"""Resumable official ModelScope download, verified against pinned HF hashes."""
from pathlib import Path
import concurrent.futures
import hashlib
import json
import threading
import time
import urllib.request
ROOT=Path(__file__).resolve().parent.parent
HOME=ROOT/'工具/本地语义验证'
TARGET=HOME/'模型/Qwen3-VL-4B-Instruct'
META=ROOT/'拾璟工作台/调研/本地语义模型_2026-10-29/Qwen3-VL-4B模型元数据.json'
STATUS=HOME/'模型准备状态.json'
CHUNK=32*1024*1024
lock=threading.Lock();last=0


def write(path,value):
    temp=path.with_suffix(path.suffix+'.tmp');temp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(path)


def file_sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
    return h.hexdigest()


if __name__=='__main__':
    started=time.time();TARGET.mkdir(parents=True,exist_ok=True)
    meta=json.loads(META.read_text(encoding='utf-8'));entries=[e for e in meta['siblings'] if e['rfilename'].endswith(('.json','.txt','.safetensors','.md'))]
    state={'model':'Qwen/Qwen3-VL-4B-Instruct','revision':meta['sha'],'phase':'downloading','download_source':'official_modelscope_with_pinned_HF_hashes','bytes_done':0,'bytes_total':sum(e['size'] for e in entries),'raw_media_uploaded':False,'paid_api_calls':0}
    index_path=HOME/'下载块索引.json';index=json.loads(index_path.read_text(encoding='utf-8')) if index_path.exists() else {'revision':meta['sha'],'files':{}}
    if index['revision']!=meta['sha']:raise ValueError('下载缓存版本不匹配')
    jobs=[]
    for entry in entries:
        name=entry['rfilename'];file=TARGET/name
        if not file.resolve().is_relative_to(TARGET.resolve()):raise ValueError('模型路径越界')
        if file.is_file():
            if file.stat().st_size!=entry['size']:raise ValueError('已有模型文件体积不匹配：'+name)
            state['bytes_done']+=entry['size'];continue
        if not name.endswith('.safetensors'):
            url='https://modelscope.cn/models/Qwen/Qwen3-VL-4B-Instruct/resolve/master/'+name
            with urllib.request.urlopen(url,timeout=45) as r:data=r.read()
            if hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()!=entry['blobId']:
                with urllib.request.urlopen('https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct/resolve/'+meta['sha']+'/'+name,timeout=45) as r:data=r.read()
                if hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()!=entry['blobId']:raise ValueError('配置文件版本校验失败')
            file.write_bytes(data);state['bytes_done']+=len(data);continue
        part=file.with_suffix('.safetensors.part');done=index['files'].setdefault(name,[])
        if not part.exists():
            if done:raise ValueError('下载索引对应文件缺失')
            with part.open('wb') as f:f.truncate(entry['size'])
        for i,start in enumerate(range(0,entry['size'],CHUNK)):
            end=min(entry['size'],start+CHUNK)-1
            if i in done:state['bytes_done']+=end-start+1
            else:jobs.append((name,i,start,end))
    write(STATUS,state)
    def download(job):
        global last
        name,i,start,end=job;error=None
        for attempt in range(4):
            try:
                url='https://modelscope.cn/models/Qwen/Qwen3-VL-4B-Instruct/resolve/master/'+name+'?part='+str(i)
                req=urllib.request.Request(url,headers={'Range':f'bytes={start}-{end}'})
                with urllib.request.urlopen(req,timeout=45) as r:
                    if r.status!=206 or r.headers.get('Content-Range','').split('/')[0]!=f'bytes {start}-{end}':raise ValueError('模型服务器未返回请求区间')
                    data=r.read(end-start+2)
                if len(data)!=end-start+1:raise ValueError('下载区间不完整')
                part=(TARGET/name).with_suffix('.safetensors.part')
                with part.open('r+b') as f:f.seek(start);f.write(data)
                with lock:
                    index['files'][name].append(i);state['bytes_done']+=len(data);write(index_path,index);write(STATUS,state)
                    if time.time()-last>10:print(f"Downloaded {state['bytes_done']/1e9:.2f}/{state['bytes_total']/1e9:.2f} GB",flush=True);last=time.time()
                return
            except Exception as e:error=e;time.sleep(min(2**attempt,8))
        raise error
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            for _ in pool.map(download,jobs):pass
        state['phase']='verifying';write(STATUS,state);checked=[]
        for entry in entries:
            file=TARGET/entry['rfilename']
            if entry['rfilename'].endswith('.safetensors'):
                candidate=file if file.exists() else file.with_suffix('.safetensors.part')
                actual=file_sha(candidate)
                if actual!=entry['lfs']['sha256']:raise ValueError('模型权重校验失败：'+file.name)
                if candidate!=file:candidate.replace(file)
                checked.append({'file':file.name,'bytes':file.stat().st_size,'sha256':actual,'official_sha256_matched':True})
            else:
                data=file.read_bytes()
                if hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()!=entry['blobId']:raise ValueError('已有配置文件校验失败：'+file.name)
        state.update(phase='ready',directory=str(TARGET),seconds=time.time()-started,checked=checked);write(STATUS,state);print('MODEL_READY_AND_VERIFIED',flush=True)
    except Exception as e:
        state.update(phase='failed',error=str(e));write(STATUS,state);raise

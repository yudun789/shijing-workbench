"""Download a pinned public model only. Never reads course materials."""
from pathlib import Path
import hashlib
import json
import os
import time
ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / '工具/本地语义验证/模型/Qwen3-VL-4B-Instruct'
META = ROOT / '拾璟工作台/调研/本地语义模型_2026-10-29/Qwen3-VL-4B模型元数据.json'
STATUS = ROOT / '工具/本地语义验证/模型准备状态.json'
os.environ['HF_HOME'] = str(ROOT / '工具/本地语义验证/下载缓存')
os.environ['HF_HUB_DISABLE_XET'] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['HF_HUB_ETAG_TIMEOUT'] = '20'
os.environ['HF_HUB_DOWNLOAD_TIMEOUT'] = '60'


def save(value):
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    temp = STATUS.with_suffix('.tmp'); temp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(STATUS)


if __name__ == '__main__':
    from huggingface_hub import snapshot_download
    meta=json.loads(META.read_text(encoding='utf-8'));started=time.time()
    state={'model':'Qwen/Qwen3-VL-4B-Instruct','revision':meta['sha'],'phase':'downloading','raw_media_uploaded':False,'paid_api_calls':0}
    save(state)
    try:
        snapshot_download(repo_id=state['model'],revision=state['revision'],local_dir=TARGET,
                          allow_patterns=['*.json','*.safetensors','*.txt','README.md'],max_workers=2)
        checked=[]
        for entry in meta['siblings']:
            if not entry['rfilename'].endswith('.safetensors'):continue
            file=TARGET/entry['rfilename'];expected=entry.get('lfs',{}).get('sha256')
            h=hashlib.sha256()
            with file.open('rb') as f:
                for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
            actual=h.hexdigest()
            if file.stat().st_size!=entry['size'] or (expected and expected!=actual):raise ValueError('模型文件校验失败：'+file.name)
            checked.append({'file':file.name,'bytes':file.stat().st_size,'sha256':actual,'official_sha256_matched':bool(expected)})
        state.update(phase='ready',directory=str(TARGET),seconds=time.time()-started,checked=checked);save(state)
        print(json.dumps({'phase':'ready','revision':state['revision'],'seconds':state['seconds']},ensure_ascii=False))
    except Exception as e:
        state.update(phase='failed',error=str(e),seconds=time.time()-started);save(state);raise

"""Real local media operations. Every command uses argument lists and new outputs."""
import difflib,hashlib,json,math,re,subprocess,zipfile,uuid,time,wave
import xml.etree.ElementTree as ET
from pathlib import Path
from functools import lru_cache
import numpy as np
from PIL import Image,ImageFilter
from core import ROOT,MEDIA_BIN,within
from decision_service import write_json

@lru_cache(maxsize=12)
def rough_waveform(path, modified_ns, file_size):
    """Return 10 ms peak levels from the generated stereo preview."""
    from base64 import b64encode
    try:
        result=subprocess.run([str(MEDIA_BIN/'ffmpeg.exe'),'-nostdin','-v','error','-i',str(path),
                               '-vn','-ac','2','-ar','4000','-f','s16le','pipe:1'],
                              capture_output=True,timeout=90,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise ValueError('暂时无法读取粗剪音频波形') from exc
    if result.returncode or not result.stdout:
        raise ValueError('粗剪音轨没有可读取的波形')
    pcm=np.frombuffer(result.stdout,dtype='<i2')
    # Keep both channels so out-of-phase audio does not cancel out.
    width=80
    blocks,tail=divmod(pcm.size,width)
    peaks=np.empty(blocks+bool(tail),dtype=np.uint8)
    def levels(frames):
        peak=np.maximum(frames.max(axis=1).astype(np.int32),-frames.min(axis=1).astype(np.int32))
        return np.minimum(255,(peak+127)//128).astype(np.uint8)
    if blocks:peaks[:blocks]=levels(pcm[:blocks*width].reshape(-1,width))
    if tail:peaks[-1:]=levels(pcm[blocks*width:].reshape(1,-1))
    return {'rate':100,'peaks':b64encode(peaks).decode('ascii')}


def fingerprint(path):
    p=within(path);s=p.stat();return {'path':str(p),'bytes':s.st_size,'mtime_ns':s.st_mtime_ns}


@lru_cache(maxsize=128)
def _image_alpha_bounds(path, modified_ns, file_size):
    with Image.open(path) as image:
        if 'A' in image.getbands():bounds=image.getchannel('A').getbbox()
        elif 'transparency' in image.info:bounds=image.convert('RGBA').getchannel('A').getbbox()
        else:bounds=(0,0,*image.size)
        return image.size,bounds


def visible_image_bounds(path,placement):
    try:
        path=within(path);info=path.stat()
        (width,height),bounds=_image_alpha_bounds(path,info.st_mtime_ns,info.st_size)
    except (OSError,ValueError,Image.DecompressionBombError):
        return placement
    if bounds is None:return None
    left,top,right,bottom=bounds
    # Match SVG xMidYMid meet and the rendered page's object-fit:contain.
    scale=min(placement['w']/width,placement['h']/height)
    x=placement['x']+(placement['w']-width*scale)/2
    y=placement['y']+(placement['h']-height*scale)/2
    return {'x':x+left*scale,'y':y+top*scale,'w':(right-left)*scale,'h':(bottom-top)*scale}


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()
def run(args,timeout=None,cwd=None,progress=None,progress_file=None,phase='capture'):
    args=[str(a) for a in args];final=None;temporary=None
    if Path(args[0]).name.lower()=='ffmpeg.exe' and args[-1] not in {'-','pipe:1'} and Path(args[-1]).suffix.lower() in {'.mp4','.mov','.mkv','.webm','.wav','.png','.jpg','.mp3'}:
        final=within(args[-1]);temporary=final.with_name(final.stem+'.partial-'+uuid.uuid4().hex[:8]+final.suffix);args[-1]=str(temporary)
    if progress and progress_file:
        child=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd=cwd,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0));started=time.monotonic();last=None
        try:
            while child.poll() is None:
                if timeout and time.monotonic()-started>timeout:
                    task='Premiere 操作' if phase=='premiere_produce' else '画面截图'
                    raise ValueError(f'{task}超时，已保留完成结果')
                try:
                    state=json.loads(Path(progress_file).read_text(encoding='utf-8'))
                    from queue_context import worker_message
                    message=worker_message(state,'生成候选截图')
                    if message!=last:progress(phase,message);last=message
                except (OSError,json.JSONDecodeError):pass
                time.sleep(.25)
            stdout,stderr=child.communicate();p=subprocess.CompletedProcess(args,child.returncode,stdout,stderr)
        finally:
            if child.poll() is None:child.terminate();child.wait(timeout=30)
    else:p=subprocess.run(args,capture_output=True,timeout=timeout,cwd=cwd,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if p.returncode:raise ValueError('本地媒体处理失败：'+p.stderr.decode('utf-8','replace')[-1800:])
    if final:
        if not temporary.exists() or not temporary.stat().st_size:raise ValueError('媒体工具未生成有效输出')
        if temporary.suffix.lower() in {'.png','.jpg'}:
            with Image.open(temporary) as im:im.verify()
        else:
            check=subprocess.run([str(MEDIA_BIN/'ffprobe.exe'),'-v','error','-show_streams','-of','json',str(temporary)],capture_output=True)
            if check.returncode or not json.loads(check.stdout).get('streams'):raise ValueError('媒体输出检查失败，未提交产物')
        try:
            temporary.replace(final)
        except PermissionError as error:
            # Premiere can keep an already-imported file open during a retry.
            # Reuse it only when the new render is byte-for-byte identical.
            if final.is_file() and final.stat().st_size==temporary.stat().st_size and sha(final)==sha(temporary):
                temporary.unlink()
            else:
                raise ValueError(f'媒体文件 {final.name} 正被其他程序占用，且本次内容不同；已保留原文件和新生成的临时文件') from error
    return p.stdout
def probe(path):
    p=within(path)
    if p.suffix.lower() in {'.png','.jpg','.jpeg','.webp','.bmp'}:
        with Image.open(p) as im:im.verify()
    d=json.loads(run([MEDIA_BIN/'ffprobe.exe','-v','error','-show_streams','-show_format','-of','json',p],30))
    return {'fingerprint':fingerprint(p),'duration':float(d.get('format',{}).get('duration',0)),
            'streams':[{k:s.get(k) for k in ('index','codec_type','codec_name','width','height','r_frame_rate','sample_rate','channels','channel_layout','duration','pix_fmt')} for s in d['streams']]}
def audition(path,index,channel,out,start=30,duration=60,info=None):
    info=probe(path) if info is None else info
    stream=next((s for s in info['streams'] if s['index']==index and s['codec_type']=='audio'),None)
    if not stream:raise ValueError('音轨不存在')
    if channel not in ('stereo','left','right'):raise ValueError('试听声道无效')
    lengths=[]
    for value in (info.get('duration'),stream.get('duration')):
        try:length=float(value)
        except (TypeError,ValueError):continue
        if math.isfinite(length) and length>0:lengths.append(length)
    length=min(lengths,default=0)
    offset=max(0,min(start,length-duration))
    args=[MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-ss',offset,'-i',path,'-t',duration,'-map',f'0:{index}']
    if channel!='stereo':
        if (stream['channels'] or 0)<2 and channel=='right':raise ValueError('单声道没有右声道')
        args+=['-af','pan=mono|c0=c'+('0' if channel=='left' else '1')]
    run(args+['-c:a','pcm_s16le',out],120)
    return [offset,min(offset+duration,length) if length else offset+duration]

def cut_audio_preview(audio,start,end,offset,out):
    start+=offset
    end+=offset
    if end<=0:raise ValueError('所选主收音未覆盖这个位置')
    channel=audio['channel']
    filters=[]
    if channel in ('left','right'):
        filters.append('pan=mono|c0=c'+('0' if channel=='left' else '1'))
    if start<0:
        filters.append(f'adelay={round(-start*1000)}:all=1')
    args=[MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-ss',max(0,start),'-i',audio['path'],
          '-map',f'0:{audio["stream_index"]}','-vn','-t',end-start]
    if filters:args.extend(['-af',','.join(filters)])
    run(args+['-ac',1 if channel in ('left','right') else 2,'-ar',24000,'-c:a','pcm_s16le',out],90)
    with wave.open(str(out),'rb') as preview:
        if preview.getnframes():return
    out.unlink(missing_ok=True)
    raise ValueError('所选主收音未覆盖这个位置')

def pcm(path,index=0,start=0,duration=90,rate=4000):
    return np.frombuffer(run([MEDIA_BIN/'ffmpeg.exe','-v','error','-ss',start,'-i',path,'-t',duration,'-map',f'0:a:{index}','-vn','-ac','1','-ar',rate,'-f','f32le','pipe:1'],120),dtype='<f4').astype(float)
def sync_offset(video,audio,video_audio_track=0,audio_track=0):
    a=pcm(video,video_audio_track);b=pcm(audio,audio_track)
    if min(len(a),len(b))<4000 or min(np.std(a),np.std(b))<1e-5:raise ValueError('音频过短或过静，需手工填写偏移并核对')
    # Envelope plus FFT, bounded to ±30 seconds. Returned offset: audio_time = video_time + offset.
    env=lambda x:np.sqrt(np.mean(x[:len(x)//80*80].reshape(-1,80)**2,axis=1))
    a=env(a);b=env(b);a-=a.mean();b-=b.mean();n=1<<(len(a)+len(b)-2).bit_length()
    c=np.fft.irfft(np.fft.rfft(b,n)*np.fft.rfft(a[::-1],n),n)[:len(a)+len(b)-1]
    lags=np.arange(len(c))-(len(a)-1);mask=np.abs(lags)<=1500;pos=np.where(mask)[0][np.argmax(c[mask])]
    return {'offset_seconds':round(float(lags[pos])*.02,3),'method':'本地波形包络互相关候选，需试听确认','confirmed':False}
def office_content(path,out):
    path=within(path);out.mkdir(parents=True,exist_ok=True);ns={'a':'http://schemas.openxmlformats.org/drawingml/2006/main','w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist())>1024**3:raise ValueError('文档解包体积过大')
        if path.suffix.lower()=='.docx':
            t=ET.fromstring(z.read('word/document.xml'));return {'text':'\n'.join(''.join(n.itertext()) for n in t.findall('.//w:t',ns)),'pages':[]}
        from production_ppt_images import extract_content_images
        content_images=extract_content_images(path,out)
        pages=[]
        for name in sorted((n for n in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+.xml',n)),key=lambda n:int(re.search(r'(\d+)\.xml',n)[1])):
            t=ET.fromstring(z.read(name));page=int(re.search(r'(\d+)\.xml',name)[1])
            pages.append({'page':page,'text':'\n'.join(n.text or '' for n in t.findall('.//a:t',ns)),'images':content_images.get(page,[])})
        return {'text':'\n\n'.join(p['text'] for p in pages),'pages':pages}
def document(path,out):
    p=within(path)
    if p.suffix.lower() in {'.docx','.pptx'}:return office_content(p,out)
    if p.suffix.lower() in {'.txt','.md','.srt'}:return {'text':p.read_text(encoding='utf-8-sig'),'pages':[]}
    raise ValueError('文稿支持TXT、DOCX，PPT支持PPTX')
def detect_region(path):
    p=within(path)
    if p.suffix.lower() not in {'.png','.jpg','.jpeg','.webp','.bmp'}:raise ValueError('请先选取底板稳定帧识别区域')
    im=Image.open(p).convert('RGB').resize((96,54));arr=np.array(im,dtype=float);edge=np.mean(np.abs(np.diff(arr,axis=0,prepend=arr[:1])),axis=2)+np.mean(np.abs(np.diff(arr,axis=1,prepend=arr[:,:1])),axis=2)
    # Largest low-detail rectangle inside the central canvas; candidate only, never auto-approved.
    allowed=(edge<15);allowed[:9]=False;allowed[46:]=False;allowed[:,:7]=False;allowed[:,87:]=False
    heights=np.zeros(96,dtype=int);best=(0,0,0,0,0)
    for y in range(54):
        heights=np.where(allowed[y],heights+1,0);stack=[]
        for x in range(97):
            h=int(heights[x]) if x<96 else 0;start=x
            while stack and stack[-1][1]>h:
                left,old=stack.pop();area=(x-left)*old
                if old>=7 and x-left>=18 and area>best[0]:best=(area,left,y-old+1,x-left,old)
                start=left
            if not stack or stack[-1][1]<h:stack.append((start,h))
    if not best[0]:
        return {'status':'unobserved','reason':'底板未检出满足尺寸的低细节区域'}
    _,x,y,w,h=best
    return {'x':x*20,'y':y*20,'w':w*20,'h':h*20,'status':'candidate_needs_review','method':'低细节最大矩形候选；须避开底板装饰并人工确认'}
def text_differences(spoken,script):
    a=''.join(w.get('display',w.get('text','')) for w in spoken);b=re.sub(r'\s+','',script);out=[]
    index=[]
    for w in spoken:index.extend([w]*len(w.get('display',w.get('text',''))))
    for tag,a0,a1,b0,b1 in difflib.SequenceMatcher(None,a,b,autojunk=False).get_opcodes():
        if tag!='equal':out.append({'kind':tag,'spoken':a[a0:a1],'script':b[b0:b1],'start':index[min(a0,len(index)-1)]['start'] if index else 0,'end':index[min(max(a0,a1-1),len(index)-1)]['end'] if index else 0,'status':'difference_not_proven_speech_error'})
    return out
def cut_candidates(words):
    cuts=[]
    for a,b in zip(words,words[1:]):
        if b['start']-a['end']>2.2:cuts.append({'id':'cut-'+str(len(cuts)+1),'start':a['end']+.3,'end':b['start']-.3,'reason':'明显长间隙候选，保留两侧自然停顿','enabled':False,'status':'needs_review'})
    # Adjacent repeated clauses only; multi-camera sources are never compared as duplicate takes.
    clauses=[];current=[]
    for w in words:
        if current and (w['start']-current[-1]['end']>.6 or len(''.join(x['text'] for x in current))>45):clauses.append(current);current=[]
        current.append(w)
    if current:clauses.append(current)
    for a,b in zip(clauses,clauses[1:]):
        ta=''.join(w['text'] for w in a);tb=''.join(w['text'] for w in b)
        if min(len(ta),len(tb))>=6 and difflib.SequenceMatcher(None,ta,tb).ratio()>.78:
            score=lambda c:(len(''.join(w['text'] for w in c)), -sum(max(0,y['start']-x['end']-.3) for x,y in zip(c,c[1:])))
            drop=a if score(b)>=score(a) else b
            cuts.append({'id':'cut-'+str(len(cuts)+1),'start':drop[0]['start'],'end':drop[-1]['end'],'reason':'相邻相似表达候选，优先更完整且间隙较少的一遍；需要核对','enabled':False,'status':'needs_review'})
    return cuts
def kept_spans(duration,cuts):
    intervals=sorted((max(0,float(c['start'])),min(duration,float(c['end']))) for c in cuts if c.get('enabled'))
    cursor=0;out=[]
    for a,b in intervals:
        if b<=a:raise ValueError('删剪区间无效')
        if a>cursor:out.append((cursor,a))
        cursor=max(cursor,b)
    if cursor<duration:out.append((cursor,duration))
    if not out:raise ValueError('不能删除整条课')
    return out

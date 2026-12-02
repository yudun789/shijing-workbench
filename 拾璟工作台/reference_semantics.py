"""Operational evidence preparation: local ASR/alignment and reference indexes.

This does not claim autonomous visual-language understanding. Semantic conclusions
are separately reviewed against the prepared images and continuous excerpts.
"""
from course_fonts import RUNTIME_FONT
from pathlib import Path
import gc
import json
import math
import sqlite3
import subprocess
import sys
import time
import wave

ROOT=Path(__file__).resolve().parent.parent
OUT=ROOT/'拾璟数据/semantic'
OUT.mkdir(parents=True,exist_ok=True)
DB=ROOT/'拾璟数据/workbench.sqlite3'
FFMPEG=ROOT/'工具/ffmpeg-portable/ffmpeg-9.0.2-essentials_build/bin/ffmpeg.exe'


def read_sources():
    db=sqlite3.connect(DB);db.row_factory=sqlite3.Row
    result=[dict(r) for r in db.execute('SELECT * FROM sources ORDER BY name')];db.close()
    return result


def save(path,obj):
    temp=path.with_suffix(path.suffix+'.tmp');temp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(path)


def overview():
    from PIL import Image,ImageDraw,ImageFont
    font=ImageFont.truetype(str(RUNTIME_FONT),18)
    reports=[]
    for source in read_sources():
        analysis=json.loads(source['analysis']);folder=ROOT/'拾璟数据'/analysis['sample_directory'];frames=sorted(folder.glob('*.jpg'))
        indices=sorted(set(round(i*(len(frames)-1)/31) for i in range(32)))
        canvas=Image.new('RGB',(1536,72+len(indices)//4*244+(244 if len(indices)%4 else 0)),'#edf3f6');draw=ImageDraw.Draw(canvas)
        draw.text((16,18),source['name']+'  |  全片等距索引  |  两秒采样',font=font,fill='#153e57')
        for n,index in enumerate(indices):
            x=n%4*384;y=72+n//4*244
            with Image.open(frames[index]) as image:canvas.paste(image.resize((376,212)),(x+4,y))
            t=index*2;draw.text((x+8,y+213),f'{t//60:02d}:{t%60:02d}  /  {t}s',font=font,fill='#153e57')
        target=OUT/(Path(source['name']).stem+'_总览.jpg');canvas.save(target,quality=90)
        reports.append({'id':source['id'],'name':source['name'],'duration':source['duration'],'overview':str(target),'times':[i*2 for i in indices]})
    save(OUT/'总览索引.json',reports)
    print(json.dumps(reports,ensure_ascii=False),flush=True)


def transcribe():
    import numpy as np
    import torch
    from qwen_asr import Qwen3ASRModel
    config=json.loads((ROOT/'工具/Qwen运行环境/运行参数.json').read_text(encoding='utf-8-sig'))
    state={'status':'preparing_audio','completed_chunks':0,'total_chunks':0,'model':'Qwen3-ASR-1.7B','alignment_model':'Qwen3-ForcedAligner-0.6B','raw_media_uploaded':False,'paid_api_calls':0}
    sources=read_sources();jobs=[]
    for source in sources:
        folder=OUT/source['id'];folder.mkdir(exist_ok=True)
        audio=folder/'audio16k.wav'
        if not audio.exists():
            subprocess.run([str(FFMPEG),'-hide_banner','-loglevel','error','-i',source['path'],'-map','0:a:0','-ac','1','-ar','16000','-c:a','pcm_s16le',str(audio)],check=True,capture_output=True)
        for index,start in enumerate(range(0,math.ceil(source['duration']),60)):
            jobs.append({'source_id':source['id'],'source_name':source['name'],'index':index,'core_start':start,'core_end':min(start+60,source['duration']),'start':max(0,start-2),'end':min(start+62,source['duration']),'folder':str(folder),'audio':str(audio)})
    state.update(status='asr',total_chunks=len(jobs));save(OUT/'语义准备状态.json',state)
    def load_audio(job):
        with wave.open(job['audio'],'rb') as audio:
            audio.setpos(int(job['start']*16000));data=audio.readframes(int((job['end']-job['start'])*16000))
        return np.frombuffer(data,dtype='<i2').astype(np.float32)/32768
    model=Qwen3ASRModel.from_pretrained(config['asr_model'],dtype=torch.bfloat16,device_map='cuda:0',attn_implementation='sdpa',max_inference_batch_size=1,max_new_tokens=1536)
    for job in jobs:
        target=Path(job['folder'])/f"chunk_{job['index']:03d}_asr.json"
        if not target.exists():
            started=time.perf_counter();result=model.transcribe(audio=(load_audio(job),16000),language=None,context='',return_time_stamps=False)[0]
            save(target,{**job,'text':result.text,'language':result.language,'elapsed_seconds':round(time.perf_counter()-started,3),'unverified_machine_transcript':True})
        state['completed_chunks']+=1;state['current_source']=job['source_name'];save(OUT/'语义准备状态.json',state)
        print(f"ASR {state['completed_chunks']}/{len(jobs)} {job['source_name']} {job['core_start']}s",flush=True)
    del model;gc.collect();torch.cuda.empty_cache()
    from qwen_asr.inference.qwen3_forced_aligner import Qwen3ForcedAligner
    aligner=Qwen3ForcedAligner.from_pretrained(config['alignment_model'],dtype=torch.bfloat16,device_map='cuda:0',attn_implementation='sdpa')
    state.update(status='alignment',aligned_chunks=0)
    for job in jobs:
        target=Path(job['folder'])/f"chunk_{job['index']:03d}_aligned.json"
        if not target.exists():
            recognized=json.loads((Path(job['folder'])/f"chunk_{job['index']:03d}_asr.json").read_text(encoding='utf-8'))
            language='English' if job['source_name'] in {'批量课5.mp4','批量课6.mp4'} else 'Chinese'
            result=aligner.align(audio=(load_audio(job),16000),text=recognized['text'],language=language)[0]
            words=[{'text':w.text,'start':round(w.start_time+job['start'],3),'end':round(w.end_time+job['start'],3)} for w in result]
            save(target,{**job,'text':recognized['text'],'words':words,'timestamp_quantization_ms':80,'unverified_machine_transcript':True})
        state['aligned_chunks']+=1;save(OUT/'语义准备状态.json',state)
    for source in sources:
        folder=OUT/source['id'];words=[];chunks=[]
        for job in [j for j in jobs if j['source_id']==source['id']]:
            data=json.loads((folder/f"chunk_{job['index']:03d}_aligned.json").read_text(encoding='utf-8'))
            words.extend(w for w in data['words'] if job['core_start']<=(w['start']+w['end'])/2<job['core_end'])
            chunks.append({'start':job['start'],'end':job['end'],'text':data['text']})
        save(folder/'transcript.json',{'source_id':source['id'],'source_name':source['name'],'duration':source['duration'],'words':words,'chunks':chunks,'unverified_machine_transcript':True})
        lines=[]
        for begin in range(0,math.ceil(source['duration']),15):
            joiner=' ' if source['name'] in {'批量课5.mp4','批量课6.mp4'} else ''
            content=joiner.join(w['text'] for w in words if begin<=(w['start']+w['end'])/2<begin+15)
            lines.append(f'[{begin//60:02d}:{begin%60:02d} - {int(min(begin+15,source["duration"]))//60:02d}:{int(min(begin+15,source["duration"]))%60:02d}] {content}')
        (OUT/(Path(source['name']).stem+'_按时间阅读.txt')).write_text('\n'.join(lines),encoding='utf-8')
    state.update(status='complete',semantic_rules_inferred=False);save(OUT/'语义准备状态.json',state)
    print(json.dumps(state,ensure_ascii=False),flush=True)


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='overview':overview()
    else:transcribe()

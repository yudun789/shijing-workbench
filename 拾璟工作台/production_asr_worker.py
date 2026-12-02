"""Offline, checkpointed Qwen ASR/forced alignment in the existing isolated runtime."""
from pathlib import Path
import dataclasses,json,os,sys,time,traceback
ROOT=Path(__file__).resolve().parent.parent
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1')
runtime=json.loads((ROOT/'工具/Qwen运行环境/运行参数.json').read_text(encoding='utf-8'))
compat=Path(runtime['extra_environment']['PYTHONPATH'])
if compat.resolve()!=(ROOT/'工具/Qwen运行环境/Lib/site-packages').resolve():raise ValueError('语音兼容路径与项目依赖目录不符')
sys.path.insert(0,str(compat))
if __name__=='__main__':
    job=Path(sys.argv[1]).resolve()
    if not job.is_relative_to((ROOT/'拾璟数据/制作项目_v1').resolve()):raise ValueError('转写任务路径无效')
    d=json.loads(job.read_text(encoding='utf-8'))
    def save():
        from atomic_json import write;write(job,d)
    from production_gpu import gpu_lease
    def waiting():d.update(status='waiting_resource');save()
    lease=gpu_lease(waiting);lease.__enter__()
    try:
        import socket
        original=socket.socket.connect
        def local(self,address):
            if isinstance(address,tuple) and address[0] not in {'127.0.0.1','localhost','::1'}:raise RuntimeError('本地转写禁止远程连接')
            return original(self,address)
        socket.socket.connect=local
        import torch,numpy as np,soundfile as sf
        from qwen_asr import Qwen3ASRModel
        modeldir=ROOT/'工具/本地语音验证/模型'
        timed=not d.get('instruction_only')
        alignment={'forced_aligner':str(modeldir/'Qwen3-ForcedAligner-0.6B'),
                   'forced_aligner_kwargs':{'dtype':torch.bfloat16,'device_map':'cuda:0','attn_implementation':'sdpa'}} if timed else {}
        model=Qwen3ASRModel.from_pretrained(str(modeldir/'Qwen3-ASR-1.7B'),dtype=torch.bfloat16,device_map='cuda:0',
                attn_implementation='sdpa',max_inference_batch_size=1,max_new_tokens=1024,**alignment)
        audio,rate=sf.read(d['audio'],dtype='float32');d.update(status='running',total_seconds=len(audio)/rate);save()
        chunks=d.setdefault('chunks',[])
        for start in range(0,len(audio),rate*45):
            at=start/rate
            if any(c['start']==at for c in chunks):continue
            lo=max(0,start-2*rate);hi=min(len(audio),start+47*rate);end=min(len(audio)/rate,at+45)
            result=model.transcribe(audio=(audio[lo:hi],rate),language='Chinese',context=d.get('context',''),return_time_stamps=timed)[0]
            raw=[{'text':w.text,'start':lo/rate+w.start_time,'end':lo/rate+w.end_time} for w in result.time_stamps.items] if timed else []
            from asr_segments import core_words
            words=core_words(raw,at,end)
            chunks.append({'start':at,'core_end':end,'context':[lo/rate,hi/rate],'text':result.text,'raw_timed_items':raw,'words':words});d['completed_seconds']=end;save();torch.cuda.empty_cache()
        d.update(status='done',words=[w for c in chunks for w in c['words']],raw_media_uploaded=False,paid_api_calls=0);save()
    except Exception as e:d.update(status='failed',error=str(e));save();traceback.print_exc();raise
    finally:lease.__exit__(None,None,None)

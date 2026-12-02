"""One local GPU job; exits and releases model memory when the batch finishes."""
from pathlib import Path
import argparse
import json
import os
import socket
import time
import traceback
ROOT=Path(__file__).resolve().parent.parent
MODEL=ROOT/'工具/本地语义验证/模型/Qwen3-VL-4B-Instruct'
os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1';os.environ['HF_HUB_DISABLE_TELEMETRY']='1'
os.environ['HF_HOME']=str(ROOT/'工具/本地语义验证/下载缓存')
from semantic_contract import SYSTEM,parse_result


def save(path,value):
    from atomic_json import write;write(path,value)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('job');args=parser.parse_args()
    job_file=Path(args.job).resolve();allowed=ROOT/'拾璟数据/语义判定_v1/jobs'
    if not job_file.is_relative_to(allowed.resolve()):raise ValueError('任务路径不在本地语义目录')
    job=json.loads(job_file.read_text(encoding='utf-8'));started=time.time();job.update(status='loading',started=started);save(job_file,job)
    import msvcrt
    gpu_lock=(ROOT/'工具/本地语义验证/semantic-worker.lock').open('a+b')
    gpu_lock.seek(0);gpu_lock.write(b'1');gpu_lock.flush();gpu_lock.seek(0)
    while True:
        try:msvcrt.locking(gpu_lock.fileno(),msvcrt.LK_NBLCK,1);break
        except OSError:
            job.update(status='waiting_resource');save(job_file,job);time.sleep(1)
    # Inference cannot establish remote network connections, even if a model asset tries to do so.
    connect=socket.socket.connect
    def local_connect(self,address):
        if isinstance(address,tuple) and address[0] not in {'127.0.0.1','localhost','::1'}:raise RuntimeError('离线推理禁止远程网络连接')
        return connect(self,address)
    socket.socket.connect=local_connect
    try:
        import torch
        from PIL import Image
        from transformers import Qwen3VLForConditionalGeneration,AutoProcessor
        torch.set_num_threads(6)
        model=Qwen3VLForConditionalGeneration.from_pretrained(str(MODEL),dtype=torch.bfloat16,device_map='cuda:0',attn_implementation='sdpa',local_files_only=True)
        processor=AutoProcessor.from_pretrained(str(MODEL),min_pixels=256*256,max_pixels=768*768,local_files_only=True)
        job.update(status='running',model_load_seconds=time.time()-started,results=job.get('cached_results',[]));save(job_file,job)
        for case in job['inputs']:
            at=time.time();content=[]
            if case.get('image'):
                image=Path(case['image']).resolve()
                if not image.is_relative_to(ROOT.resolve()):raise ValueError('配图路径越界')
                with Image.open(image) as source:
                    picture=source.convert('RGBA')
                    canvas=Image.new('RGBA',picture.size,'white');canvas.alpha_composite(picture);picture=canvas.convert('RGB')
                    picture.thumbnail((768,768),Image.Resampling.LANCZOS)
                content.append({'type':'image','image':picture})
            content.append({'type':'text','text':json.dumps(case['payload'],ensure_ascii=False)})
            messages=[{'role':'system','content':[{'type':'text','text':SYSTEM}]},{'role':'user','content':content}]
            result=None;raw='';error=None
            for attempt in range(2):
                inputs=processor.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,return_dict=True,return_tensors='pt').to(model.device)
                job.update(current_scene=case['scene_id'],current_input_tokens=inputs['input_ids'].shape[-1],current_started=time.time())
                save(job_file,job)
                with torch.inference_mode():generated=model.generate(**inputs,max_new_tokens=650,do_sample=False,repetition_penalty=1.02)
                raw=processor.decode(generated[0][inputs['input_ids'].shape[-1]:],skip_special_tokens=True)
                try:result=parse_result(raw,case['payload']);break
                except (ValueError,TypeError,KeyError) as e:
                    error=str(e);messages.append({'role':'assistant','content':[{'type':'text','text':raw}]});messages.append({'role':'user','content':[{'type':'text','text':'结果检查未通过：'+error+'。请依据最初资料修正，只返回规定的JSON。不要伪造引用。'}]})
            row={'scene_id':case['scene_id'],'cache_key':case['cache_key'],'seconds':time.time()-at,'raw_output':raw,'input_tokens':inputs['input_ids'].shape[-1],
                 'image_processed_size':list(picture.size) if case.get('image') else None,
                 'result':result,'status':'candidate' if result and result['ready_for_candidate_trial'] else 'needs_review' if result else 'invalid_output','error':None if result else error}
            job['results'].append(row);job['completed']=len(job['results']);job['gpu_peak_gib']=torch.cuda.max_memory_allocated()/2**30;save(job_file,job)
            del inputs,generated
            torch.cuda.empty_cache()
            print(json.dumps({'scene':row['scene_id'],'status':row['status'],'seconds':round(row['seconds'],2)},ensure_ascii=False),flush=True)
        job.update(status='done',seconds=time.time()-started,finished=time.time(),remote_network_allowed=False,raw_media_uploaded=False,paid_api_calls=0);save(job_file,job)
    except Exception as e:
        job.update(status='failed',error=str(e),finished=time.time());save(job_file,job);traceback.print_exc();raise

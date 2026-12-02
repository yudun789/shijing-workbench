"""Two checkpointed local inference phases; no cloud or arbitrary generated code."""
import json,os,socket,sys,time,traceback
from pathlib import Path
from core import ROOT
from design_skill_contract import policy,system_prompt,check_planning,check_review
from project_sample_rules import SAMPLE_PROMPT,check_frame
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1')

if __name__=='__main__':
    task=Path(sys.argv[1]).resolve()
    if not task.is_relative_to((ROOT/'拾璟数据/制作项目_v1').resolve()):raise ValueError('任务路径不属于本机项目')
    d=json.loads(task.read_text(encoding='utf-8'));p=policy()
    if p['hash']!=d['policy_hash']:raise ValueError('设计技能资料已变化，请重新排队')
    from atomic_json import write
    sample_stage=d['stage']=='sample'
    if d['stage']=='instruction':
        from production_instruction import check_model
        prompt=d['prompt']
        check=lambda raw,case:check_model(raw,case['payload'])
    else:
        prompt=SAMPLE_PROMPT if sample_stage else system_prompt(d['stage'],p)
        check=check_frame if sample_stage else check_planning if d['stage']=='plan' else check_review
    def save():write(task,d)
    from production_gpu import gpu_lease
    def waiting():d.update(status='waiting_resource');save()
    with gpu_lease(waiting):
        try:
            connect=socket.socket.connect
            def local(self,address):
                if isinstance(address,tuple) and address[0] not in {'localhost','127.0.0.1','::1'}:raise RuntimeError('设计技能本地推理禁止远程连接')
                return connect(self,address)
            socket.socket.connect=local
            import torch
            from PIL import Image
            from transformers import Qwen3VLForConditionalGeneration,AutoProcessor
            started=time.time();d.update(status='loading');save();torch.set_num_threads(6)
            modeldir=ROOT/'工具/本地语义验证/模型/Qwen3-VL-4B-Instruct'
            model=Qwen3VLForConditionalGeneration.from_pretrained(str(modeldir),dtype=torch.bfloat16,device_map='cuda:0',attn_implementation='sdpa',local_files_only=True)
            processor=AutoProcessor.from_pretrained(str(modeldir),min_pixels=256*256,max_pixels=960*540,local_files_only=True)
            d.update(status='running',model_load_seconds=time.time()-started);save()
            for case in d['inputs']:
                if any(r['cache_key']==case['cache_key'] for r in d.get('results',[])):continue
                d['current_scene']=case['scene_id'];d['current_scene_title']=case['payload'].get('title') or case['payload'].get('scene_title');save()
                content=[]
                for name in case.get('images',[]):
                    file=Path(name).resolve()
                    if not file.is_relative_to(task.parent.resolve()):raise ValueError('候选截图路径越界')
                    with Image.open(file) as im:
                        im=im.convert('RGB');im.thumbnail((960,540));content.append({'type':'image','image':im.copy()})
                content.append({'type':'text','text':json.dumps(case['payload'],ensure_ascii=False)})
                messages=[{'role':'system','content':[{'type':'text','text':prompt}]},{'role':'user','content':content}]
                raw='';result=None;error=None;at=time.time()
                for attempt in range(2):
                    inputs=processor.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,return_dict=True,return_tensors='pt').to(model.device)
                    with torch.inference_mode():generated=model.generate(**inputs,max_new_tokens=800 if sample_stage else 650,do_sample=False,repetition_penalty=1.05)
                    raw=processor.decode(generated[0][inputs['input_ids'].shape[-1]:],skip_special_tokens=True)
                    try:result=check(raw,case);break
                    except (ValueError,KeyError,TypeError) as exc:
                        error=str(exc);messages.extend([{'role':'assistant','content':[{'type':'text','text':raw}]},{'role':'user','content':[{'type':'text','text':'格式检查失败：'+error+'。保持输入事实，仅修正JSON。'}]}])
                d.setdefault('results',[]).append({'scene_id':case['scene_id'],'cache_key':case['cache_key'],'result':result,'raw_output':raw,'error':None if result else error,'seconds':time.time()-at,'input_tokens':inputs['input_ids'].shape[-1]});d['completed']=len(d['results']);save();del inputs,generated;torch.cuda.empty_cache()
            d.update(status='done',current_scene=None,raw_media_uploaded=False,paid_api_calls=0);save()
        except Exception as e:d.update(status='failed',error=str(e));save();traceback.print_exc();raise

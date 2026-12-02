"""Offline Qwen worker used only for rough-cut recommendations."""
import json,os,sys
from pathlib import Path
from production_local_cuts import SYSTEM,checked
from atomic_json import write
from core import ROOT


def cut_input(words):
    # Positions in the compact prompt are local to the segment.
    tokens=[[i,w.get('display') or w['text']] for i,w in enumerate(words,1)]
    return (f'Use only the integer labels 1 to {len(words)} from these '
            '[index,text] pairs. Do not count characters. '
            'Return {"cuts":[]} when no reliable cut can be located.\n'
            +json.dumps(tokens,ensure_ascii=False,separators=(',',':')))


def validated_cuts(result,words):
    rows=result.get('cuts')
    if not isinstance(rows,list) or len(rows)>100:
        raise ValueError('Invalid rough-cut response')
    accepted=[]
    for row in rows:
        if not isinstance(row,dict):
            continue
        start,end=row.get('start_word'),row.get('end_word')
        if type(start) is not int or type(end) is not int or not 1<=start<=end<=len(words):
            continue
        mapped={**row,'start_word':words[start-1]['index'],'end_word':words[end-1]['index']}
        try:
            checked({'cuts':[mapped]},words)
        except ValueError:
            continue
        accepted.append(mapped)
    return {'cuts':accepted},len(rows)-len(accepted)


def main(file):
    file=Path(file).resolve()
    if not file.is_relative_to((ROOT/'拾璟数据/制作项目_v1').resolve()):raise ValueError('粗剪任务路径无效')
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1')
    import socket
    connect=socket.socket.connect
    def local(sock,address):
        if isinstance(address,tuple) and address[0] not in {'127.0.0.1','localhost','::1'}:raise RuntimeError('本地粗剪禁止远程连接')
        return connect(sock,address)
    socket.socket.connect=local
    state=json.loads(file.read_text(encoding='utf-8'))
    def save():write(file,state)
    from production_gpu import gpu_lease
    def waiting():state.update(status='waiting_resource');save()
    try:
        with gpu_lease(waiting):
            import torch
            from transformers import Qwen3VLForConditionalGeneration,AutoProcessor
            directory=ROOT/'工具/本地语义验证/模型/Qwen3-VL-4B-Instruct'
            model=Qwen3VLForConditionalGeneration.from_pretrained(str(directory),dtype=torch.bfloat16,device_map='cuda:0',attn_implementation='sdpa',local_files_only=True)
            processor=AutoProcessor.from_pretrained(str(directory),local_files_only=True)
            for case in state['inputs']:
                if any(r.get('key')==case['key'] for r in state['results']):continue
                messages=[{'role':'system','content':[{'type':'text','text':SYSTEM}]},{'role':'user','content':[{'type':'text','text':cut_input(case['words'])}]}]
                print(f"Rough cut segment {len(state['results'])+1}/{state['total']}",flush=True)
                inputs=processor.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,return_dict=True,return_tensors='pt').to(model.device)
                with torch.inference_mode():generated=model.generate(**inputs,max_new_tokens=768,do_sample=False,repetition_penalty=1.02)
                raw=processor.decode(generated[0][inputs['input_ids'].shape[-1]:],skip_special_tokens=True)
                from design_skill_contract import json_result
                result,rejected=validated_cuts(json_result(raw),case['words'])
                if rejected:
                    print(f'Ignored {rejected} candidate(s) with invalid locations or format',flush=True)
                state['results'].append({'key':case['key'],'result':result})
                state.update(status='running',completed=len(state['results']));save()
                del inputs,generated
                torch.cuda.empty_cache()
            state.update(status='done',model='Qwen3-VL-4B-Instruct',raw_media_uploaded=False);save()
    except Exception:
        state.update(status='failed',error='本地粗剪未通过校验，未采用删除');save();raise


if __name__=='__main__':main(sys.argv[1])

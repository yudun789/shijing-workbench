"""Text-only production AI routing, checkpointed calls and budget accounting.

Text stages never contain media, local paths, keys in prompts, or whole projects.
The sample-rules vision stage may send extracted PNG/JPEG frames only, never source video, audio, or PPT files.
An ambiguous request is not retried, including after restarting the workbench.
"""
import copy,json,math,time,urllib.request,urllib.parse,urllib.error
from pathlib import Path
from decision_engine import digest
from decision_service import write_json
from production_store import now,reserve_call,validate_budget,BudgetPause

STAGES={'content':'内容策划','layout':'排版策划','instruction':'描述修改','sample':'样片分析'}
DEFAULTS={'content':False,'layout':False,'instruction':False,'sample':True,'max_call_cost':0.5}
BAILIAN={'model':'qwen3.7-plus','endpoint':'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions','input_per_million':2,'output_per_million':8,'api_style':'bailian'}

def settings(d):return {**DEFAULTS,**d.get('production_ai',{})}

def enabled(d,stage):return settings(d).get(stage) is True

def signature(d):
    p=d.get('providers',{}).get('text',{})
    return digest([settings(d),{k:p.get(k) for k in ('model','endpoint','prices','configured','api_style','pricing_basis')}])

def configure_stages(d,p):
    value=settings(d)
    for stage in STAGES:
        if stage in p:
            if type(p[stage]) is not bool:raise ValueError('请选择制作环节是否使用在线AI')
            value[stage]=p[stage]
    cap=validate_budget(p.get('max_call_cost',value['max_call_cost']))
    if cap is None or cap<=0:raise ValueError('请设置大于零的单次调用上限')
    value['max_call_cost']=cap
    if any(value[k] for k in STAGES if k!='sample'):validate_provider(d)
    d['production_ai']=value

def validate_provider(d):
    p=d.get('providers',{}).get('text')
    if not p:raise ValueError('先在“队列与费用”保存工作台共用文字 API，再启用在线制作环节')
    if not p.get('secret'):raise ValueError('文字API缺少本机密钥，请重新保存服务配置')
    from production_ai_providers import validate
    validate(p)
    if any(not isinstance(p.get('prices',{}).get(k),(int,float)) or not math.isfinite(p['prices'][k]) or p['prices'][k]<=0 for k in ('input_per_million','output_per_million')):raise ValueError('自动制作前请填写大于零的人民币输入、输出单价')
    return p

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError('API地址发生跳转，请核对服务地址后重新配置')

def encode_frame(path,root):
    import base64,hashlib
    file=Path(path).resolve();base=Path(root).resolve()
    if not file.is_file() or not file.is_relative_to(base):raise ValueError('样片截图路径无效')
    data=file.read_bytes()
    if len(data)>32*1024*1024:raise ValueError('样片截图过大')
    if data.startswith(b'\x89PNG\r\n\x1a\n'):mime='image/png'
    elif data.startswith(b'\xff\xd8\xff'):mime='image/jpeg'
    elif data.startswith(b'RIFF') and data[8:12]==b'WEBP':mime='image/webp'
    elif data.startswith(b'GIF87a') or data.startswith(b'GIF89a'):mime='image/gif'
    else:raise ValueError('样片截图格式不受支持')
    return {'url':'data:%s;base64,%s'%(mime,base64.b64encode(data).decode('ascii')),'detail':'original'},hashlib.sha256(data).hexdigest()

def request_json(provider,body):
    from production_online import protect
    req=urllib.request.Request(provider['endpoint'],data=json.dumps(body,ensure_ascii=False).encode('utf-8'),headers={'Content-Type':'application/json','Authorization':'Bearer '+protect(provider['secret'],True)})
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=180) as response:
        raw=response.read(4*1024*1024+1)
    if len(raw)>4*1024*1024:raise ValueError('接口响应过大')
    return json.loads(raw)

class Runtime:
    def __init__(self,service,job,work,progress):
        self.service=service;self.job=job;self.work=Path(work)/'online-ai';self.work.mkdir(parents=True,exist_ok=True);self.progress=progress
        self.config_signature=job.get('production_ai_signature')

    def complete(self,stage,scene_id,system,payload,check,max_tokens=2048,images=None):
        store=self.service.store
        d=store.with_online_ai(store.load(self.job['project_id']))
        if self.config_signature and signature(d)!=self.config_signature:raise ValueError('在线AI设置已改变，请重新排队；已有结果保留')
        label=STAGES.get(stage,'连接验证')
        if stage!='probe' and not enabled(d,stage):raise ValueError(label+'尚未启用在线AI')
        provider=validate_provider(d)
        user_text=json.dumps(payload,ensure_ascii=False)
        from production_ai_providers import text_body,usage_cost,http_error_message,vision_user_content,vision_input_tokens
        fingerprints=[]
        if images:
            from production_ai_providers import validate as validate_style
            if validate_style(provider)!='deepseek':raise ValueError('当前样片看图仅支持已配置的 DeepSeek Flash')
            encoded=[]
            for name in images:
                part,digest_value=encode_frame(name,self.work.parent)
                encoded.append(part);fingerprints.append(digest_value)
            messages=[{'role':'system','content':system},{'role':'user','content':vision_user_content(user_text,encoded)}]
        else:
            messages=[{'role':'system','content':system},{'role':'user','content':user_text}]
        body=text_body(provider,messages,max_tokens,structured=True)
        # Text estimates stay conservative UTF-8 bytes. Vision must not treat base64 as tokens.
        upper=vision_input_tokens(body['messages'],len(fingerprints)) if fingerprints else len(json.dumps(body['messages'],ensure_ascii=False).encode('utf-8'))+1024
        if upper>200000:raise ValueError('单段文字过长，请先拆分内容后调用')
        prices=provider['prices'];estimate=round((upper*prices['input_per_million']+max_tokens*prices['output_per_million'])/1e6,8)
        if estimate>settings(d)['max_call_cost']+1e-9:raise BudgetPause('本段预计费用超过单次调用上限，已暂停；请调整额度或缩小范围')
        key=digest([self.job['id'],stage,scene_id,body,signature(d)]) if not fingerprints else digest([self.job['id'],stage,scene_id,system,user_text,fingerprints,signature(d),'vision'])
        path=self.work/(key+'.json')
        prior=next((c for c in d['calls'] if c.get('request_key')==key),None)
        if prior and prior['status'] in {'sent','unknown'} and not prior.get('result'):
            raise ValueError('上次在线请求结果或费用未知，请先核对台账；没有自动重复付费调用')
        if prior and prior.get('result'):
            saved=json.loads(Path(prior['result']['path']).read_text(encoding='utf-8'))
            return self._checked(saved,check,prior)
        self.progress('online_'+stage,'在线'+label+'（'+provider['model']+'） · 画面 '+str(scene_id))
        box={}
        def reserve(current):
            if signature(store.with_online_ai(current))!=signature(d):raise ValueError('在线AI设置已改变，请重新排队')
            record=next((c for c in current['calls'] if c.get('request_key')==key),None)
            if record and record['status']=='cancelled_before_send':
                record['cancelled_request_key']=record.pop('request_key');record=None
            if record and record['status']!='reserved':raise ValueError('请求状态已变化，请刷新队列')
            if not record:
                record=reserve_call(current,self.job['lesson_id'],estimate,label)
                record.update(request_key=key,job_id=self.job['id'],scene_id=scene_id,source_model=provider['model'],source_raw_media_uploaded=False,source_frames_uploaded=bool(fingerprints))
            box['call']=copy.deepcopy(record)
        self.service.store.mutate(d['id'],'reserve_production_ai',reserve);call=box['call']
        def settle(status,**values):
            def change(current):
                row=next(c for c in current['calls'] if c['id']==call['id']);row.update(status=status,**values)
            self.service.store.mutate(d['id'],'production_ai_'+status,change)
        try:self.progress('online_'+stage,'已预留费用，在线'+label+'（'+provider['model']+'） · 画面 '+str(scene_id))
        except Exception:
            settle('cancelled_before_send',actual=0);raise
        settle('sent')
        started=time.monotonic()
        try:
            response=request_json(provider,body)
            usage=response.get('usage',{});actual,billing=usage_cost(provider,usage)
            # Persist the raw answer before parsing; invalid JSON is still billed,
            # and recovery must reuse it rather than issue another paid request.
            saved={'response':response,'model':provider['model'],'served_model':response.get('model',provider['model']),'call_id':call['id'],'stage':stage,'scene_id':scene_id,'created':now(),'elapsed_seconds':round(time.monotonic()-started,3),'source_raw_media_uploaded':False,'source_frames_uploaded':bool(fingerprints)}
            write_json(path,saved)
            result={'path':str(path),'source_model':provider['model'],'call_id':call['id'],'source_raw_media_uploaded':False}
            settle('usage_recorded' if actual is not None else 'unknown',actual=actual,usage=usage,result=result,billing=billing,served_model=saved['served_model'],elapsed_seconds=saved['elapsed_seconds'],invoice_verified=False)
        except urllib.error.HTTPError as exc:
            message=http_error_message(exc.code);settle('unknown',http_status=exc.code,error=message)
            raise ValueError(message+'；费用状态保留待核对，未自动重试') from None
        except Exception:
            settle('unknown');raise ValueError('在线请求未取得可核对结果，费用待核对；未自动重试，已有结果保留') from None
        return self._checked(saved,check,call)

    def _checked(self,saved,check,call):
        problem=None
        try:
            message=saved['response']['choices'][0]['message'];raw=message['content']
            if not isinstance(raw,str):raise ValueError('返回内容不是文字')
            if not raw.strip():problem='返回为空白，未得到JSON方案';raise ValueError(problem)
            if saved['response']['choices'][0].get('finish_reason') not in (None,'stop'):problem='输出被截断或未完成，请缩小本段要求';raise ValueError(problem)
            result=check(raw)
        except (ValueError,KeyError,TypeError,IndexError):
            raise ValueError((problem or '在线AI输出未通过格式或内容校验')+'，原稿保留；结果与费用已记录，继续任务不会自动重付费。请调整后重新发起任务') from None
        return {'result':result,'source_model':saved['model'],'served_model':saved.get('served_model',saved['model']),'elapsed_seconds':saved.get('elapsed_seconds'),'call_id':call['id'],'raw_path':str(self.work/(call['request_key']+'.json')),'needs_human_review':True,'source_raw_media_uploaded':False}

def content_case(spoken,ppt=''):
    return {'spoken':spoken,'ppt':ppt}

def content_proposal(runtime,scene_id,case):
    from production_content_worker import SYSTEM,checked
    return runtime.complete('content',scene_id,SYSTEM,case,lambda raw:checked(raw,case))

def skill_planning(runtime,cases,work,progress,p):
    from design_skill_contract import system_prompt,check_planning
    from queue_context import counted_message
    rows={}
    for case in cases:
        progress('online_layout',counted_message('在线版式规划',len(rows),len(cases),'画面'))
        row=runtime.complete('layout',case['scene_id'],system_prompt('plan',p),case['payload'],lambda raw:check_planning(raw,case),max_tokens=768)
        rows[case['scene_id']]={**row,'scene_id':case['scene_id'],'cache_key':case['cache_key']}
    write_json(Path(work)/'model-plan.json',{'stage':'plan','policy_hash':p['hash'],'status':'done','mode':'online_text','results':list(rows.values())})
    return rows

def probe(runtime):
    from design_skill_contract import json_result
    def check(raw):
        value=json_result(raw)
        if value!={'ready':True}:raise ValueError('连接验证未返回约定JSON')
        return value
    return runtime.complete('probe','连接验证','你在验证课程工作台接口。只返回JSON对象：{"ready":true}。',{'task':'连接与JSON格式验证，不包含课程资料'},check,max_tokens=64)

def can_use_sample_vision(d):
    if settings(d).get('sample') is not True:return False
    try:
        from production_ai_providers import style
        p=d.get('providers',{}).get('text') or {}
        return bool(p.get('secret')) and style(p)=='deepseek'
    except (ValueError,KeyError,TypeError):
        return False

def sample_frames(runtime,cases,progress):
    """Online look-at-frame JSON. Missing or failed frames are left for the local VLM."""
    from project_sample_rules import SAMPLE_PROMPT,check_frame
    rows={};stop=None
    for index,case in enumerate(cases):
        if stop:break
        progress('online_sample',counted_progress(index,len(cases)))
        try:
            row=runtime.complete('sample',case['scene_id'],SAMPLE_PROMPT,case['payload'],lambda raw,case=case:check_frame(raw,case),max_tokens=2048,images=case.get('images') or [])
            rows[case['scene_id']]={**row,'scene_id':case['scene_id'],'cache_key':case['cache_key']}
        except BudgetPause:
            stop='budget'
        except ValueError as exc:
            text=str(exc)
            if any(mark in text for mark in ('密钥','余额不足','没有访问权限','限流','接口拒绝','请求地址或模型不存在','服务账户')):
                stop='provider'
    return rows

def counted_progress(index,total):
    from queue_context import counted_message
    return counted_message('在线看图分析样片',index,total,'张')

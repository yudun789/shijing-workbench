"""Local semantic-model jobs and read-only proposals for existing course scenes."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import threading
import time
import uuid
from core import ROOT
from semantic_contract import model_input,cache_key,parse_result,PROMPT_VERSION
from decision_engine import render_plan_svg
from rule_execution import safe_layout
from semantic_layout_feedback import apply_feedback,signature

REPRESENTATIVE=('X-S03','X-S04','X-S08','X-S17','X-S22','X-S29','J-S07','J-S10','J-S12','J-S15','J-S20','J-S27')
MODEL_NAME='Qwen/Qwen3-VL-4B-Instruct'


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(path)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def process_alive(pid):
    import ctypes
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.GetExitCodeProcess.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=kernel.OpenProcess(0x1000,False,int(pid))
    if not handle:return False
    try:
        code=wintypes.DWORD();return bool(kernel.GetExitCodeProcess(handle,ctypes.byref(code))) and code.value==259
    finally:kernel.CloseHandle(handle)


class SemanticService:
    def __init__(self,decisions,directory=None,review=None):
        self.decisions=decisions;self.directory=Path(directory or decisions.store.data/'语义判定_v1')
        self.review=review
        self.directory.mkdir(parents=True,exist_ok=True);(self.directory/'jobs').mkdir(exist_ok=True);(self.directory/'cache').mkdir(exist_ok=True)
        self.lock=threading.RLock();self.active=None
        metadata=ROOT/'拾璟工作台/调研/本地语义模型_2026-10-29/Qwen3-VL-4B模型元数据.json'
        self.meta=json.loads(metadata.read_text(encoding='utf-8')) if metadata.exists() else {'sha':'ebb281ec70b05090aa6165b016eac8ec08e71b17'}

    def model_status(self):
        file=ROOT/'工具/本地语义验证/模型准备状态.json'
        return json.loads(file.read_text(encoding='utf-8')) if file.exists() else {'phase':'not_downloaded'}

    def latest(self):
        path=self.directory/'latest.json'
        if not path.exists():return None
        row=json.loads(path.read_text(encoding='utf-8'));file=self.directory/'jobs'/f'{row["id"]}.json'
        job=json.loads(file.read_text(encoding='utf-8'))
        if job['status'] in {'waiting','loading','running'} and not (self.active and self.active.is_alive()):
            process=file.with_suffix('.process.json')
            pid=json.loads(process.read_text(encoding='utf-8'))['pid'] if process.exists() else None
            if not pid or not process_alive(pid):
                job.update(status='interrupted',error='上次本地进程已结束，已完成结果保留；重新分析会复用完成项');write(file,job)
                for result in job.get('results',[]):
                    if result.get('result'):write(self.directory/'cache'/f'{result["cache_key"]}.json',result)
        if job['status'] in {'done','failed','interrupted'}:
            for result in job.get('results',[]):
                cached=self.directory/'cache'/f'{result["cache_key"]}.json'
                if result.get('result') and not cached.exists():write(cached,result)
        return job

    def representative_ids(self):
        known = getattr(self.decisions, "by_id", {})
        return [sid for sid in REPRESENTATIVE if sid in known]

    def status(self):
        job=self.latest()
        public=None if not job else {k:job.get(k) for k in ('id','status','completed','total','error','seconds','model_load_seconds','gpu_peak_gib')}
        if public and public.get('error'):
            public['error']='本地分析未完成，已完成结果保留；可查看记录或重新分析'
        return {'model':self.model_status(),'representative_scene_ids':self.representative_ids(),'job':public,
                'inference_local_only':True,'raw_media_uploaded':False,'paid_api_calls':0,'prompt_version':PROMPT_VERSION}

    def prepare(self,sid):
        if sid not in self.decisions.by_id:raise ValueError('课节片段不存在')
        scene=copy.deepcopy(self.decisions.by_id[sid])
        media=self.decisions.settings().get('media') or {}
        entry=media.get('alignment/'+scene['course']) or {}
        aligned=Path(entry.get('path',''))
        if not aligned.is_file():raise ValueError('请登记当前课节的口播时点资料')
        from core import within
        aligned=within(aligned,ROOT)
        data=json.loads(aligned.read_text(encoding='utf-8-sig'))
        words=[w for w in data['items'] if scene['start']<=w['start']<scene['end']]
        # Raw text remains source wording. Neither old layout nor rule answers enter this payload.
        transcript=''.join(w.get('display',w['text']) for w in words)
        image=None
        if scene.get('figure'):
            try:image=self.decisions.asset('figure',sid)
            except ValueError:pass
        previous=''.join(w.get('display',w['text']) for w in data['items'] if scene['start']-8<=w['start']<scene['start'])[-60:]
        following=''.join(w.get('display',w['text']) for w in data['items'] if scene['end']<=w['start']<scene['end']+8)[:60]
        payload=model_input(scene,transcript,image,previous,following)
        image_sha=sha(image) if image else None
        return {'scene_id':sid,'payload':payload,'image':str(image) if image else None,'image_sha256':image_sha,
                'alignment_sha256':sha(aligned),'cache_key':cache_key(payload,image_sha,self.meta['sha'])}

    def start(self,payload):
        with self.lock:
            if self.active and self.active.is_alive():return self.status()
            previous=self.latest()
            if previous and previous['status'] in {'waiting','loading','running'}:return self.status()
            ready=self.model_status()
            if ready.get('phase')!='ready':raise ValueError('本地模型尚在准备，现有工程不受影响')
            ids=payload.get('scene_ids',self.representative_ids())
            if not isinstance(ids,list) or not ids or len(ids)>20 or len(set(ids))!=len(ids):raise ValueError('每批请选择一至二十个不同片段')
            cases=[self.prepare(sid) for sid in ids];pending=[];cached=[]
            for case in cases:
                file=self.directory/'cache'/f'{case["cache_key"]}.json'
                if file.exists():
                    row=json.loads(file.read_text(encoding='utf-8'));parse_result(row['raw_output'],case['payload']);cached.append(row)
                else:pending.append(case)
            job={'id':uuid.uuid4().hex[:16],'status':'waiting' if pending else 'done','total':len(cases),'completed':len(cached),
                 'inputs':pending,'cached_results':cached,'all_inputs':cases,'results':cached,'model':MODEL_NAME,'revision':self.meta['sha'],
                 'prompt_version':PROMPT_VERSION,'created':time.time(),'raw_media_uploaded':False,'paid_api_calls':0,'formal_design_approved':False}
            file=self.directory/'jobs'/f'{job["id"]}.json';write(file,job);write(self.directory/'latest.json',{'id':job['id']})
            if pending:
                self.active=threading.Thread(target=self._run,args=(file,),daemon=True);self.active.start()
            return self.status()

    def _run(self,file):
        log=file.with_suffix('.log')
        try:
            with log.open('wb') as output:
                process=subprocess.Popen([str(ROOT/'工具/Qwen运行环境/Scripts/python.exe'),str(ROOT/'拾璟工作台/semantic_worker.py'),str(file)],stdout=output,stderr=subprocess.STDOUT,
                                         creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess,'CREATE_NO_WINDOW') else 0)
                write(file.with_suffix('.process.json'),{'pid':process.pid});process.wait()
        except Exception as e:
            job=json.loads(file.read_text(encoding='utf-8'));job.update(status='failed',error='未能启动本地语义进程：'+str(e));write(file,job);return
        job=json.loads(file.read_text(encoding='utf-8'))
        if process.returncode and job['status'] not in {'failed','done'}:
            job.update(status='failed',error='本地语义进程中断，已完成结果保留');write(file,job)
        for row in job.get('results',[]):
            if row.get('result'):
                write(self.directory/'cache'/f'{row["cache_key"]}.json',row)

    def results(self):
        job=self.latest()
        if not job:return {'rows':[]}
        cases={c['scene_id']:c for c in job['all_inputs']};rows=[]
        feedback_path=self.directory/'排版反馈_2026-10-30/人工排版修订.json'
        feedback=json.loads(feedback_path.read_text(encoding='utf-8')) if feedback_path.exists() else {'entries':{}}
        before_path=self.directory/'排版反馈/反馈前快照.json'
        before={r['scene_id']:r for r in json.loads(before_path.read_text(encoding='utf-8'))['rows']} if before_path.exists() else {}
        typography=(job.get('typography') or {}).copy()
        locks={s['id']:s['locked'] for s in self.review.state().get('scenes',[])} if self.review else {}
        for row in job.get('results',[]):
            sid=row['scene_id'];case=cases[sid];item=copy.deepcopy(row);item['input']=case['payload'];item['image_available']=bool(case['image'])
            item['baseline']=self.decisions.run_one({'scene_id':sid},persist=False)['mode_label']
            if (row.get('result') or {}).get('ready_for_candidate_trial'):
                facts={**row['result']['facts']}
                if locks.get(sid):facts['locked']=True
                plan=self.decisions.run_one({'scene_id':sid,'facts':facts},persist=False)
                entry=feedback['entries'].get(sid)
                applicable=entry and entry['scene_signature']==signature(plan['scene']) and not locks.get(sid)
                item['model_mode_before_feedback']=plan['mode_label']
                if applicable and entry.get('mode'):
                    overrides=[{'scope':'manual','scope_key':feedback['project'],'mode':entry['mode'],'reason':entry['reason']}]
                    plan=self.decisions.run_one({'scene_id':sid,'facts':facts,'overrides':overrides},persist=False)
                if plan['layout']:
                    plan['layout']=safe_layout(plan)
                    if plan['mode']=='side' and (plan['layout']['issues'] or plan['layout']['split_review_required']) and not (applicable and entry.get('mode')):
                        facts['side_legible']=False
                        plan=self.decisions.run_one({'scene_id':sid,'facts':facts},persist=False)
                        plan['layout']=safe_layout(plan)
                        plan['review_notes'].append('按底板实际安全区域复核，侧板容量不足，改为全屏候选')
                    if applicable:
                        plan=apply_feedback(plan,entry)
                    plan['blockers']+=plan['layout']['issues']
                    if plan['layout']['split_review_required']:plan['review_notes'].append('底板安全区域需分页，须审核语义完整性')
                from production_pipeline import typography_plan
                plan=typography_plan(plan,typography)
                plan['svg']=render_plan_svg(plan)
                for evidence in plan['feature_evidence']:
                    if evidence.get('source')=='explicit_fact_input' and evidence['feature'] in row['result']['facts']:evidence['source']='local_model_candidate'
                    elif evidence.get('source')=='explicit_fact_input' and evidence['feature']=='locked':evidence['source']='current_project_lock'
                plan.update(model_candidate_source={'model':MODEL_NAME,'revision':job['revision'],'prompt_version':job['prompt_version'],'cache_key':row['cache_key']},
                            autonomous_semantic_model_used=True,semantic_model_scope='transcript_and_provided_ppt_image',
                            facts_are_input_declarations_not_defect_detection=True)
                item['proposal']=plan
                if entry:
                    item['manual_feedback']={'version':feedback['version'],'source':'user_project_feedback','reason':entry['reason'],'applied':bool(applicable),'status':'needs_review',
                                             'note':'已按本项目人工意见调整，尚待审看' if applicable else '画面已锁定或内容已变化，本次未应用'}
                    item['before_feedback_svg']=(before.get(sid,{}).get('proposal') or {}).get('svg')
            else:item['proposal']=None
            rows.append(item)
        return {'job_id':job['id'],'status':job['status'],'rows':rows,'applied_to_project':False,'formal_design_approved':False,
                'note':'模型只生成候选条件，规则执行器提出建议；没有覆盖原工程、人工调整、锁定或审核状态。'}

"""An isolated real-media workflow check. It never approves the user's course."""
from pathlib import Path
import copy,json,sys,time,urllib.request
from core import ROOT,MEDIA_BIN
from production_store import ProjectStore,uid,scene_signature
from production_pipeline import typography_plan
from production_media import run,fingerprint
from rule_execution import anchor_points

BASE='http://127.0.0.1:18744'
def api(data=None,path='/api/production'):
    req=urllib.request.Request(BASE+path,data=json.dumps(data).encode() if data else None,headers={'Content-Type':'application/json'})
    try:return json.load(urllib.request.urlopen(req,timeout=120))
    except urllib.error.HTTPError as e:raise ValueError(e.read().decode())
def wait(jid):
    previous=None
    for attempt in range(1800):
        jobs=api(path='/api/production-state')['jobs'];job=next(j for j in jobs if j['id']==jid)
        desc=(job['status'],job['phase'])
        if desc!=previous:print(json.dumps({'job':jid,'status':job['status'],'phase':job['phase'],'message':job['message']},ensure_ascii=False),flush=True);previous=desc
        if job['status']=='done':return job
        if job['status'] in {'failed','blocked','budget_paused','interrupted'}:raise ValueError(job)
        time.sleep(1)
    raise TimeoutError('流程检查超时')
def setup():
    store=ProjectStore();source=store.load('cbf44d5b36d3453c');d=store.create('制作功能核验（独立测试）');d['purpose']='developer_smoke_only_not_user_approval';d=store.save(d,'mark_technical_project');d['shared']=copy.deepcopy(source['shared'])
    d['typography']=copy.deepcopy(source['typography']);d['output'].update(burn_subtitles=True,denoise=True)
    l=copy.deepcopy(source['lessons'][1]);l.update(id=uid(),name='十一秒真实片段 · 流程核验',course=None,artifacts=[],scenes=[]);folder=store.folder(d['id']);clip=folder/'test-source.mp4';start=560.3;end=571.7333333333333
    run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-ss',start,'-i',l['composition']['path'],'-t',end-start,'-c:v','h264_nvenc','-c:a','aac',clip])
    l['words']=[{**w,'start':w['start']-start,'end':w['end']-start} for w in l['words'] if start<=w['start']<end];l['duration']=end-start;l['composition']={'path':str(clip),'fingerprint':fingerprint(clip)}
    data=api(path='/api/semantic-results');row=next(r for r in data['rows'] if r['scene_id']=='J-S27');plan=copy.deepcopy(row['proposal']);plan['scene'].update(start=0,end=end-start)
    plan=typography_plan(plan,d['typography']);plan['reveal_timing']=anchor_points(plan['scene'],l['words']);plan['figure_path']=str(ROOT/'拾璟数据/语义判定_v1/排版反馈_2026-10-30/J-S27.png')
    l['source_srt']=str(ROOT/'拾璟数据/openfilm试接/projects/机械量_J27_语义驱动验证_v2/技术试接.srt')
    l['scenes']=[{'id':'J-S27','plan':plan,'locked':False,'approval':None,'history':[]}];l['sample_approval']=None;l['design_approval']=None;d['lessons']=[l];d=store.save(d,'setup_technical_fixture_no_user_course_approval')
    return d['id'],l['id']
if __name__=='__main__':
    pid,lid=setup();record={'project_id':pid,'lesson_id':lid,'scope':'isolated_technical_fixture_not_user_approval','checks':[]};out=ROOT/'拾璟工作台/核验记录/完整制作_实际链路检查.json';out.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    def action(name,**kw):
        d=api(path='/api/production-state?project='+pid)['project'];l=d['lessons'][0];guard={}
        if name=='approve_scene':guard['expected_signature']=l['scenes'][0]['review_signature']
        if name=='approve_design':guard['expected_design_signature']=l['review_signature']
        if name=='approve_sample':guard['artifact_id']=next(a['id'] for a in reversed(l['artifacts']) if a['kind']=='sample')
        return api({'action':name,'project_id':pid,'lesson_id':lid,**guard,**kw})
    # The gate must reject the new project before the isolated test approves its fixture.
    try:action('task',kind='sample');raise AssertionError('审核关卡没有阻止样片')
    except ValueError:record['checks'].append('unreviewed_sample_blocked')
    action('approve_scene',scene_id='J-S27');action('approve_design')
    for kind in ('sample','full','export','bundle','chart'):
        if kind=='full':action('approve_sample')
        job=action('task',kind=kind,options={'title':'功能测试','labels':['甲','乙','丙'],'values':[3,7,5],'source':'开发测试数据 不是课程事实'} if kind=='chart' else {});wait(job['id']);record['checks'].append(kind+'_actual_job_done');out.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    record['status']='passed';out.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(record,ensure_ascii=False),flush=True)

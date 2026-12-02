"""Three-minute timing/batch fixture, deliberately not a pedagogical layout approval."""
import copy,json,time
from core import ROOT,MEDIA_BIN
from production_store import ProjectStore,uid
from production_media import run,fingerprint,probe
from production_pipeline import typography_plan
from production_render import _namebar
from decision_engine import PlanningEngine
from check_production_extended import state,action,task
from check_production_flow import api,wait

if __name__=='__main__':
    store=ProjectStore();src=store.load('cbf44d5b36d3453c');d=store.create('三分钟与多课队列核验（独立测试）');d.update(purpose='developer_smoke_only_not_user_approval',shared=copy.deepcopy(src['shared']),typography=copy.deepcopy(src['typography']),instructor={'name':'功能核验','unit':'独立测试','title':'','verified':True});d=store.save(d,'mark_independent_long_timing_fixture');pid=d['id'];work=store.folder(pid)/'fixture';work.mkdir()
    body=work/'three-minutes.mp4';run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',src['lessons'][0]['composition']['path'],'-t',180,'-c:v','h264_nvenc','-c:a','aac',body])
    music=work/'test-music.wav';run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi','-i','sine=frequency=220:duration=3','-af','volume=0.02','-c:a','pcm_s16le',music]);d['shared']['music']={'path':str(music),'fingerprint':fingerprint(music),'purpose':'generated_developer_fixture_not_course_music'};d['output'].update(burn_subtitles=True,denoise=True)
    lesson=copy.deepcopy(src['lessons'][0]);lesson.update(id=uid(),course=None,name='三分钟时序核验',duration=180,artifacts=[],scenes=[],design_approval=None,sample_approval=None,composition={'path':str(body),'fingerprint':fingerprint(body)},words=[w for w in src['lessons'][0]['words'] if w['start']<180]);lesson['scenes']=[]
    for i,(a,b) in enumerate([(0,60),(60,120),(120,180)]):
        scene={'id':'timing-'+str(i),'title':'时序核验','points':[],'start':a,'end':b};p=PlanningEngine().evaluate(scene,facts={'teacher_led':True,'first_presenter_appearance':i==0});p=typography_plan(p,d['typography']);_namebar(d,p);lesson['scenes'].append({'id':scene['id'],'plan':p,'locked':False,'approval':None,'history':[]})
    second=copy.deepcopy(store.load('1c1ec42bd397420b')['lessons'][0]);second.update(id=uid(),name='短课队列核验',artifacts=[],sample_approval=None,design_approval=None)
    for s in second['scenes']:s['approval']=None
    d['lessons']=[lesson,second];d=store.save(d,'setup_two_lesson_timing_fixture_no_user_course_approval')
    for l in d['lessons']:
        for s in l['scenes']:action(pid,l['id'],'approve_scene',scene_id=s['id'])
        action(pid,l['id'],'approve_design')
    started=time.time();jobs=api({'action':'batch','project_id':pid,'kind':'sample'});
    for j in jobs:wait(j['id'])
    statejobs=api(path='/api/production-state')['jobs'];finished=[next(x for x in statejobs if x['id']==j['id']) for j in jobs];assert finished[1]['started']>=finished[0]['finished']
    d=state(pid);l=d['lessons'][0];a=next(a for a in l['artifacts'] if a['kind']=='sample');info=probe(a['path']);assert a['body_duration']==180 and a['intro_duration']>0 and abs(info['duration']-180-a['intro_duration'])<.034
    from production_subtitles import validate_srt
    assert not validate_srt(__import__('pathlib').Path(a['srt']).read_text(encoding='utf-8'))
    record={'status':'passed','project_id':pid,'scope':'isolated_long_timing_and_serial_batch_only_not_pedagogical_quality','body_seconds':180,'intro_seconds':a['intro_duration'],'total_seconds':info['duration'],'batch_lessons':2,'serial_order_verified':True,'seconds_for_two_sample_jobs':time.time()-started,'music_and_denoise_and_burn_subtitles_exercised':True,'probe':info,'real_course_approvals_changed':False}
    (ROOT/'拾璟工作台/核验记录/完整制作_三分钟与队列检查.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(record,ensure_ascii=False))

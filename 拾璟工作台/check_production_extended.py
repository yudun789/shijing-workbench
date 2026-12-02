"""Actual local jobs on separate, visibly marked developer fixtures only."""
import copy,json,time,sys,xml.etree.ElementTree as ET
from pathlib import Path
from core import ROOT,MEDIA_BIN
from production_store import ProjectStore,uid
from production_media import run,fingerprint,probe
from check_production_flow import api,wait

STORE=ProjectStore();OUT=ROOT/'拾璟工作台/核验记录/完整制作_扩展实际检查.json'
record={'scope':'isolated_technical_fixtures_not_real_user_approvals','started':time.time(),'checks':[]}
def log(name,**data):
    record['checks'].append({'name':name,**data});OUT.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(record['checks'][-1],ensure_ascii=False),flush=True)
def state(pid):return api(path='/api/production-state?project='+pid)['project']
def action(pid,lid,verb,**kw):
    d=state(pid);l=next(l for l in d['lessons'] if l['id']==lid);guard={}
    if verb=='approve_scene':guard['expected_signature']=next(s['review_signature'] for s in l['scenes'] if s['id']==kw['scene_id'])
    if verb=='approve_design':guard['expected_design_signature']=l['review_signature']
    if verb=='approve_sample':guard['artifact_id']=next(a['id'] for a in reversed(l['artifacts']) if a['kind']=='sample')
    return api({'action':verb,'project_id':pid,'lesson_id':lid,**guard,**kw})
def task(pid,lid,kind,**options):
    job=action(pid,lid,'task',kind=kind,options=options);wait(job['id']);return state(pid)

if __name__=='__main__':
    if '--continue-raw' in sys.argv:
        record=json.loads(OUT.read_text(encoding='utf-8'));pid=next(r['project_id'] for r in record['checks'] if r['name']=='two_actual_recording_groups_audio_and_assembly');d=state(pid);lid=d['lessons'][0]['id'];src=STORE.load('cbf44d5b36d3453c')['lessons'][1]
    else:
        # Re-run the changed encoding and export paths with the user's confirmed role table.
        pid='324379183b164845';d=state(pid);lid=d['lessons'][0]['id'];assert d['purpose']=='developer_smoke_only_not_user_approval'
        for s in d['lessons'][0]['scenes']:action(pid,lid,'approve_scene',scene_id=s['id'])
        action(pid,lid,'approve_design')
        for kind in ('sample','full','export','export_nle'):
            if kind=='full':action(pid,lid,'approve_sample')
            d=task(pid,lid,kind);log(kind+'_new_encoding_and_export',project_id=pid)
        l=d['lessons'][0];full=next(a for a in reversed(l['artifacts']) if a['kind']=='full');info=probe(full['path']);v=next(s for s in info['streams'] if s['codec_type']=='video');a=next(s for s in info['streams'] if s['codec_type']=='audio')
        assert (v['width'],v['height'],v['r_frame_rate'],a['sample_rate'])==(1920,1080,'30/1','48000')
        assert abs(float(a['duration'])-float(v['duration']))<.035
        log('final_streams_aligned',probe=info)
        nle=next(a for a in reversed(l['artifacts']) if a['kind']=='nle_project');folder=Path(nle['project_dir']);root=ET.parse(folder/'Premiere.xml').getroot();assert len(root.findall('.//video/track'))>=2
        draft=json.loads((folder/'剪映草稿/draft_content.json').read_text(encoding='utf-8'));assert draft['canvas_config']['width']==1920 and len(draft['tracks'])>=3
        log('PR_XML_and_jianying_structure',native_editor_import_verified=False,xml_clips=len(root.findall('.//clipitem')))
        # A fresh course made from two actual raw green-screen recording groups.
        source=STORE.load('cbf44d5b36d3453c');src=source['lessons'][1];d=STORE.create('原始素材全链路核验（独立测试）');d.update(purpose='developer_smoke_only_not_user_approval',shared=copy.deepcopy(source['shared']),typography=copy.deepcopy(source['typography']));d=STORE.save(d,'mark_independent_technical_fixture')
        pid=d['id'];d=STORE.add_lesson(pid,'两段原始口播功能检查');lid=d['lessons'][0]['id'];work=STORE.folder(pid)/'fixture';work.mkdir();clips=[]
        for i in range(2):
            out=work/f'raw-{i}.mp4';at=771.5+i*3
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-ss',at,'-i',src['assets']['main_video']['path'],'-ss',at,'-i',src['selected_audio']['path'],'-map','0:v:0','-map','1:a:0','-t',3,'-c:v','h264_nvenc','-cq','18','-c:a','aac',out]);clips.append(out)
            action(pid,lid,'recording',main=str(out),side='')
        d=task(pid,lid,'auditions');l=d['lessons'][0]
        for g in l['recordings']:
            track=next(a for a in l['auditions'] if a['recording_id']==g['id'] and a['channel']=='stereo')
            action(pid,lid,'recording_audio',recording_id=g['id'],path=track['source'],stream_index=track['stream_index'],channel='stereo');action(pid,lid,'recording_sync',recording_id=g['id'],offset=0)
        d=task(pid,lid,'assemble');assert len(d['lessons'][0]['recording_map'])==2;log('two_actual_recording_groups_audio_and_assembly',project_id=pid)
    action(pid,lid,'keying',**src['keying']);action(pid,lid,'instructor',name='功能核验',unit='独立测试',title='',verified=True,namebar_verified=False)
    for kind in ('audio_preview','transcribe','cuts','defects'):
        d=task(pid,lid,kind);log(kind+'_from_new_raw_material',project_id=pid)
    action(pid,lid,'cuts_confirm');d=task(pid,lid,'compose');assert d['lessons'][0]['words'] and d['lessons'][0]['composition'];log('new_raw_keying_and_composition',project_id=pid)
    d=task(pid,lid,'design');assert d['lessons'][0]['scenes'] and all(s.get('content_proposal') for s in d['lessons'][0]['scenes']);log('new_raw_local_AI_outline_and_design',project_id=pid,scenes=len(d['lessons'][0]['scenes']),automatic_user_approval=False)
    record.update(status='passed',finished=time.time(),raw_media_uploaded=False,paid_calls=0);OUT.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')

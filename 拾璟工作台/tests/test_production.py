import copy,json,tempfile,time,unittest,zipfile,sys
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from production_store import ProjectStore,scene_signature,current_design_signature,reserve_call
from production_service import ProductionService
from production_pipeline import typography_plan,edit_scene,validate_scene
from production_subtitles import normalize,from_words,validate_srt
from production_packages import import_bundle
from planning_fixtures import planning_engine, rule_bundle

class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录',prefix='production-test-')
        self.root=Path(self.temp.name);self.service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.root)
        if self.service.worker:self.service.worker.join(3)
        self.project=self.service.store.create('隔离测试');self.pid=self.project['id'];self.project=self.service.store.add_lesson(self.pid,'检查课');self.lid=self.project['lessons'][0]['id']
        roles={m+'.'+r:v for m in ['side','full'] for r,v in [('title',52),('body',40),('label',44),('caption',32)]}
        p=planning_engine().evaluate({'id':'T01','title':'测试','points':['实际口播'],'start':0,'end':10},facts={'needs_detail':True,'first_presenter_appearance':False})
        self.project['rule_bundle']=rule_bundle(planning_engine())
        self.project['typography']={'confirmed':True,'roles':roles};p=typography_plan(p,self.project['typography']);p['blockers']=[]
        self.project['lessons'][0]['scenes']=[{'id':'T01','plan':p,'approval':None,'locked':False,'history':[]}];self.project['lessons'][0]['composition']={'path':'technical-placeholder-not-rendered'}
        self.project['lessons'][0].update(selected_audio={'path':'test.wav','stream_index':0,'channel':'stereo'},sync_confirmed=True)
        self.project=self.service.store.save(self.project,'fixture');self.s=self.project['lessons'][0]['scenes'][0]
    def tearDown(self):
        if self.service.worker:self.service.worker.join(3)
        self.temp.cleanup()
    def action(self,a,**kw):
        d=self.service.store.load(self.pid);l=d['lessons'][0];guard={}
        if a in {'approve_scene','lock'}:guard['expected_signature']=scene_signature(l['scenes'][0])
        if a=='approve_design':guard['expected_design_signature']=current_design_signature(l)
        return self.service.action({'action':a,'project_id':self.pid,'lesson_id':self.lid,**guard,**kw})
    def test_sample_gate_requires_current_scene_and_whole_design_approval(self):
        with self.assertRaises(ValueError):self.service.check_gate(self.project,self.project['lessons'][0],'sample')
        d=self.action('approve_scene',scene_id='T01')
        with self.assertRaisesRegex(ValueError,'整条'):self.service.check_gate(d,d['lessons'][0],'sample')
        with patch('production_preflight.require_design'):
            d=self.action('approve_design');self.service.check_gate(d,d['lessons'][0],'sample')
            with self.assertRaisesRegex(ValueError,'样片'):self.service.check_gate(d,d['lessons'][0],'full')
    def test_locked_scene_is_not_overwritten(self):
        self.action('approve_scene',scene_id='T01');self.action('lock',scene_id='T01')
        with self.assertRaisesRegex(ValueError,'锁定'):self.action('edit',scene_id='T01',patch={'node':{'id':0,'x':500}})
    def test_layout_geometry_blocks_scene_approval_and_output_with_location(self):
        lesson=self.project['lessons'][0]
        scene=lesson['scenes'][0]
        layout=scene['plan']['layout']
        first=layout['nodes'][0]
        first['x']=layout['box']['x']-20
        layout['nodes'].append({**first,'id':99,'text':'另一段文字'})
        self.service.store.save(self.project,'overlap_and_overflow')
        with self.assertRaisesRegex(ValueError,'超出安全框.*相互重叠'):
            self.action('approve_scene',scene_id='T01')
        with self.assertRaisesRegex(ValueError,'T01.*超出安全框.*另一段文字'):
            self.service.check_gate(self.project,lesson,'sample')
    def test_local_edit_keeps_sample_approval_but_requires_scene_review(self):
        d=self.service.store.load(self.pid);d['lessons'][0]['sample_approval']={'style_version':1,'artifact_id':'old'};self.service.store.save(d,'fixture_sample_history')
        d=self.action('edit',scene_id='T01',patch={'node':{'id':0,'x':200}})
        self.assertIsNotNone(d['lessons'][0]['sample_approval']);self.assertIsNone(d['lessons'][0]['scenes'][0]['approval'])
    def test_font_size_cannot_be_changed_independently(self):
        with self.assertRaisesRegex(ValueError,'字号'):self.action('edit',scene_id='T01',patch={'font_size':80})
        d=self.action('edit',scene_id='T01',patch={'text':{'id':0,'value':'一条新的口播说明'}})
        self.assertEqual(d['lessons'][0]['scenes'][0]['plan']['layout']['nodes'][0]['font_size'],40)
    def test_unconfirmed_reference_font_profile_blocks_approval(self):
        d=self.service.store.load(self.pid);d['typography']['confirmed']=False;self.service.store.save(d,'fixture_pending_fonts')
        with self.assertRaisesRegex(ValueError,'字号'):self.action('approve_scene',scene_id='T01')
    def test_versions_and_optimistic_editing(self):
        rev=self.service.store.load(self.pid)['revision'];self.action('settings',budget=5)
        with self.assertRaisesRegex(ValueError,'新修改'):self.action('settings',budget=10,expected_revision=rev)
        self.assertGreaterEqual(len(list((self.root/self.pid/'versions').glob('*.json'))),4)
    def test_resume_clears_the_previous_finish_time_and_keeps_checkpoints(self):
        from decision_service import write_json

        job={'id':'retry-job','project_id':self.pid,'lesson_id':self.lid,'status':'blocked',
             'finished':123,'checkpoints':{'completed_stage':'timeline'}}
        write_json(self.service.jobdir/'retry-job.json',job)
        with patch.object(self.service,'_start'):
            resumed=self.action('job',job_id=job['id'],operation='resume')
        self.assertEqual(resumed['status'],'queued')
        self.assertIsNone(resumed['finished'])
        self.assertEqual(resumed['checkpoints'],job['checkpoints'])
    def test_project_lifecycle_preserves_lessons_and_archive_on_undelete(self):
        initial_revision=self.project['revision']
        lesson=copy.deepcopy(self.project['lessons'][0])
        renamed=self.action('rename_project',expected_revision=initial_revision,name=' 项目新名称 ')
        with self.assertRaisesRegex(ValueError,'新修改'):
            self.action('archive_project',expected_revision=initial_revision)
        archived=self.action('archive_project',expected_revision=renamed['revision'])
        state=self.service.state(self.pid)
        self.assertEqual(state['project']['name'],'项目新名称')
        self.assertEqual(state['project']['status'],'archived')
        self.assertEqual(state['projects'][0]['lesson_count'],1)
        self.assertFalse(self.service.store.list())
        with self.assertRaisesRegex(ValueError,'已归档'):
            self.action('add_lesson',name='不可编辑')
        with self.assertRaisesRegex(ValueError,'已归档'):
            self.service.queue(self.pid,self.lid,'bundle')

        deleted=self.action('delete_project',expected_revision=archived['revision'])
        self.assertIsNone(self.service.state(self.pid)['project'])
        self.assertEqual(self.service.state()['projects'][0]['status'],'deleted')
        undeleted=self.action('restore_project',expected_revision=deleted['revision'])
        self.assertEqual(undeleted['status'],'archived')
        restored=self.action('restore_project',expected_revision=undeleted['revision'])
        self.assertEqual(restored['status'],'active')
        self.assertEqual(self.service.store.load(self.pid)['lessons'],[lesson])
        self.assertEqual(self.service.store.list()[0]['id'],self.pid)

        self.action('restore_version',revision=archived['revision'])
        self.assertEqual(self.service.state(self.pid)['project']['status'],'active')

    def test_archive_and_delete_require_project_tasks_to_finish(self):
        from decision_service import write_json

        job={'id':'test-job','project_id':self.pid,'lesson_id':None,'status':'queued','created':'2026-01-01'}
        path=self.service.jobdir/'test-job.json'
        write_json(path,job)
        with self.assertRaisesRegex(ValueError,'还有制作任务'):
            self.action('archive_project',expected_revision=self.project['revision'])

        job['status']='cancelled'
        write_json(path,job)
        self.service.running_job=job
        with self.assertRaisesRegex(ValueError,'还有制作任务'):
            self.action('delete_project',expected_revision=self.project['revision'])
    def test_manage_lesson_keeps_materials_and_hides_jobs_until_restored(self):
        from decision_service import write_json

        project=self.service.store.add_lesson(self.pid,'另一节课')
        lesson=copy.deepcopy(project['lessons'][0])
        job={'id':'test-job','project_id':self.pid,'lesson_id':self.lid,'status':'queued','created':'2026-01-01'}
        job_path=self.service.jobdir/'test-job.json'
        write_json(job_path,job)
        with self.assertRaisesRegex(ValueError,'活动任务'):
            self.action('delete_lesson',expected_revision=project['revision'])

        job['status']='cancelled'
        write_json(job_path,job)
        self.service.running_job=job
        with self.assertRaisesRegex(ValueError,'活动任务'):
            self.action('delete_lesson',expected_revision=project['revision'])
        self.service.running_job=None

        renamed=self.action('rename_lesson',expected_revision=project['revision'],name=' 修改后的课名 ')
        lesson['name']='修改后的课名'
        with self.assertRaisesRegex(ValueError,'新修改'):
            self.action('delete_lesson',expected_revision=project['revision'])
        archived=self.action('delete_lesson',expected_revision=renamed['revision'])
        state=self.service.state(self.pid)
        self.assertEqual([row['id'] for row in state['project']['lessons']],[project['lessons'][1]['id']])
        self.assertEqual(state['project']['deleted_lessons'][0]['name'],lesson['name'])
        self.assertFalse(state['jobs'])
        with self.assertRaisesRegex(ValueError,'课节不存在'):
            self.action('job',job_id=job['id'],operation='resume')

        self.action('restore_lesson',expected_revision=archived['revision'])
        restored=self.service.store.load(self.pid)
        self.assertEqual(restored['lessons'][0],lesson)
        self.assertFalse(restored['deleted_lessons'])
        self.assertEqual(self.service.state(self.pid)['jobs'][0]['id'],job['id'])
    def test_simultaneous_clicks_queue_only_one_matching_task(self):
        from concurrent.futures import ThreadPoolExecutor
        def click():
            try:return self.service.queue(self.pid,self.lid,'bundle')['id']
            except ValueError:return None
        with patch.object(self.service,'_start'):
            with ThreadPoolExecutor(max_workers=5) as pool:results=list(pool.map(lambda _:click(),range(5)))
        self.assertEqual(sum(r is not None for r in results),1);self.assertEqual(len(self.service.jobs()),1)
    def test_parallel_snapshot_reads_never_see_partial_json(self):
        from concurrent.futures import ThreadPoolExecutor
        from atomic_json import read,write
        file=self.root/'concurrent.json';write(file,{'number':0,'text':'并发快照'*1000})
        def run(i):
            for n in range(12):
                if i%2:write(file,{'number':n,'text':'并发快照'*1000})
                else:self.assertEqual(read(file)['text'],'并发快照'*1000)
        with ThreadPoolExecutor(max_workers=6) as pool:list(pool.map(run,range(6)))
    def test_generation_preserves_manual_layout_and_locked_scenes(self):
        from production_render import build_design
        d=self.service.store.load(self.pid);l=d['lessons'][0];l['duration']=10;s=l['scenes'][0];s['plan']['layout']['nodes'][0]['x']+=8;s['history']=[{'reason':'用户明确移动'}];s['locked']=True
        self.service.decisions=SimpleNamespace(scenes=[],rule_states=lambda:{})
        self.service.semantics=SimpleNamespace(results=lambda:{'rows':[]})
        with patch('production_render._assets'):
            result=build_design(self.service,d,l,self.root,lambda *a:None)
        self.assertEqual(result,[s]);self.assertTrue(result[0]['locked'])
        with self.assertRaisesRegex(ValueError,'锁定'):build_design(self.service,d,l,self.root,lambda *a:None,{'scene_ids':['T01']})
    def test_word_correction_keeps_original_and_only_invalidates_affected_scene(self):
        d=self.service.store.load(self.pid);l=d['lessons'][0];other=copy.deepcopy(l['scenes'][0]);other['id']='T02';other['plan']['scene'].update(id='T02',start=10,end=20);l['scenes'].append(other)
        for s in l['scenes']:s['approval']=scene_signature(s)
        l['words']=[{'text':'误','start':2,'end':3}];self.service.store.save(d,'fixture_words')
        d=self.action('edit_word',word_index=0,value='字');l=d['lessons'][0]
        self.assertEqual(l['words'][0]['text'],'误');self.assertEqual(l['words'][0]['display'],'字');self.assertIsNone(l['scenes'][0]['approval']);self.assertEqual(l['scenes'][1]['approval'],scene_signature(l['scenes'][1]))
    def test_namebar_missing_role_is_a_readable_block_not_a_crash(self):
        d=copy.deepcopy(self.project);s=copy.deepcopy(self.s);s['plan']['namebar']={'required':True,'status':'ready','action':'render_text','name':'测试','unit':''}
        self.assertTrue(any('人名条字号' in t for t in validate_scene(d,s)))
    def test_provided_formula_is_native_text_instead_of_a_missing_image(self):
        from production_render import _assets
        from PIL import Image
        d=copy.deepcopy(self.project);file=self.root/'plate.png';Image.new('RGB',(2,2),'white').save(file)
        for role in ('side','full'):d['shared'][role]={'path':str(file)}
        p=copy.deepcopy(self.s['plan']);p['scene']['figure']='y = a₀ + a₁x';p['layout']['image']={'x':188,'y':300,'w':800,'h':200}
        _assets(self.service,d,{'composition':None},p,self.root)
        self.assertEqual(p['formula']['text'],'y = a₀ + a₁x');self.assertEqual(p['formula']['font_size'],40);self.assertNotIn('figure_path',p)
        from openfilm_adapter import page_document
        self.assertIn('y = a₀ + a₁x',page_document(p))
    def test_missing_image_blocks_its_scene_without_aborting_other_designs(self):
        from production_render import _assets
        from PIL import Image
        d=copy.deepcopy(self.project);file=self.root/'plate.png';Image.new('RGB',(2,2),'white').save(file)
        for role in ('side','full'):d['shared'][role]={'path':str(file)}
        self.service.decisions=SimpleNamespace(by_id={'T01':{'figure':'J/999/999'}},asset=lambda *a:(_ for _ in ()).throw(ValueError('not found')))
        p=copy.deepcopy(self.s['plan']);p['scene']['figure']='J/999/999';_assets(self.service,d,{'composition':None},p,self.root)
        self.assertTrue(p['figure_missing']);self.assertTrue(any('配图缺失' in b for b in p['blockers']))
    def test_known_name_does_not_silently_allow_an_opening_without_a_presenter(self):
        from production_render import _namebar,automatic_opening
        d=copy.deepcopy(self.project);d['instructor']={'name':'测试','unit':'','title':'','verified':True};d['typography']['roles'].update({'namebar.name':76,'namebar.detail':50})
        engine=planning_engine();p=engine.evaluate({'id':'opening','title':'测试','points':['实际口播'],'start':0,'end':10},facts={'needs_detail':True,'first_presenter_appearance':True});_namebar(d,p)
        self.assertEqual(p['mode'],'full');self.assertTrue(any('开场当前为全屏' in b for b in p['blockers']))
        p['blockers'].append('本地要点提炼未通过引用检查')
        p=automatic_opening(engine,d,p,{});_namebar(d,p)
        self.assertEqual(p['mode'],'presenter');self.assertTrue(any('引用检查' in b for b in p['blockers']))
    def test_presenter_only_mode_has_no_invisible_body_reveal_entries(self):
        s=copy.deepcopy(self.s);s['plan']['reveal_timing']={'items':[{'point_id':0,'reveal_at':1}],'unmatched_count':0}
        edit_scene(self.project,s,{'mode':'presenter'});self.assertEqual(s['plan']['reveal_timing']['items'],[])
    def test_pending_picture_mode_keeps_a_readable_block_when_fonts_are_adopted(self):
        plan=copy.deepcopy(self.s['plan']);plan.update(mode=None,layout=None)
        result=typography_plan(plan,self.project['typography']);self.assertIsNone(result['mode']);self.assertTrue(any('画面类型待核对' in s for s in result['blockers']))
    def test_manual_mode_resolves_unknown_mode_but_does_not_forge_content_verification(self):
        d=self.service.store.load(self.pid);s=d['lessons'][0]['scenes'][0];s['plan'].update(mode=None,layout=None,blockers=['此前模型引用不符，需人工核对本段教学任务']);s['plan']['features'].update(teacher_led=False,needs_detail=None,side_legible=True)
        self.service.store.save(d,'fixture_unknown')
        d=self.action('edit',scene_id='T01',patch={'mode':'full'});p=d['lessons'][0]['scenes'][0]['plan'];self.assertEqual(p['mode'],'full');self.assertFalse(any('无法确定画面类型' in b for b in p['blockers']));self.assertTrue(any('引用不符' in b for b in p['blockers']))
        d=self.action('confirm_content',scene_id='T01');self.assertFalse(any('引用不符' in b for b in d['lessons'][0]['scenes'][0]['plan']['blockers']))
    def test_spaces_force_subtitle_line_breaks(self):
        s=from_words([{'text':'第一点 第二点','start':0,'end':2}]);self.assertIn('第一点\n第二点',s);self.assertFalse(validate_srt(s))
    def test_zero_duration_recognized_words_are_not_deleted(self):
        from asr_segments import core_words
        raw=[{'text':'因','start':0,'end':0},{'text':'为','start':.16,'end':.4}];words=core_words(raw,0,1)
        self.assertEqual(''.join(w['text'] for w in words),'因为');self.assertTrue(words[0]['zero_duration']);self.assertIn('因为',from_words(words))
    def test_script_comparison_uses_the_users_corrected_word(self):
        from production_media import text_differences
        words=[{'text':'社会评估','display':'售后评估','start':26.4,'end':27.04}]
        self.assertEqual(text_differences(words,'售后评估'),[]);self.assertEqual(words[0]['text'],'社会评估')
    def test_rebasing_presenter_only_scene_has_no_hidden_reveal_nodes(self):
        from production_timing import rebase_scenes
        old=copy.deepcopy(self.s);edit_scene(self.project,old,{'mode':'presenter'});old['plan']['scene']['source_kept_spans']=[{'source_start':20,'source_end':30}]
        scenes,_=rebase_scenes([old],[{'source_start':20,'source_end':30,'output_start':0,'output_end':10}],[{'text':'实际口播','start':0,'end':1}],10)
        self.assertEqual(scenes[0]['plan']['reveal_timing']['items'],[])
    def test_burned_subtitle_matches_the_confirmed_pixel_size(self):
        import shutil,numpy as np
        from PIL import Image,ImageFont
        from production_subtitles import as_ass
        from production_media import run
        from core import MEDIA_BIN
        from decision_engine import FONT
        self.project['shared']['font'] = {'path': str(FONT)}
        font=Path(self.project['shared']['font']['path']);(self.root/'font').mkdir();shutil.copy2(font,self.root/'font/Course.ttf')
        (self.root/'caption.ass').write_text(as_ass('1\n00:00:00,000 --> 00:00:02,000\n汽车试验学\n',40,font_file=font),encoding='utf-8')
        out=self.root/'caption.png';run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi','-i','color=c=black:s=1920x1080:d=0.1','-vf','ass=caption.ass:fontsdir=font','-frames:v',1,out],cwd=self.root)
        pixels=np.array(Image.open(out).convert('RGB'));rows=np.where(np.max(pixels,axis=2)>16)[0];height=int(rows.max()-rows.min()+1);box=ImageFont.truetype(str(font),40).getbbox('汽车试验学');expected=box[3]-box[1]
        self.assertLessEqual(abs(height-expected),2,{'rendered':height,'expected':expected})
    def test_local_outline_rejects_a_quote_absent_from_spoken_source(self):
        from production_content_worker import checked
        proposal={'title':'测试','task':'general','points':[{'text':'未经提供的结论','quote':'没有说过的原句'}]}
        with self.assertRaisesRegex(ValueError,'引用'):checked(json.dumps(proposal),{'spoken':'这里是本段实际口播'})
    def test_image_downloader_rejects_a_resolved_private_address(self):
        from production_online import public_url
        with patch('production_online.socket.getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]):
            with self.assertRaisesRegex(ValueError,'私网'):public_url('https://images.example/picture.png')
    def test_downloaded_transparent_diagram_keeps_its_alpha(self):
        import io
        from PIL import Image
        from production_online import download_image
        data=io.BytesIO();Image.new('RGBA',(2,2),(0,0,0,0)).save(data,'PNG');payload=data.getvalue()
        opener=SimpleNamespace(open=lambda *a,**kw:io.BytesIO(payload))
        with patch('production_online.public_url',side_effect=lambda u:u),patch('production_online.urllib.request.build_opener',return_value=opener):download_image('https://images.example/picture.png',self.root/'download.png')
        with Image.open(self.root/'download.png') as im:self.assertEqual(im.mode,'RGBA');self.assertEqual(im.getpixel((0,0))[3],0)
    def test_review_cannot_approve_a_changed_unseen_scene(self):
        old=scene_signature(self.s);self.action('edit',scene_id='T01',patch={'text':{'id':0,'value':'内容已改变'}})
        with self.assertRaisesRegex(ValueError,'最新画面'):self.action('approve_scene',scene_id='T01',expected_signature=old)
    def test_changed_cut_clears_stale_subtitles_and_blocks_render(self):
        d=self.service.store.load(self.pid);l=d['lessons'][0];l.update(source_srt='old.srt',cuts=[{'id':'cut1','enabled':True,'start':2,'end':3}]);self.service.store.save(d,'fixture_cut')
        d=self.action('cut',cut_id='cut1',enabled=False);self.assertIsNone(d['lessons'][0]['source_srt'])
        with self.assertRaisesRegex(ValueError,'重新剪辑'):self.service.check_gate(d,d['lessons'][0],'sample')
    def test_source_time_shift_preserves_layout_and_review(self):
        from production_timing import rebase_scenes
        old=copy.deepcopy(self.s);sc=old['plan']['scene'];sc.update(start=10,end=20,source_kept_spans=[{'source_start':20,'source_end':30}]);old['plan']['reveal_timing']={'items':[{'point_id':0,'reveal_at':4,'text':'实际口播','status':'user_set','user_source_time':24}],'unmatched_count':0};old['approval']=scene_signature(old)
        out,report=rebase_scenes([old],[{'source_start':20,'source_end':30,'output_start':0,'output_end':10}],[{'text':'实际口播','start':4,'end':5}],10)
        self.assertEqual(report['preserved_review_scene_ids'],['T01']);self.assertEqual(out[0]['plan']['scene']['start'],0);self.assertEqual(out[0]['plan']['layout'],old['plan']['layout']);self.assertEqual(out[0]['approval'],scene_signature(out[0]))
    def test_removing_manual_anchor_requires_review(self):
        from production_timing import rebase_scenes
        old=copy.deepcopy(self.s);sc=old['plan']['scene'];sc.update(source_kept_spans=[{'source_start':20,'source_end':30}]);old['plan']['reveal_timing']={'items':[{'point_id':0,'reveal_at':4,'text':'实际口播','status':'user_set','user_source_time':24}],'unmatched_count':0};old['approval']=scene_signature(old)
        out,report=rebase_scenes([old],[{'source_start':20,'source_end':24,'output_start':0,'output_end':4},{'source_start':26,'source_end':30,'output_start':4,'output_end':8}],[],8)
        self.assertIsNone(out[0]['approval']);self.assertIsNone(out[0]['plan']['reveal_timing']['items'][0]['reveal_at']);self.assertIn('T01',report['affected_scene_ids'])
    def test_uncertain_bill_reserves_budget_and_blocks_extra_call(self):
        d=copy.deepcopy(self.project);d['budget']=2;d['lessons'][0]['budget']=2
        c=reserve_call(d,self.lid,1.5,'test');c['status']='unknown'
        with self.assertRaisesRegex(ValueError,'额度'):reserve_call(d,self.lid,.6,'retry')
        self.assertEqual(len(d['calls']),1)
    def test_unsafe_zip_never_escapes_import_directory(self):
        archive=self.root/'bad.zip'
        with zipfile.ZipFile(archive,'w') as z:z.writestr('../escape.txt','bad')
        with self.assertRaises(ValueError):import_bundle(archive,self.root/'import')
        self.assertFalse((self.root/'escape.txt').exists())
    def test_subtitle_numbers_dates_and_no_spaces(self):
        self.assertEqual(normalize('3遍 13次，2012年12月30日 西土城2号203房间 0.6'),'三遍\n十三次2012年12月30日\n西土城2号203房间\n零点六')
        words=[{'text':c,'start':i*.2,'end':i*.2+.18} for i,c in enumerate('这是一段不应该被固定字数拆开词语的实际口播')]
        s=from_words(words);self.assertFalse(validate_srt(s));self.assertIn('-->',s)

if __name__=='__main__':unittest.main()

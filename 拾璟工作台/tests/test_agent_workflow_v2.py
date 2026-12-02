import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock

from production_agent_design import checked_scenes,body_examples,build,adopt_typography
from production_agent_policy import require_task
from production_agent_review import review
from production_common_rules import checked_rules
from production_local_cuts import checked as checked_cuts
from production_workflow_reset import reset_workspace,reset_project
from production_service import ProductionService
from production_pipeline import execute_job
from test_review_layout_pptimg import side_fixture
from test_project_layout_rules import fixture


class AgentWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).parent);self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.words=[{'text':'分辨率表示最小变化','start':0,'end':3},{'text':'保留测量细节','start':4,'end':7}]
        self.row={'start':0,'end':10,'mode':'side','title':'分辨率','ppt_pages':[],
                  'points':[{'text':'最小变化','quote':'分辨率表示最小变化','at':0,'x':240,'y':450,'w':700,'line_height':1.3}],
                  'source_model':'Codex-test','reason':'按本项目样片安排'}

    def test_plan_grounding_and_complete_coverage(self):
        self.assertEqual(len(checked_scenes({'scenes':[self.row]},self.words,0,10,[])),1)
        for key,value in [('start',1),('end',9),('ppt_pages',[99])]:
            bad=copy.deepcopy(self.row);bad[key]=value
            with self.assertRaises(ValueError):checked_scenes({'scenes':[bad]},self.words,0,10,[])

    def test_opening_presenter_may_omit_title_and_renders_without_it(self):
        from decision_engine import render_plan_svg
        from openfilm_adapter import page_document
        project, lesson, _ = side_fixture()
        project['workflow_version'] = 2
        lesson.update(scenes=[], words=self.words)
        service = SimpleNamespace(store=SimpleNamespace(
            directory=self.folder, folder=lambda pid:self.folder, mutate=lambda pid,event,fn:fn(project)),
            decisions=SimpleNamespace(by_id={}))
        opening = {'start':0, 'end':4, 'mode':'presenter', 'title':'', 'points':[]}
        side = {**self.row, 'start':4, 'points':[
            {**self.row['points'][0], 'quote':'保留测量细节', 'at':4}]}
        for missing_title in ('', '  ', None):
            with self.subTest(missing_title=missing_title):
                row = {**opening, 'title':missing_title} if missing_title is not None else {
                    k:v for k,v in opening.items() if k != 'title'}
                checked = checked_scenes({'scenes':[row,side]},self.words,0,10,[])
                self.assertEqual(checked[0]['title'],'讲师出镜')
                self.assertEqual(checked[1]['title'],side['title'])
                self.assertEqual(row.get('title'),missing_title)
        with patch('production_agent_design.plan_rows',return_value=[
            {**row,'source_model':'Codex-test'} for row in checked]),patch(
            'production_ppt_images.lesson_content_images',return_value={}),patch('production_render._assets'):
            scenes = build(service,project,lesson,self.folder,lambda *args:None,{})
        plan = scenes[0]['plan']
        self.assertEqual(plan['mode'],'presenter')
        self.assertEqual(plan['scene']['title'],'讲师出镜')
        self.assertNotIn('讲师出镜',render_plan_svg(plan))
        self.assertNotIn('id="title"',page_document(plan))

    def test_text_boards_still_require_valid_titles(self):
        for mode in ('side','full'):
            for title in ('', '  ', 123, '字'*81):
                with self.subTest(mode=mode,title=title),self.assertRaisesRegex(ValueError,'标题须为'):
                    row = {**self.row,'mode':mode,'title':title}
                    checked_scenes({'scenes':[row]},self.words,0,10,[])
        presenter = {**self.row,'mode':'presenter','title':' 导入下一节 '}
        self.assertEqual(checked_scenes({'scenes':[presenter]},self.words,0,10,[])[0]['title'],'导入下一节')

    def test_plan_rejects_invented_quote_or_wrong_anchor_or_font_contract(self):
        for key,value in [('quote','不存在的知识'),('at',5),('line_height',.5),('x',float('nan'))]:
            bad=copy.deepcopy(self.row);bad['points'][0][key]=value
            with self.assertRaises(ValueError):checked_scenes({'scenes':[bad]},self.words,0,10,[])

    def test_point_limit_reports_exact_scene_and_count(self):
        from production_agent_design import MAX_SCENE_POINTS, PLAN_INSTRUCTION
        row = {**self.row, 'points':self.row['points']*MAX_SCENE_POINTS}
        self.assertIn(f'1–{MAX_SCENE_POINTS} 条正文',PLAN_INSTRUCTION)
        self.assertEqual(len(checked_scenes({'scenes':[row]},self.words,0,10,[])[0]['points']),12)
        row['points'] += self.row['points']
        with self.assertRaisesRegex(ValueError,'分辨率.*0.00–10.00.*13 条正文.*最多 12 条'):
            checked_scenes({'scenes':[row]},self.words,0,10,[])

    def test_planning_repairs_only_failed_batch_and_resumes_from_original_output(self):
        from decision_service import write_json
        from production_agent_design import plan_rows
        project, lesson, _ = side_fixture()
        lesson.update(duration=118,words=[*self.words,{'text':'开始分类','start':100,'end':101}]+[
            {'text':f'测试点{i}','start':float(i),'end':i+1} for i in range(101,114)])
        service = SimpleNamespace(store=SimpleNamespace(directory=self.folder,folder=lambda pid:self.folder))
        points = [{**self.row['points'][0], 'text':f'测试点{i}','quote':f'测试点{i}','at':i} for i in range(101,114)]
        dense = {**self.row,'title':'按试验目的分类','start':100,'end':118,'mode':'full','points':points}
        def result(rows):
            return {'version':1,'task':'plan_design','scenes':rows,'model':'fixture-vision'}
        originals = {'agent-plan-1':result([{**self.row,'end':100}]),'agent-plan-2':result([dense])}
        failure_retry = []
        def rejected(_project, folder, task, payload, _progress):
            if folder.name == 'correction':
                failure_retry.append(payload)
                return originals[folder.parent.name]
            write_json(folder/'agent-request.json',{'task':task,'payload':payload})
            response = originals[folder.name]
            write_json(folder/'agent-response.json',response)
            return response
        with patch('production_agent_design.lesson_outline',return_value=[]),patch(
            'local_agent.invoke',side_effect=rejected
        ) as invoke:
            with self.assertRaisesRegex(ValueError,'第 2 批.*13 条正文'):
                plan_rows(service,project,lesson,self.folder,lambda *args:None,{})
        self.assertEqual(invoke.call_count,3)
        self.assertEqual(len(failure_retry),1)
        self.assertIn('按试验目的分类',failure_retry[0]['validation_feedback'])
        self.assertFalse((self.folder/'agent-plan-2'/'validated.json').is_file())

        fixed = result([{**dense,'end':107,'points':points[:6]},
                        {**dense,'start':107,'points':points[6:]}])
        with patch('production_agent_design.lesson_outline',return_value=[]),patch(
            'local_agent.invoke',return_value=fixed
        ) as invoke:
            rows = plan_rows(service,project,lesson,self.folder,lambda *args:None,{})
            invoke.assert_called_once()
            self.assertEqual(invoke.call_args.args[1],self.folder/'agent-plan-2'/'correction')
            self.assertEqual([len(row['points']) for row in rows],[1,6,7])
            invoke.reset_mock()
            self.assertEqual(plan_rows(service,project,lesson,self.folder,lambda *args:None,{}),rows)
            invoke.assert_not_called()

    def test_side_example_keeps_title_band_without_fabricating_title(self):
        project, _, _ = side_fixture()
        before = copy.deepcopy(project)
        safe = project['regions']['side']
        self.assertEqual(body_examples(project)['side'], {key: safe[key] for key in ('x', 'y', 'w', 'h')})
        self.assertEqual(project, before)
        self.assertNotIn('side', project['visual_profile']['titles'])

        # An explicitly measured single-line title extends into the safe frame.
        title = {'x': 190, 'y': 291, 'w': 800, 'h': 90, 'weight': 650,
                 'color': '#26344C', 'align': 'left', 'leading': 1.25}
        project['visual_profile']['titles']['side'] = title
        before = copy.deepcopy(project)
        box = body_examples(project)['side']
        self.assertAlmostEqual(box['y'], 400)
        self.assertAlmostEqual(box['y'] + box['h'], safe['y'] + safe['h'])
        self.assertEqual(project, before)

    def test_disabled_routes_cannot_fallback(self):
        project={'workflow_version':2}
        for kind,options in [('semantic',{}),('ai_content',{}),('ai_instruction',{}),('design',{'allow_fallback':True}),('design',{'rebuild_mode':'skill'})]:
            with self.assertRaises(ValueError):require_task(project,kind,options)
        require_task(project,'cuts',{})
        require_task(project,'design',{'review_only':True})

    def test_materializes_agent_geometry_without_model_workers(self):
        project,lesson,_=side_fixture();project['workflow_version']=2;lesson['scenes']=[];lesson['words']=self.words
        service=SimpleNamespace(store=SimpleNamespace(directory=self.folder,folder=lambda pid:self.folder,mutate=lambda pid,event,fn:fn(project)),decisions=SimpleNamespace(by_id={}))
        before=copy.deepcopy(project['regions']);titles=copy.deepcopy(project['visual_profile'])
        with patch('production_agent_design.plan_rows',return_value=[self.row]),patch('production_ppt_images.lesson_content_images',return_value={}),patch('production_render._assets'),patch('production_models.run_worker') as model,patch('production_design_skills.enhance') as enhance:
            scenes=build(service,project,lesson,self.folder,lambda *a:None,{})
        model.assert_not_called();enhance.assert_not_called()
        self.assertEqual(scenes[0]['plan']['layout']['nodes'][0]['x'],240)
        self.assertEqual(scenes[0]['plan']['layout']['nodes'][0]['font_size'],40)
        self.assertEqual(project['regions'],before);self.assertEqual(project['visual_profile'],titles)
        self.assertEqual(scenes[0]['plan']['reveal_timing']['items'][0]['reveal_at'],0)

    def test_locked_design_requires_explicit_unlock(self):
        project,lesson,_=side_fixture();lesson['scenes'][0]['locked']=True
        with patch('production_agent_design.plan_rows') as plan:
            with self.assertRaises(ValueError):build(None,project,lesson,self.folder,lambda *a:None,{})
        plan.assert_not_called()

    def test_visual_review_receives_current_render_images(self):
        project,lesson,scene=side_fixture();scene['plan']['blockers']=[]
        service=SimpleNamespace(store=SimpleNamespace(directory=self.folder,folder=lambda pid:self.folder))
        frames=[{'scene_id':scene['id'],'path':'current-render.png','state':'全部内容'}]
        with patch('production_agent_review.captures',return_value=frames) as render,patch('local_agent.invoke',return_value={'approved':True,'needs_rework':False,'model':'test'}) as invoke:
            result=review(service,project,lesson,[scene],[{'id':scene['id'],'plan':scene['plan']}],self.folder,lambda *a:None,0)
        render.assert_called_once();self.assertIn(frames[0],invoke.call_args.args[3]['frames']);self.assertTrue(result['approved'])

    def test_geometry_failure_overrules_agent_approval(self):
        project,lesson,scene=side_fixture();scene['plan']['layout']['nodes'][0]['y']=360
        service=SimpleNamespace(store=SimpleNamespace(directory=self.folder,folder=lambda pid:self.folder))
        with patch('production_agent_review.captures',return_value=[]),patch('local_agent.invoke',return_value={'approved':True,'needs_rework':False}):
            result=review(service,project,lesson,[scene],[{'id':scene['id']}],self.folder,lambda *a:None,0)
        self.assertFalse(result['approved']);self.assertIn(scene['id'],result['edits'])

    def test_common_rules_require_evidence_and_do_not_confirm_timing_from_stills(self):
        rule={'category':'speech_reveal','instruction':'按口播出字','confidence':'high','evidence':[{'video':'a.mp4','second':2}]}
        self.assertEqual(checked_rules({'rules':[rule]},[{'video':'a.mp4','second':2}])[0]['confidence'],'uncertain')
        with self.assertRaises(ValueError):checked_rules({'rules':[rule]},[{'video':'b.mp4','second':2}])
        rule['category']='project_color'
        with self.assertRaises(ValueError):checked_rules({'rules':[rule]},[{'video':'a.mp4','second':2}])

    def test_local_cut_proposals_are_source_grounded_and_not_applied(self):
        words=[{**w,'index':i} for i,w in enumerate(self.words)];before=copy.deepcopy(words)
        rows=checked_cuts({'cuts':[{'start_word':0,'end_word':0,'category':'false_start','reason':'放弃后重说'}]},words)
        self.assertEqual(rows[0]['start'],0);self.assertEqual(rows[0]['end'],3)
        self.assertFalse(rows[0]['reviewed']);self.assertNotIn('enabled',rows[0]);self.assertEqual(words,before)
        with self.assertRaises(ValueError):checked_cuts({'cuts':[{'start_word':0,'end_word':99,'category':'duplicate','reason':'错误'}]},words)

    def test_typography_missing_modes_stays_unconfirmed(self):
        project,_,_=side_fixture();project['typography']={'roles':{},'confirmed':False}
        adopt_typography(project,{'frames':[{'mode':'full'}],'agent_typography':{'roles':{'full.title':60,'side.title':68},'evidence':[{'role':'full.title','frame_index':0},{'role':'side.title','frame_index':0}],'confidence':'high'}})
        self.assertEqual(project['typography']['roles'],{'full.title':60});self.assertFalse(project['typography']['confirmed'])

    def test_typography_confirms_from_both_measured_core_roles(self):
        project,_,_=side_fixture()
        project['typography']={'roles':{},'confirmed':False}
        given={'side.title':68,'side.body':40,'full.title':60,'full.body':44,'full.label':36}
        evidence=[{'role':role,'frame_index':int(role.startswith('full'))} for role in given]
        adopt_typography(project,{'frames':[{'mode':'side'},{'mode':'full'}],
                         'agent_typography':{'roles':given,'evidence':evidence,'confidence':'high'}})
        typography=project['typography']
        self.assertTrue(typography['confirmed'])
        self.assertEqual(typography['roles']['side.label'],40)
        self.assertEqual(typography['roles']['full.label'],36)
        self.assertEqual(typography['inherited_roles']['full.caption'],'full.body')
        self.assertNotIn('full.label',typography['inherited_roles'])
        self.assertEqual(len(typography['evidence']),5)

    def test_sample_agent_preserves_explicitly_confirmed_project_typography(self):
        project,_,_=side_fixture()
        typography={'roles':{'full.body':38},'confirmed':True,'status':'confirmed'}
        project['typography']=typography.copy()
        adopt_typography(project,{'frames':[{'mode':'full'}],'agent_typography':{'roles':{'full.body':46},
                         'evidence':[{'role':'full.body','frame_index':0}],'confidence':'high'}})
        self.assertEqual(project['typography'],typography)

    def make_service(self):
        with patch.object(ProductionService,'_start'):
            service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.folder/'data')
        project=service.store.create('隔离测试');project=service.store.add_lesson(project['id'],'测试课')
        return service,project

    def test_reset_archives_scenes_and_keeps_sources_and_credentials_unread(self):
        service,project=self.make_service();pid=project['id'];source=service.store.folder(pid)/'inputs'/'source.mp4';source.parent.mkdir();source.write_bytes(b'raw')
        project['lessons'][0]['assets']={'main_video':{'path':str(source)}};project['lessons'][0]['scenes']=[{'id':'old'}]
        service.store.save(project,'fixture');sensitive=service.store.directory/'online_ai.json';sensitive.write_bytes(b'not-valid-json-do-not-read')
        report=reset_workspace(service.store.directory,self.folder/'archive')
        result=service.store.load(pid)
        self.assertEqual(report['status'],'reset_complete');self.assertEqual(result['lessons'][0]['scenes'],[])
        self.assertEqual(result['workflow_version'],2);self.assertEqual(source.read_bytes(),b'raw')
        self.assertEqual(sensitive.read_bytes(),b'not-valid-json-do-not-read')
        self.assertFalse((self.folder/'archive'/'online_ai.json').exists())
        self.assertEqual(json.loads((self.folder/'archive'/pid/'project.json').read_text(encoding='utf-8'))['lessons'][0]['scenes'],[{'id':'old'}])
        with self.assertRaises(ValueError):reset_workspace(service.store.directory,self.folder/'archive')

    def test_reset_refuses_active_jobs(self):
        service,project=self.make_service();file=service.store.folder(project['id'])/'project.json';before=file.read_bytes()
        (service.jobdir/'active.json').write_text('{"status":"running"}',encoding='utf-8')
        with self.assertRaises(ValueError):reset_workspace(service.store.directory,self.folder/'archive')
        self.assertEqual(file.read_bytes(),before)

    def test_v2_review_only_skips_build_and_online_settings(self):
        service,project=self.make_service();source,_,scene=side_fixture()
        project.update(workflow_version=2,typography=source['typography'],regions=source['regions'],visual_profile=source['visual_profile'])
        project['lessons'][0]['scenes']=[scene];project=service.store.save(project,'fixture')
        with patch.object(service,'_start'),patch.object(service.store,'with_online_ai',side_effect=AssertionError('online settings must not be read')):
            job=service.queue(project['id'],project['lessons'][0]['id'],'design',{'review_only':True})
            with patch('production_render.build_design') as build_design,patch('production_agent_review.review',return_value={'approved':True,'needs_rework':False,'model':'Codex-test'}),patch('production_models.run_worker') as worker:
                execute_job(service,job)
        build_design.assert_not_called();worker.assert_not_called()
        self.assertEqual(len(service.store.load(project['id'])['lessons'][0]['scenes']),1)

    def test_new_projects_use_v2(self):
        service,_=self.make_service();self.assertEqual(service.action({'action':'create','name':'新项目'})['workflow_version'],2)

    def test_usage_limit_has_explicit_reason(self):
        from local_agent import classify_failure
        self.assertEqual(classify_failure(RuntimeError('request timed out; You have hit your usage limit')),'usage_limit')

    def test_common_rules_resume_without_reanalyzing_completed_video(self):
        from production_common_rules import analyze,current_report
        data=self.folder/'data';data.mkdir();work=self.folder/'work'
        videos=[self.folder/'a.mp4',self.folder/'b.mp4']
        def answer(*args, settings_directory):
            self.assertEqual(settings_directory,data)
            payload=args[3]
            if payload.get('phase')=='integrate':return {'rules':payload['observations']}
            f=payload['frames'][0]
            return {'rules':[{'category':'readability','instruction':'保持清晰层级','confidence':'high','evidence':[{'video':f['video'],'second':f['second']}]}]}
        count=0
        def fail_second(*args, **kwargs):
            nonlocal count
            count+=1
            if count==2:raise RuntimeError('usage limit')
            return answer(*args, **kwargs)
        with patch('production_common_rules.sources',return_value=videos),patch('production_common_rules.fingerprint',return_value={'test':1}),patch('production_common_rules.probe',return_value={'duration':60}),patch('production_render._poster',side_effect=lambda v,t,p:p):
            with patch('local_agent.invoke',side_effect=fail_second):
                with self.assertRaisesRegex(ValueError,'用量'):analyze(data,work,lambda *a:None)
            self.assertEqual(len(current_report(data)['sources']),1)
            self.assertEqual(current_report(data)['active_rules'],[])
            with patch('local_agent.invoke',side_effect=answer) as invoke:
                result=analyze(data,self.folder/'different-job',lambda *a:None)
            self.assertEqual(invoke.call_count,2) # Remaining video plus consolidation.
            self.assertEqual(result['status'],'ready');self.assertEqual(len(result['sources']),2)

    def test_project_rule_parse_is_agent_scoped(self):
        from production_agent_design import interpret_rule
        project=fixture()
        svc=SimpleNamespace(store=SimpleNamespace(folder=lambda pid:self.folder))
        response={'spec':{'kind':'line_height','scope':'project','modes':['side','full'],'values':{'side':1.2,'full':1.3}},'explanation':'适当收紧行距'}
        with patch('local_agent.invoke',return_value=response) as invoke:
            result=interpret_rule(svc,project,{'description':'侧板行距1.2倍','scope':'project','modes':['side']})
        self.assertEqual(result['spec']['modes'],['side']);self.assertEqual(invoke.call_args.args[2],'project_rule')


if __name__=='__main__':unittest.main()

# -*- coding: utf-8 -*-
import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from decision_engine import digest
from local_agent import FallbackConfirmRequired, LOCAL_AGENT_TIMEOUT, compact_error, invoke, try_salvage_response
from project_sample_rules import analyze, auto_confirm_report, check_frame, observe_frame
from production_visual_profile import adopt_sample_geometry, box_values, profile
from production_service import ProductionService
from production_store import now


class BoxObjectParsingTests(unittest.TestCase):
    def test_body_object_with_color_is_accepted(self):
        box=box_values({'box':[97,220,903,700],'color':'#000000'},'样片建议区域')
        self.assertEqual(box, {'x':97,'y':220,'w':903,'h':700})

    def test_check_frame_keeps_body_and_color_from_object(self):
        raw={'mode':'full','align':'left','observation':'全屏标题和正文列表',
             'title':{'box':[180,80,800,90],'color':'#112233','align':'left','weight':700,'radius':0},
             'body':{'box':[97,220,903,700],'color':'#000000'}}
        result=check_frame(raw,{})
        self.assertEqual(result['body'],[97,220,903,700])
        self.assertEqual(result['body_color'],'#000000')
        self.assertEqual(result['title']['box'],[180,80,800,90])


class AgentObservationTests(unittest.TestCase):
    def test_check_frame_normalizes_invented_mode_and_chinese_align(self):
        raw={'mode':'text_explanation','align':'左对齐','observation':'全屏方法说明和列表',
             'title':{'box':[200,100,900,80],'color':'#123456','align':'left','weight':700,'radius':0},
             'body':[200,220,1400,600],'body_color':'#233b42'}
        result=check_frame(raw,{})
        self.assertEqual(result['mode'],'full')
        self.assertEqual(result['align'],'left')
        self.assertEqual(result['body'],[200,220,1400,600])

    def test_observe_frame_does_not_write_illegal_mode(self):
        result=observe_frame({'mode':'not-a-mode','align':'maybe','observation':'无法识别'})
        self.assertEqual(result['mode'],'other')
        self.assertEqual(result['align'],'unknown')


class AutoConfirmGeometryTests(unittest.TestCase):
    def project(self):
        return {'shared':{'sample':{'path':'sample.mp4'}},'regions':{},'lessons':[{'scenes':[],'id':'L1'}]}

    def test_only_full_geometry_is_auto_confirmed(self):
        p=self.project()
        title={'box':[120,100,500,80],'color':'#112233','align':'left','weight':700,'radius':0}
        report={'source':{'path':'sample.mp4'},'generated_at':1,'frames':[
            {'mode':'full','body':{'box':[120.5,220,1600,700],'color':'#000000'},'title':title,'body_color':'#000000'}]}
        p['regions']={'side':{'x':180,'y':335,'w':830,'h':360,'confirmed':True}}
        p['sample_design_rules']=report
        adopt_sample_geometry(p,report)
        self.assertEqual(p['regions']['full']['x'],120)
        self.assertTrue(p['regions']['full']['confirmed'])
        self.assertEqual(p['regions']['side']['x'],180)
        self.assertIn('full',profile(p)['titles'])
        self.assertNotIn('side',profile(p)['titles'])
        self.assertTrue(profile(p).get('auto_confirmed'))

    def test_sample_suggestion_preserves_a_confirmed_manual_box(self):
        p=self.project()
        title={'box':[120,100,500,80],'color':'#112233','align':'left','weight':700,'radius':0}
        report={'source':{'path':'sample.mp4'},'generated_at':1,'frames':[
            {'mode':'full','body':[120,220,1600,700],'title':title},
            {'mode':'side','body':[900,220,800,700],'title':{**title,'box':[900,100,500,80]}}]}
        p['regions']={'side':{'x':1000,'y':200,'w':700,'h':600,'confirmed':True}}
        adopt_sample_geometry(p,report)
        self.assertEqual(p['regions']['side'],{'x':1000,'y':200,'w':700,'h':600,'confirmed':True})
        self.assertEqual(p['regions']['full']['source'],'sample_analysis')

    def test_keeps_manual_box_when_analysis_has_no_replacement(self):
        p=self.project()
        title={'box':[120,100,500,80],'color':'#112233','align':'left','weight':700,'radius':0}
        report={'source':{'path':'sample.mp4'},'generated_at':1,'frames':[
            {'mode':'full','body':[120,220,1600,700],'title':title}]}
        p['regions']={'side':{'x':1000,'y':200,'w':700,'h':600,'confirmed':True}}
        adopt_sample_geometry(p,report)
        self.assertEqual(p['regions']['side']['x'],1000)

    def test_analysis_does_not_approve_rules_but_explicit_confirmation_does(self):
        from project_sample_rules import accepted, confirm, ready, report_for

        project = self.project()
        frames = [{'mode': 'full', 'second': 2, 'align': 'left', 'observation': '观察到左对齐'}]
        report = report_for(project, frames, '合成样片观察')
        project['sample_design_rules'] = report
        self.assertEqual(report['rules'], [])
        self.assertFalse(ready(project))
        report['rules'] = [{'id': 'fixture-align', 'source_ref': {'second': 2}}]
        auto_confirm_report(project, report)
        self.assertTrue(ready(project))
        self.assertTrue(report['analysis_complete'])
        self.assertEqual(report['accepted'], [])
        self.assertEqual(accepted(project), set())
        self.assertNotIn('reviewed_at', report)
        self.assertFalse(report.get('auto_confirmed'))
        token = digest([report['source'], report['generated_at']])
        confirm(project, ['fixture-align'], token)
        self.assertEqual(accepted(project), {'fixture-align'})
        self.assertTrue(report['reviewed_at'])
        self.assertFalse(report['auto_confirmed'])


class TimeoutSalvageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.folder=Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def valid_payload(self):
        return {'version':1,'task':'first_sample','rules':{
            'text_safe_box':{},'title_style':{},'font_hierarchy':{},'decorative_text_overlap':{},'speech_aligned_reveal':{}
        },'frame_observations':[]}

    def test_salvage_from_stdout_after_timeout(self):
        from codex_agent_adapter import salvage_answer
        answer, _=salvage_answer('first_sample',self.folder/'missing.txt',json.dumps(self.valid_payload()),b'',time.time())
        self.assertEqual(answer['task'],'first_sample')
        self.assertEqual(answer['version'],1)

    def test_salvage_from_session_jsonl(self):
        from codex_agent_adapter import salvage_from_session
        session=self.folder/'rollout-test.jsonl'
        payload=self.valid_payload()
        payload['observation_marker']='from-session'
        lines=[
            json.dumps({'turn_context':{'model':'fixture-salvage-model'}}),
            json.dumps({'phase':'final_answer','message':json.dumps(payload,ensure_ascii=False)}),
        ]
        session.write_text('\n'.join(lines)+'\n',encoding='utf-8')
        answer,model=salvage_from_session(session,'first_sample')
        self.assertEqual(model,'fixture-salvage-model')
        self.assertEqual(answer['observation_marker'],'from-session')

    def test_invoke_salvages_timeout_and_treats_as_success(self):
        work=self.folder/'job';work.mkdir()
        payload=self.valid_payload()
        def fake_run(*args,**kwargs):
            raise subprocess.TimeoutExpired(cmd=args[0],timeout=1,output=json.dumps(payload).encode('utf-8'),stderr=b'timed out after 1 seconds')
        project=self.folder/'project';project.mkdir()
        with patch('local_agent.subprocess.run',side_effect=fake_run):
            result=invoke(project,work,'first_sample',{'frames':[],'required_rules':list(payload['rules'])},timeout=1,
                          selection={'backend':'codex','model':'fixture-salvage-model','reasoning_effort':'low'})
        self.assertEqual(result['task'],'first_sample')
        self.assertTrue((work/'agent-response.json').is_file())
        self.assertIn('timed out',compact_error(subprocess.TimeoutExpired(['x'],2)))

    def test_timeout_constant_is_at_least_six_minutes_and_exceeds_adapter(self):
        from codex_agent_adapter import ADAPTER_TIMEOUT
        self.assertGreaterEqual(ADAPTER_TIMEOUT,360)
        self.assertGreater(LOCAL_AGENT_TIMEOUT,ADAPTER_TIMEOUT)


class NoAutoFallbackTests(unittest.TestCase):
    def test_analyze_does_not_call_vision_without_confirmation(self):
        project={'shared':{'sample':{'path':'sample.mp4','fingerprint':{'path':'sample.mp4'}}},'lessons':[]}
        with patch('production_media.fingerprint',return_value={'path':'sample.mp4'}), \
             patch('project_sample_rules.extract_sample_frames',return_value=[{'second':1,'frame':{'path':'a.png'}}]), \
             patch('production_media.probe',return_value={'duration':100}), \
             patch('local_agent.invoke',side_effect=RuntimeError('Codex CLI timed out after 360 seconds, no salvageable answer')), \
             patch('production_ai.sample_frames') as sample_frames, \
             patch('production_design_skills.inference') as inference:
            with self.assertRaises(FallbackConfirmRequired) as ctx:
                analyze(project,Path(self.enter_temp()),lambda *a:None)
            self.assertEqual(ctx.exception.reason,'timeout_without_salvage')
            self.assertIn('是否改用在线 DeepSeek 和本机 Qwen',str(ctx.exception))
            sample_frames.assert_not_called()
            inference.assert_not_called()

    def enter_temp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        return Path(self.temp.name)

    def test_analyze_uses_fallback_only_after_allow_flag(self):
        project={'shared':{'sample':{'path':'sample.mp4','fingerprint':{'path':'sample.mp4'}}},'lessons':[]}
        frame={'second':20,'frame':{'path':'a.png'}}
        vision={'样片-1':{'result':{'mode':'full','align':'left','observation':'全屏正文','body':[1,2,3,4]}}}
        with patch('production_media.fingerprint',return_value={'path':'sample.mp4'}), \
             patch('project_sample_rules.extract_sample_frames',return_value=[frame]), \
             patch('production_media.probe',return_value={'duration':100}), \
             patch('local_agent.invoke',side_effect=RuntimeError('Codex CLI unavailable')), \
             patch('production_ai.can_use_sample_vision',return_value=True), \
             patch('production_ai.sample_frames',return_value=vision) as sample_frames, \
             patch('production_design_skills.inference') as inference:
            report=analyze(project,Path(self.enter_temp()),lambda *a:None,ai_runtime=object(),allow_fallback=True)
        sample_frames.assert_called_once()
        inference.assert_not_called()
        self.assertIn('DeepSeek',report['method'])
        self.assertEqual(report['frames'][0]['mode'],'full')


class ConfirmFallbackActionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录',prefix='fallback-test-')
        self.root=Path(self.temp.name)
        self.service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.root)
        if self.service.worker:self.service.worker.join(3)
        self.project=self.service.store.create('回退确认');self.pid=self.project['id']

    def tearDown(self):
        if self.service.worker:self.service.worker.join(3)
        self.temp.cleanup()

    def write_job(self,status='needs_fallback_confirm',**extra):
        job={'id':'job-fallback','project_id':self.pid,'lesson_id':None,'kind':'sample_rules','options':{},
             'status':status,'message':'本机 Agent 未能完成样片分析，是否改用在线 DeepSeek 和本机 Qwen？',
             'error':'本机 Agent 未能完成样片分析，是否改用在线 DeepSeek 和本机 Qwen？',
             'fallback_reason':'timeout_without_salvage','fallback_prompt':'本机 Agent 未能完成样片分析，是否改用在线 DeepSeek 和本机 Qwen？',
             'allow_fallback':False,'created':now()}
        job.update(extra)
        path=self.service.jobdir/(job['id']+'.json')
        path.write_text(json.dumps(job,ensure_ascii=False),encoding='utf-8')
        return job

    def test_allow_requeues_with_fallback_flag(self):
        self.write_job()
        with patch.object(self.service,'_start') as start:
            result=self.service.action({'action':'confirm_agent_fallback','project_id':self.pid,'job_id':'job-fallback','decision':'allow'})
        self.assertEqual(result['status'],'queued')
        self.assertTrue(result['allow_fallback'])
        self.assertTrue(result['options']['allow_fallback'])
        start.assert_called()

    def test_decline_leaves_failed_without_fallback(self):
        self.write_job()
        with patch.object(self.service,'_start') as start:
            result=self.service.action({'action':'confirm_agent_fallback','project_id':self.pid,'job_id':'job-fallback','decision':'decline'})
        self.assertEqual(result['status'],'failed')
        self.assertFalse(result['allow_fallback'])
        self.assertTrue(result['fallback_declined'])
        start.assert_not_called()

    def test_resume_without_confirm_is_rejected(self):
        self.write_job()
        with self.assertRaisesRegex(ValueError,'看图回退'):
            self.service.action({'action':'job','project_id':self.pid,'job_id':'job-fallback','operation':'resume'})


if __name__=='__main__':
    unittest.main()

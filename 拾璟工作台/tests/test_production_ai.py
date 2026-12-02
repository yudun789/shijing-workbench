import copy,json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_project_layout_rules import fixture
from production_store import ProjectStore,scene_signature,BudgetPause
from production_service import ProductionService
from production_ai import Runtime,configure_stages,signature,content_proposal,skill_planning
from production_ai_proposals import payload_for_edit,checked_edit,edit_trial,content_trial,generate,guard,issues,apply_preview
from production_pipeline import execute_job
from decision_service import write_json

def response(value,**kwargs):
    return {'choices':[{'message':{'content':json.dumps(value,ensure_ascii=False)},'finish_reason':'stop'}],'usage':{'prompt_tokens':100,'completion_tokens':50},**kwargs}

class ProductionAITests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录',prefix='online-ai-test-')
        self.root=Path(self.temp.name);self.store=ProjectStore(self.root);self.d=fixture();self.d['id']='abc';self.l=self.d['lessons'][0]
        self.l['budget']=5;self.d['budget']=5;self.d['providers']['text']={'secret':'not-a-real-key','model':'qwen3.7-plus','endpoint':'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions','prices':{'input_per_million':2,'output_per_million':8},'api_style':'bailian','configured':1}
        configure_stages(self.d,{'content':True,'layout':True,'instruction':True})
        self.l['words']=[{'text':'校准需要比较已知标准','start':1,'end':4},{'text':'测量需要记录实际结果','start':5,'end':8}]
        self.d=self.store.save(self.d,'fixture');self.l=self.d['lessons'][0];self.service=SimpleNamespace(store=self.store,jobdir=self.root/'jobs');self.service.jobdir.mkdir()
        self.job={'id':'1234567890abcdef','project_id':'abc','lesson_id':'lesson','kind':'ai_instruction','options':{'scene_id':'T01','instruction':'正文下移一点并增加字距'},'production_ai_signature':signature(self.d),'status':'running'}
        self.runtime=Runtime(self.service,self.job,self.root/'work',lambda *args:None)
    def tearDown(self):self.temp.cleanup()
    def complete(self):return self.runtime.complete('instruction','T01','system',{'text':'文字数据'},lambda raw:json.loads(raw))
    def test_text_request_is_json_bounded_nonthinking_and_checkpointed(self):
        with patch('production_ai.request_json',return_value=response({'ok':True})) as network:
            a=self.complete();b=self.complete()
        self.assertEqual(a,b);self.assertEqual(network.call_count,1);body=network.call_args.args[1]
        self.assertFalse(body['enable_thinking']);self.assertFalse(body['stream']);self.assertEqual(body['response_format'],{'type':'json_object'})
        self.assertEqual([m['role'] for m in body['messages']],['system','user']);self.assertNotIn('not-a-real-key',json.dumps(body))
        calls=self.store.load('abc')['calls'];self.assertEqual(len(calls),1);self.assertEqual(calls[0]['status'],'usage_recorded');self.assertAlmostEqual(calls[0]['actual'],0.0006)
    def test_timeout_unknown_and_restart_does_not_resend(self):
        with patch('production_ai.request_json',side_effect=TimeoutError) as network:
            with self.assertRaisesRegex(ValueError,'未自动重试'):self.complete()
            # Simulate a new Runtime after a restarted process.
            self.runtime=Runtime(self.service,self.job,self.root/'work',lambda *args:None)
            with self.assertRaisesRegex(ValueError,'没有自动重复'):self.complete()
        self.assertEqual(network.call_count,1);self.assertEqual(self.store.load('abc')['calls'][0]['status'],'unknown')
    def test_invalid_json_is_billed_but_not_retried(self):
        bad=response({});bad['choices'][0]['message']['content']='not json'
        with patch('production_ai.request_json',return_value=bad) as network:
            for _ in range(2):
                with self.assertRaisesRegex(ValueError,'未通过'):self.complete()
        self.assertEqual(network.call_count,1);self.assertEqual(self.store.load('abc')['calls'][0]['status'],'usage_recorded')
    def test_missing_usage_keeps_reservation_but_reuses_answer(self):
        answer=response({'ok':True});answer.pop('usage')
        with patch('production_ai.request_json',return_value=answer) as network:self.complete();self.complete()
        self.assertEqual(network.call_count,1);self.assertEqual(self.store.load('abc')['calls'][0]['status'],'unknown')
    def test_budget_pause_has_no_network_or_reserved_call(self):
        self.store.mutate('abc','budget',lambda d:d.update(budget=0))
        with patch('production_ai.request_json') as network,self.assertRaises(BudgetPause):self.complete()
        network.assert_not_called();self.assertFalse(self.store.load('abc')['calls'])
    def test_cancellation_after_reserve_releases_money_and_can_resume(self):
        def stopped(*args):
            if self.store.load('abc')['calls']:raise ValueError('任务暂停')
        self.runtime.progress=stopped
        with patch('production_ai.request_json') as network,self.assertRaisesRegex(ValueError,'暂停'):self.complete()
        network.assert_not_called();self.assertEqual(self.store.load('abc')['calls'][0]['status'],'cancelled_before_send')
        self.runtime.progress=lambda *args:None
        with patch('production_ai.request_json',return_value=response({'ok':True})) as network:self.complete()
        self.assertEqual(network.call_count,1)
    def test_changed_configuration_and_disabled_stage_never_send(self):
        self.store.mutate('abc','disable',lambda d:d['production_ai'].update(instruction=False))
        with patch('production_ai.request_json') as network,self.assertRaisesRegex(ValueError,'设置已改变'):self.complete()
        network.assert_not_called()
    def test_content_quote_must_exist_in_spoken_not_just_ppt(self):
        with patch('production_ai.request_json',return_value=response({'title':'校准','task':'general','points':[{'text':'检查标准','quote':'PPT特有结论'}]})):
            with self.assertRaisesRegex(ValueError,'未通过'):content_proposal(self.runtime,'T01',{'spoken':'实际口播只有校准','ppt':'PPT特有结论'})
    def test_selection_and_fonts_are_protected_in_complex_operations(self):
        s=self.l['scenes'][0];payload=payload_for_edit(self.d,s,'字距大一点并下移',[0])
        for op in ({'type':'style','ids':[1],'letter_spacing_delta':1},{'type':'node','id':0,'font_size':30},{'type':'layout','layout':'columns'},{'type':'breaks','id':0,'text':'新知识'}):
            with self.subTest(op=op),self.assertRaises(ValueError):checked_edit(json.dumps({'summary':'修改','operations':[op]}),payload)
        result=checked_edit(json.dumps({'summary':'第一段下移十像素并加字距一像素','operations':[{'type':'move','ids':[0],'dy':10},{'type':'style','ids':[0],'letter_spacing_delta':1}]}),payload)
        trial=edit_trial(self.d,self.l,s,result);self.assertEqual(trial['plan']['layout']['nodes'][0]['y'],s['plan']['layout']['nodes'][0]['y']+10)
        self.assertEqual(trial['plan']['layout']['nodes'][1],s['plan']['layout']['nodes'][1]);self.assertEqual(trial['plan']['scene'],s['plan']['scene'])
        self.assertEqual(trial['plan']['layout']['nodes'][0]['font_size'],40)
    def test_content_is_grounded_in_quote_time_and_fixed_title(self):
        s=self.l['scenes'][0];row={'result':{'title':'不采用的候选标题','task':'general','points':[{'text':'校准与标准比较','quote':'校准需要比较已知标准'}]},'source_model':'qwen3.7-plus','call_id':'test'}
        trial=content_trial(self.d,self.l,s,row);self.assertEqual(trial['plan']['scene']['title'],s['plan']['scene']['title']);self.assertEqual(trial['plan']['title_font_size'],42)
        self.assertEqual(trial['plan']['reveal_timing']['unmatched_count'],0);self.assertEqual(trial['plan']['reveal_timing']['items'][0]['reveal_at'],1)
        self.assertEqual(trial['plan']['layout']['nodes'][0]['font_size'],40)
    def test_preview_apply_selected_only_with_history_and_stale_guard(self):
        self.job['status']='done';write_json(self.service.jobdir/(self.job['id']+'.json'),self.job)
        answer={'summary':'第一段下移十像素','operations':[{'type':'move','ids':[0],'dy':10}]}
        runtime=SimpleNamespace(complete=lambda *args,**kwargs:{'result':answer,'source_model':'qwen3.7-plus','call_id':'test'})
        work=self.store.folder('abc')/'work'/self.job['id'];work.mkdir(parents=True)
        before=copy.deepcopy(self.l['scenes']);preview=generate(self.service,self.job,self.d,self.l,work,lambda *args:None,runtime)
        self.assertEqual(self.l['scenes'],before);self.assertEqual(preview['rows'][0]['status'],'ready')
        apply_preview(self.service,self.d,self.l,{'job_id':self.job['id'],'scene_ids':['T01']})
        self.assertEqual(self.l['scenes'][1:],before[1:]);self.assertIsNone(self.l['scenes'][0]['approval']);self.assertEqual(self.l['scenes'][0]['history'][-1]['plan'],before[0]['plan'])
        with self.assertRaisesRegex(ValueError,'已修改'):apply_preview(self.service,self.d,self.l,{'job_id':self.job['id'],'scene_ids':['T01']})
    def test_existing_geometry_errors_do_not_allow_an_unsafe_candidate(self):
        before=copy.deepcopy(self.l['scenes'][0]);trial=copy.deepcopy(before);trial['plan']['layout']['nodes'][0]['x']=-1000
        self.assertTrue(issues(self.d,before,trial)[1])
    def test_content_batch_skips_locked_and_manual_without_sending(self):
        self.l['scenes'][0]['locked']=True;self.l['scenes'][1]['manual_edits']={'layout':True};self.l['scenes'][2]['locked']=True
        j={**self.job,'kind':'ai_content','options':{}};runtime=SimpleNamespace(complete=lambda *a: self.fail('protected scenes must not be sent'))
        preview=generate(self.service,j,self.d,self.l,self.root,lambda *args:None,runtime)
        self.assertEqual([r['status'] for r in preview['rows']],['locked','manual','locked'])
    def test_design_planning_adapter_consumes_real_skill_contract(self):
        from design_skill_contract import policy
        cases=[{'scene_id':'T01','cache_key':'test','payload':{'allowed_layouts':['stack','columns']}}]
        with patch('production_ai.request_json',return_value=response({'candidates':[{'layout':'columns','reason':'两条内容均衡分组'}]})) as network:
            result=skill_planning(self.runtime,cases,self.root,lambda *a:None,policy())
        self.assertEqual(result['T01']['source_model'],'qwen3.7-plus');self.assertIn('Group by meaning',network.call_args.args[1]['messages'][0]['content'])
    def test_online_layout_reaches_editable_candidates_then_local_visual_review(self):
        from production_design_skills import enhance
        from decision_engine import FONT
        self.d['shared']['font']={'path':str(FONT)};s=self.l['scenes'][0];before=copy.deepcopy(s)
        def local_review(stage,cases,*args):
            self.assertEqual(stage,'review');self.assertTrue(cases[0]['images'])
            return {'T01':{'result':{'choice':'columns','acceptable':True,'reason':'两组并列内容清楚','issues':[]}}}
        with patch('production_ai.request_json',return_value=response({'candidates':[{'layout':'columns','reason':'并列要点分组'}]})) as network,patch('production_design_skills.inference',side_effect=local_review),patch('production_media.run') as capture:
            result=enhance(self.service,self.d,self.l,[s],self.root,lambda *a:None,ai_runtime=self.runtime)
        self.assertEqual(network.call_count,1);capture.assert_called_once();audit=result[0]['plan']['design_skills']
        self.assertEqual(audit['planning_model'],'qwen3.7-plus');self.assertEqual(audit['planning_source'],'online_text');self.assertEqual(audit['visual_model'],'Qwen3-VL-4B-Instruct')
        self.assertEqual(result[0]['plan']['scene'],before['plan']['scene']);self.assertEqual(audit['chosen_layout'],'columns');self.assertFalse(audit['human_approval'])
    def test_provider_key_can_be_retained_but_cannot_be_sent_to_a_changed_host(self):
        from production_online import configure
        d=copy.deepcopy(self.d);p={'kind':'text','model':'qwen3.7-plus','endpoint':d['providers']['text']['endpoint'],'input_per_million':2,'output_per_million':8}
        configure(d,p);self.assertEqual(d['providers']['text']['secret'],'not-a-real-key')
        with self.assertRaisesRegex(ValueError,'重新填写'):configure(d,{**p,'endpoint':'https://other.example/chat/completions'})
        with self.assertRaisesRegex(ValueError,'官方Chat'):configure(d,{**p,'endpoint':'https://other.example/chat/completions','api_style':'bailian','api_key':'fake'})
    def test_actual_queue_runs_both_preview_stages_without_changing_design(self):
        service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.root)
        before=copy.deepcopy(self.store.load('abc')['lessons'][0]['scenes'])
        replies=[response({'summary':'第一段下移十像素','operations':[{'type':'move','ids':[0],'dy':10}]}),response({'title':'校准','task':'general','points':[{'text':'校准与标准比较','quote':'校准需要比较已知标准'}]})]
        import time
        with patch('production_ai.request_json',side_effect=replies) as network:
            jobs=[]
            for kind,options in [('ai_instruction',{'scene_id':'T01','instruction':'第一段下移十像素'}),('ai_content',{'scene_ids':['T02']})]:
                job=service.queue('abc','lesson',kind,options)
                for _ in range(100):
                    live=next(j for j in service.jobs() if j['id']==job['id'])
                    if live['status'] not in {'queued','running'}:break
                    time.sleep(.02)
                self.assertEqual(live['status'],'done',live.get('error'));jobs.append(live)
        self.assertEqual(network.call_count,2);after=self.store.load('abc');self.assertEqual(after['lessons'][0]['scenes'],before)
        self.assertEqual(len(after['lessons'][0]['ai_previews']),2)
        for job in jobs:
            preview=service.action({'action':'ai_preview','project_id':'abc','lesson_id':'lesson','job_id':job['id']})
            self.assertTrue(preview['rows'][0]['after_svg']);self.assertNotIn('scene',preview['rows'][0])
        service.action({'action':'ai_apply_preview','project_id':'abc','lesson_id':'lesson','job_id':jobs[0]['id'],'scene_ids':['T01'],'expected_revision':after['revision']})
        changed=self.store.load('abc');self.assertEqual(changed['lessons'][0]['scenes'][1:],before[1:]);self.assertEqual(len(changed['calls']),2)
        service.action({'action':'undo','project_id':'abc','lesson_id':'lesson','scene_id':'T01','expected_revision':changed['revision']})
        restored=self.store.load('abc')['lessons'][0]['scenes'][0];self.assertEqual(restored['plan'],before[0]['plan'])
    def test_new_lesson_outline_uses_online_content_and_keeps_checkpoints(self):
        from production_content import outline
        output={'title':'校准','task':'general','points':[{'text':'校准与标准比较','quote':'校准需要比较已知标准'}]}
        with patch('production_ai.request_json',return_value=response(output)) as network,patch('production_content.run_worker') as local:
            rows=outline(self.l['words'],[],10,self.root,lambda *a:None,online=self.runtime)
            outline(self.l['words'],[],10,self.root,lambda *a:None,online=self.runtime)
        self.assertEqual(network.call_count,1);local.assert_not_called();self.assertEqual(rows[0]['scene']['points'],['校准与标准比较']);self.assertEqual(rows[0]['content_proposal']['source_model'],'qwen3.7-plus')

    def test_shared_connection_migrates_and_keeps_budget_with_new_project(self):
        service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.root)
        new=service.action({'action':'create','name':'第二个项目'})
        new=service.action({'action':'add_lesson','project_id':new['id'],'name':'第一课'})
        pid,lid=new['id'],new['lessons'][0]['id']
        current=service.state(pid)
        self.assertEqual(current['project']['providers']['text']['model'],'qwen3.7-plus')
        self.assertNotIn('secret',current['project']['providers']['text'])
        self.assertTrue(current['project']['production_ai']['content'])
        self.assertIsNone(current['project']['budget'])
        self.assertIsNone(current['project']['lessons'][0]['budget'])
        self.assertEqual(self.store.load(pid)['providers'],{})
        action={'project_id':pid,'lesson_id':lid}
        job={**self.job,**action,'production_ai_signature':current['production_ai_signature']}
        runtime=Runtime(service,job,self.root/'new-project-work',lambda *args:None)
        with patch('production_ai.request_json',return_value=response({'ready':True})) as network:
            with self.assertRaisesRegex(BudgetPause,'项目和课节额度'):runtime.complete('probe','test','system',{},json.loads)
            service.action({**action,'action':'settings','budget':3,'lesson_budget':1})
            runtime.complete('probe','test','system',{},json.loads)
        self.assertEqual(network.call_count,1)
        self.assertEqual(self.store.load(pid)['calls'][0]['lesson_id'],lid)
        self.assertEqual(self.store.load('abc')['calls'],[])
        self.assertEqual(self.store.load('abc')['budget'],5)

    def test_shared_settings_use_shared_revision_and_survive_restart(self):
        service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.root)
        revision=service.state('abc')['online_ai_revision']
        changed=service.action({'action':'production_ai_settings','content':False,'expected_online_ai_revision':revision})
        self.assertEqual(changed['online_ai_revision'],revision+1)
        with self.assertRaisesRegex(ValueError,'共用 AI 设置已更新'):
            service.action({'action':'production_ai_settings','content':True,'expected_online_ai_revision':revision})
        restarted=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.root)
        self.assertFalse(restarted.state('abc')['project']['production_ai']['content'])
        self.assertTrue(self.store.load('abc')['production_ai']['content'])

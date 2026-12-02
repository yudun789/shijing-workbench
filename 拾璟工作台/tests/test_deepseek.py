import copy,io,json,sys,tempfile,time,unittest,urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_project_layout_rules import fixture
from test_production_ai import response
from production_ai_providers import PRESETS,presets,validate,text_body,usage_cost
from production_online import configure
from production_ai import Runtime,configure_stages,signature,probe
from production_service import ProductionService
from production_store import ProjectStore,BudgetPause

class DeepSeekTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录',prefix='deepseek-test-');self.root=Path(self.temp.name)
        self.store=ProjectStore(self.root);self.d=fixture();self.d['budget']=5;self.d['lessons'][0]['budget']=5
        p=presets()['deepseek'];self.provider={'endpoint':p['endpoint'],'model':p['model'],'api_style':p['api_style'],'configured':1,'secret':'not-a-real-key','pricing_basis':p['pricing_basis'],'prices':{k:p[k] for k in ('input_per_million','cached_input_per_million','output_per_million')}}
        self.d['providers']['text']=self.provider;configure_stages(self.d,{'content':True,'layout':True,'instruction':True});self.d=self.store.save(self.d,'fixture')
        self.service=SimpleNamespace(store=self.store);self.job={'id':'1234567890abcdef','project_id':'abc','lesson_id':'lesson','production_ai_signature':signature(self.d)}
        self.runtime=Runtime(self.service,self.job,self.root/'work',lambda *a:None)
    def tearDown(self):self.temp.cleanup()
    def complete(self):return self.runtime.complete('instruction','T01','只返回JSON对象：{"ready":true}',{'instruction':'测试'},json.loads)
    def test_flash_contract_closes_thinking_and_enables_json_without_bailian_parameters(self):
        body=text_body(self.provider,[{'role':'system','content':'处理课程数据'}],structured=True)
        self.assertEqual(body['thinking'],{'type':'disabled'});self.assertEqual(body['response_format'],{'type':'json_object'});self.assertFalse(body['stream']);self.assertNotIn('enable_thinking',body)
        self.assertIn('json',body['messages'][0]['content'].lower());self.assertLessEqual(body['max_tokens'],2048)
    def test_preset_is_public_and_copies_are_independent(self):
        a=presets();a['deepseek']['model']='changed';self.assertEqual(presets()['deepseek']['model'],'deepseek-flash');self.assertNotIn('secret',json.dumps(presets()))
    def test_deepseek_endpoint_model_and_service_type_are_validated(self):
        for url in ('https://api.deepseek.com/chat/completions','https://api.deepseek.com/v1/chat/completions'):self.assertEqual(validate({**self.provider,'endpoint':url}),'deepseek')
        for change in ({'model':'deepseek-chat'},{'endpoint':'https://other.example/chat/completions'},{'endpoint':'https://api.deepseek.com/chat/completions?api_key=example'},{'endpoint':'https://api.deepseek.com:8443/chat/completions'}):
            with self.subTest(change=change),self.assertRaises(ValueError):validate({**self.provider,**change})
        with self.assertRaises(ValueError):validate(self.provider,'image')
    def test_generic_official_flash_configuration_is_upgraded_to_deepseek_contract(self):
        body=text_body({**self.provider,'api_style':'compatible'},[{'role':'user','content':'hello'}]);self.assertEqual(body['thinking'],{'type':'disabled'})
    def test_service_switch_requires_new_key_and_does_not_carry_other_vendor_parameters(self):
        d=copy.deepcopy(self.d);d['providers']['text']={**self.provider,'api_style':'bailian','model':'qwen3.7-plus','endpoint':presets()['bailian']['endpoint']}
        payload={**presets()['deepseek'],'kind':'text'}
        with self.assertRaisesRegex(ValueError,'重新填写'):configure(d,payload)
        with patch('production_online.protect',return_value='encrypted-deepseek-key'):configure(d,{**payload,'api_key':'fake-deepseek'})
        self.assertEqual(d['providers']['text']['secret'],'encrypted-deepseek-key');self.assertEqual(d['providers']['text']['api_style'],'deepseek');self.assertNotIn('enable_thinking',text_body(d['providers']['text'],[{'role':'user','content':'test'}]))
        with patch('production_online.protect',return_value='encrypted-bailian-key'):configure(d,{**presets()['bailian'],'kind':'text','api_key':'fake-bailian'})
        self.assertNotIn('cached_input_per_million',d['providers']['text']['prices']);self.assertNotIn('thinking',text_body(d['providers']['text'],[{'role':'user','content':'test'}]))
    def test_peak_cache_split_is_used_without_guessing_offpeak_or_holiday(self):
        amount,billing=usage_cost(self.provider,{'prompt_tokens':1000,'completion_tokens':100,'prompt_cache_hit_tokens':800,'prompt_cache_miss_tokens':200})
        self.assertAlmostEqual(amount,(800*.04+200*2+100*8)/1e6);self.assertEqual(billing['cached_tokens_used'],800);self.assertEqual(billing['basis'],'deepseek_peak_upper_bound')
    def test_cache_inconsistency_falls_back_to_conservative_full_input(self):
        for usage in ({'prompt_tokens':100,'completion_tokens':50,'prompt_cache_hit_tokens':999},{'prompt_tokens':100,'completion_tokens':50,'prompt_cache_hit_tokens':80,'prompt_cache_miss_tokens':80}):
            amount,billing=usage_cost(self.provider,usage);self.assertAlmostEqual(amount,.0006);self.assertFalse(billing['cache_discount_applied'])
        amount,_=usage_cost(self.provider,{'prompt_tokens':100,'completion_tokens':50,'prompt_tokens_details':{'cached_tokens':80}});self.assertLess(amount,.0006)
    def test_bad_usage_preserves_unknown_cost(self):
        for usage in (None,{}, {'prompt_tokens':-1,'completion_tokens':3},{'prompt_tokens':True,'completion_tokens':3}):self.assertIsNone(usage_cost(self.provider,usage)[0])
    def test_response_records_served_model_cache_cost_and_reuses_checkpoint(self):
        answer=response({'ready':True},model='DeepSeek-V4.1-Flash-1017');answer['usage'].update(prompt_cache_hit_tokens=80,prompt_cache_miss_tokens=20)
        with patch('production_ai.request_json',return_value=answer) as network:
            a=self.complete();b=self.complete()
        self.assertEqual(network.call_count,1);self.assertEqual(a,b);self.assertEqual(a['source_model'],'deepseek-flash');self.assertEqual(a['served_model'],'DeepSeek-V4.1-Flash-1017')
        call=self.store.load('abc')['calls'][0];self.assertAlmostEqual(call['actual'],(80*.04+20*2+50*8)/1e6);self.assertEqual(call['billing']['cached_tokens_used'],80)
    def test_whitespace_only_output_is_recorded_without_paid_retry(self):
        answer=response({});answer['choices'][0]['message']['content']=' \n\t '
        with patch('production_ai.request_json',return_value=answer) as network:
            for _ in range(2):
                with self.assertRaisesRegex(ValueError,'空白'):self.complete()
        self.assertEqual(network.call_count,1);self.assertEqual(self.store.load('abc')['calls'][0]['status'],'usage_recorded')
    def test_truncated_json_is_not_applied_or_retried(self):
        answer=response({'ready':True});answer['choices'][0]['finish_reason']='length'
        with patch('production_ai.request_json',return_value=answer) as network:
            for _ in range(2):
                with self.assertRaisesRegex(ValueError,'截断'):self.complete()
        self.assertEqual(network.call_count,1)
    def test_http_errors_are_actionable_and_never_echo_secret_or_error_body(self):
        for status,phrase in ((401,'密钥'),(402,'余额不足'),(429,'限流')):
            with self.subTest(status=status):
                j={**self.job,'id':format(status,'016x')};runtime=Runtime(self.service,j,self.root/str(status),lambda *a:None)
                error=urllib.error.HTTPError(self.provider['endpoint'],status,'sensitive fake key must not appear',{},io.BytesIO(b'private error body'))
                with patch('production_ai.request_json',side_effect=error) as network:
                    with self.assertRaisesRegex(ValueError,phrase) as caught:runtime.complete('instruction','T01','JSON',{},json.loads)
                    self.assertNotIn('sensitive',str(caught.exception));self.assertNotIn('private',str(caught.exception))
                    with self.assertRaisesRegex(ValueError,'没有自动重复'):runtime.complete('instruction','T01','JSON',{},json.loads)
                self.assertEqual(network.call_count,1)
    def test_connection_probe_needs_no_stage_enabled_and_sends_no_course(self):
        self.store.mutate('abc','disable',lambda d:d['production_ai'].update(content=False,layout=False,instruction=False));self.job['production_ai_signature']=signature(self.store.load('abc'));self.runtime=Runtime(self.service,self.job,self.root/'probe',lambda *a:None)
        with patch('production_ai.request_json',return_value=response({'ready':True})) as network:result=probe(self.runtime)
        body=network.call_args.args[1];self.assertEqual(body['max_tokens'],64);self.assertEqual(body['thinking']['type'],'disabled');self.assertNotIn('第一个说明要点',json.dumps(body,ensure_ascii=False));self.assertTrue(result['result']['ready'])
    def test_zero_budget_blocks_probe_before_network(self):
        self.store.mutate('abc','budget',lambda d:d.update(budget=0))
        with patch('production_ai.request_json') as network,self.assertRaises(BudgetPause):probe(self.runtime)
        network.assert_not_called()
    def test_probe_runs_in_actual_persistent_queue_and_reports_model(self):
        service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.root)
        before=copy.deepcopy(self.store.load('abc')['lessons'][0]['scenes'])
        with patch('production_ai.request_json',return_value=response({'ready':True},model='DeepSeek-V4.1-Flash-1017')):
            job=service.queue('abc','lesson','ai_probe')
            for _ in range(100):
                live=next(j for j in service.jobs() if j['id']==job['id'])
                if live['status'] not in ('queued','running'):break
                time.sleep(.02)
        self.assertEqual(live['status'],'done',live.get('error'));self.assertEqual(live['result']['source_model'],'deepseek-flash');self.assertEqual(self.store.load('abc')['lessons'][0]['scenes'],before)
    def test_transport_uses_official_endpoint_bearer_and_json_body(self):
        from production_ai import request_json
        from unittest.mock import MagicMock
        body=text_body(self.provider,[{'role':'system','content':'JSON'}],structured=True)
        stream=MagicMock();stream.__enter__.return_value.read.return_value=json.dumps(response({'ready':True})).encode();opener=MagicMock();opener.open.return_value=stream
        with patch('production_ai.urllib.request.build_opener',return_value=opener),patch('production_online.protect',return_value='test-only-key'):
            result=request_json(self.provider,body)
        req=opener.open.call_args.args[0];self.assertEqual(req.full_url,'https://api.deepseek.com/chat/completions');self.assertEqual(req.get_header('Authorization'),'Bearer test-only-key');self.assertEqual(json.loads(req.data)['thinking'],{'type':'disabled'});self.assertIn('choices',result)
    def test_flash_layout_planning_runs_with_local_review_and_fixed_fonts(self):
        from production_design_skills import enhance
        from decision_engine import FONT
        self.d['shared']['font']={'path':str(FONT)};l=self.d['lessons'][0];s=l['scenes'][0];before=copy.deepcopy(s)
        def review(stage,cases,*args):
            self.assertEqual(stage,'review');self.assertTrue(cases[0]['images'])
            return {'T01':{'result':{'choice':'columns','acceptable':True,'reason':'分组清楚','issues':[]}}}
        with patch('production_ai.request_json',return_value=response({'candidates':[{'layout':'columns','reason':'并列要点分组'}]})) as network,patch('production_design_skills.inference',side_effect=review),patch('production_media.run'):
            trial=enhance(self.service,self.d,l,[s],self.root,lambda *a:None,ai_runtime=self.runtime)[0]
        self.assertEqual(network.call_args.args[1]['thinking'],{'type':'disabled'});self.assertEqual(network.call_args.args[1]['max_tokens'],768)
        self.assertEqual(trial['plan']['design_skills']['planning_model'],'deepseek-flash');self.assertEqual(trial['plan']['design_skills']['visual_model'],'Qwen3-VL-4B-Instruct');self.assertEqual(trial['plan']['scene'],before['plan']['scene'])
        self.assertEqual([n['font_size'] for n in trial['plan']['layout']['nodes']],[40,40]);self.assertFalse(trial['plan']['design_skills']['human_approval'])

class DeepSeekVisionTests(DeepSeekTests):
    def setUp(self):
        super().setUp()
        configure_stages(self.d,{'sample':True})
        self.d=self.store.save(self.d,'enable-sample')
        self.job['production_ai_signature']=signature(self.d)
        self.runtime=Runtime(self.service,self.job,self.root/'work',lambda *a:None)
        self.frame=self.root/'work'/'sample-rule-00.png'
        self.frame.parent.mkdir(parents=True,exist_ok=True)
        self.frame.write_bytes(b'\x89PNG\r\n\x1a\n'+b'\x00'*16)
        # valid tiny 1x1 PNG
        import struct,zlib
        def chunk(tag,data):return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data)&0xffffffff)
        raw=b'\x00\x00\x00\x00\x00'
        self.frame.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',1,1,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b'\x00\x00\x00\x00'))+chunk(b'IEND',b''))
    def case(self):
        return {'scene_id':'\u6837\u7247-1','cache_key':'k1','payload':{'title':'\u6837\u7247\u7b2c 1 \u79d2','time':1},'images':[str(self.frame)]}
    def test_vision_body_uses_user_image_original_detail_without_paths_or_retry_estimate_blowup(self):
        from production_ai import sample_frames
        from production_ai_providers import vision_input_tokens
        answer=response({'mode':'full','align':'left','observation':'\u5168\u5c4f\u5de6\u5bf9\u9f50\u6b63\u6587'})
        with patch('production_ai.request_json',return_value=answer) as network:
            rows=sample_frames(self.runtime,[self.case()],lambda *a:None)
            rows2=sample_frames(self.runtime,[self.case()],lambda *a:None)
        self.assertEqual(network.call_count,1)
        body=network.call_args.args[1]
        self.assertEqual(body['thinking'],{'type':'disabled'})
        self.assertEqual(body['response_format'],{'type':'json_object'})
        self.assertEqual(body['max_tokens'],2048)
        user=body['messages'][1]
        self.assertEqual(user['role'],'user')
        self.assertIsInstance(user['content'],list)
        kinds=[p['type'] for p in user['content']]
        self.assertEqual(kinds,['text','image_url'])
        self.assertEqual(user['content'][1]['image_url']['detail'],'original')
        self.assertTrue(user['content'][1]['image_url']['url'].startswith('data:image/png;base64,'))
        packed=json.dumps(body,ensure_ascii=False)
        self.assertNotIn(str(self.frame),packed)
        self.assertNotIn('secret',packed.lower())
        self.assertLess(vision_input_tokens(body['messages'],1),5000)
        self.assertEqual(rows['\u6837\u7247-1']['result']['mode'],'full')
        self.assertEqual(rows['\u6837\u7247-1']['source_model'],'deepseek-flash')
        call=self.store.load('abc')['calls'][0]
        self.assertTrue(call.get('source_frames_uploaded'))
        self.assertFalse(call.get('source_raw_media_uploaded'))
        self.assertLess(call.get('actual') or call.get('reserved') or 0,0.05)
        self.assertEqual(rows,rows2)
    def test_auth_error_does_not_retry_and_leaves_frame_for_local_fallback(self):
        from production_ai import sample_frames
        error=urllib.error.HTTPError('https://api.deepseek.com/chat/completions',401,'nope',{},io.BytesIO(b'secret'))
        with patch('production_ai.request_json',side_effect=error) as network:
            rows=sample_frames(self.runtime,[self.case(),{**self.case(),'scene_id':'\u6837\u7247-2','cache_key':'k2'}],lambda *a:None)
        self.assertEqual(network.call_count,1)
        self.assertEqual(rows,{})
    def test_analyze_uses_deepseek_then_falls_back_only_for_missing_frames(self):
        from project_sample_rules import analyze
        answer=response({'mode':'side','align':'center','observation':'\u4fa7\u677f\u77ed\u53e5\u5c45\u4e2d'})
        local={'scene_id':'x','result':{'mode':'full','align':'left','observation':'\u672c\u673a\u56de\u9000\u5206\u7c7b'}}
        def fake_infer(stage,cases,work,progress,p):
            self.assertEqual(stage,'sample')
            return {c['scene_id']:{'result':{'mode':'full','align':'left','observation':'\u672c\u673a\u56de\u9000\u5206\u7c7b'},'cache_key':c['cache_key']} for c in cases}
        project=self.d
        project['shared']={'sample':{'path':str(self.root/'sample.mp4'),'fingerprint':'abc'}}
        def fake_frame(path,second,dest):
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(self.frame.read_bytes())
            return dest
        with patch('production_media.fingerprint',return_value='abc'),patch('production_media.probe',return_value={'duration':100}),patch('production_render._poster',side_effect=fake_frame),patch('project_sample_rules.scene_change_times',return_value=[]),patch('local_agent.invoke',side_effect=RuntimeError('Codex CLI unavailable')),patch('production_ai.request_json',side_effect=[answer,urllib.error.HTTPError('https://api.deepseek.com/chat/completions',401,'nope',{},io.BytesIO(b'x'))]),patch('production_design_skills.inference',side_effect=fake_infer):
            report=analyze(project,self.root/'work',lambda *a:None,self.runtime,allow_fallback=True)
        self.assertIn('DeepSeek Flash',report['method'])
        self.assertIn('\u56de\u9000',report['method'])
        self.assertGreaterEqual(len(report['frames']),7)
        self.assertEqual(report['frames'][0]['mode'],'side')
        self.assertEqual(report['frames'][1]['observation'],'\u672c\u673a\u56de\u9000\u5206\u7c7b')


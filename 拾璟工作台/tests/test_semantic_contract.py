import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from semantic_contract import model_input,parse_result,cache_key
from semantic_service import SemanticService,write
from planning_fixtures import planning_engine
from decision_engine import PROFILE


class SemanticContractTests(unittest.TestCase):
    def setUp(self):
        self.payload=model_input({'id':'X-S03','title':'比较两种方法','points':['比较精度']},'请同时比较两种方法的精度和适用条件。',None)
        self.value={'task_summary':'比较测量方法','teacher_led':True,'visual_role':'none','needs_comparison':True,'needs_relationship':False,'needs_process':False,'needs_detail':False,
                    'evidence':[{'condition':'needs_comparison','quote':'同时比较两种方法的精度','explanation':'需要共同观察差别'}],
                    'image_observation':'未提供','uncertainties':[],'confidence':'medium'}

    def test_historical_mode_and_layout_do_not_enter_model_input(self):
        a=model_input({'id':'X','title':'题目','points':['内容'],'mode':'full','layout_v2':{'answer':'full'}},'口播')
        self.assertNotIn('mode',a);self.assertNotIn('layout_v2',a)

    def test_valid_evidence_becomes_candidate_not_approval(self):
        result=parse_result(json.dumps(self.value,ensure_ascii=False),self.payload)
        self.assertTrue(result['facts']['needs_comparison']);self.assertEqual(result['knowledge_status'],'model_candidate_not_user_confirmed')

    def test_invented_quote_is_rejected(self):
        self.value['evidence'][0]['quote']='输入里没有这句话'
        with self.assertRaisesRegex(ValueError,'引用'):parse_result(json.dumps(self.value),self.payload)

    def test_context_quote_cannot_masquerade_as_current_speech(self):
        self.payload['transcript']='这一段只介绍方法名称';self.payload['previous_context']='同时比较两种方法的精度'
        with self.assertRaisesRegex(ValueError,'引用'):parse_result(json.dumps(self.value),self.payload)

    def test_true_condition_requires_evidence(self):
        self.value['evidence']=[]
        with self.assertRaisesRegex(ValueError,'缺少口播依据'):parse_result(json.dumps(self.value),self.payload)

    def test_summary_evidence_does_not_replace_positive_condition_evidence(self):
        self.value['evidence'][0]['condition']='task_summary'
        with self.assertRaisesRegex(ValueError,'缺少口播依据'):parse_result(json.dumps(self.value),self.payload)

    def test_no_image_cannot_be_visual_primary(self):
        self.value['visual_role']='primary';self.value['evidence'].append({'condition':'visual_primary','quote':'同时比较两种方法','explanation':'图本身是任务'})
        with self.assertRaisesRegex(ValueError,'未提供配图'):parse_result(json.dumps(self.value),self.payload)

    def test_low_confidence_stays_out_of_automatic_trial(self):
        self.value['confidence']='low';self.assertFalse(parse_result(json.dumps(self.value),self.payload)['ready_for_candidate_trial'])

    def test_string_boolean_and_invalid_json_are_rejected(self):
        self.value['needs_comparison']='true'
        with self.assertRaises(ValueError):parse_result(json.dumps(self.value),self.payload)
        with self.assertRaises(ValueError):parse_result('建议全屏',self.payload)

    def test_cache_changes_with_input_image_revision(self):
        a=cache_key(self.payload,'image-a','rev-a')
        self.assertNotEqual(a,cache_key(self.payload,'image-b','rev-a'))
        self.assertNotEqual(a,cache_key(self.payload,'image-a','rev-b'))


class SemanticServiceTests(unittest.TestCase):
    def setUp(self):
        base=Path(__file__).resolve().parents[1]/'核验记录';self.temp=tempfile.TemporaryDirectory(prefix='semantic-test-',dir=base)
        self.directory=Path(self.temp.name).resolve();self.assertTrue(self.directory.is_relative_to(base.resolve()))
        engine=planning_engine();self.calls=[]
        def run_one(payload,persist=True):
            self.calls.append(persist)
            return engine.evaluate({'id':'T-01','title':'两种方法','points':['比较精度'],'start':1,'end':10},PROFILE,payload.get('facts'),trial=True)
        self.service=SemanticService(SimpleNamespace(store=SimpleNamespace(data=self.directory),run_one=run_one),self.directory)

    def tearDown(self):self.temp.cleanup()

    def test_model_not_ready_does_not_launch_gpu(self):
        self.service.model_status=lambda:{'phase':'downloading'}
        with self.assertRaisesRegex(ValueError,'尚在准备'):self.service.start({})

    def test_invalid_result_is_shown_without_silent_fallback(self):
        self.service.latest=lambda:{'id':'job','status':'done','all_inputs':[{'scene_id':'T-01','payload':{'title':'题目'},'image':None}],
                                    'results':[{'scene_id':'T-01','result':None,'status':'invalid_output','raw_output':'无效'}]}
        result=self.service.results();self.assertIsNone(result['rows'][0]['proposal']);self.assertFalse(result['applied_to_project'])
        self.assertTrue(all(p is False for p in self.calls))

    def test_candidate_proposal_is_read_only_and_source_is_model(self):
        value={'task_summary':'同时比较精度','teacher_led':True,'visual_role':'none','needs_comparison':True,'needs_relationship':False,'needs_process':False,'needs_detail':False,
               'evidence':[{'condition':'needs_comparison','quote':'同时比较精度','explanation':'比较差别'}],'image_observation':'未提供','uncertainties':[],'confidence':'medium'}
        payload=model_input({'id':'T-01','title':'两种方法'},'同时比较精度')
        row={'scene_id':'T-01','cache_key':'key','result':parse_result(json.dumps(value),payload)}
        self.service.latest=lambda:{'id':'job','status':'done','revision':'rev','prompt_version':'test','all_inputs':[{'scene_id':'T-01','payload':payload,'image':None}],'results':[row]}
        result=self.service.results();plan=result['rows'][0]['proposal'];self.assertEqual(plan['mode'],'full')
        self.assertTrue(any(e['source']=='local_model_candidate' for e in plan['feature_evidence']))
        self.assertTrue(plan['autonomous_semantic_model_used']);self.assertFalse(plan['autonomous_defect_detection_used'])
        self.assertFalse(result['applied_to_project']);self.assertTrue(all(p is False for p in self.calls))

    def test_cache_reuse_does_not_start_worker(self):
        payload=model_input({'id':'X','points':[]},'讲师说明方法')
        value={'task_summary':'说明方法','teacher_led':True,'visual_role':'none','needs_comparison':False,'needs_relationship':False,'needs_process':False,'needs_detail':False,'evidence':[],'image_observation':'未提供','uncertainties':[],'confidence':'medium'}
        raw=json.dumps(value);case={'scene_id':'X','payload':payload,'image':None,'cache_key':'cache'}
        row={'scene_id':'X','cache_key':'cache','raw_output':raw,'result':parse_result(raw,payload)}
        write(self.directory/'cache/cache.json',row);self.service.model_status=lambda:{'phase':'ready'};self.service.prepare=lambda sid:case
        result=self.service.start({'scene_ids':['X']});self.assertEqual(result['job']['status'],'done');self.assertEqual(result['job']['completed'],1);self.assertIsNone(self.service.active)


if __name__=='__main__':unittest.main()

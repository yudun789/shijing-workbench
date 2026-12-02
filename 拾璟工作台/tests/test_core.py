import copy
import json
import sys
import tempfile
import unittest
import subprocess
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Workbench, now, within, MEDIA_BIN


class RuleWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.media=self.root/'reference.mp4';self.media.write_bytes(b'local reference fixture')
        self.w=Workbench(self.root/'data',self.root)
        with self.w.db() as db:
            db.execute('INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',('s',str(self.media),'reference',self.w.fingerprint(self.media),20,1920,1080,'sampled',1,None,None,now()))
            db.execute('INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?)',('e','s',2,10,4,'test.jpg',0,'{}'))
        self.rule={'title':'分类采用全屏','status':'confirmed','scope':'general','scope_key':'','content_type':'classification','condition':'分类内容需要展示层级时使用全屏','action':{'mode':'full','text_box':{'x':.1,'y':.3,'w':.76,'h':.52},'font_size':44,'max_chars':20},'evidence':['e']}
        self.input={'content_type':'classification','project':'汽车实验学','style':'课堂','title':'汽车试验的分类','points':['室内试验','室外试验']}

    def tearDown(self):
        self.temp.cleanup()

    def test_candidate_cannot_be_confirmed_without_classification(self):
        rule=copy.deepcopy(self.rule);rule['action']['mode']='unknown'
        with self.assertRaisesRegex(ValueError,'确认前'):self.w.save_rule(rule)

    def test_pending_and_disabled_do_not_apply(self):
        rule=copy.deepcopy(self.rule);rule['status']='pending';saved=self.w.save_rule(rule)
        with self.assertRaisesRegex(ValueError,'暂无可用'):self.w.apply(self.input)
        saved['status']='disabled';self.w.save_rule(saved,saved['id'])
        with self.assertRaisesRegex(ValueError,'暂无可用'):self.w.apply(self.input)

    def test_versions_preserve_applications_and_detect_stale_write(self):
        rule=self.w.save_rule(self.rule);first=self.w.apply(self.input)
        update=copy.deepcopy(rule);update['action']['font_size']=60
        changed=self.w.save_rule(update,rule['id']);second=self.w.apply(self.input)
        self.assertEqual((first['rule']['version'],second['rule']['version']),(1,2))
        self.assertNotEqual(first['svg'],second['svg'])
        with self.assertRaisesRegex(ValueError,'其他页面'):self.w.save_rule(update,rule['id'])
        self.assertEqual(len(self.w.history(rule['id'])),2)
        with self.w.db() as db:
            old=json.loads(db.execute('SELECT document FROM applications WHERE id=?',(first['id'],)).fetchone()[0])
        self.assertEqual(old['rule']['action']['font_size'],44)

    def test_priority_and_scope(self):
        self.w.save_rule(self.rule)
        style=copy.deepcopy(self.rule);style.update(title='风格',scope='style',scope_key='课堂');style['action']['font_size']=50;self.w.save_rule(style)
        project=copy.deepcopy(self.rule);project.update(title='项目',scope='project',scope_key='汽车实验学');project['action']['font_size']=54;self.w.save_rule(project)
        manual=copy.deepcopy(self.rule);manual.update(title='人工',scope='manual',scope_key='汽车实验学');manual['action']['font_size']=58;self.w.save_rule(manual)
        result=self.w.apply(self.input);self.assertEqual(result['rule']['scope'],'manual');self.assertEqual(len(result['overridden']),3)
        outside={**self.input,'project':'另一个项目','style':'另一个风格'}
        self.assertEqual(self.w.apply(outside)['rule']['scope'],'general')

    def test_same_priority_conflict(self):
        self.w.save_rule(self.rule)
        other=copy.deepcopy(self.rule);other['action']['font_size']=50;self.w.save_rule(other)
        with self.assertRaisesRegex(ValueError,'同优先级'):self.w.apply(self.input)

    def test_region_and_evidence_validation(self):
        rule=copy.deepcopy(self.rule);rule['action']['text_box']['w']=2
        with self.assertRaisesRegex(ValueError,'画面内'):self.w.save_rule(rule)
        rule=copy.deepcopy(self.rule);rule['action']['text_box']['x']=float('nan')
        with self.assertRaisesRegex(ValueError,'画面内'):self.w.save_rule(rule)
        rule=copy.deepcopy(self.rule);rule['evidence']=['missing']
        with self.assertRaisesRegex(ValueError,'证据不存在'):self.w.save_rule(rule)

    def test_overflow_and_locked_title_overlap(self):
        self.w.save_rule(self.rule)
        long={**self.input,'points':['长内容'*80]}
        result=self.w.apply(long);self.assertFalse(result['passed']);self.assertTrue(result['title_locked'])
        rule=self.w.rule_list()[0];rule['action']['text_box']['y']=.15;self.w.save_rule(rule,rule['id'])
        self.assertIn('正文区域与固定标题重叠，请调整正文区域',self.w.apply(self.input)['issues'])

    def test_source_mutation_blocks_application(self):
        self.w.save_rule(self.rule);self.media.write_bytes(b'changed reference')
        with self.assertRaisesRegex(ValueError,'暂无可用'):self.w.apply(self.input)

    def test_paths_cannot_escape_workspace(self):
        with self.assertRaises(ValueError):within(self.root/'../outside',self.root)

    def test_storage_survives_restart(self):
        rule=self.w.save_rule(self.rule)
        reopened=Workbench(self.root/'data',self.root)
        self.assertEqual(reopened.rule_list()[0]['id'],rule['id'])
        self.assertTrue(reopened.apply(self.input)['passed'])

    def test_fresh_media_analysis_and_decode_checkpoint(self):
        folder=self.root/'new-media';folder.mkdir();video=folder/'synthetic.mp4'
        subprocess.run([str(MEDIA_BIN/'ffmpeg.exe'),'-hide_banner','-loglevel','error','-f','lavfi','-i','testsrc2=size=320x180:rate=10','-t','6','-c:v','libx264','-pix_fmt','yuv420p',str(video)],check=True,capture_output=True)
        imported=self.w.import_folder(folder);self.assertEqual(len(imported['added']),1)
        source=next(s for s in self.w.sources() if s['id']==imported['added'][0])
        self.w.analyze(source,'first-analysis')
        done=next(s for s in self.w.sources() if s['id']==source['id'])
        self.assertEqual(done['status'],'sampled');self.assertGreater(done['analysis']['sample_count'],1)
        self.assertTrue(self.w.evidence(source['id']))
        with patch('core.subprocess.Popen',side_effect=AssertionError('completed decode must be reused')):
            self.w.analyze(source,'second-analysis')
        duplicate=self.w.import_folder(folder);self.assertEqual(duplicate['added'],[])

    def test_long_title_keeps_style_and_reports_issue(self):
        self.w.save_rule(self.rule)
        result=self.w.apply({**self.input,'title':'标题'*20})
        self.assertFalse(result['passed']);self.assertTrue(any('标题超出' in i for i in result['issues']))

    def test_semantic_policy_is_not_reduced_to_a_fixed_content_type(self):
        candidate=copy.deepcopy(self.rule);candidate.update(status='pending',origin='semantic-review:v1:G01')
        saved=self.w.save_rule(candidate);saved['status']='confirmed'
        with self.assertRaisesRegex(ValueError,'固定版式'):self.w.save_rule(saved,saved['id'])
        self.assertEqual(self.w.rule_list()[0]['status'],'pending')

    def test_user_confirmed_policy_is_separate_from_runtime_activation(self):
        folder=self.w.data/'semantic';folder.mkdir()
        origin='semantic-review:v1:G10'
        (folder/'policy_annotations.json').write_text(json.dumps({origin:{'knowledge_status':'user_confirmed','execution_status':'not_implemented','rule_origin':'user_explicit'}}),encoding='utf-8')
        candidate=copy.deepcopy(self.rule);candidate.update(status='pending',origin=origin)
        saved=self.w.save_rule(candidate)
        self.assertEqual(saved['knowledge_status'],'user_confirmed')
        listed=self.w.rule_list()[0]
        self.assertEqual(listed['execution_status'],'not_implemented')
        self.assertEqual(listed['status'],'pending')
        with self.assertRaisesRegex(ValueError,'暂无可用'):self.w.apply(self.input)

    def test_article_provenance_does_not_require_fabricated_video_evidence(self):
        folder=self.w.data/'semantic';folder.mkdir()
        origin='layout-review:v1:P01'
        (folder/'policy_annotations.json').write_text(json.dumps({origin:{'document_sources':[{'title':'参考文章','url':'https://example.org/article','section':'对齐'}],'execution_status':'not_implemented'}}),encoding='utf-8')
        candidate=copy.deepcopy(self.rule);candidate.update(status='pending',origin=origin,evidence=[])
        saved=self.w.save_rule(candidate)
        self.assertEqual(saved['evidence'],[])
        self.assertEqual(self.w.rule_list()[0]['document_sources'][0]['section'],'对齐')
        saved['status']='confirmed'
        with self.assertRaisesRegex(ValueError,'固定版式'):self.w.save_rule(saved,saved['id'])

    def test_unregistered_or_unsafe_document_source_cannot_replace_evidence(self):
        candidate=copy.deepcopy(self.rule);candidate.update(status='pending',origin='layout-review:unregistered',evidence=[])
        with self.assertRaisesRegex(ValueError,'文章来源'):self.w.save_rule(candidate)
        folder=self.w.data/'semantic';folder.mkdir()
        (folder/'policy_annotations.json').write_text(json.dumps({candidate['origin']:{'document_sources':[{'title':'invalid','url':'javascript:alert(1)'}]}}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'文章来源'):self.w.save_rule(candidate)


if __name__=='__main__':unittest.main(verbosity=2)

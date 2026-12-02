import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import ROOT,Workbench,now
from decision_service import DecisionService
from planning_fixtures import planning_engine, write_approved_fixture


class DecisionServiceTests(unittest.TestCase):
    def setUp(self):
        folder=ROOT/'拾璟工作台/核验记录';folder.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(prefix='decision-test-',dir=folder)
        self.root=Path(self.temp.name);self.store=Workbench(self.root/'data',ROOT)
        engine=planning_engine()
        write_approved_fixture(self.store.data/'制作项目_v1', {'active_rules':list(engine.catalog.values()),
            'catalogs':{'semantic':engine.semantic,'layout':engine.layout}})
        media=self.root/'source.mp4';media.write_bytes(b'fixture')
        with self.store.db() as db:
            db.execute('INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',('s',str(media),'fixture',self.store.fingerprint(media),30,1920,1080,'sampled',1,None,None,now()))
            db.execute('INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?)',('e','s',1,10,4,'fixture.jpg',0,'{}'))
        self.rule=self.store.save_rule({'title':'G01 fixture','status':'pending','scope':'general','scope_key':'','content_type':'definition','condition':'已编译测试条件','action':{'mode':'side','text_box':None,'font_size':44,'max_chars':20},'evidence':['e'],'origin':'semantic-review:v1:G01'})
        self.manifest=self.root/'scenes.json'
        self.manifest.write_text(json.dumps({'scenes':[
            {'id':'X-S01','course':'X','start':0,'end':8,'title':'课程导入','points':['教学目标'],'mode':'full'},
            {'id':'X-S04','course':'X','start':8,'end':16,'title':'方法说明','points':['先观察再记录'],'layout_v2':{}},
        ]},ensure_ascii=False),encoding='utf-8')
        with patch('decision_service.MANIFEST',self.manifest),patch('decision_service.ASSETS',self.root/'absent-assets.json'):
            self.service=DecisionService(self.store)

    def tearDown(self):self.temp.cleanup()

    def test_current_content_not_historical_layout_is_loaded(self):
        data=self.service.public_scenes()
        self.assertEqual(data['count'],2)
        self.assertTrue(all('mode' not in s and 'layout_v2' not in s for s in data['scenes']))
        self.assertTrue(all(c['verified'] is False for c in data['cut_boundary_candidates']))

    def test_service_can_start_after_historical_courses_are_removed(self):
        with patch('decision_service.MANIFEST',self.root/'absent-scenes.json'),patch('decision_service.ASSETS',self.root/'absent-assets.json'):
            service=DecisionService(self.store)
        self.assertEqual(service.public_scenes()['count'],0)
        result=service.run_one({'scene':{'title':'测试','points':['使用自定义片段'],'start':0}},persist=False)
        self.assertEqual(result['input_provenance'],'自定义试验输入')

    def test_namebar_with_name_reuses_asset_and_detects_mutation(self):
        bar=self.root/'namebar.png';Image.new('RGBA',(800,160),(0,90,140,180)).save(bar)
        settings=self.service.save_settings({'namebar':{'role':'project_namebar','path':str(bar),'contains_name_verified':True}})
        self.assertEqual(settings['identity_check']['status'],'ready')
        result=self.service.run_one({'scene_id':'X-S01'})
        self.assertEqual(result['namebar']['action'],'reuse_provided_asset')
        self.assertIn('/api/decision-assets/namebar/current',result['svg'])
        self.assertEqual(self.service.asset('namebar','current'),bar)
        stat=bar.stat();os.utime(bar,ns=(stat.st_atime_ns,stat.st_mtime_ns+1000000))
        changed=self.service.run_one({'scene_id':'X-S01'})
        self.assertEqual(changed['namebar']['status'],'needs_information')

    def test_rule_text_changes_are_not_silently_interpreted(self):
        original=self.service.rule_states()['G01'];self.assertFalse(original['binding_changed'])
        changed={**self.rule,'condition':'用户修改后的另一种条件'}
        self.store.save_rule(changed,self.rule['id'])
        self.assertTrue(self.service.rule_states()['G01']['binding_changed'])

    def test_input_change_is_blocked_and_trial_snapshots_survive(self):
        result=self.service.run_one({'scene_id':'X-S04'})
        self.assertTrue((self.service.directory/'runs'/f'{result["id"]}.json').exists())
        with self.store.db() as db:
            saved=json.loads(db.execute('SELECT document FROM decision_runs WHERE id=?',(result['id'],)).fetchone()[0])
        self.assertEqual(saved['policy_hash'],result['policy_hash'])
        self.assertFalse(saved['formal_design_approved'])
        key=next(iter(self.service.input_signatures));self.service.input_signatures[key]['bytes']+=1
        with self.assertRaisesRegex(ValueError,'输入已变化'):self.service.run_one({'scene_id':'X-S04'})


if __name__=='__main__':unittest.main(verbosity=2)

import copy,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from planning_fixtures import planning_engine, rule_bundle
from production_pipeline import typography_plan
from production_render import build_design
from rule_execution import safe_layout
from semantic_layout_feedback import validate_layout
from body_markup import node_html,node_svg

class ParagraphRuleTests(unittest.TestCase):
    def setUp(self):
        self.engine=planning_engine()
        self.scene={'id':'T01','title':'测试内容','points':['第一个完整要点说明','第二个完整要点说明'],'start':1,'end':10}
        self.fonts={'confirmed':True,'roles':{m+'.'+r:v for m in ('side','full') for r,v in [('title',42),('body',40),('label',44),('caption',40)]}}
    def plan(self,scene=None,states=None):
        return self.engine.evaluate(scene or self.scene,{'body_font_size':40},facts={'side_legible':True,'visual_supporting':True,'first_presenter_appearance':False},rule_states=states)
    def test_multi_paragraphs_get_one_glyph_each_and_continuations_do_not(self):
        scene={**self.scene,'points':['一个足够长的完整说明要点'*8,'第二个要点']}
        p=self.plan(scene)
        for n in p['layout']['nodes']:
            self.assertEqual(node_html(n,p['layout']).count('data-marker='),1)
            self.assertEqual(node_svg(n,p['layout']).count('data-marker='),1)
        self.assertGreater(len(p['layout']['nodes'][0]['lines']),1)
    def test_single_paragraph_and_disabled_policy_get_no_new_glyph(self):
        p=self.plan({**self.scene,'points':['一个完整段落']})
        self.assertFalse(any(n.get('marker') for n in p['layout']['nodes']))
        p=self.plan(states={'P12':{'status':'disabled'}})
        self.assertFalse(any(n.get('marker') for n in p['layout']['nodes']))
    def test_safe_side_layout_reserves_gutter_and_typography_is_idempotent(self):
        p=self.plan();p['layout']=safe_layout(p);p=typography_plan(p,self.fonts)
        self.assertEqual(validate_layout(p['layout']),[])
        before=copy.deepcopy(p['layout']['nodes'])
        p=typography_plan(p,self.fonts)
        self.assertEqual(before,p['layout']['nodes'])
        self.assertTrue(all(n['font_size']==40 for n in before))
    def test_supplied_bullets_and_ordinals_are_not_duplicated(self):
        p=self.plan({**self.scene,'points':['● 已有角标','1、已有编号']})
        self.assertFalse(any(n.get('marker') for n in p['layout']['nodes']))
    def test_all_shapes_share_html_svg_marker_and_safety_detection(self):
        p=self.plan();n=p['layout']['nodes'][0]
        for shape in ('dot','square','diamond','dash','number'):
            node={**n,'marker':shape}
            self.assertIn('data-marker="'+shape+'"',node_html(node,p['layout']))
            self.assertIn('data-marker="'+shape+'"',node_svg(node,p['layout']))
        n['x']=p['layout']['box']['x'];n['marker']='diamond'
        self.assertIn('分点标识超出安全框',validate_layout(p['layout']))
    def fixture(self):
        p=self.plan();p.pop('paragraph_markers_enabled',None)
        for n in p['layout']['nodes']:n.pop('marker',None)
        p['policy_hash']='old-catalog'
        scenes=[{'id':'T01','plan':p,'history':[],'approval':'old','locked':False}]
        d={'id':'fixture','name':'测试项目','rule_bundle':rule_bundle(self.engine),'typography':self.fonts,'regions':{},'shared':{},'lessons':[]}
        l={'id':'lesson','scenes':scenes,'composition':{'path':'fixture.mp4'},'duration':10,'words':[]}
        store=SimpleNamespace(mutate=lambda *args:None)
        service=SimpleNamespace(store=store,decisions=SimpleNamespace(rule_states=lambda:{},scenes=[]),semantics=SimpleNamespace(results=lambda:{'rows':[]}))
        return service,d,l
    def run_build(self,service,d,l,options=None):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录',prefix='paragraph-test-') as folder,patch('production_render._assets'),patch('production_defects.for_scene',return_value=[]),patch('production_render.anchor_points',return_value={'items':[],'unmatched_count':0,'matched_count':0}):
            return build_design(service,d,l,Path(folder),lambda *args:None,options)
    def test_whole_lesson_generation_recalculates_existing_plans(self):
        service,d,l=self.fixture();result=self.run_build(service,d,l)
        self.assertNotEqual(result[0]['plan']['policy_hash'],'old-catalog')
        self.assertIn('P12',result[0]['plan']['rule_application']['rule_ids'])
        self.assertTrue(all(n.get('marker') for n in result[0]['plan']['layout']['nodes']))
        self.assertIsNone(result[0]['approval']);self.assertEqual(len(result[0]['history']),1)
    def test_scoped_generation_and_locked_scenes_do_not_change_other_scenes(self):
        service,d,l=self.fixture();other=copy.deepcopy(l['scenes'][0]);other['id']='T02';other['plan']['scene']['id']='T02';l['scenes'].append(other)
        result=self.run_build(service,d,l,{'scene_ids':['T02']})
        self.assertEqual(result[0],l['scenes'][0]);self.assertTrue(result[1]['plan']['rule_application']['refreshed'])
        l['scenes'][0]['locked']=True;result=self.run_build(service,d,l)
        self.assertEqual(result[0],l['scenes'][0])
        with self.assertRaisesRegex(ValueError,'锁定'):self.run_build(service,d,l,{'scene_ids':['T01']})
    def test_explicit_mode_and_manual_geometry_survive_general_rule_refresh(self):
        service,d,l=self.fixture();old=l['scenes'][0]
        old['plan']['override']={'scope':'manual','scope_key':d['name'],'mode':'side'}
        old['history']=[{'plan':copy.deepcopy(old['plan'])}]
        old['plan']['layout']['nodes'][0]['x']+=30
        x=old['plan']['layout']['nodes'][0]['x'];text=old['plan']['scene']['points'][:]
        result=self.run_build(service,d,l)[0]
        self.assertEqual(result['plan']['mode'],'side')
        self.assertEqual(result['plan']['scene']['points'],text)
        self.assertEqual(result['plan']['layout']['nodes'][0]['x'],x+32)
        self.assertTrue(result['plan']['rule_application']['manual_layout_preserved'])
    def test_mode_only_change_does_not_freeze_generated_geometry(self):
        from production_render import has_manual_geometry
        service,d,l=self.fixture();old=l['scenes'][0]
        previous=copy.deepcopy(old);previous['plan']['mode']='full';old['history']=[previous]
        self.assertFalse(has_manual_geometry(old))
        old['manual_edits']={'layout':True};self.assertTrue(has_manual_geometry(old))
    def test_different_pages_do_not_create_false_overlap(self):
        p=self.plan();layout=p['layout'];n=layout['nodes'][0]
        layout['nodes']=[n,{**copy.deepcopy(n),'id':1,'page':1}]
        self.assertNotIn('分点文字相互重叠',validate_layout(layout))
    def test_legacy_sequence_gutter_is_not_added_twice(self):
        from paragraph_markers import ensure
        p=self.plan();p['layout']['kind']='sequence';n=p['layout']['nodes'][0]
        n.pop('marker',None);n['x']=p['layout']['box']['x']+46
        x=n['x'];ensure(p)
        self.assertEqual(n['x'],x);self.assertEqual(n['marker'],'number')

if __name__=='__main__':unittest.main()

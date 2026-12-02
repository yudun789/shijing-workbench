import copy,json,sys,tempfile,unittest,shutil
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_project_layout_rules import fixture
import design_skill_contract as contract
from design_skill_layout import allowed,candidate,hard_issues
from production_design_skills import enhance
from production_store import scene_signature
from decision_engine import FONT
from semantic_layout_feedback import font_at

class DesignSkillsTests(unittest.TestCase):
    def setUp(self):self.d=fixture();self.l=self.d['lessons'][0];self.s=self.l['scenes'][0];self.d['shared']['font']={'path':str(FONT)}
    def test_sources_are_verified_and_real_guidance_is_read(self):
        p=contract.policy();self.assertEqual({s['name'] for s in p['skills']},{'frontend-slides','impeccable'});self.assertIn('Group by meaning',p['planning_guidance']);self.assertIn('Fixed 16:9',p['planning_guidance']);self.assertIn('Grouping',p['review_guidance'])
    def test_source_tampering_fails_closed(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as temp:
            dest=Path(temp)/'skills';shutil.copytree(contract.SOURCE,dest);(dest/'impeccable/reference/layout.md').write_text('changed',encoding='utf-8')
            with patch.object(contract,'SOURCE',dest),self.assertRaises(ValueError):contract.policy()
    def test_planning_rejects_code_unknown_layouts_and_invalid_shapes(self):
        case={'payload':{'allowed_layouts':['stack','columns']}}
        result=contract.check_planning('{"candidates":[{"layout":"columns","reason":"按要点分组"}]}',case);self.assertEqual(result['candidates'][0]['layout'],'columns')
        for raw in ('print(1)','{"candidates":[]}','{"candidates":[{"layout":"image_left","reason":"有图"}]}'):
            with self.subTest(raw=raw),self.assertRaises((ValueError,KeyError,TypeError)):contract.check_planning(raw,case)
    def test_review_selects_only_a_real_candidate_and_boolean(self):
        case={'payload':{'candidates':[{'id':'base'},{'id':'columns'}]}}
        self.assertEqual(contract.check_review('{"choice":"columns","acceptable":true,"reason":"层次清楚","issues":[]}',case)['choice'],'columns')
        for raw in ('{"choice":"invented","acceptable":true,"reason":"好","issues":[]}','{"choice":"base","acceptable":"true","reason":"好","issues":[]}'):
            with self.assertRaises(ValueError):contract.check_review(raw,case)
    def test_layouts_keep_source_fonts_title_mode_order_and_breaks(self):
        self.s['plan']['layout']['nodes'][0]['text']='第一行\n第二行';self.s['plan']['scene']['points'][0]='第一行\n第二行'
        before=copy.deepcopy(self.s)
        for kind in allowed(self.s['plan']):
            trial=candidate(self.d,self.l,self.s,kind);self.assertEqual(trial['plan']['scene'],before['plan']['scene']);self.assertEqual(trial['plan']['mode'],before['plan']['mode']);self.assertEqual([n['font_size'] for n in trial['plan']['layout']['nodes']],[40,40]);self.assertEqual(trial['plan']['layout']['nodes'][0]['text'],'第一行\n第二行')
        self.assertEqual(self.s,before)
    def test_part_hierarchy_keeps_font_roles_and_all_text(self):
        n=self.s['plan']['layout']['nodes'][0];n['parts']=[{'x':0,'y':0,'w':200,'h':57.2,'font_size':44,'weight':750,'lines':['校准']},{'x':0,'y':60,'w':600,'h':52,'font_size':40,'weight':550,'lines':['与标准比较']}]
        trial=candidate(self.d,self.l,self.s,'columns');self.assertFalse(any('层级' in e for e in hard_issues(self.d,self.s,trial)));parts=trial['plan']['layout']['nodes'][0]['parts'];self.assertEqual([p['font_size'] for p in parts],[44,40]);self.assertEqual([p['text'] for p in parts],['校准','与标准比较'])
    def test_comparison_and_steps_need_supported_content_relationships(self):
        self.assertNotIn('comparison',allowed(self.s['plan']));self.assertNotIn('steps',allowed(self.s['plan']));self.s['plan']['features']['needs_comparison']=True;self.assertIn('comparison',allowed(self.s['plan']));self.s['plan']['features']['needs_process']=True;self.assertIn('steps',allowed(self.s['plan']))
    def test_image_candidates_keep_image_and_source_aspect(self):
        p=self.s['plan'];p['layout']['image']={'x':1000,'y':300,'w':500,'h':300};self.assertEqual(allowed(p),['image_left','image_right','image_top'])
        for kind in allowed(p):
            trial=candidate(self.d,self.l,self.s,kind);im=trial['plan']['layout']['image'];self.assertAlmostEqual(im['w']/im['h'],5/3);self.assertTrue(im['w']>0 and im['h']>0)
    def test_fixed_font_charts_are_preserved(self):
        self.s['plan']['figure_typography']={'width':1400,'height':500};self.assertEqual(allowed(self.s['plan']),[])
    def test_chinese_single_tail_is_balanced_without_changing_hard_breaks(self):
        from text_editing import pretty_wrap
        font=font_at(40)
        text='确定输出与输入的关系';width=font.getlength(text[:-1])+.1
        lines=pretty_wrap(text,width,font);self.assertEqual(''.join(lines),text);self.assertGreater(len(lines[-1]),1)
        manual=pretty_wrap(text[:-1]+'\n'+text[-1],width,font);self.assertEqual(manual[-1],text[-1])
    def test_overflow_and_content_changes_are_rejected(self):
        t=candidate(self.d,self.l,self.s,'stack');t['plan']['layout']['nodes'][0]['y']=2000;self.assertIn('正文超出安全框',hard_issues(self.d,self.s,t));t['plan']['scene']['title']='替换了标题';self.assertIn('标题、内容或模式发生变化',hard_issues(self.d,self.s,t))
    def test_active_project_rules_run_after_skill_geometry(self):
        self.d['project_layout_rules']=[{'id':'rule','enabled':True,'activated':1,'spec':{'kind':'letter_spacing','scope':'project','modes':['full'],'values':{'full':2},'description':'字距','lesson_id':None,'scene_id':None}}]
        t=candidate(self.d,self.l,self.s,'columns');self.assertTrue(all(n['letter_spacing']==2 for n in t['plan']['layout']['nodes']))
    def test_manual_locked_and_out_of_scope_never_invoke_model(self):
        self.s['manual_edits']={'layout':True};locked=self.l['scenes'][1];locked['locked']=True;other=self.l['scenes'][2];other['plan']['mode']='presenter';before=copy.deepcopy(locked)
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as temp,patch('production_design_skills.inference') as model:
            result=enhance(None,self.d,self.l,self.l['scenes'],Path(temp),lambda *a:None);model.assert_not_called()
        self.assertEqual(result[1],before);self.assertEqual(result[0]['plan']['design_skills']['status'],'preserved_manual')
    def test_scope_does_not_touch_other_scenes(self):
        before=copy.deepcopy(self.l['scenes']);self.s['locked']=True
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as temp,patch('production_design_skills.inference') as model:
            enhance(None,self.d,self.l,self.l['scenes'],Path(temp),lambda *a:None,{'scene_ids':[self.s['id']]});model.assert_not_called()
        self.assertEqual(self.l['scenes'][1:],before[1:])
    def test_regeneration_cannot_drop_fixed_chart_protection(self):
        self.s['plan']['figure_typography']={'width':1400,'height':500};trial=copy.deepcopy(self.s);trial['plan'].pop('figure_typography');trial['plan']['layout']['nodes'][0]['x']+=50
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as temp,patch('production_design_skills.inference') as model:
            result=enhance(None,self.d,self.l,[trial],Path(temp),lambda *a:None,{'scene_ids':[trial['id']]});model.assert_not_called()
        self.assertEqual(result[0]['plan']['layout'],self.s['plan']['layout']);self.assertEqual(result[0]['plan']['design_skills']['status'],'preserved_fixed_chart')
    def test_pipeline_uses_planning_and_screenshots_before_visual_choice(self):
        def infer(stage,cases,*args):
            if stage=='plan':return {c['scene_id']:{'result':{'candidates':[{'layout':'columns','reason':'并列要点分组'}]}} for c in cases}
            self.assertTrue(all(c['images'] for c in cases));return {c['scene_id']:{'result':{'choice':'columns','acceptable':True,'reason':'并列清楚','issues':[]}} for c in cases}
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as temp,patch('production_design_skills.inference',side_effect=infer),patch('production_media.run') as capture:
            result=enhance(None,self.d,self.l,[self.s],Path(temp),lambda *a:None);capture.assert_called_once();self.assertEqual(result[0]['plan']['design_skills']['chosen_layout'],'columns');self.assertEqual(result[0]['plan']['design_skills']['status'],'reviewed');self.assertFalse(result[0]['plan']['design_skills']['human_approval'])
    def test_failed_planning_is_visible_and_keeps_original(self):
        before=copy.deepcopy(self.s['plan']['layout'])
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as temp,patch('production_design_skills.inference',return_value={self.s['id']:{'result':None,'error':'invalid'}}):
            result=enhance(None,self.d,self.l,[self.s],Path(temp),lambda *a:None)
        self.assertEqual(result[0]['plan']['layout'],before);self.assertEqual(result[0]['plan']['design_skills']['status'],'planning_failed');self.assertTrue(any('技能' in s for s in result[0]['plan']['blockers']))
    def test_human_layout_confirmation_never_clears_other_review_problems(self):
        from production_service import ProductionService
        from production_store import ProjectStore
        self.s['plan']['design_skills']={'status':'needs_visual_review','human_approval':False};self.s['plan']['blockers']=['技能视觉检查仍需人工核对本段排版并确认','语义判断待核','正文超出安全框']
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as temp:
            service=object.__new__(ProductionService);service.store=ProjectStore(temp);d=service.store.save(self.d,'fixture');s=d['lessons'][0]['scenes'][0]
            after=service.action({'action':'confirm_skill_layout','project_id':d['id'],'lesson_id':self.l['id'],'scene_id':s['id'],'expected_signature':scene_signature(s),'expected_revision':d['revision']});s=after['lessons'][0]['scenes'][0]
            self.assertEqual(s['plan']['blockers'],['语义判断待核','正文超出安全框']);self.assertIsNone(s['approval']);self.assertFalse(s['plan']['design_skills']['human_approval']);self.assertEqual(len(s['history']),1)

    def test_force_skill_layout_rebuilds_ppt_and_stack(self):
        ppt=copy.deepcopy(self.s);ppt['plan']['ppt_layout']={'page':3,'source':'provided_ppt'};ppt['plan']['layout']['kind']='native_ppt_layout'
        stack=copy.deepcopy(self.l['scenes'][1]);stack['plan']['layout']['kind']='sample_text_stack';stack['plan'].pop('ppt_layout',None)
        def infer(stage,cases,*args):
            if stage=='plan':return {c['scene_id']:{'result':{'candidates':[{'layout':'stack','reason':'强制重排'}]}} for c in cases}
            return {c['scene_id']:{'result':{'choice':'stack','acceptable':True,'reason':'可读','issues':[]}} for c in cases}
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as temp,patch('production_design_skills.inference',side_effect=infer),patch('production_media.run'):
            result=enhance(None,self.d,self.l,[ppt,stack],Path(temp),lambda *a:None,{'rebuild_layout':True,'force_skill_layout':True,'rebuild_mode':'skill','scene_ids':[ppt['id'],stack['id']]})
        self.assertNotIn('ppt_layout',result[0]['plan'])
        self.assertEqual(result[0]['plan']['design_skills']['status'],'reviewed')
        self.assertEqual(result[1]['plan']['design_skills']['status'],'reviewed')
    def test_sample_rebuild_skips_skill_on_ppt_and_stack(self):
        ppt=copy.deepcopy(self.s);ppt['plan']['ppt_layout']={'page':3,'source':'provided_ppt','object_split':True};ppt['plan']['layout']['kind']='ppt_editable_objects'
        stack=copy.deepcopy(self.l['scenes'][1]);stack['plan']['layout']['kind']='sample_text_stack';stack['plan'].pop('ppt_layout',None)
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as temp,patch('production_design_skills.inference') as model:
            result=enhance(None,self.d,self.l,[ppt,stack],Path(temp),lambda *a:None,{'rebuild_layout':True,'rebuild_mode':'sample','scene_ids':[ppt['id'],stack['id']]})
            model.assert_not_called()
        self.assertEqual(result[0]['plan']['design_skills']['status'],'not_applicable')
        self.assertEqual(result[1]['plan']['design_skills']['status'],'not_applicable')
        self.assertIn('ppt_layout',result[0]['plan'])
    def test_failed_visual_review_keeps_original_not_geometry_winner(self):
        before=copy.deepcopy(self.s['plan']['layout'])
        def infer(stage,cases,*args):
            if stage=='plan':return {c['scene_id']:{'result':{'candidates':[{'layout':'columns','reason':'并列'}]}} for c in cases}
            return {c['scene_id']:{'result':{'choice':'columns','acceptable':False,'reason':'观感差','issues':['疏密不均']}} for c in cases}
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as temp,patch('production_design_skills.inference',side_effect=infer),patch('production_media.run'):
            result=enhance(None,self.d,self.l,[self.s],Path(temp),lambda *a:None)
        self.assertEqual(result[0]['plan']['layout'],before)
        self.assertEqual(result[0]['plan']['design_skills']['status'],'needs_visual_review')
        self.assertTrue(result[0]['plan']['design_skills'].get('human_selection_required'))
        self.assertTrue(any('技能视觉检查' in b for b in result[0]['plan']['blockers']))

    def test_stale_human_layout_confirmation_cannot_write(self):
        from production_service import ProductionService
        from production_store import ProjectStore
        self.s['plan']['design_skills']={'status':'needs_visual_review','human_approval':False}
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as temp:
            service=object.__new__(ProductionService);service.store=ProjectStore(temp);d=service.store.save(self.d,'fixture')
            with self.assertRaises(ValueError):service.action({'action':'confirm_skill_layout','project_id':d['id'],'lesson_id':self.l['id'],'scene_id':self.s['id'],'expected_signature':'stale','expected_revision':d['revision']})
            self.assertEqual(service.store.load(d['id']),d)


    def test_sample_rebuild_skips_even_engine_kind(self):
        """rebuild_mode=sample must not call skills even if kind is a generic engine stack."""
        import copy, tempfile
        from pathlib import Path
        from production_design_skills import enhance
        scene=copy.deepcopy(self.s)
        scene["plan"]["layout"]["kind"]="stack"
        scene["plan"].pop("ppt_layout", None)
        with tempfile.TemporaryDirectory() as temp:
            result=enhance(None,self.d,self.l,[scene],Path(temp),lambda *a:None,
                           {"rebuild_layout":True,"rebuild_mode":"sample","scene_ids":[scene["id"]]})
        self.assertEqual(result[0]["plan"]["design_skills"]["status"],"not_applicable")

if __name__=='__main__':unittest.main()

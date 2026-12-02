import copy,json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from project_layout_rules import normalize,interpret,save,preview,apply_preview,active,apply_to_plan,generation_rules,generation_signature,portable_rules,import_portable,title_bottom
from decision_engine import PlanningEngine
from production_pipeline import typography_plan
from production_render import build_design
from production_service import ProductionService
from production_store import ProjectStore,scene_signature
from rule_execution import safe_layout

def fixture():
    fonts={'confirmed':True,'roles':{m+'.'+r:v for m in ('side','full') for r,v in [('title',42),('body',40),('label',44),('caption',40)]}}
    p=PlanningEngine().evaluate({'id':'T01','title':'测试标题','points':['第一个说明要点','第二个说明要点'],'start':0,'end':10},{'body_font_size':40},facts={'first_presenter_appearance':False,'side_legible':False,'visual_primary':True},overrides=[{'scope':'manual','mode':'full'}])
    p['layout']=safe_layout(p);p=typography_plan(p,fonts)
    p['layout'].update(box={'x':223,'y':300,'w':1400,'h':700},image=None,reserved_regions=[],decorations=[],issues=[])
    for i,n in enumerate(p['layout']['nodes']):n.update(x=300,y=380+i*110,w=600,page=0)
    p['blockers']=[];p['rule_application']={'refreshed':True}
    scenes=[]
    for i in range(3):
        plan=copy.deepcopy(p);plan['scene']['id']='T0'+str(i+1)
        s={'id':plan['scene']['id'],'plan':plan,'history':[],'locked':False,'approval':None};s['approval']=scene_signature(s);scenes.append(s)
    l={'id':'lesson','name':'测试课','scenes':scenes,'design_approval':{'old':True},'sample_approval':{'old':True},'composition':{'path':'fixture.mp4'},'duration':10,'words':[],'artifacts':[],'input_version':1}
    return {'id':'abc','name':'测试项目','revision':1,'typography':fonts,'lessons':[l],'shared':{},'regions':{},'events':[],'providers':{},'calls':[],'artifacts':[],'budget':None,'style_version':1,'output':{}}

class ProjectLayoutRuleTests(unittest.TestCase):
    def setUp(self):self.d=fixture()
    def test_project_title_and_native_ppt_render_once_without_title_overlap(self):
        from decision_engine import render_plan_svg
        from openfilm_adapter import page_document
        from production_visual_profile import geometry_issues,use_project_layout

        self.d['shared']['sample']={'fingerprint':{'bytes':1}}
        self.d['visual_profile'] = {
            'sample_source': {'bytes': 1},
            'title_theme': 'project_sample',
            'titles': {'full': {'x': 150, 'y': 120, 'w': 900, 'h': 100, 'color': '#284637',
                                'align': 'left', 'weight': 720,
                                'marker': {'x': 125, 'y': 125, 'w': 12, 'h': 45, 'color': '#B75437'}}},
        }
        lesson=self.d['lessons'][0]
        lesson['documents']={'ppt':{'pages':[{'page':3,'text':'课件原题\n课件正文'}]}}
        plan=lesson['scenes'][0]['plan']
        plan['scene']['ppt_pages']=[3]
        plan['reveal_timing']={'items':[],'unmatched_count':0}
        use_project_layout(self.d,lesson,plan,{3:Path('slide-3.png')})
        self.assertEqual(plan['scene']['title'],'课件原题')
        self.assertEqual(plan['layout']['nodes'],[])
        self.assertEqual(geometry_issues(plan),[])
        for markup in (render_plan_svg(plan),page_document(plan)):
            self.assertIn('#B75437', markup)
            self.assertNotIn('#62a6de', markup)
            self.assertNotIn('第一个说明要点', markup)
            self.assertEqual(markup.count('课件原题'), 1)
        plan['layout']['image']['y']=145
        self.assertTrue(any('与标题区域重叠' in issue for issue in geometry_issues(plan)))
    def test_native_ppt_safety_uses_visible_pixels_and_keeps_actual_overflow(self):
        from PIL import Image
        from production_pipeline import validate_scene
        from production_visual_profile import IMAGE_OUTSIDE,geometry_issues

        scene=self.d['lessons'][0]['scenes'][0];plan=scene['plan'];layout=plan['layout']
        layout.update(kind='native_ppt_layout',box={'x':160,'y':222,'w':1600,'h':764},
                      image={'x':160.3,'y':219.6,'w':1600,'h':764},nodes=[],pages=[[]])
        plan.update(ppt_layout={'page':8,'source':'provided_ppt'},blockers=[IMAGE_OUTSIDE,'待核对术语'])
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as folder:
            file=Path(folder)/'native.png';plan['figure_path']=str(file)
            image=Image.new('RGBA',(200,90));image.paste((20,50,30,255),(5,5,194,85));image.save(file)
            self.assertEqual(geometry_issues(plan),[])
            self.assertEqual(validate_scene(self.d,scene),['待核对术语'])
            ppt=plan.pop('ppt_layout')
            self.assertEqual(geometry_issues(plan),[])
            layout['image']['x']=117.9
            self.assertIn('配图内容超出安全框（左侧 2.1 像素）',geometry_issues(plan,explain_image=True))
            plan['ppt_layout']=ppt
            self.assertIn('PPT 正文内容超出安全框（左侧 2.1 像素）',geometry_issues(plan,explain_image=True))
            self.assertIn(IMAGE_OUTSIDE,validate_scene(self.d,scene))
        self.assertIn(IMAGE_OUTSIDE,geometry_issues(plan))
    def spec(self,kind='title_gap',value=200,**kw):return {'kind':kind,'scope':'project','modes':['full'],'values':{'full':value},'description':'测试规则',**kw}
    def draft(self,**kw):return save(self.d,{'spec':self.spec(**kw)})
    def trial(self,r=None,**kw):return preview(self.d,{'rule_id':(r or self.d['project_layout_rules'][-1])['id'],**kw},False)
    def apply(self,t,keys=None):return apply_preview(self.d,{'rule_id':t['rule_id'],'token':t['token'],'override_manual':t['override_manual'],'selected_keys':keys if keys is not None else [r['key'] for r in t['rows'] if r['status']=='ready']})
    def test_save_and_preview_are_non_mutating_to_design_and_review(self):
        before=copy.deepcopy(self.d['lessons']);r=self.draft();snapshot=copy.deepcopy(self.d);t=self.trial(r)
        self.assertEqual(self.d,snapshot);self.assertEqual(self.d['lessons'],before);self.assertEqual(t['counts']['ready'],3)
    def test_only_selected_scene_changes_review_history_and_fonts_stay(self):
        r=self.draft();before=copy.deepcopy(self.d['lessons'][0]);t=self.trial(r);self.apply(t,[t['rows'][0]['key']]);l=self.d['lessons'][0]
        self.assertEqual(l['scenes'][1:],before['scenes'][1:]);self.assertIsNone(l['scenes'][0]['approval']);self.assertEqual(len(l['scenes'][0]['history']),1)
        self.assertIsNone(l['design_approval']);self.assertEqual(l['sample_approval'],before['sample_approval'])
        for old,new in zip(before['scenes'][0]['plan']['layout']['nodes'],l['scenes'][0]['plan']['layout']['nodes']):self.assertEqual(old['text'],new['text']);self.assertEqual(old['font_size'],new['font_size'])
        self.assertEqual(before['scenes'][0]['plan']['title_font_size'],l['scenes'][0]['plan']['title_font_size']);self.assertTrue(r['enabled'])
    def test_repeated_rules_are_idempotent(self):
        r=self.draft();self.apply(self.trial(r));s=self.d['lessons'][0]['scenes'][0];before=copy.deepcopy(s['plan']['layout']);generation_rules(self.d,self.d['lessons'][0],s);self.assertEqual(before,s['plan']['layout'])
        self.assertEqual(self.trial(r)['counts']['unchanged'],3)
    def test_locked_manual_and_explicit_override(self):
        self.d['lessons'][0]['scenes'][0]['locked']=True;self.d['lessons'][0]['scenes'][1]['manual_edits']={'layout':True};r=self.draft();t=self.trial(r)
        self.assertEqual([x['status'] for x in t['rows']],['locked','manual','ready']);t=self.trial(r,override_manual=True);self.assertEqual([x['status'] for x in t['rows']],['locked','ready','ready'])
        with self.assertRaises(ValueError):self.apply(t,[t['rows'][0]['key']])
    def test_earlier_user_layout_feedback_is_also_preserved(self):
        self.d['lessons'][0]['scenes'][0]['manual_feedback']={'applied':True};self.draft();t=self.trial()
        self.assertEqual(t['rows'][0]['status'],'manual');self.assertEqual(self.trial(override_manual=True)['rows'][0]['status'],'ready')
    def test_stale_revision_and_rule_draft_cannot_apply(self):
        r=self.draft();t=self.trial(r);self.d['revision']+=1
        with self.assertRaises(ValueError):self.apply(t)
        self.d['revision']-=1;r['draft']['values']['full']=210
        with self.assertRaises(ValueError):self.apply(t)
    def test_overflow_preview_is_blocked_and_apply_rejects(self):
        r=self.draft(value=400);s=self.d['lessons'][0]['scenes'][0];s['plan']['layout']['nodes'][-1]['y']=900;t=self.trial(r)
        self.assertEqual(t['rows'][0]['status'],'blocked')
        with self.assertRaises(ValueError):self.apply(t,[t['rows'][0]['key']])
    def test_manual_and_locked_are_unchanged_after_apply(self):
        l=self.d['lessons'][0];l['scenes'][0]['locked']=True;l['scenes'][1]['manual_edits']={'layout':True};old=copy.deepcopy(l['scenes'][:2]);self.draft();self.apply(self.trial());self.assertEqual(l['scenes'][:2],old)
    def test_current_scope_and_higher_specificity(self):
        r=self.draft(kind='letter_spacing',value=1);self.apply(self.trial(r),[])
        r2=save(self.d,{'spec':self.spec(kind='letter_spacing',value=2,scope='scene',lesson_id='lesson',scene_id='T01')});self.apply(self.trial(r2),[])
        l=self.d['lessons'][0]
        for s in l['scenes']:generation_rules(self.d,l,s)
        self.assertEqual(l['scenes'][0]['plan']['layout']['nodes'][0]['letter_spacing'],2)
        self.assertEqual(l['scenes'][1]['plan']['layout']['nodes'][0]['letter_spacing'],1)
    def test_active_edit_saves_draft_until_preview_applied(self):
        r=self.draft(kind='letter_spacing',value=1);self.apply(self.trial(r));before=generation_signature(self.d)
        save(self.d,{'rule_id':r['id'],'spec':self.spec(kind='letter_spacing',value=2)})
        self.assertEqual(r['spec']['values']['full'],1);self.assertEqual(generation_signature(self.d),before)
        self.apply(self.trial(r));self.assertEqual(r['spec']['values']['full'],2);self.assertNotIn('draft',r)
    def test_pause_affects_future_only(self):
        r=self.draft();self.apply(self.trial(r));old=copy.deepcopy(self.d['lessons']);r['enabled']=False;self.assertEqual(active(self.d),[]);self.assertEqual(old,self.d['lessons'])
    def test_description_converts_relative_to_fixed_values(self):
        t=interpret(self.d,{**self.spec(),'description':'标题与正文的间距需要增大一点'})
        baseline=380-title_bottom(self.d['lessons'][0]['scenes'][0]['plan']);self.assertAlmostEqual(t['spec']['values']['full'],round(baseline+20,2))
        t=interpret(self.d,{**self.spec(),'description':'正文行距设置为1.5倍'});self.assertEqual(t['spec']['values']['full'],1.5)
    def test_unsupported_or_ambiguous_description_is_not_guessed(self):
        for text in ('字号变大','不要改标题与正文间距','排版好看一点','标题与正文间距'):
            with self.subTest(text=text),self.assertRaises(ValueError):interpret(self.d,{**self.spec(),'description':text})
    def test_invalid_values_and_scope_rejected(self):
        for value in (float('nan'),True,401,-1):
            with self.subTest(value=value),self.assertRaises(ValueError):normalize(self.d,self.spec(value=value))
        with self.assertRaises(ValueError):normalize(self.d,self.spec(scope='scene',lesson_id='missing',scene_id='T01'))
    def test_other_rule_types_and_svg_use_shared_rendering(self):
        for kind,val in [('letter_spacing',1),('line_height',1.4),('paragraph_gap',30),('text_align','center')]:
            self.d=fixture();r=self.draft(kind=kind,value=val);t=self.trial(r);self.assertEqual(t['counts']['ready'],3);self.apply(t)
            t=preview(self.d,{'rule_id':r['id']});self.assertIn('after_svg',t['rows'][0]);self.assertEqual(t['counts']['unchanged'],3)
    def test_portable_rules_copy_only_project_scope_with_fresh_ids(self):
        r=self.draft();self.apply(self.trial(r),[])
        scoped=save(self.d,{'spec':self.spec(scope='lesson',lesson_id='lesson')});self.apply(self.trial(scoped),[])
        portable=portable_rules(self.d);self.assertEqual(len(portable),1);a=import_portable(portable);b=import_portable(portable);self.assertNotEqual(a[0]['id'],b[0]['id']);self.assertEqual(a[0]['spec'],r['spec'])
    def test_generation_hook_applies_saved_rule_and_respects_manual(self):
        r=self.draft(kind='letter_spacing',value=1,modes=['side','full'],values={'side':1,'full':1});self.apply(self.trial(r),[]);d=self.d;l=d['lessons'][0]
        service=SimpleNamespace(store=SimpleNamespace(mutate=lambda *a:None),decisions=SimpleNamespace(rule_states=lambda:{},scenes=[]),semantics=SimpleNamespace(results=lambda:{'rows':[]}))
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as folder,patch('production_render._assets'),patch('production_defects.for_scene',return_value=[]),patch('production_render.anchor_points',return_value={'items':[],'unmatched_count':0,'matched_count':0}):
            result=build_design(service,d,l,Path(folder),lambda *a:None)
        self.assertTrue(all(n.get('letter_spacing')==1 for s in result for n in s['plan']['layout']['nodes']))
        l['scenes'][0]['manual_edits']={'layout':True};old=copy.deepcopy(l['scenes'][0]['plan']['layout']);generation_rules(d,l,l['scenes'][0],manual=True);self.assertEqual(l['scenes'][0]['plan']['layout'],old)
        l['scenes'][0]['plan']['layout']['nodes'][0]['x']=777
        l['scenes'][1]['locked']=True
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as folder,patch('production_render._assets'),patch('production_defects.for_scene',return_value=[]),patch('production_render.anchor_points',return_value={'items':[],'unmatched_count':0,'matched_count':0}):
            rebuilt=build_design(service,d,l,Path(folder),lambda *a:None,{'rebuild_layout':True})
        self.assertNotEqual(rebuilt[0]['plan']['layout']['nodes'][0]['x'],777)
        self.assertEqual(rebuilt[0]['plan']['layout']['nodes'][0]['letter_spacing'],1)
        self.assertEqual(rebuilt[0]['history'][-1]['plan']['layout']['nodes'][0]['x'],777)
        self.assertEqual(rebuilt[1],l['scenes'][1])
    def test_service_revision_guard_and_durable_reload(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as folder:
            service=object.__new__(ProductionService);service.store=ProjectStore(folder);d=service.store.save(self.d,'fixture');pid=d['id']
            payload={'action':'project_rule_save','project_id':pid,'spec':self.spec(),'expected_revision':d['revision']};d=service.action(payload)
            self.assertEqual(service.store.load(pid)['project_layout_rules'],d['project_layout_rules'])
            with self.assertRaises(ValueError):service.action(payload)
            t=service.action({'action':'project_rule_preview','project_id':pid,'rule_id':d['project_layout_rules'][0]['id']})
            self.assertEqual(t['counts']['ready'],3);self.assertEqual(service.store.load(pid)['revision'],d['revision'])

if __name__=='__main__':unittest.main()

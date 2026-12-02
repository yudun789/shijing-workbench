import copy,json,sys,tempfile,unittest,zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_project_layout_rules import fixture
from production_background_variants import options,add,choose,asset,manually_choose,person_clip,registered
from production_asset_imports import AssetImports
from production_media import fingerprint
from production_service import ProductionService
from production_store import scene_signature

class BackgroundVariantTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录',prefix='plate-variants-');self.root=Path(self.temp.name)
        self.service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.root);d=fixture();d['lessons'][0]['assets']={};d['lessons'][0]['composition']=None
        for role in ('side','full','person_background'):
            p=self.root/('默认'+role+'.png');Image.new('RGB',(1920,1080),'white').save(p);d['shared'][role]={'path':str(p),'fingerprint':fingerprint(p)}
        self.other=self.root/'流程全屏.png';Image.new('RGB',(1920,1080),'lightblue').save(self.other)
        self.d=self.service.store.save(d,'fixture');self.l=self.d['lessons'][0]
    def tearDown(self):
        if self.service.worker:self.service.worker.join(3)
        self.temp.cleanup()
    def action(self,action,**kw):
        d=self.service.store.load('abc');return self.service.action({'action':action,'project_id':'abc','lesson_id':'lesson','expected_revision':d['revision'],**kw})
    def test_candidates_append_and_keep_original_defaults_and_all_reviews(self):
        before=copy.deepcopy(self.d['lessons']);d=self.action('asset_variants',role='full',paths=[str(self.other)],import_id='token')
        self.assertEqual(d['shared'],self.d['shared']);self.assertEqual(d['lessons'],before);self.assertEqual(len(options(d,'full')),2)
        again=self.action('asset_variants',role='full',paths=[str(self.other)],import_id='token');self.assertEqual(len(options(again,'full')),2)
    def test_multi_file_upload_becomes_candidates_and_cancel_cannot_delete_them(self):
        m=AssetImports(self.service);files=[{'name':'款一.png','size':3},{'name':'款二.png','size':3}];t=m.start({'project_id':'abc','lesson_id':'lesson','role':'full','files':files})['upload_id']
        for i in range(2):m.chunk(t,i,0,b'png')
        m.finish(t);d=self.service.store.load('abc');self.assertEqual(len(options(d,'full')),3);self.assertTrue(registered(d,'full',t));self.assertFalse(m.cancel(t)['cancelled']);self.assertTrue(m.finish(t)['associated'])
    def test_automatic_matching_is_content_related_and_manual_selection_wins(self):
        add(self.d,'full',[str(self.other)],'token');plan=copy.deepcopy(self.l['scenes'][0]['plan']);plan['features']['needs_process']=True;choose(self.d,plan)
        self.assertEqual(asset(self.d,plan,'full')['path'],str(self.other));default=options(self.d,'full')[0];manually_choose(self.d,plan,'full',default['id']);choose(self.d,plan,plan);self.assertEqual(asset(self.d,plan,'full')['id'],default['id']);self.assertEqual(plan['background_choices']['full']['source'],'manual')
    def test_preview_refresh_does_not_reselect_other_automatic_choices(self):
        from production_render import _assets
        plan=copy.deepcopy(self.l['scenes'][0]['plan']);choose(self.d,plan);before=copy.deepcopy(plan['background_choices']);add(self.d,'full',[str(self.other)],'token');plan['features']['needs_process']=True
        _assets(self.service,self.d,self.l,plan,self.root)
        self.assertEqual(plan['background_choices'],before)
    def test_manual_switch_updates_preview_only_target_review_and_undo_restores(self):
        d=self.action('asset_variants',role='full',paths=[str(self.other)],import_id='token');before=copy.deepcopy(d['lessons'][0]['scenes']);candidate=options(d,'full')[1]
        d=self.action('background_choice',scene_id='T01',role='full',asset_id=candidate['id'],expected_signature=scene_signature(before[0]));scenes=d['lessons'][0]['scenes']
        self.assertEqual(scenes[1:],before[1:]);self.assertIsNone(scenes[0]['approval']);self.assertEqual(asset(d,scenes[0]['plan'],'full')['path'],str(self.other));self.assertEqual(scenes[0]['plan']['layout'],before[0]['plan']['layout']);self.assertEqual(scenes[0]['plan']['title_font_size'],before[0]['plan']['title_font_size'])
        restored=self.action('undo',scene_id='T01');self.assertEqual(restored['lessons'][0]['scenes'][0]['plan'],before[0]['plan'])
    def test_locked_scenes_allow_adding_candidates_but_not_switching(self):
        self.service.store.mutate('abc','lock',lambda d:d['lessons'][0]['scenes'][0].update(locked=True));d=self.action('asset_variants',role='full',paths=[str(self.other)],import_id='token');candidate=options(d,'full')[1]
        with self.assertRaisesRegex(ValueError,'锁定'):self.action('background_choice',scene_id='T01',role='full',asset_id=candidate['id'],expected_signature=scene_signature(d['lessons'][0]['scenes'][0]))
    def test_stale_selection_and_changed_file_are_rejected(self):
        d=self.action('asset_variants',role='full',paths=[str(self.other)],import_id='token')
        with self.assertRaisesRegex(ValueError,'画面已变化'):self.action('background_choice',scene_id='T01',role='full',asset_id=options(d,'full')[1]['id'],expected_signature='old')
        p=self.l['scenes'][0]['plan'];manually_choose(d,p,'full',options(d,'full')[1]['id']);self.other.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'变化或缺失'):asset(d,p,'full')
    def test_new_design_keeps_manual_plate_choice(self):
        from production_render import build_design
        d=self.action('asset_variants',role='full',paths=[str(self.other)],import_id='token');l=d['lessons'][0];manually_choose(d,l['scenes'][0]['plan'],'full',options(d,'full')[1]['id']);l['composition']={'path':'placeholder'};l['words']=[]
        self.service.design_skill_runtime=False;self.service.decisions=SimpleNamespace(scenes=[],rule_states=lambda:{});self.service.semantics=SimpleNamespace(results=lambda:{'rows':[]})
        with patch('production_render._assets'):result=build_design(self.service,d,l,self.root,lambda *a:None,{'scene_ids':['T01']})
        self.assertEqual(result[0]['plan']['background_choices']['full']['source'],'manual');self.assertEqual(asset(d,result[0]['plan'],'full')['path'],str(self.other))
    def test_person_recomposition_uses_exact_kept_source_intervals(self):
        add(self.d,'person_background',[str(self.other)],'token');l=self.l;s=l['scenes'][0];s['plan']['scene'].update(start=.25,end=.75);manually_choose(self.d,s['plan'],'person_background',options(self.d,'person_background')[1]['id']);l.update(duration=1,assets={'main_video':{'path':'raw.mp4'}},composition={'path':'old.mp4'},kept_spans=[{'source_start':1,'source_end':1.5,'output_start':0,'output_end':.5},{'source_start':3,'source_end':3.5,'output_start':.5,'output_end':1}])
        with patch('production_background_variants.probe',return_value={'duration':4}),patch('production_render.compose',return_value={'composition':{'path':'new.mp4'}}) as compose:
            path,start=person_clip(self.service,self.d,l,s,self.root/'clip',lambda *a:None)
        self.assertEqual((path,start),('new.mp4',0));cuts=compose.call_args.args[2]['cuts'];self.assertEqual([(v['start'],v['end']) for v in cuts],[(0,1.25),(1.5,3.0),(3.25,4)])
    def test_export_keeps_person_selection_even_without_a_namebar(self):
        from production_render import prepare_pages
        from decision_engine import FONT
        d=self.d;l=self.l;l['scenes']=l['scenes'][:1];s=l['scenes'][0];s['plan']['mode']='presenter';s['plan']['namebar']={'status':'missing'}
        d['shared']['font']={'path':str(FONT)};l['composition']={'path':'old.mp4'};clip=self.root/'selected-person.mp4';clip.write_bytes(b'video')
        work=self.root/'export';work.mkdir()
        with patch('production_background_variants.person_clip',return_value=(str(clip),0)),patch('production_render.run'):
            result=prepare_pages(self.service,d,l,work,motion_asset=True)
        self.assertEqual(result,[]);self.assertEqual(s['plan']['background_media']['person'],{'video':'T01-person.mp4','start':0});self.assertEqual((work/'assets/T01-person.mp4').read_bytes(),b'video')
    def test_export_assigns_different_full_plate_to_each_scene(self):
        from production_render import prepare_pages
        from decision_engine import FONT
        add(self.d,'full',[str(self.other)],'token');d=self.d;l=self.l;d['shared']['font']={'path':str(FONT)};l['scenes']=l['scenes'][:2]
        manually_choose(d,l['scenes'][1]['plan'],'full',options(d,'full')[1]['id']);work=self.root/'two-plates';work.mkdir()
        with patch('production_render.run'):prepare_pages(self.service,d,l,work)
        with Image.open(work/'assets/T01-full.png') as first,Image.open(work/'assets/T02-full.png') as second:
            self.assertEqual(first.getpixel((100,100)),(255,255,255));self.assertEqual(second.getpixel((100,100)),(173,216,230))
    def test_rule_import_retains_candidate_ids_without_duplicating_default(self):
        from decision_engine import PlanningEngine
        from production_media import sha
        from production_packages import import_bundle
        add(self.d,'full',[str(self.other)],'token');rows=options(self.d,'full');engine=PlanningEngine()
        manifest={'format':'shijing-style-bundle-v1','regions':{},'typography':self.d['typography'],'assets':{'full':{'file':'default.png','sha256':sha(rows[0]['path'])}},'catalogs':{'semantic':engine.semantic,'layout':engine.layout},'background_variants':{'full':[{'id':a['id'],'display_name':a['display_name'],'file':str(i)+'.png','sha256':sha(a['path'])} for i,a in enumerate(rows)]}}
        archive=self.root/'style.zip'
        def write():
            with zipfile.ZipFile(archive,'w') as z:
                z.writestr('manifest.json',json.dumps(manifest));z.write(rows[0]['path'],'default.png')
                for i,a in enumerate(rows):z.write(a['path'],str(i)+'.png')
        write();d=self.action('import_bundle',path=str(archive));self.assertEqual([a['id'] for a in options(d,'full')],[a['id'] for a in rows]);self.assertNotEqual(options(d,'full')[1]['path'],str(self.other))
        manifest['background_variants']['full'][0]['id']='../escape';write()
        with self.assertRaisesRegex(ValueError,'编号'):import_bundle(archive,self.root/'bad-bundle')

import copy,shutil,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from PIL import Image
from test_project_layout_rules import fixture
from production_asset_imports import AssetImports,CHUNK
from production_asset_management import catalog,font_options
from production_background_variants import add,options,manually_choose,asset
from production_media import fingerprint
from production_service import ProductionService
from decision_engine import FONT,render_plan_svg
from semantic_layout_feedback import font_at
from course_fonts import using_project_font
from production_store import scene_signature

class AssetManagementTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录',prefix='asset-manage-');self.root=Path(self.temp.name)
        self.service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.root);d=fixture();d['lessons'][0].update(assets={},recordings=[]);d['shared']['font']={'path':str(FONT),'fingerprint':fingerprint(FONT)};self.service.store.save(d,'fixture')
    def tearDown(self):
        if self.service.worker:self.service.worker.join(2)
        self.temp.cleanup()
    def load(self):return self.service.store.load('abc')
    def act(self,action,**kw):return self.service.action({'action':action,'project_id':'abc','lesson_id':'lesson','expected_revision':self.load()['revision'],**kw})
    def manage(self,role,key,op,**kw):return self.act('manage_asset',role=role,asset_id=key,operation=op,**kw)
    def test_multi_font_upload_does_not_change_current_font_or_approvals_even_when_locked(self):
        self.service.store.mutate('abc','lock',lambda d:d['lessons'][0]['scenes'][0].update(locked=True));before=self.load();payload=FONT.read_bytes();m=AssetImports(self.service)
        token=m.start({'project_id':'abc','lesson_id':'lesson','role':'font','files':[{'name':f'候选{i}.ttf','size':len(payload)} for i in (1,2)]})['upload_id']
        for i in (0,1):
            for at in range(0,len(payload),CHUNK):m.chunk(token,i,at,payload[at:at+CHUNK])
        self.assertTrue(m.finish(token)['associated']);after=self.load();self.assertEqual(len(font_options(after)),3);self.assertEqual(after['shared'],before['shared']);self.assertEqual(after['lessons'],before['lessons']);self.assertFalse(m.cancel(token)['cancelled'])
        with self.assertRaisesRegex(ValueError,'锁定'):self.manage('font',catalog(after)['font'][1]['id'],'use')
    def test_select_font_reflows_with_selected_metrics_at_confirmed_sizes(self):
        source=Path('C:/Windows/Fonts/consola.ttf')
        if not source.is_file():self.skipTest('Windows test font unavailable')
        target=self.root/'选择.ttf';shutil.copy2(source,target);old=self.load();self.act('font_variants',paths=[str(target)],import_id='font-test')
        d=self.manage('font',catalog(self.load())['font'][1]['id'],'use');self.assertEqual(d['shared']['font']['path'],str(target));self.assertEqual(d['typography'],old['typography']);self.assertIsNone(d['lessons'][0]['sample_approval'])
        self.assertTrue(all(s['approval'] is None for s in d['lessons'][0]['scenes']));self.assertEqual([n['font_size'] for n in d['lessons'][0]['scenes'][0]['plan']['layout']['nodes']],[40,40]);self.assertEqual(len(font_options(d)),2)
        with using_project_font(d):self.assertEqual(font_at(40).getname()[0],d['shared']['font']['font_family'])
        self.assertNotEqual(font_at(40).getname()[0],d['shared']['font']['font_family'])
    def test_font_roles_use_separate_faces_in_review_and_export_and_protect_used_fonts(self):
        sources=[Path('C:/Windows/Fonts')/name for name in ('arial.ttf','consola.ttf')]
        if not all(p.is_file() for p in sources):self.skipTest('Windows test fonts unavailable')
        files=[Path(shutil.copy2(p,self.root/p.name)) for p in sources]
        self.act('font_variants',paths=list(map(str,files)),import_id='three-roles')
        def sample_text(d):
            for role in ('side','full'):
                file=self.root/(role+'.png');Image.new('RGB',(20,20)).save(file)
                d['shared'][role]={'path':str(file),'fingerprint':fingerprint(file)}
            scene=d['lessons'][0]['scenes'][0];node=scene['plan']['layout']['nodes'][0]
            node.update(text='MMMM：\n正文内容',emphasis_prefix='MMMM：',w=55)
            scene['plan']['scene']['points'][0]=node['text']
        old=self.service.store.mutate('abc','test_scene',sample_text)
        body,title,emphasis=[r['id'] for r in catalog(old)['font']]
        d=self.act('set_font_roles',assignments={'body':body,'title':title,'emphasis':emphasis})
        lesson=d['lessons'][0];scene=lesson['scenes'][0];plan=scene['plan'];node=plan['layout']['nodes'][0]
        self.assertEqual(d['typography'],old['typography'])
        self.assertNotEqual(scene_signature(scene),scene_signature(old['lessons'][0]['scenes'][0]))
        self.assertIsNone(lesson['sample_approval'])
        self.assertEqual(node['font_size'],40)
        with using_project_font(d):
            self.assertEqual(font_at(40,role='title').getname()[0],'Arial')
            self.assertEqual(font_at(40,role='emphasis').getname()[0],'Consolas')
            self.assertEqual(font_at(40).getname(),font_at(40,role='body').getname())
        svg=render_plan_svg(plan)
        self.assertIn('CourseTitle,Course',svg)
        self.assertGreater(svg.count('<tspan font-family="CourseEmphasis'),1)
        from production_render import prepare_pages
        work=self.root/'render';work.mkdir();prepare_pages(self.service,d,lesson,work)
        page=(work/'scenes/T01.html').read_text(encoding='utf-8')
        self.assertIn('font-family:CourseTitle;src:url("../assets/CourseTitle.ttf")',page)
        self.assertIn('font-family:CourseEmphasis;src:url("../assets/CourseEmphasis.ttf")',page)
        self.assertIn('font-family:CourseEmphasis,Course,sans-serif;font-weight:750',page)
        self.assertEqual((work/'assets/CourseTitle.ttf').read_bytes(),files[0].read_bytes())
        self.assertEqual((work/'assets/CourseEmphasis.ttf').read_bytes(),files[1].read_bytes())
        with self.assertRaisesRegex(ValueError,'重点内容'):self.manage('font',emphasis,'remove')
        self.act('set_font_roles',assignments={'body':body,'title':title,'emphasis':None})
        d=self.manage('font',emphasis,'remove')
        self.assertEqual(next(a for a in catalog(d)['font'] if a['id']==emphasis)['status'],'archived')
        self.assertTrue(files[1].exists())
    def test_invalid_fonts_do_not_partly_register_batch(self):
        a=self.root/'valid.ttf';shutil.copy2(FONT,a);b=self.root/'bad.ttf';b.write_bytes(b'broken');before=self.load()
        with self.assertRaisesRegex(ValueError,'无法读取'):self.act('font_variants',paths=[str(a),str(b)],import_id='invalid')
        self.assertEqual(self.load(),before)
    def test_rename_detach_restore_retains_file_and_guards_stale_revision(self):
        path=self.root/'原稿.txt';path.write_text('原文',encoding='utf-8');before=self.act('asset',role='script',path=str(path));key=catalog(before,'lesson')['script'][0]['id'];rev=before['revision'];d=self.manage('script',key,'rename',name='绪论逐字稿')
        self.assertEqual(d['lessons'],before['lessons']);self.assertEqual(catalog(d,'lesson')['script'][0]['display_name'],'绪论逐字稿')
        with self.assertRaisesRegex(ValueError,'刷新'):self.service.action({'action':'manage_asset','project_id':'abc','lesson_id':'lesson','role':'script','asset_id':key,'operation':'remove','expected_revision':rev})
        d=self.manage('script',key,'remove');self.assertNotIn('script',d['lessons'][0]['assets']);self.assertEqual(catalog(d,'lesson')['script'][0]['status'],'archived');self.assertTrue(path.is_file());d=self.manage('script',key,'use');self.assertEqual(d['lessons'][0]['assets']['script']['path'],str(path));self.assertEqual(catalog(d,'lesson')['script'][0]['status'],'active')
    def test_used_plate_protected_and_archived_plate_retains_historical_render(self):
        for name in ('one.png','two.png'):Image.new('RGB',(10,10)).save(self.root/name)
        self.act('asset_variants',role='full',paths=[str(self.root/'one.png'),str(self.root/'two.png')],import_id='plates');d=self.load();row=options(d,'full')[1];key=row['id'];plan=copy.deepcopy(d['lessons'][0]['scenes'][0]['plan']);manually_choose(d,plan,'full',key)
        self.service.store.mutate('abc','set_reference',lambda d:d['lessons'][0]['scenes'][0].update(plan=plan))
        with self.assertRaisesRegex(ValueError,'仍有画面'):self.manage('full',key,'remove')
        self.service.store.mutate('abc','remove_reference',lambda d:d['lessons'][0]['scenes'][0]['plan'].pop('background_choices'));d=self.manage('full',key,'remove');self.assertEqual(len(options(d,'full')),1);self.assertEqual(asset(d,plan,'full')['path'],row['path']);self.assertEqual(len(options(self.manage('full',key,'use'),'full')),2)

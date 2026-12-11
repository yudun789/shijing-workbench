import copy
from contextlib import ExitStack
from io import BytesIO
import tempfile
import unittest
from pathlib import Path
from planning_fixtures import write_approved_fixture
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image, ImageDraw

from decision_engine import digest, render_plan_svg
from decision_service import write_json
from production_layered_design import basis, session_root, prepare, library_sample_frames, render_session, sample_style_rows, validate_layers, validate_spoken_order, validate_effective_reveal_order, reading_order_text_layers, checked_layer, checked_weight, presenter_png, preview_keying_fallback, sample_green_screen_color, replacements, is_packaging_source, packaging_digest
from production_libraries import library_digest
from production_media import fingerprint
from production_service import ProductionService
from production_store import current_design_signature, scene_signature
from production_storyboard_job import require_current
from production_storyboard_p1 import file_sha
from production_workflow import REQUIRED_MATERIALS, rough_audio_signature
from test_project_layout_rules import fixture


class LayeredDesignTests(unittest.TestCase):
    def test_sample_green_screen_color_ignores_dark_presenter_and_outer_black_border(self):
        image=Image.new('RGB',(320,180),(36,180,50))
        draw=ImageDraw.Draw(image)
        draw.rectangle((0,0,319,4),fill='black')
        draw.rectangle((0,175,319,179),fill='black')
        draw.rectangle((0,0,4,179),fill='black')
        draw.rectangle((315,0,319,179),fill='black')
        draw.rectangle((110,15,210,170),fill=(35,30,35))
        self.assertEqual(sample_green_screen_color(image),'0x24B432')

    def test_v2_presenter_preview_samples_current_video_without_saving_keying(self):
        from core import MEDIA_BIN
        from production_media import run

        frame=self.folder/'green-screen.png'
        video=self.folder/'green-screen.mkv'
        image=Image.new('RGB',(320,180),(36,180,50))
        draw=ImageDraw.Draw(image)
        draw.rectangle((0,0,319,4),fill='black')
        draw.rectangle((0,175,319,179),fill='black')
        draw.rectangle((0,0,4,179),fill='black')
        draw.rectangle((315,0,319,179),fill='black')
        draw.rectangle((110,15,210,170),fill=(35,30,35))
        image.save(frame)
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-loop','1','-i',frame,
             '-frames:v','3','-c:v','ffv1','-pix_fmt','yuv444p',video],30)
        self.project.pop('keying',None)
        self.lesson.pop('keying',None)
        self.lesson['assets']['main_video']['path']=str(video)
        settings=preview_keying_fallback(video,0,self.folder)
        self.assertEqual(settings['source'],'fallback')
        self.assertEqual(settings['field'],'keying.color')
        self.assertEqual(settings['value'],settings['color'])
        self.assertEqual(settings['usage'],'design_preview')
        self.assertTrue(settings['reason'])
        self.assertEqual({key:settings[key] for key in ('method','similarity','blend','despill','scale','x','y')},
                         {'method':'colorkey','similarity':.12,'blend':.05,'despill':.5,'scale':1,'x':0,'y':0})
        self.assertFalse(list(self.folder.glob('preview-keying-*.png')))
        output=self.folder/'presenter.png'
        alpha=self.folder/'audit-alpha.png'
        presenter_png(self.project,self.lesson,0,output,audit_alpha=alpha)
        with Image.open(output) as result, Image.open(alpha) as audit:
            self.assertEqual(result.mode,'RGBA')
            self.assertEqual(audit.mode,'L')
            self.assertLess(result.getpixel((200,500))[3],10)
            self.assertGreater(result.getpixel((960,540))[3],245)
            self.assertLess(audit.getpixel((200,500)),10)
            self.assertGreater(audit.getpixel((960,540)),245)
        self.assertNotIn('keying',self.project)
        self.assertNotIn('keying',self.lesson)
        self.assertFalse(list(self.folder.glob('preview-keying-*.png')))

    def test_v1_presenter_preview_without_keying_still_requires_confirmation(self):
        self.project['workflow_version']=1
        self.project.pop('keying',None)
        self.lesson.pop('keying',None)
        with self.assertRaisesRegex(ValueError,'^请先从当前讲师原片取色并确认抠像参数$'):
            presenter_png(self.project,self.lesson,0,self.folder/'presenter.png')

    def test_checked_weight_normalizes_css_names_and_numeric_strings(self):
        for value, expected in [('bold',700),('normal',400),('medium',500),('semibold',600),
                                ('regular',400),('demibold',600),('700',700)]:
            with self.subTest(value=value):
                self.assertEqual(checked_weight(value),expected)
                layer={'kind':'text','text':'试验','size':40,'color':'#224466',
                       'x':200,'y':230,'w':900,'h':60,'weight':value}
                self.assertEqual(checked_layer(layer,1,set())['weight'],expected)

    def test_checked_weight_rejects_invalid_names_bounds_and_bool(self):
        for value in ('superbold','',50,1000,True,'50','1000'):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError,'^字重超出允许范围$'):
                    checked_weight(value)

    def test_storyboard_rejects_a_term_already_spoken_in_previous_scene(self):
        row={'title':'预热行驶','layers':[{'kind':'text','role':'body','text':'发动机出水温度',
                                      'x':200,'y':300,'reveal_at':3}]}
        words=[{'text':'发动机出水温度','start':2,'end':3,'kept_span':0}]
        with self.assertRaisesRegex(ValueError,'已在 2.00 秒口播'):
            validate_spoken_order([row],[5],10,words)
        validate_spoken_order([row],[0],10,words)

    def test_storyboard_rejects_reversed_text_reveals_in_same_column(self):
        row={'title':'顺序','layers':[{'kind':'text','role':'body','text':'先讲的内容',
                                    'x':200,'y':300,'reveal_at':8},
                                   {'kind':'text','role':'body','text':'后讲的内容',
                                    'x':200,'y':400,'reveal_at':3}]}
        with self.assertRaisesRegex(ValueError,'出场顺序与口播不一致'):
            validate_spoken_order([row],[0],10,[])

    def test_storyboard_rejects_automatic_cue_after_lower_manual_cue(self):
        layers=[{'id':1,'kind':'text','role':'body','text':'前面的段落','x':200,'y':300},
                {'id':2,'kind':'text','role':'body','text':'后面的段落','x':200,'y':400,'reveal_at':3}]
        scene={'id':'first','plan':{'scene':{'title':'顺序','start':0,'end':10},'layers':layers}}
        words=[{'text':'前面的段落','start':8,'end':9,'kept_span':0}]
        with self.assertRaisesRegex(ValueError,'实际出字倒序'):
            validate_effective_reveal_order([scene],words)

    def test_reading_order_groups_offset_same_row_with_minimal_layers(self):
        left={'x':220,'y':296}
        right={'x':496,'y':292}
        lower={'x':220,'y':400}
        self.assertEqual(reading_order_text_layers([right,lower,left]),[left,right,lower])

    def test_same_row_label_before_higher_body_passes_both_orders(self):
        left={'id':1,'kind':'text','role':'label','text':'左侧标签','x':220,'y':296,'w':200,'h':36,'reveal_at':.3}
        right={'id':2,'kind':'text','role':'body','text':'右侧正文','x':496,'y':292,'w':700,'h':60,'reveal_at':1.7}
        row={'title':'同行','layers':[left,right]}
        scene={'id':'same','plan':{'scene':{'title':'同行','start':0,'end':10},'layers':[left,right]}}
        words=[{'text':'其他口播','start':2,'end':3,'kept_span':0}]
        validate_spoken_order([row],[0],10,words)
        validate_effective_reveal_order([scene],words)
        left['reveal_at']=9.0
        with self.assertRaisesRegex(ValueError,'出场顺序与口播不一致'):
            validate_spoken_order([row],[0],10,words)
        with self.assertRaisesRegex(ValueError,'实际出字倒序'):
            validate_effective_reveal_order([scene],words)

    def test_true_vertical_reveal_inversion_remains_blocked(self):
        upper={'id':1,'kind':'text','role':'body','text':'上方正文','x':220,'y':200,'w':400,'h':40,'reveal_at':8}
        lower={'id':2,'kind':'text','role':'body','text':'下方正文','x':220,'y':320,'w':400,'h':40,'reveal_at':1}
        row={'title':'上下','layers':[upper,lower]}
        scene={'id':'vertical','plan':{'scene':{'title':'上下','start':0,'end':10},'layers':[upper,lower]}}
        words=[{'text':'其他口播','start':2,'end':3,'kept_span':0}]
        with self.assertRaisesRegex(ValueError,'出场顺序与口播不一致'):
            validate_spoken_order([row],[0],10,words)
        with self.assertRaisesRegex(ValueError,'实际出字倒序'):
            validate_effective_reveal_order([scene],words)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        self.source=self.folder/'original.png'
        Image.new('RGB',(64,36),'white').save(self.source)
        with patch.object(ProductionService,'_start'):
            self.service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.folder/'data')
        self.store=self.service.store
        project=fixture()
        project['workflow_version']=2
        project['output'].update({'fps':30,'fps_confirmed':True})
        asset={'path':str(self.source),'fingerprint':fingerprint(self.source)}
        project['shared']={role:asset for role in (*REQUIRED_MATERIALS,'sample')}
        project['regions']={'full':{'confirmed':True,'x':185,'y':160,'w':1500,'h':750}}
        lesson=project['lessons'][0]
        lesson.update(scenes=[],composition=None,assets={'main_video':asset},workflow_started=True,
                      cut_reviewed=True,transcript={'source':'test'},cuts=[],sync_confirmed=True,
                      selected_audio={**asset,'stream_index':1,'channel':'stereo'})
        lesson['rough_audio']={**asset,'signature':rough_audio_signature(lesson)}
        self.project=self.store.save(project,'fixture')
        self.lesson=self.project['lessons'][0]
        self.timing={'duration':10,'words':[{'start':0,'end':1,'text':'试验'}],'source_duration':10,
                     'kept_spans':[{'source_start':0,'source_end':10,'output_start':0,'output_end':10}]}
        self.image={'kind':'image','source':'full','x':0,'y':0,'w':1920,'h':1080}
        self.text={'kind':'text','role':'body','text':'试验说明','size':40,'color':'#224466','x':200,'y':230,'w':900,'h':60}

    def action(self, action, **kwargs):
        return self.service.action({'action':action,'project_id':self.project['id'],'lesson_id':self.lesson['id'],**kwargs})

    def fake_captures(self, project, scenes, folder, versioned=False):
        previews=folder/'previews'
        previews.mkdir(parents=True,exist_ok=True)
        for s in scenes:
            from production_store import scene_signature
            signature=scene_signature(s)
            png=previews/(s['id']+('-'+signature[:16] if versioned else '')+'.png')
            Image.new('RGB',(64,36),'white').save(png)
            s['plan']['composition_preview']={'path':str(png),'scene_signature':signature}

    def storyboard_manual_fixture(self):
        content=checked_layer({'kind':'image','source':'illustration:original.png','x':100,'y':100,
                               'w':640,'h':360,'opacity':1},1,{'illustration:original.png'})
        content.update(path=str(self.source),fingerprint=fingerprint(self.source))
        plate=checked_layer({'kind':'image','source':'full:plate-A','x':0,'y':0,
                             'w':1920,'h':1080,'opacity':1},2,{'full:plate-A'})
        plate.update(path=str(self.source),fingerprint=fingerprint(self.source))
        scene={'id':'L01','plan':{'mode':'layered','scene':{'title':'测试','start':0,'end':10,'points':[]},
               'layers':[content,plate],'storyboard_p1':{'rendered_preview':{
                   'path':str(self.source),'sha256':file_sha(self.source)}}},
               'history':[],'edit_log':[],'approval':None,'locked':False}
        self.lesson['scenes']=[scene]
        self.lesson['layered_design']={'folder':str(self.folder),'storyboard_review':{
            'design_signature':current_design_signature(self.lesson),'visual':{'items':[]},
            'manifest_digest':'manifest'}}
        self.project=self.store.save(self.project,'storyboard_fixture',expected=self.project['revision'])
        self.lesson=self.project['lessons'][0]
        return self.lesson['scenes'][0]

    def test_batch_layer_edit_is_atomic_and_one_undo_step(self):
        scene=self.storyboard_manual_fixture()
        before=scene_signature(scene)
        operations=[{'id':1,'patch':{'x':120}},{'id':2,'patch':{'opacity':.9}}]
        with patch('production_layered_design.refresh_layer_previews'),patch('production_layered_design.added_layer_issues',return_value=[]):
            edited=self.action('edit_layer',scene_id=scene['id'],operations=operations,
                               label='整体微调',expected_signature=before)
            lesson=edited['lessons'][0];changed=lesson['scenes'][0]
            self.assertEqual([layer['x'] for layer in changed['plan']['layers']],[120,0])
            self.assertEqual(changed['plan']['layers'][1]['opacity'],.9)
            self.assertEqual(len(changed['history']),1)
            self.assertEqual(changed['edit_log'][-1]['label'],'整体微调')
            self.assertEqual(lesson['layered_design']['storyboard_review']['design_signature'],current_design_signature(lesson))
            self.assertEqual(lesson['layered_design']['storyboard_review']['manual_edits']['count'],1)
            undone=self.action('undo',scene_id=scene['id'],expected_revision=edited['revision'])
        restored=undone['lessons'][0]['scenes'][0]
        self.assertEqual([layer['x'] for layer in restored['plan']['layers']],[100,0])
        self.assertEqual(restored['plan']['layers'][1]['opacity'],1)
        self.assertEqual(len(restored['history']),0)
        with self.assertRaisesRegex(ValueError,'1 至 40 项'):
            self.action('edit_layer',scene_id=scene['id'],operations=[],expected_signature=scene_signature(restored))

    def test_storyboard_manual_edits_and_upload_preserve_library_digest(self):
        scene=self.storyboard_manual_fixture()
        self.assertFalse(is_packaging_source('illustration:original.png'))
        self.assertTrue(is_packaging_source('full:plate-A'))
        self.assertIn('分镜配图 · original.png',[r['label'] for r in replacements(self.lesson)])
        with self.assertRaisesRegex(ValueError,'只能替换内容配图'):
            self.action('edit_layer',scene_id=scene['id'],layer_id=2,
                        expected_signature=scene_signature(scene),patch={'image_path':str(self.source)})
        original_library=library_digest(self.project,self.lesson)
        with patch('production_layered_design.refresh_layer_previews'),patch('production_layered_design.added_layer_issues',return_value=[]):
            edited=self.action('edit_layer',scene_id=scene['id'],layer_id=1,
                               expected_signature=scene_signature(scene),patch={'x':120})
            lesson=edited['lessons'][0];scene=lesson['scenes'][0]
            receipt=lesson['layered_design']['storyboard_review']
            self.assertEqual(receipt['design_signature'],current_design_signature(lesson))
            self.assertEqual(receipt['manual_edits']['count'],1)
            restored=self.action('restore_history',scene_id=scene['id'],index=0)
            lesson=restored['lessons'][0];scene=lesson['scenes'][0]
            self.assertEqual(lesson['layered_design']['storyboard_review']['manual_edits']['count'],2)
            undone=self.action('undo',scene_id=scene['id'])
            lesson=undone['lessons'][0];scene=lesson['scenes'][0]
            self.assertEqual(lesson['layered_design']['storyboard_review']['manual_edits']['count'],3)
            image=BytesIO();Image.new('RGB',(80,45),'blue').save(image,format='PNG')
            uploaded=self.service.upload_layer_image(self.project['id'],self.lesson['id'],scene['id'],1,
                    'replacement.png',image.getvalue(),undone['revision'],scene_signature(scene))
        lesson=uploaded['lessons'][0];scene=lesson['scenes'][0]
        self.assertEqual(lesson['layered_design']['storyboard_review']['manual_edits']['count'],4)
        self.assertEqual(lesson['layered_design']['storyboard_review']['design_signature'],current_design_signature(lesson))
        self.assertEqual(library_digest(uploaded,lesson),original_library)
        self.assertEqual(len(lesson['manual_layer_images']),1)
        self.assertTrue(any(r['label']=='replacement.png' for r in replacements(lesson)))
        with self.assertRaisesRegex(ValueError,'只能替换内容配图'):
            self.service.upload_layer_image(self.project['id'],self.lesson['id'],scene['id'],2,
                    'bad.png',image.getvalue(),uploaded['revision'],scene_signature(scene))
        with self.assertRaisesRegex(ValueError,'配图文件无效'):
            self.service.upload_layer_image(self.project['id'],self.lesson['id'],scene['id'],1,
                    'bad.png',b'not an image',uploaded['revision'],scene_signature(scene))
        latest=self.store.load(self.project['id']);latest['lessons'][0]['storyboard_rework']={'job_id':'pending'}
        latest=self.store.save(latest,'rework',expected=latest['revision'])
        for action in ('edit_layer','undo','restore_history'):
            with self.subTest(action=action),self.assertRaisesRegex(ValueError,'当前有退改重算任务'):
                self.action(action,scene_id=scene['id'],layer_id=1,expected_signature=scene_signature(scene),
                            patch={'x':130},index=0)
        with self.assertRaisesRegex(ValueError,'当前有退改重算任务'):
            self.service.upload_layer_image(self.project['id'],self.lesson['id'],scene['id'],1,
                'blocked.png',image.getvalue(),latest['revision'],scene_signature(scene))

    def test_require_current_tracks_lesson_teacher_namebar_packaging(self):
        namebar={'path':str(self.source),'fingerprint':fingerprint(self.source),
                 'contains_name_verified':True}
        self.lesson['assets']['teacher_namebar']=namebar
        self.assertNotEqual(packaging_digest(self.project),packaging_digest(self.project,self.lesson))
        draft={'scenes':[]}
        write_json(self.folder/'draft.json',draft)
        write_json(self.folder/'session.json',{
            'library_digest':library_digest(self.project,self.lesson),
            'packaging_digest':packaging_digest(self.project,self.lesson)})
        proof={'status':'passed','plan_digest':'locked','draft_digest':digest(draft)}
        manifest={'session':{},'scenes':[],'storyboard_p1':proof}
        manifest['digest']=digest(manifest)
        write_json(self.folder/'manifest.json',manifest)
        self.lesson['layered_design']={'folder':str(self.folder),'storyboard_review':{
            'manifest_digest':manifest['digest'],
            'design_signature':current_design_signature(self.lesson),
            'visual':{'items':[]}}}
        with ExitStack() as stack:
            stack.enter_context(patch('production_layered_design.checked_context',return_value={'production_rules':{}}))
            stack.enter_context(patch('production_design_rules.check_snapshot'))
            stack.enter_context(patch('production_layered_design.lesson_timing',return_value={}))
            stack.enter_context(patch('production_layered_design.session_image_plan',return_value={'digest':'locked'}))
            stack.enter_context(patch('production_storyboard_job.verify_evidence'))
            require_current(self.store,self.project,self.lesson)
            namebar['fingerprint']='changed-fingerprint'
            with self.assertRaisesRegex(ValueError,'^项目素材或包装已更新，请重算设计稿$'):
                require_current(self.store,self.project,self.lesson)

    def test_storyboard_manual_signature_keeps_file_evidence_checks(self):
        scene=self.storyboard_manual_fixture()
        with patch('production_layered_design.refresh_layer_previews'),patch('production_layered_design.added_layer_issues',return_value=[]):
            changed=self.action('edit_layer',scene_id=scene['id'],layer_id=1,
                                expected_signature=scene_signature(scene),patch={'x':125})
        lesson=changed['lessons'][0];scene=lesson['scenes'][0]
        review_image=self.folder/'review-image.png';review_image.write_bytes(self.source.read_bytes())
        receipt=lesson['layered_design']['storyboard_review']
        receipt['visual']['items']=[{'path':str(review_image),'sha256':file_sha(review_image)}]
        draft={'scenes':[]};write_json(self.folder/'draft.json',draft)
        write_json(self.folder/'session.json',{'library_digest':'library','packaging_digest':'packaging'})
        proof={'status':'passed','plan_digest':'locked','draft_digest':digest(draft)}
        manifest={'session':{},'scenes':[],'storyboard_p1':proof}
        manifest['digest']=digest(manifest)
        write_json(self.folder/'manifest.json',manifest)
        receipt['manifest_digest']=manifest['digest']
        changed=self.store.save(changed,'evidence_fixture',expected=changed['revision'])
        lesson=changed['lessons'][0];scene=lesson['scenes'][0]
        with ExitStack() as stack:
            stack.enter_context(patch('production_layered_design.checked_context',return_value={'production_rules':{}}))
            stack.enter_context(patch('production_design_rules.check_snapshot'))
            stack.enter_context(patch('production_layered_design.lesson_timing',return_value={}))
            stack.enter_context(patch('production_layered_design.session_image_plan',return_value={'digest':'locked'}))
            stack.enter_context(patch('production_layered_design.library_digest',return_value='library'))
            stack.enter_context(patch('production_layered_design.packaging_digest',return_value='packaging'))
            stack.enter_context(patch('production_storyboard_job.verify_evidence'))
            stack.enter_context(patch('production_layered_design.refresh_layer_previews'))
            stack.enter_context(patch('production_pipeline.validate_scene',return_value=[]))
            require_current(self.store,changed,lesson)
            approved=self.action('approve_scene',scene_id=scene['id'],expected_signature=scene_signature(scene))
            with patch.object(self.service,'check_gate'):
                signed=self.action('approve_design',expected_design_signature=current_design_signature(approved['lessons'][0]))
            self.assertEqual(signed['lessons'][0]['design_approval']['signature'],current_design_signature(signed['lessons'][0]))
            review_image.write_bytes(b'external change')
            with self.assertRaisesRegex(ValueError,'审核时使用的教学图片已变化'):
                require_current(self.store,changed,lesson)
            review_image.write_bytes(self.source.read_bytes())
            self.source.write_bytes(b'external change')
            with self.assertRaisesRegex(ValueError,'已审核的分镜预览文件变化'):
                require_current(self.store,changed,lesson)

    def test_v2_library_frames_retain_observed_modes_and_visual_peers(self):
        from atomic_json import read
        from production_storyboard_visual import check_states
        from production_template_library import evidence_folder, project_file

        root=evidence_folder(self.store,self.project['id'],'sample-one')
        root.mkdir(parents=True)
        fallback=root/'style-full.png'
        Image.new('RGB',(64,36),'white').save(fallback)
        write_json(root/'input-evidence.json',{'frames':[
            {'sha256':'side-sha','path':str(self.source)},
            {'sha256':'missing-sha','path':str(root/'missing.png')}]})
        write_json(project_file(self.store,self.project['id']),{'samples':{'sample-one':{
            'observations':[
                {'mode':'side','second':1,'frame_sha256':'side-sha'},
                {'mode':'full','second':2,'frame_sha256':'full-sha'},
                {'mode':'  ','second':3,'frame_sha256':'side-sha'},
                {'mode':'full','second':4,'frame_sha256':'missing-sha'}],
            'style_evidence':[{'frame_sha256':'full-sha','frame':fallback.name}]}}})
        expected=[{'mode':'side','second':1,'path':str(self.source)},
                  {'mode':'full','second':2,'path':str(fallback)}]
        self.assertEqual(library_sample_frames(self.store,self.project),expected)
        with patch('production_layered_design.lesson_timing',return_value=self.timing),patch(
            'production_layered_design.session_assets',return_value=({'full':self.source,'side':self.source},[])
        ),patch('project_sample_rules.extract_sample_frames',side_effect=AssertionError('V2 frames must be used')):
            session=prepare(self.store,self.project,self.lesson)
        context=read(Path(session['folder'])/'lesson-context.json')
        refs=context['sample_frames']
        self.assertEqual([(r['mode'],r['second'],r['path']) for r in refs],
                         [('side',1,str(self.source)),('full',2,str(fallback))])
        entries=[({'id':'side','plan':{'sample_ref':refs[0]['id']}},0,[
                     {'id':1,'kind':'image','source':'side','path':str(self.source)},
                     {'id':2,'kind':'person','path':str(self.source)}]),
                 ({'id':'full','plan':{'sample_ref':refs[1]['id']}},30,[
                     {'id':3,'kind':'image','source':'full','path':str(self.source)}])]
        def capture(project,views,folder):
            for view in views:
                path=folder/(view['id']+'.png')
                Image.new('RGB',(1920,1080),'white').save(path)
                view['plan']['composition_preview']={'path':str(path)}
        issues=[]
        with patch('production_storyboard_visual.measure_head',return_value={'status':'passed'}):
            report=check_states(self.project,entries,context,self.folder,capture,issues)
        self.assertEqual(issues,[])
        self.assertEqual([report[key][0]['profile']['sample_id'] for key in ('side','full')],
                         [refs[0]['id'],refs[1]['id']])

    def test_v2_library_frames_safely_fall_back_when_evidence_is_missing_or_damaged(self):
        from production_template_library import evidence_folder, project_file

        library=project_file(self.store,self.project['id'])
        self.assertEqual(library_sample_frames(None,self.project),[])
        self.assertEqual(library_sample_frames(self.store,self.project),[])
        library.parent.mkdir(parents=True,exist_ok=True)
        library.write_text('{bad json',encoding='utf-8')
        self.assertEqual(library_sample_frames(self.store,self.project),[])
        write_json(library,{'samples':{'sample-one':{
            'observations':[{'mode':'side','second':1,'frame_sha256':'side-sha'}]}}})
        self.assertEqual(library_sample_frames(self.store,self.project),[])
        evidence=evidence_folder(self.store,self.project['id'],'sample-one')/'input-evidence.json'
        evidence.parent.mkdir(parents=True,exist_ok=True)
        evidence.write_text('{bad json',encoding='utf-8')
        self.assertEqual(library_sample_frames(self.store,self.project),[])
        write_json(evidence,{'frames':[{'sha256':'side-sha','path':str(self.source)}]})
        self.assertEqual(library_sample_frames(self.store,self.project),
                         [{'mode':'side','second':1,'path':str(self.source)}])

    def test_v2_library_without_observations_uses_legacy_frame_extraction(self):
        from atomic_json import read
        from production_template_library import evidence_folder, project_file

        root=evidence_folder(self.store,self.project['id'],'sample-one')
        root.mkdir(parents=True)
        write_json(root/'input-evidence.json',{'frames':[{'sha256':'side-sha','path':str(self.source)}]})
        write_json(project_file(self.store,self.project['id']),{'samples':{'sample-one':{'observations':[]}}})
        with patch('production_layered_design.lesson_timing',return_value=self.timing),patch(
            'production_layered_design.session_assets',return_value=({'full':self.source},[])
        ),patch('production_media.probe',return_value={'duration':10}),patch(
            'project_sample_rules.extract_sample_frames',return_value=[{'second':2,'frame':{'path':str(self.source)}}]
        ) as extract:
            session=prepare(self.store,self.project,self.lesson)
        extract.assert_called_once()
        self.assertEqual(read(Path(session['folder'])/'lesson-context.json')['sample_frames'],
                         [{'id':'S01','second':2,'path':str(self.source)}])

    def test_manual_session_publishes_same_native_layers_and_supports_edit_and_undo(self):
        assets={'full':self.source}
        with patch('production_layered_design.lesson_timing',return_value=self.timing),patch(
            'production_layered_design.session_assets',return_value=(assets,[])
        ),patch('project_sample_rules.extract_sample_frames',return_value=[]),patch('production_media.probe',return_value={'duration':10}),patch(
            'production_layered_design.capture_scenes',side_effect=self.fake_captures
        ),patch.object(self.service,'_start'):
            self.project['sample_design_rules']={'source':self.project['shared']['sample']['fingerprint'],
                'frames':[{'mode':'full','second':0,'frame':{'path':str(self.source)}}]}
            spec={'kind':'text_align','scope':'project','modes':['full'],'values':{'full':'left'},
                  'lesson_id':None,'scene_id':None}
            self.project['project_layout_rules']=[{'id':'project-align','enabled':True,'spec':spec,'activated':22}]
            write_approved_fixture(self.store.directory,{'status':'ready','created':25,
                       'active_rules':[{'id':'common-reading','instruction':'同类要点保持阅读顺序'}]})
            self.project=self.store.save(self.project,'sample')
            self.lesson=self.project['lessons'][0]
            session=self.action('confirm_rough_and_design',expected_rough_signature=self.lesson['rough_audio']['signature'],
                                expected_design_signature=current_design_signature(self.lesson))
            self.assertEqual(self.service.jobs(),[])
            self.assertFalse(session['according_to_ppt'])
            folder=Path(session['folder'])
            self.assertTrue(Path(session['instructions']).is_file())
            self.assertIn('ImageGen',Path(session['instructions']).read_text(encoding='utf-8'))
            self.assertTrue((self.store.directory/'制作修改复盘.md').is_file())
            self.assertFalse((self.store.directory.parent/'制作修改复盘.md').exists())
            self.assertEqual(session['rule_summary'],{'common':1,'project':1})
            self.assertEqual(Path(session['project_folder']).name,self.project['name'])
            self.assertEqual(folder.parents[1],Path(session['project_folder']))
            self.assertEqual(session['lesson_name'],self.lesson['name'])
            self.assertFalse(session['legacy_workspace'])
            thread='6c40164e-f98a-4b18-9417-a4bbeea1247d'
            with self.assertRaisesRegex(ValueError,'不属于本项目'):
                self.action('register_codex_thread',session_id=session['id'],thread_id=thread,cwd=str(folder))
            bound=self.action('register_codex_thread',session_id=session['id'],thread_id=thread,cwd=session['project_folder'])
            self.assertEqual(bound['thread_id'],thread)
            write_json(folder/'draft.json',{'scenes':[{'start':0,'title':'试验','visual_mode':'full',
                                                     'sample_ref':'S01','layers':[self.image,self.text]}]})
            saved_draft=(folder/'draft.json').read_bytes()
            Path(session['instructions']).write_text('旧版会话说明',encoding='utf-8')
            refreshed=self.action('prepare_codex_workspace',expected_session_id=session['id'])
            self.assertEqual(refreshed['id'],session['id'])
            self.assertFalse(refreshed['requires_update'])
            self.assertEqual((folder/'draft.json').read_bytes(),saved_draft)
            renders=render_session(self.store,folder)
            rule_checks=__import__('json').loads((folder/'rule-checks.json').read_text(encoding='utf-8'))
            self.assertEqual(rule_checks['project'][0]['status'],'compliant')
            self.assertEqual(rule_checks['project'][0]['measurements'],[{'layer_ids':[2],'value':'left'}])
            self.assertTrue((folder/'sample-review-01.jpg').is_file())
            document=__import__('json').loads((folder/'manifest.json').read_text(encoding='utf-8'))
            with self.assertRaisesRegex(ValueError,'审核'):
                self.action('publish_layered_design',session_id=session['id'])
            report={'approved':True,'manifest_digest':document['digest'],'scene_ids':[renders[0]['id']]}
            write_json(folder/'review.json',report)
            with self.assertRaisesRegex(ValueError,'ImageGen'):
                self.action('publish_layered_design',session_id=session['id'])
            report['imagegen']={'status':'skipped','sources':[],'note':'样片底板满足本幕需要'}
            report['design_issues']=['本幕检查到出场顺序问题并修正']
            write_json(folder/'review.json',report)
            with self.assertRaisesRegex(ValueError,'sample_review'):
                self.action('publish_layered_design',session_id=session['id'])
            report['sample_review']=[{'scene_id':renders[0]['id'],'sample_ref':'S01','approved':True,'note':'按样片使用全屏底板及分层正文'}]
            write_json(folder/'review.json',report)
            with self.assertRaisesRegex(ValueError,'common_rule_review'):
                self.action('publish_layered_design',session_id=session['id'])
            report['common_rule_review']=[{'rule_id':'common-reading','status':'adopted','scene_ids':[renders[0]['id']],
                                            'note':'本幕按口播顺序安排试验说明'}]
            report['learning']=[{'issue':'本幕文字出场顺序与口播不一致','cause':'初稿未逐词核对口播时间',
                                 'change':'按口播重新安排文字入场','next_check':'逐幕核对文字清晰时刻',
                                 'rule':'文字应在对应口播点前清晰出现','applies_when':'正文按口播分步揭示时'}]
            write_json(folder/'review.json',report)
            self.assertEqual(self.action('publish_layered_design',session_id=session['id'])['scene_count'],1)
            saved=self.store.load(self.project['id'])
            l=saved['lessons'][0];s=l['scenes'][0]
            self.assertEqual(s['plan']['mode'],'layered')
            rules=l['layered_design']['rule_application']
            self.assertEqual(rules['digest'],rule_checks['rules_digest'])
            self.assertEqual(rules['common'][0]['scene_ids'],[s['id']])
            self.assertEqual(rules['snapshot']['project'][0]['source_version'],22)
            self.assertEqual(saved['regions'],self.project['regions'])
            self.assertIn('试验说明',render_plan_svg(s['plan']))
            self.assertNotIn(s['plan']['composition_preview']['path'],render_plan_svg(s['plan']))
            old=scene_signature(s)
            result=self.action('edit_layer',scene_id=s['id'],layer_id=2,expected_signature=old,
                               expected_revision=saved['revision'],patch={'text':'调整后的说明','color':'#182755','align':'center','x':255})
            changed=result['lessons'][0]['scenes'][0]
            self.assertNotEqual(scene_signature(changed),old)
            self.assertIn('调整后的说明',render_plan_svg(changed['plan']))
            undo=self.action('undo',scene_id=s['id'],expected_revision=result['revision'])
            self.assertEqual(scene_signature(undo['lessons'][0]['scenes'][0]),old)
            self.assertIn('text-align:left',render_plan_svg(undo['lessons'][0]['scenes'][0]['plan']))

            with self.assertRaisesRegex(ValueError,'审核通过'):
                self.action('task',kind='export_nle')
            signed=self.action('approve_scene',scene_id=s['id'],expected_signature=old)
            with self.assertRaisesRegex(ValueError,'确认当前版本'):
                self.action('task',kind='export_nle')
            from production_workflow import state
            self.assertFalse(state(signed,signed['lessons'][0])['steps']['output']['open'])
            confirmed=self.action('approve_design',expected_design_signature=current_design_signature(signed['lessons'][0]))
            steps=state(confirmed,confirmed['lessons'][0])['steps']
            self.assertEqual(steps['design']['action']['value'],'output')
            self.assertTrue(steps['output']['open'])
            job=self.action('workflow_task',step='output',kind='premiere_produce')
            self.assertEqual(job['kind'],'premiere_produce')
            old_draft=__import__('json').loads((folder/'draft.json').read_text(encoding='utf-8'))
            old_draft['presenter_preview']={'color':'0x22994F'}
            write_json(folder/'draft.json',old_draft)
            latest=self.store.load(self.project['id'])
            l=latest['lessons'][0]
            revision=self.action('prepare_layered_feedback',description='标题参照样片改为深蓝',expected_revision=latest['revision'],
                                 expected_design_signature=current_design_signature(l))
            self.assertEqual(revision['thread_id'],thread)
            self.assertTrue(revision['revision_work'])
            self.assertNotEqual(revision['id'],session['id'])
            self.assertEqual(self.store.load(self.project['id'])['lessons'][0]['scenes'],l['scenes'])
            self.assertIn('标题参照样片改为深蓝',Path(revision['folder'],'feedback.json').read_text(encoding='utf-8'))
            revised=__import__('json').loads(Path(revision['folder'],'draft.json').read_text(encoding='utf-8'))
            self.assertEqual(revised['presenter_preview'],old_draft['presenter_preview'])

    def test_existing_session_moves_forward_to_named_workspace_without_rewriting_original(self):
        from atomic_json import read
        project=self.project
        lesson=self.lesson
        root=session_root(self.store,project['id'],lesson['id'])
        legacy=root/'prepared-01'
        asset=legacy/'layers'/'full.png'
        asset.parent.mkdir(parents=True)
        Image.new('RGB',(20,20),'white').save(asset)
        snapshot={'project_id':project['id'],'lesson_id':lesson['id'],'id':legacy.name,
                  'basis':basis(project,lesson),'according_to_ppt':False}
        write_json(legacy/'session.json',snapshot)
        write_json(root/'active.json',{'id':legacy.name})
        write_json(legacy/'lesson-context.json',{'assets':{'full':str(asset),'background':str(self.source)},
                                                 'sample_frames':[{'path':str(asset),'second':0}],
                                                 'ppt_pages':[{'layout_reference':str(asset)}]})
        draft={'scenes':[{'start':0,'title':'课节已有画面','layers':[self.image,self.text]}]}
        write_json(legacy/'draft.json',draft)
        write_json(legacy/'manifest.json',{'previous_review':True})

        with self.assertRaisesRegex(ValueError,'课节会话已更新'):
            self.action('prepare_codex_workspace',expected_session_id='stale')
        ready=self.action('prepare_codex_workspace',expected_session_id=legacy.name)
        folder=Path(ready['folder'])
        self.assertEqual(Path(ready['project_folder']).name,project['name'])
        self.assertNotEqual(ready['id'],legacy.name)
        self.assertIn(str(folder),Path(ready['instructions']).read_text(encoding='utf-8'))
        self.assertEqual(read(folder/'draft.json'),draft)
        local=folder/'layers'/'full.png'
        context=read(folder/'lesson-context.json')
        self.assertEqual(local.read_bytes(),asset.read_bytes())
        self.assertEqual(context['assets']['background'],str(self.source))
        self.assertEqual(context['assets']['full'],str(local))
        self.assertEqual(context['sample_frames'][0]['path'],str(local))
        self.assertEqual(context['ppt_pages'][0]['layout_reference'],str(local))
        self.assertEqual(read(legacy/'manifest.json'),{'previous_review':True})
        self.assertEqual(read(legacy/'session.json'),snapshot)
        self.assertEqual(self.action('prepare_codex_workspace',expected_session_id=ready['id']),ready)
        write_approved_fixture(self.store.directory,{'status':'ready','created':26,
                   'active_rules':[{'id':'common-next','instruction':'重新核对阅读顺序'}]})
        from production_layered_design import session_state
        self.assertTrue(session_state(self.store,project,lesson)['requires_update'])
        refreshed=self.action('prepare_codex_workspace',expected_session_id=ready['id'])
        self.assertNotEqual(refreshed['id'],ready['id'])
        self.assertEqual(read(Path(refreshed['folder'])/'draft.json'),draft)
        self.assertFalse(read(folder/'lesson-context.json')['production_rules']['common'])
        self.assertEqual(refreshed['rule_summary'],{'common':1,'project':0})
        self.assertEqual(self.service.jobs(),[])

    def test_design_rule_scope_precedence_and_measured_exceptions(self):
        from production_design_rules import checked_application,check_snapshot,snapshot
        from decision_engine import digest
        project=self.project
        lesson=self.lesson
        layout=lambda kind,value,**fields:{'kind':kind,'scope':'project','modes':['full'],
                                          'values':{'full':value},'lesson_id':None,'scene_id':None,**fields}
        first={'id':'first','plan':{'visual_mode':'full_presenter','scene':{'start':0,'end':5},
               'layers':[{'id':1,'kind':'text','role':'body','align':'center'}]}}
        missing={**first,'id':'new','plan':{**first['plan'],'scene':{'start':5,'end':10}}}
        lesson['scenes']=[first]
        project['project_layout_rules']=[
            {'id':'project','enabled':True,'spec':layout('text_align','left')},
            {'id':'lesson','enabled':True,'spec':layout('text_align','right',scope='lesson',lesson_id=lesson['id'])},
            {'id':'first','enabled':True,'spec':layout('text_align','center',scope='scene',lesson_id=lesson['id'],scene_id='first')},
            {'id':'spacing','enabled':True,'spec':layout('letter_spacing',3)},
            {'id':'other','enabled':True,'spec':layout('text_align','left',scope='lesson',lesson_id='other')},
            {'id':'disabled','enabled':False,'spec':layout('text_align','center')},
        ]
        data=snapshot(self.store.directory,project,lesson)
        self.assertEqual({row['id'] for row in data['project']},{'project','lesson','first','spacing'})
        with self.assertRaisesRegex(ValueError,'项目规则 lesson 未符合'):
            checked_application(data,[first,missing],{})
        exceptions=[{'rule_id':'lesson','scene_id':'new','reason':'本幕用户明确要求中央对齐配图'}]
        report=checked_application(data,[first,missing],{'project_rule_exceptions':exceptions})
        self.assertEqual({(row['rule_id'],row['scene_id']):row['status'] for row in report['project']},
                         {('project','first'):'superseded',('lesson','first'):'superseded',
                          ('first','first'):'compliant',('spacing','first'):'unsupported',
                          ('project','new'):'superseded',('lesson','new'):'exception',('spacing','new'):'unsupported'})
        with self.assertRaisesRegex(ValueError,'本课制作规则已更新'):
            check_snapshot(self.store.directory,project,lesson,{'rules_digest':digest({'tampered':True})},data)

    def test_sample_reference_guides_style_without_requiring_its_layout_or_mode_mix(self):
        refs=[{'id':key,'mode':mode,'path':str(self.source)}
              for key,mode in [('S01','presenter'),('S02','side'),('S03','full')]]
        context={'sample_frames':refs,'assets':{'background':str(self.source),'side':str(self.source)}}
        full={'sample_ref':'S03','visual_mode':'full','layers':[self.image]}
        presenter={'sample_ref':'S01','visual_mode':'presenter','layers':[{'kind':'person'}]}
        side={'sample_ref':'S02','visual_mode':'side','layers':[{'kind':'person'},{'kind':'image','source':'side'}]}
        inset={'sample_ref':'S03','visual_mode':'full_presenter','layers':[self.image,{
            'kind':'person','frame':{'shape':'ellipse','crop':[100,100,420,420]}}]}
        with self.assertRaisesRegex(ValueError,'开场'):
            sample_style_rows([full]*4,context)
        sample_style_rows([presenter,full,inset,{**full,'sample_ref':'S02'}],context)
        with self.assertRaisesRegex(ValueError,'实际图层不一致'):
            sample_style_rows([presenter,{**inset,'visual_mode':'full'}],context)
        with self.assertRaisesRegex(ValueError,'出镜框'):
            sample_style_rows([presenter,{**inset,'layers':[self.image,{'kind':'person'}]}],context)
        with self.assertRaisesRegex(ValueError,'缺少有效的项目样片风格参考'):
            sample_style_rows([presenter,{**full,'sample_ref':'missing'}],context)
        with self.assertRaisesRegex(ValueError,'请使用项目侧板'):
            sample_style_rows([presenter,{**presenter,'layers':[
                {'kind':'person'},{'kind':'text','role':'body','text':'知识点正文'}]}],context)
        sample_style_rows([presenter,side,full,full],context)

    def test_title_and_body_font_choices_reach_independent_editable_layers(self):
        from production_layered_design import build_scenes, render_svg

        context={'sample_frames':[{'id':'S01','mode':'full','path':str(self.source)}],
                 'assets':{'full':str(self.source)},'fonts':{'asset-title':{},'asset-body':{}}}
        draft={'fonts':{'title':'asset-title','body':'asset-body'},'scenes':[{'start':0,'title':'字体',
               'sample_ref':'S01','visual_mode':'full','layers':[self.image,{**self.text,'role':'title'},self.text]}]}
        plan=build_scenes(self.project,self.lesson,self.timing,draft,{'full':self.source},self.folder,context=context)[0]['plan']
        svg=render_svg(plan,lambda layer:layer['path'])
        self.assertIn('font-family:DesignFontasset-title',svg)
        self.assertIn('font-family:DesignFontasset-body',svg)
        draft['fonts']['body']='not-in-project'
        with self.assertRaisesRegex(ValueError,'候选字体'):
            build_scenes(self.project,self.lesson,self.timing,draft,{'full':self.source},self.folder,context=context)

    def test_codex_receives_board_variants_optional_cuts_and_local_illustrations(self):
        from production_background_variants import add
        from production_layered_design import build_scenes,packaging_context,registered_assets,session_assets

        alt=self.folder/'alternative.png'
        Image.new('RGB',(64,36),'blue').save(alt)
        add(self.project,'full',[str(alt)],'test-full')
        add(self.project,'transition',[str(alt)],'test-transition')
        assets,_=session_assets(self.project,self.lesson,self.folder)
        context={'assets':{key:str(path) for key,path in assets.items()},**packaging_context(self.project,assets),
                 'sample_frames':[{'id':'S01','mode':'full','path':str(self.source)}]}
        full=next(key for key in assets if key.startswith('full:'))
        self.assertEqual(assets[full],alt)
        self.assertNotIn('transition',self.project['shared'])
        self.assertFalse(any(key.startswith('transition:') for key in assets))
        illustrations=self.folder/'illustrations'
        illustrations.mkdir()
        figure=illustrations/'diagram.png'
        Image.new('RGB',(40,40),'green').save(figure)
        write_json(self.folder/'lesson-context.json',context)
        draft={'scenes':[{'start':0,'title':'候选包装','sample_ref':'S01','visual_mode':'full',
               'layers':[{**self.image,'source':full},
                         {**self.image,'source':'illustration:diagram.png'}]}]}
        context['teacher_ending']=False
        plan=build_scenes(self.project,self.lesson,self.timing,draft,registered_assets(self.folder),
                          self.folder,context=context)[0]['plan']
        self.assertEqual(plan['layers'][1]['path'],str(figure))
        draft['scenes'][0]['layers'].append({**self.image,'source':'transition:any'})
        with self.assertRaisesRegex(ValueError,'Premiere 出片'):
            build_scenes(self.project,self.lesson,self.timing,draft,registered_assets(self.folder),self.folder,context=context)

    def test_codex_selects_shared_artwork_and_lesson_video_from_the_libraries(self):
        from core import MEDIA_BIN
        from production_layered_design import build_scenes, include_library_context, registered_assets
        from production_media import probe, run
        from production_nle import motion_packaging

        shared=self.folder/'shared'
        shared.mkdir()
        title_card=shared/'标题底框.png'
        Image.new('RGBA',(60,30),(10,50,100,190)).save(title_card)
        (shared/'说明.txt').write_text('包装素材说明',encoding='utf-8')
        clip=self.folder/'演示.MOV'
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-f','lavfi','-i','color=blue:size=96x54:rate=30',
             '-t','1','-c:v','libx264','-f','mov',clip],30)
        self.project['shared']['shared_library']={'path':str(shared)}
        self.lesson['assets']['library']={'path':str(clip)}
        context={'assets':{'full':str(self.source)},
                 'sample_frames':[{'id':'S01','mode':'full','path':str(self.source)}]}
        include_library_context(self.project,self.lesson,context)
        items={row['name']:row for row in context['library_files']}
        self.assertNotIn('source',items['说明.txt'])
        draft={'scenes':[{'start':0,'title':'素材试验','sample_ref':'S01','visual_mode':'full',
                          'layers':[self.image,{**self.image,'source':items[title_card.name]['source'],
                                                'w':500,'h':120,'decoration':True},self.text,
                                    {**self.image,'source':items[clip.name]['source'],'w':400,'h':250}]}]}
        write_json(self.folder/'lesson-context.json',context)
        assets=registered_assets(self.folder)
        layers=build_scenes(self.project,self.lesson,self.timing,draft,assets,self.folder,context=context)[0]['plan']['layers']
        self.assertEqual(Path(layers[1]['path']),title_card)
        self.assertEqual(Path(layers[3]['moving_asset']['path']),clip)
        with Image.open(layers[3]['path']) as poster:
            self.assertEqual(poster.size,(96,54))
        video,duration,alpha=motion_packaging(None,self.project,layers[3],self.folder,.2)
        self.assertEqual(duration,.2)
        self.assertTrue(alpha)
        self.assertEqual([stream['codec_type'] for stream in probe(video)['streams']],['video'])

    def test_teacher_ending_uses_a_full_only_sample_without_inheriting_its_cutoff(self):
        from production_layered_design import verify_teacher_ending

        context={'assets':{'background':str(self.source)},'teacher_ending':True,'reusable_namebar':True,
                 'sample_frames':[{'id':'S01','mode':'full','path':str(self.source)}]}
        full={'layers':[self.image],'visual_mode':'full','sample_ref':'S01'}
        presenter={'layers':[{'kind':'person'}],'visual_mode':'presenter','sample_ref':'S01'}
        bar={'kind':'image','source':'namebar'}
        with self.assertRaisesRegex(ValueError,'结尾需保留讲师'):
            verify_teacher_ending([full],context)
        with self.assertRaisesRegex(ValueError,'已核对的人名条'):
            verify_teacher_ending([full,presenter],context)
        presenter['layers'].append(bar)
        sample_style_rows([full,presenter],context)
        verify_teacher_ending([full,presenter],context)
        sample_style_rows([presenter,full],context)

    def test_verified_name_asset_is_required_on_top_of_first_presenter(self):
        from production_layered_design import verify_opening_namebar

        context={'reusable_namebar':True,'verified_lecturer':None}
        presenter={'kind':'person'}
        bar={'kind':'image','source':'namebar'}
        placeholder={'kind':'text','text':'讲师'}
        with self.assertRaisesRegex(ValueError,'已核对的人名条'):
            verify_opening_namebar([{'layers':[presenter,placeholder]}],context)
        with self.assertRaisesRegex(ValueError,'人物之上'):
            verify_opening_namebar([{'layers':[bar,presenter]}],context)
        verify_opening_namebar([{'layers':[presenter,bar]}],context)

    def test_codex_instruction_previews_and_adopts_only_the_current_layers(self):
        from atomic_json import read
        from production_layered_design import build_scenes
        from production_pipeline import execute_job
        folder=self.store.folder(self.project['id'])/'fixture-layer-draft'
        folder.mkdir()
        scenes=build_scenes(self.project,self.lesson,self.timing,{'scenes':[
            {'start':0,'title':'试验','layers':[self.image,self.text]}
        ]},{'full':self.source},folder)
        for scene in scenes:
            for layer in scene['plan']['layers']:
                if layer.get('path'):layer['url']='/api/production-media/test/example.png'
        self.project=self.store.mutate(self.project['id'],'fixture',lambda p:p['lessons'][0].update(scenes=scenes))
        scene=self.project['lessons'][0]['scenes'][0]
        signature=scene_signature(scene)
        response={'version':1,'task':'refine_layers','summary':'正文改成蓝色并向下移。',
                  'operations':[{'id':2,'patch':{'color':'#114499','y':250}}]}
        with patch('local_agent.invoke',return_value=response) as codex,patch(
            'production_layered_design.capture_scenes',side_effect=self.fake_captures
        ),patch.object(self.service,'_start'):
            job=self.action('task',kind='local_instruction',
                            options={'scene_id':scene['id'],'instruction':'把正文改成蓝色，再往下移 20 像素。',
                                     'expected_signature':signature})
            execute_job(self.service,job)
        codex.assert_called_once()
        self.assertEqual(codex.call_args.args[2],'refine_layers')
        self.assertEqual(codex.call_args.args[3]['regions'],self.project['regions'])
        self.assertTrue(Path(codex.call_args.args[3]['frames'][0]['path']).is_file())
        saved=self.store.load(self.project['id'])
        self.assertEqual(scene_signature(saved['lessons'][0]['scenes'][0]),signature)
        file=self.service.jobdir/(job['id']+'.json')
        write_json(file,{**read(file),'status':'done'})
        row=self.action('ai_preview',job_id=job['id'])['rows'][0]
        self.assertEqual(row['status'],'ready')
        self.assertIn('#114499',row['after_svg'])
        self.assertNotIn('layer_ops',row)
        applied=self.action('ai_apply_preview',job_id=job['id'],scene_ids=[scene['id']],
                            expected_revision=saved['revision'])
        updated=applied['lessons'][0]['scenes'][0]
        self.assertEqual(updated['plan']['layers'][0],scene['plan']['layers'][0])
        self.assertEqual(updated['plan']['layers'][1]['y'],250)
        self.assertEqual(len(updated['history']),1)
        self.assertEqual(applied['regions'],self.project['regions'])
        with self.assertRaisesRegex(ValueError,'画面已修改'):
            self.action('ai_apply_preview',job_id=job['id'],scene_ids=[scene['id']],expected_revision=applied['revision'])
        undone=self.action('undo',scene_id=scene['id'],expected_revision=applied['revision'])
        self.assertEqual(scene_signature(undone['lessons'][0]['scenes'][0]),signature)

    def test_instruction_adds_project_side_packaging_as_an_editable_layer(self):
        from atomic_json import read
        from decision_engine import digest
        from production_layered_design import build_scenes, session_folder
        from production_pipeline import execute_job

        session_id='fixture-packaging'
        folder=session_folder(self.store,self.project['id'],self.lesson['id'],session_id)
        side=folder/'layers'/'side.png'
        side.parent.mkdir(parents=True)
        Image.new('RGBA',(160,90),(40,90,150,120)).save(side)
        video=self.folder/'侧板.mov'
        video.write_bytes(b'fixture packaging video')
        write_json(folder/'lesson-context.json',{'assets':{'side':str(side)}})
        scenes=build_scenes(self.project,self.lesson,self.timing,{'scenes':[
            {'start':0,'title':'第一幕','layers':[self.image,self.text]},
            {'start':5,'title':'第二幕','layers':[self.image,self.text]}
        ]},{'full':self.source},folder)
        for scene in scenes:
            scene['plan']['layers'][0]['url']='/api/production-media/test/background'
        self.project['shared']['side']={'path':str(video)}
        self.project['regions']['side']={'confirmed':True,'x':80,'y':400,'w':450,'h':300}
        self.project['lessons'][0].update(scenes=scenes,layered_design={'id':session_id})
        self.project=self.store.save(self.project,'packaging fixture')
        scene,other=self.project['lessons'][0]['scenes']
        signature=scene_signature(scene)
        response={'version':1,'task':'refine_layers','summary':'在文字下方补上本项目侧板装饰。',
                  'operations':[{'type':'add_image','source':'side','x':200,'y':310,'w':480,'h':270,'before_id':2}]}
        with patch('local_agent.invoke',return_value=response) as codex,patch(
            'production_layered_design.capture_scenes',side_effect=self.fake_captures
        ),patch.object(self.service,'_start'):
            job=self.action('task',kind='local_instruction',
                            options={'scene_id':scene['id'],'instruction':'左边文字下面放一个包装里的侧板装饰。',
                                     'expected_signature':signature})
            execute_job(self.service,job)
        payload=codex.call_args.args[3]
        self.assertEqual(payload['packaging_images'],[{'source':'side','label':'侧板装饰','frame_index':1}])
        self.assertEqual(Path(payload['frames'][1]['path']),side)
        saved=self.store.load(self.project['id'])
        self.assertEqual(saved['lessons'][0]['scenes'],[scene,other])
        key=digest(str(side))[:16]
        self.assertEqual(self.service.media(self.project['id'],key),side)
        file=self.service.jobdir/(job['id']+'.json')
        write_json(file,{**read(file),'status':'done'})
        row=self.action('ai_preview',job_id=job['id'])['rows'][0]
        self.assertEqual(row['status'],'ready')
        self.assertNotIn(key,row['before_svg'])
        self.assertIn(key,row['after_svg'])
        self.assertNotIn('layer_ops',row)
        applied=self.action('ai_apply_preview',job_id=job['id'],scene_ids=[scene['id']],
                            expected_revision=saved['revision'])
        updated,other_saved=applied['lessons'][0]['scenes']
        self.assertEqual(other_saved,other)
        layers=updated['plan']['layers']
        self.assertEqual([layer['id'] for layer in layers],[1,3,2])
        self.assertEqual([layers[0],layers[2]],scene['plan']['layers'])
        self.assertEqual((layers[1]['kind'],layers[1]['source'],layers[1]['y']),('image','side',310))
        self.assertEqual(applied['regions'],self.project['regions'])
        undone=self.action('undo',scene_id=scene['id'],expected_revision=applied['revision'])
        self.assertEqual(scene_signature(undone['lessons'][0]['scenes'][0]),signature)

    def test_packaging_preview_rejects_undeclared_media_or_changed_file(self):
        from production_layered_design import packaging_images, patched_layers, session_folder

        session_id='fixture-packaging'
        folder=session_folder(self.store,self.project['id'],self.lesson['id'],session_id)
        self.lesson['layered_design']={'id':session_id}
        foreign=self.folder/'other.png'
        Image.new('RGB',(64,36),'blue').save(foreign)
        write_json(folder/'lesson-context.json',{'assets':{'side':str(foreign),'namebar':str(self.source)}})
        self.project['shared']['namebar']={'path':str(self.source),'contains_name_verified':False}
        self.assertEqual(packaging_images(self.store,self.project,self.lesson),{})
        scene={'plan':{'layers':[]}}
        with self.assertRaisesRegex(ValueError,'包装素材缺失或已更新'):
            patched_layers(self.store,self.project,self.lesson,scene,[
                {'type':'add_image','source':'side','x':100,'y':100,'w':160,'h':90,'fingerprint':fingerprint(foreign)}
            ])
        write_json(folder/'lesson-context.json',{'assets':{'side':str(self.source)}})
        stamp=fingerprint(self.source)
        Image.new('RGB',(128,72),'black').save(self.source)
        with self.assertRaisesRegex(ValueError,'包装素材缺失或已更新'):
            patched_layers(self.store,self.project,self.lesson,scene,[
                {'type':'add_image','source':'side','x':100,'y':100,'w':160,'h':90,'fingerprint':stamp}
            ])

    def test_render_contract_keeps_confirmed_box(self):
        layer=copy.deepcopy(self.text)
        layer['x']=180
        self.assertIn('已确认的正文安全框',validate_layers(self.project,[layer])[0])
        self.assertEqual(validate_layers(self.project,[self.text]),[])


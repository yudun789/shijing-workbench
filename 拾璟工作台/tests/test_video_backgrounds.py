import copy,json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import MEDIA_BIN
from production_media import fingerprint,run,probe
from production_backgrounds import motion,make_motion_asset,segment_command,background_track
from production_render import _poster,prepare_pages,compose
from production_asset_imports import EXTENSIONS,AssetImports
from production_service import ProductionService
from test_project_layout_rules import fixture
from decision_engine import FONT

class VideoBackgroundTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录',prefix='motion-background-test-');self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def test_both_background_roles_accept_video_through_real_import_service(self):
        service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.root);d=fixture();d['lessons'][0]['assets']={};service.store.save(d,'fixture');manager=AssetImports(service)
        for role in ('full','person_background'):
            self.assertIn('.mp4',EXTENSIONS[role]);self.assertIn('.mov',EXTENSIONS[role]);t=manager.start({'project_id':'abc','lesson_id':'lesson','role':role,'files':[{'name':'视频底板.mov','size':3}]})['upload_id'];manager.chunk(t,0,0,b'abc');manager.finish(t)
            saved=service.store.load('abc')['shared'][role];self.assertEqual(Path(saved['path']).suffix,'.mov');self.assertEqual(saved['display_name'],'视频底板.mov')
        if service.worker:service.worker.join(2)
    def test_motion_segment_uses_looped_video_below_text_and_original_voice_only(self):
        states=[{'path':'first.png','time':0},{'path':'second.png','time':1}];cmd=[str(v) for v in segment_command('rough.mp4',4,2,states,'out.mkv','full.mov')];graph=cmd[cmd.index('-filter_complex')+1]
        self.assertIn('-stream_loop',cmd);self.assertIn('[plate][2:v]',graph);self.assertIn('[v0][3:v]',graph);self.assertIn('0:a:0',cmd);self.assertNotIn('1:a:0',cmd)
        plain=[str(v) for v in segment_command('rough.mp4',0,2,states,'out.mkv')];self.assertNotIn('-stream_loop',plain)
    def test_capture_is_transparent_for_motion_and_static_for_image(self):
        d=fixture();l=d['lessons'][0];l['scenes']=l['scenes'][:1];d['shared'].update(font={'path':str(FONT)},full={'path':str(self.root/'plate.mov')},side={'path':str(self.root/'side.png')});Image.new('RGB',(2,2),'white').save(self.root/'side.png')
        def poster(src,t,out):Image.new('RGB',(2,2),'white').save(out);return out
        for name,moving in [('video',True),('image',False)]:
            work=self.root/name;work.mkdir();d['shared']['full']['path']=str(self.root/('plate.mov' if moving else 'side.png'))
            with patch('production_render._poster',side_effect=poster),patch('production_render.run'):
                prepare_pages(None,d,l,work)
            text=(work/'scenes/T01-capture.html').read_text(encoding='utf-8');self.assertEqual('../assets/T01-full.png' in text,not moving)
    def test_editable_background_uses_video_and_static_projects_keep_images(self):
        self.assertIn('<video',background_track('full',3,8,True));self.assertIn('muted',background_track('full',3,8,True));self.assertIn('full-motion.mp4#t=0,8',background_track('full',3,8,True));self.assertIn('<img',background_track('full',3,8,False));self.assertEqual(background_track('side',0,5,True),'')

class MotionRenderVerification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录',prefix='motion-render-');cls.root=Path(cls.temp.name);cls.bg=cls.root/'short-background.mp4';cls.rough=cls.root/'voice.mp4'
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi','-i','color=c=red:s=320x180:r=30:d=0.25[r];color=c=blue:s=320x180:r=30:d=0.25[b];[r][b]concat=n=2:v=1:a=0','-f','lavfi','-i','sine=frequency=880:sample_rate=48000','-t',.533333,'-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',cls.bg])
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi','-i','color=c=black:s=320x180:r=30:d=1.2','-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t',1.2,'-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',cls.rough])
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def pixel(self,path,at):
        raw=run([MEDIA_BIN/'ffmpeg.exe','-v','error','-ss',at,'-i',path,'-vf','scale=2:2','-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','pipe:1']);return np.frombuffer(raw,dtype=np.uint8).reshape(2,2,3)[1,1].astype(float)
    def test_short_video_poster_is_valid_even_when_requested_at_five_seconds(self):
        target=self.root/'poster.png';_poster(self.bg,5,target)
        with Image.open(target) as image:self.assertEqual(image.size,(320,180))
    def test_real_motion_loop_transparent_overlay_and_voice_survive(self):
        overlay=self.root/'text.png';Image.new('RGBA',(1920,1080),(0,0,0,0)).save(overlay);out=self.root/'full-scene.mkv'
        run(segment_command(self.rough,0,1.2,[{'path':str(overlay),'time':0}],out,self.bg,encoder='libx264'))
        first=self.pixel(out,.1);second=self.pixel(out,.35);looped=self.pixel(out,.7)
        self.assertGreater(first[0],first[2]+100);self.assertGreater(second[2],second[0]+100);self.assertGreater(looped[0],looped[2]+100)
        audio=np.frombuffer(run([MEDIA_BIN/'ffmpeg.exe','-v','error','-i',out,'-map','0:a:0','-ac','1','-ar','48000','-f','f32le','pipe:1']),dtype='<f4');frequency=np.fft.rfftfreq(len(audio),1/48000)[np.argmax(abs(np.fft.rfft(audio)))];self.assertLess(abs(frequency-440),4)
        info=probe(out);v=next(s for s in info['streams'] if s['codec_type']=='video');self.assertEqual((v['width'],v['height']),(1920,1080));self.assertAlmostEqual(info['duration'],1.2,delta=.04)
    def test_editable_motion_asset_is_extended_and_has_no_audio(self):
        out=make_motion_asset(self.bg,self.root/'editable-motion.mp4',1.2,encoder='libx264');info=probe(out);self.assertAlmostEqual(info['duration'],1.2,delta=.04);self.assertFalse(any(s['codec_type']=='audio' for s in info['streams']));self.assertGreater(self.pixel(out,.35)[2],150)
    def test_presenter_composition_really_loops_video_background(self):
        d=fixture();l=d['lessons'][0];l.update(assets={'main_video':{'path':str(self.rough)}},selected_audio={'path':str(self.rough),'stream_index':1,'channel':'stereo'},sync_confirmed=True,cut_reviewed=True,cuts=[],av_offset=0,scenes=[],source_words=[],words=[])
        d['shared']['person_background'] = {'path': str(self.bg)}
        l.update(keying={'color': '0x000000', 'similarity': .05, 'blend': .01, 'x': 0, 'y': 0},
                 keying_source=fingerprint(self.rough))
        l['assets']['main_video']['fingerprint'] = l['keying_source']
        def cpu_run(args,*a,**kw):
            args=list(args)
            if 'h264_nvenc' in args:
                args[args.index('h264_nvenc')]='libx264';args[args.index('p4')]='fast';args[args.index('-cq')]='-crf'
            return run(args,*a,**kw)
        service=SimpleNamespace(store=SimpleNamespace(mutate=lambda *args:None));work=self.root/'presenter';work.mkdir(exist_ok=True)
        with patch('production_render.material_issues',return_value=[]),patch('production_render.run',side_effect=cpu_run):result=compose(service,d,l,work,lambda *a:None)
        out=result['composition']['path'];self.assertGreater(self.pixel(out,.1)[0],150);self.assertGreater(self.pixel(out,.35)[2],150);self.assertGreater(self.pixel(out,.7)[0],150)
    def test_person_variant_preview_and_render_really_use_selected_blue_background(self):
        from production_background_variants import add,options,manually_choose,frame_preview,person_clip
        d=fixture();l=d['lessons'][0];blue=self.root/'blue.png';Image.new('RGB',(320,180),'blue').save(blue);d['shared']['person_background']={'path':str(self.bg),'fingerprint':fingerprint(self.bg)};add(d,'person_background',[str(blue)],'test')
        l.update(assets={'main_video':{'path':str(self.rough)}},selected_audio={'path':str(self.rough),'stream_index':1,'channel':'stereo'},sync_confirmed=True,cut_reviewed=True,cuts=[],av_offset=0,duration=1.2,source_words=[],words=[],composition={'path':str(self.rough),'background_identity':fingerprint(self.bg)},kept_spans=[{'source_start':0,'source_end':1.2,'output_start':0,'output_end':1.2}])
        l.update(keying={'color': '0x000000', 'similarity': .05, 'blend': .01, 'x': 0, 'y': 0},
                 keying_source=fingerprint(self.rough))
        l['assets']['main_video']['fingerprint'] = l['keying_source']
        scene = l['scenes'][0]
        scene['plan']['scene'].update(start=.2, end=.8)
        manually_choose(d, scene['plan'], 'person_background', options(d, 'person_background')[1]['id'])
        preview=frame_preview(d,l,scene['plan'],self.root/'variant-preview.png')
        with Image.open(preview) as image:self.assertGreater(image.convert('RGB').getpixel((1000,500))[2],150)
        def cpu_run(args,*a,**kw):
            args=list(args)
            if 'h264_nvenc' in args:args[args.index('h264_nvenc')]='libx264'
            if 'p4' in args:args[args.index('p4')]='fast'
            if '-cq' in args:args[args.index('-cq')]='-crf'
            return run(args,*a,**kw)
        service=SimpleNamespace(store=SimpleNamespace(mutate=lambda *args:None))
        with patch('production_render.material_issues',return_value=[]),patch('production_render.run',side_effect=cpu_run):path,start=person_clip(service,d,l,scene,self.root/'variant-clip',lambda *a:None)
        self.assertEqual(start,0);self.assertAlmostEqual(probe(path)['duration'],.6,delta=.04);self.assertGreater(self.pixel(path,.1)[2],150)

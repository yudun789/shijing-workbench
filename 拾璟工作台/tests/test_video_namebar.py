import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from PIL import Image

from core import MEDIA_BIN
from decision_engine import FONT,render_plan_svg
from production_asset_imports import AssetImports,CHUNK
from production_backgrounds import segment_command
from production_media import probe,run
from production_namebars import input_args,prepare_overlay
from production_render import prepare_pages
from production_service import ProductionService
from test_project_layout_rules import fixture

class VideoNamebarTests(unittest.TestCase):
    def test_transparent_namebar_is_imported_verified_and_played_once_without_its_audio(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as temp:
            root=Path(temp);ffmpeg=MEDIA_BIN/'ffmpeg.exe'
            for i,color in enumerate(('red','blue')):
                frame=Image.new('RGBA',(320,80))
                frame.paste(color,(80,10,240,70));frame.save(root/f'bar{i}.png')
            source=root/'透明人名条.mov'
            run([ffmpeg,'-v','error','-y','-framerate',4,'-i',root/'bar%d.png','-f','lavfi','-i',
                 'sine=frequency=880:sample_rate=48000','-t',.5,'-c:v','qtrle','-c:a','pcm_s16le',source])
            service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),root/'data')
            d=fixture();l=d['lessons'][0];l.update(assets={},scenes=l['scenes'][:1]);s=l['scenes'][0]
            s['plan'].update(mode='presenter',layout=None,namebar={'required':True});s['plan']['scene']['end']=1
            plate=root/'plate.png';Image.new('RGB',(32,32)).save(plate)
            d['shared'].update(side={'path':str(plate)},full={'path':str(plate)},font={'path':str(FONT)})
            service.store.save(d,'fixture')
            upload=AssetImports(service);payload=source.read_bytes()
            token=upload.start({'project_id':'abc','lesson_id':'lesson','role':'namebar','files':[{'name':source.name,'size':len(payload)}]})['upload_id']
            for offset in range(0,len(payload),CHUNK):upload.chunk(token,0,offset,payload[offset:offset+CHUNK])
            upload.finish(token)
            d=service.store.load('abc')
            self.assertEqual(d['lessons'][0]['scenes'][0]['plan']['namebar']['status'],'needs_information')
            with Image.open(d['shared']['namebar']['motion']['poster']['path']) as poster:
                self.assertEqual(poster.convert('RGBA').getpixel((0,0))[3],0)
            verified = {'action': 'instructor', 'project_id': 'abc', 'lesson_id': 'lesson', 'namebar_verified': True}
            d = service.action(verified)
            plan = d['lessons'][0]['scenes'][0]['plan']
            self.assertTrue(plan['namebar']['video'])
            self.assertIn('width="320" height="80"', render_plan_svg(plan))
            self.assertTrue(any(row['field'] == 'namebar.asset_box' and row['source'] == 'fallback'
                                for row in plan['fallbacks']))

            placement = {'x': 180, 'y': 860, 'w': 780, 'h': 120}
            service.store.mutate('abc', 'fixture-placement',
                                 lambda project: project['shared']['namebar'].update(asset_box=placement))
            d = service.action(verified)
            l = d['lessons'][0]
            plan = l['scenes'][0]['plan']
            self.assertTrue(plan['namebar']['video'])
            self.assertEqual(plan['namebar']['asset_box'], placement)
            self.assertIn('x="180" y="860" width="780" height="120"', render_plan_svg(plan))
            work=root/'delivery';work.mkdir()
            with patch('production_render.run'):prepare_pages(service,d,l,work)
            self.assertNotIn('id="namebar"',(work/'scenes/T01-capture.html').read_text(encoding='utf-8'))
            bar=work/'assets'/plan['background_media']['namebar']['file']
            self.assertAlmostEqual(probe(bar)['duration'],.5,places=2)
            self.assertEqual([s['codec_type'] for s in probe(bar)['streams']],['video'])
            webm=prepare_overlay(plan['namebar'],work/'assets',1,'webm')
            alpha=run([ffmpeg,'-v','error',*input_args(work/'assets'/webm['file'],'vp9'),'-vf',
                       'crop=2:2:0:0,format=rgba','-frames:v',1,'-f','rawvideo','pipe:1'])
            self.assertEqual(alpha[3],0)
            rough=root/'voice.mp4'
            run([ffmpeg,'-v','error','-y','-f','lavfi','-i','color=c=green:s=1920x1080:r=30:d=1','-f','lavfi','-i',
                 'sine=frequency=440:sample_rate=48000','-t',1,'-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',rough])
            out=root/'opening.mkv'
            run(segment_command(rough,0,1,[],out,encoder='libx264',namebar=bar))
            def pixel(at,x,y):
                rgb=run([ffmpeg,'-v','error','-ss',at,'-i',out,'-vf',f'crop=2:2:{x}:{y},format=rgb24',
                         '-frames:v',1,'-f','rawvideo','pipe:1'])
                return tuple(rgb[:3])
            self.assertGreater(pixel(.10,570,920)[0],180)
            self.assertGreater(pixel(.35,570,920)[2],180)
            self.assertGreater(pixel(.10,30,30)[1],80)
            self.assertGreater(pixel(.75,570,920)[1],80)
            audio=np.frombuffer(run([ffmpeg,'-v','error','-i',out,'-vn','-ac',1,'-ar',48000,'-f','f32le','pipe:1']),dtype='<f4')
            peak=np.fft.rfftfreq(len(audio),1/48000)[np.argmax(np.abs(np.fft.rfft(audio)))]
            self.assertAlmostEqual(peak,440,delta=3)

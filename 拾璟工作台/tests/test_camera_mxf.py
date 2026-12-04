import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from core import MEDIA_BIN
from decision_engine import digest
from production_asset_imports import AssetImports, CAMERA_VIDEO, EXTENSIONS
from production_media import audition, probe, run
from production_nle import unkeyed_source
from production_service import ProductionService
from test_project_layout_rules import fixture


class CameraMxfTests(unittest.TestCase):
    def test_only_camera_roles_accept_mxf(self):
        self.assertIn('.mxf', CAMERA_VIDEO)
        for role in ('main_video', 'side_video'):
            self.assertIn('.mxf', EXTENSIONS[role])
        for role in ('intro', 'outro', 'sample', 'namebar', 'full', 'side'):
            self.assertNotIn('.mxf', EXTENSIONS[role])
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as folder:
            service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),Path(folder)/'data')
            project=fixture();project['lessons'][0]['assets']={};service.store.save(project,'fixture')
            imports=AssetImports(service)
            for role in ('intro','outro','sample','namebar','full','side'):
                with self.subTest(role=role),self.assertRaises(ValueError):
                    imports.start({'project_id':'abc','lesson_id':'lesson','role':role,'files':[{'name':'wrong.mxf','size':1}]})
            if service.worker:service.worker.join(2)

    def test_real_mxf_upload_media_probe_audition_and_unkeyed_source(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录') as folder:
            root=Path(folder)
            original=root/'camera.MXF'
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi','-i','testsrc=size=160x90:rate=30',
                 '-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t','0.5',
                 '-c:v','mpeg2video','-pix_fmt','yuv422p','-c:a','pcm_s16le','-f','mxf',original])
            service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),root/'data')
            project=fixture();project['lessons'][0]['assets']={};service.store.save(project,'fixture')
            imports=AssetImports(service)
            payload=original.read_bytes()
            for role,name in (('main_video','main.MXF'),('side_video','side.mxf')):
                token=imports.start({'project_id':'abc','lesson_id':'lesson','role':role,'files':[{'name':name,'size':len(payload)}]})['upload_id']
                imports.chunk(token,0,0,payload)
                imports.finish(token)
                saved=service.store.load('abc')['lessons'][0]['assets'][role]['path']
                self.assertEqual(service.media('abc',digest(saved)[:16]),Path(saved))
                info=probe(saved)
                self.assertTrue(any(stream['codec_type']=='video' for stream in info['streams']))
                stream=next(s for s in info['streams'] if s['codec_type']=='audio')
                preview=root/(role+'.wav')
                audition(saved,stream['index'],'stereo',preview,start=0,duration=.3,info=info)
                self.assertTrue(preview.is_file())
            lesson=service.store.load('abc')['lessons'][0]
            out=unkeyed_source(lesson,root,lambda *_:None)
            self.assertTrue(out.is_file())
            self.assertTrue(any(stream['codec_type']=='video' for stream in probe(out)['streams']))
            if service.worker:service.worker.join(2)

    def test_frontend_extensions_restrict_mxf_to_camera_roles(self):
        import json
        import shutil
        import subprocess
        node = shutil.which('node')
        if not node:
            self.skipTest('Node runtime unavailable')
        assets_js = Path(__file__).resolve().parents[1] / 'web' / 'production_assets.js'
        script = (
            'const fs=require("fs"),vm=require("vm");'
            'const ctx={window:{addEventListener:()=>{}}};'
            'vm.createContext(ctx);'
            f'vm.runInContext(fs.readFileSync({json.dumps(str(assets_js))},"utf8"),ctx);'
            'console.log(JSON.stringify({'
            'main:ctx.extensionsFor("main_video"),'
            'side:ctx.extensionsFor("side_video"),'
            'intro:ctx.extensionsFor("intro"),'
            'acceptMain:ctx.assetAccept("main_video"),'
            'teacher:ctx.extensionsFor("teacher_namebar")'
            '}));'
        )
        result = subprocess.run([node, '-e', script], capture_output=True, text=True, check=True)
        parsed = json.loads(result.stdout)
        self.assertIn('mxf', parsed['main'])
        self.assertIn('mxf', parsed['side'])
        self.assertIn('.mxf', parsed['acceptMain'])
        self.assertNotIn('mxf', parsed['intro'])
        self.assertIn('png', parsed['teacher'])
        self.assertIn('mov', parsed['teacher'])

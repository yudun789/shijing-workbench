import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from PIL import Image

from codex_agent_adapter import build_command
from core import MEDIA_BIN
from production_agent_flow import rough_timing
from production_media import fingerprint, run
from production_nle import export_nle
from production_service import ProductionService
from test_project_layout_rules import fixture
from test_review_layout_pptimg import side_fixture


class PremiereAgentFlowTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def test_retry_reuses_identical_media_when_premiere_locks_destination(self):
        target=self.folder/'frame.png'
        def render(color):
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi','-i',
                 f'color=c={color}:s=16x16:d=1','-frames:v','1',target],30)
        render('green')
        original=target.read_bytes()
        replace=Path.replace
        def locked(source,destination):
            if Path(destination)==target:
                raise PermissionError(5,'Access denied',str(destination))
            return replace(source,destination)
        with patch.object(Path,'replace',locked):
            render('green')
            self.assertEqual(target.read_bytes(),original)
            self.assertFalse(list(self.folder.glob('frame.partial-*.png')))
            with self.assertRaisesRegex(ValueError,'内容不同'):
                render('red')
        self.assertEqual(target.read_bytes(),original)
        self.assertEqual(len(list(self.folder.glob('frame.partial-*.png'))),1)

    def test_cli_arguments_follow_configured_model_and_effort(self):
        from agent_routing import required_route, save_settings
        saved = {'backend': 'codex', 'model': 'fixture-vision', 'reasoning_effort': 'xhigh'}
        save_settings(self.folder, {'routes': {'analysis': saved, 'design': None}, 'expected_revision': 0})
        selection = required_route('first_sample', self.folder)
        command = build_command('codex.exe', 'answer.txt', ['reference.png'], selection=selection)
        self.assertEqual(command[command.index('--model') + 1], saved['model'])
        self.assertIn('model_reasoning_effort="' + saved['reasoning_effort'] + '"', command)

    def test_retry_reuses_only_matching_preliminary_keying(self):
        from production_premiere import calibrated_keying

        project={'shared':{'sample':{'path':'sample.mp4'},'person_background':{'path':'plate.png'}}}
        lesson={'assets':{'main_video':{'path':'original.mov'}},'cuts':[]}
        video={'width':1920,'height':1080}
        settings={'method':'chromakey','color':'0x21a434','crop':[600,0,760,1080],
                  'scale':1,'x':1000,'y':0}
        progress=lambda *args:None
        with patch('production_agent_keying.calibrate',return_value=(settings,{'approved':True})) as run_keying:
            first=calibrated_keying(project,lesson,video,self.folder,progress)
            self.assertEqual(calibrated_keying(project,lesson,video,self.folder,progress),first)
            run_keying.assert_called_once()
            lesson['assets']['main_video']['path']='reshoot.mov'
            calibrated_keying(project,lesson,video,self.folder,progress)
            self.assertEqual(run_keying.call_count,2)

    def test_new_agent_draft_cannot_use_the_old_background_design_job(self):
        with patch.object(ProductionService, '_start'):
            service = ProductionService(SimpleNamespace(), SimpleNamespace(), SimpleNamespace(), self.folder / 'data')
        project = fixture()
        project['workflow_version'] = 2
        project = service.store.save(project, 'fixture')
        with self.assertRaisesRegex(ValueError, '准备本课 Codex 会话'):
            service.queue(project['id'], project['lessons'][0]['id'], 'design')
        self.assertFalse(service.jobs())

    def test_premiere_export_has_unkeyed_source_and_separate_art(self):
        project, lesson, side = side_fixture()
        from decision_engine import FONT
        project['shared']['font'] = {'path': str(FONT)}
        project['workflow_version'] = 2
        project['output'] = {'denoise': False, 'loudness': -16}
        lesson['composition'] = None
        work = self.folder / 'export'
        work.mkdir()
        source = self.folder / 'source-25fps.mp4'
        raw_args = [MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi']
        run([*raw_args,'-i','color=lime:size=320x180:rate=25:duration=4','-c:v','libx264',source],30)
        bumper = self.folder / 'bumper.mp4'
        run([*raw_args,'-i','color=black:size=320x180:rate=24:duration=1','-c:v','libx264',bumper],30)
        sound = self.folder / 'rough.wav'
        run([*raw_args,'-i','sine=frequency=350:duration=3','-c:a','pcm_s16le',sound],30)
        background = self.folder / 'board.png'
        Image.new('RGB',(1920,1080),'white').save(background)
        project['shared'].update({r:{'path':str(background)} for r in ('person_background','side','full')})
        project['shared'].update({r:{'path':str(bumper)} for r in ('intro','outro')})
        lesson.update(assets={'main_video':{'path':str(source)}}, rough_audio={'path':str(sound)},
                      cuts=[{'enabled':True,'start':1,'end':2}], source_words=[{'text':'测试','start':0,'end':.8}])
        lesson.update(rough_timing(lesson,4))
        side['plan']['scene'].update(start=0,end=2)
        full = fixture()['lessons'][0]['scenes'][0]
        full['id']='T-full'
        full['plan']['scene'].update(id=full['id'],start=2,end=3)
        lesson['scenes']=[side,full]
        with patch('production_background_variants.person_clip',side_effect=AssertionError('old keying path')):
            artifact = export_nle(None,project,lesson,work,lambda *args:None)
        self.assertTrue(artifact['premiere_finishing'])
        with ZipFile(artifact['path']) as package:
            names = package.namelist()
            self.assertIn('正机位-未抠像.mp4',names)
            self.assertIn('program-audio.wav',names)
            self.assertIn('字幕.srt', names)
            xml = ElementTree.fromstring(package.read('Premiere.xml'))
        tracks=xml.findall('./sequence/media/video/track')
        self.assertEqual(len(tracks),4)
        self.assertEqual(len(tracks[1].findall('clipitem')),2)
        raw_clips=tracks[2].findall('clipitem')
        self.assertEqual([(clip.findtext('start'),clip.findtext('in'),clip.findtext('out')) for clip in raw_clips],
                         [('30','0','30'),('60','60','90')])
        self.assertEqual(len(tracks[3].findall('clipitem')),2)
        self.assertTrue(all(c.findtext('alphatype')=='straight' for c in tracks[3].findall('clipitem')))
        ffmpeg = MEDIA_BIN/'ffmpeg.exe'
        rgba=run([ffmpeg,'-v','error','-i',work/'正机位-未抠像.mp4','-vf','scale=1:1','-frames:v','1',
                  '-pix_fmt','rgb24','-f','rawvideo','pipe:1'],30)
        self.assertGreater(rgba[1],180)
        self.assertLess(rgba[0],60)
        self.assertLess(rgba[2],60)

    def test_layered_premiere_export_preserves_stacking_and_raw_cuts(self):
        project, lesson, _ = side_fixture()
        project['workflow_version'] = 2
        project['output'] = {'denoise': False, 'loudness': -16}
        work = self.folder / 'layered-export'
        work.mkdir()
        ffmpeg=MEDIA_BIN/'ffmpeg.exe'
        source=self.folder/'camera.mp4'
        bumper=self.folder/'bumper.mp4'
        sound=self.folder/'rough.wav'
        run([ffmpeg,'-v','error','-y','-f','lavfi','-i','color=lime:size=320x180:rate=25:duration=4',
             '-c:v','libx264',source],30)
        run([ffmpeg,'-v','error','-y','-f','lavfi','-i','color=black:size=320x180:rate=24:duration=1',
             '-c:v','libx264',bumper],30)
        run([ffmpeg,'-v','error','-y','-f','lavfi','-i','sine=frequency=350:duration=4',sound],30)
        picture=self.folder/'board.png'
        Image.new('RGB',(64,36),'blue').save(picture)
        project['shared'].update({r:{'path':str(bumper)} for r in ('intro','outro')})
        lesson.update(assets={'main_video':{'path':str(source)}},rough_audio={'path':str(sound)},
                      cuts=[{'enabled':True,'start':1,'end':2}],source_words=[{'text':'试验','start':0,'end':.8}],
                      selected_audio={'path':str(sound),'stream_index':0,'channel':'stereo'},
                      composition=None,layered_design={'id':'test-layered'})
        lesson.update(rough_timing(lesson,4))
        plate={'id':1,'kind':'image','source':'background','path':str(picture),'fingerprint':fingerprint(picture),
               'x':0,'y':0,'w':1920,'h':1080,'opacity':1}
        person={'id':2,'kind':'person','source':'person','x':960,'y':0,'w':960,'h':1080,'opacity':1}
        title={'id':3,'kind':'text','text':'独立文字层','role':'title','x':10,'y':10,'w':600,'h':70,'opacity':1,
               'size':42,'line_height':1.1,'color':'#ffffff','align':'left','weight':500}
        decoration={'id':4,'kind':'rect','x':80,'y':85,'w':40,'h':20,'opacity':1,'color':'#ff0000','radius':0}
        lesson['scenes']=[
            {'id':'L01','plan':{'mode':'layered','scene':{'start':0,'end':2,'title':'讲师'},'layers':[plate,person,decoration,title]}},
            {'id':'L02','plan':{'mode':'layered','scene':{'start':2,'end':3,'title':'内容'},'layers':[plate,decoration,title]}},
        ]
        with patch('production_render.prepare_pages',side_effect=AssertionError('legacy renderer')),patch(
             'production_layered_design.presenter_png',side_effect=AssertionError('export must retain the green screen')):
            artifact=export_nle(None,project,lesson,work,lambda *args:None,sequence_version=2)
        self.assertTrue(artifact['layered_timeline'])
        from production_media import probe
        self.assertAlmostEqual(probe(work/'讲师完整收音.wav')['duration'],4,places=3)
        with ZipFile(artifact['path']) as package:
            names=package.namelist()
            self.assertEqual(len([n for n in names if n.startswith('图层/')]),2)
            self.assertIn('字幕.srt',names)
            self.assertIn('正机位-未抠像.mp4',names)
            xml=ElementTree.fromstring(package.read('Premiere.xml'))
        tracks=xml.findall('./sequence/media/video/track')
        self.assertEqual(len(tracks),4)
        self.assertEqual(len(tracks[1].findall('clipitem')),1)
        raw=tracks[2].findall('clipitem')
        self.assertEqual([(c.findtext('start'),c.findtext('in'),c.findtext('out')) for c in raw],
                         [('30','0','60'),('90','60','90')])
        self.assertEqual(raw[1].findtext('enabled'),'FALSE')
        self.assertIsNotNone(raw[0].find('filter/effect/parameter/value/horiz'))
        nest=raw[0].find('sequence')
        self.assertEqual(xml.findtext('./sequence/name'),f'{project["name"]} · {lesson["name"]}-V2')
        self.assertEqual(nest.findtext('name'),'讲师 · 整课粗剪-V2')
        self.assertEqual([(c.findtext('in'),c.findtext('out')) for c in nest.findall('./media/video/track/clipitem')],
                         [('0','30'),('60','120')])
        self.assertEqual([c.findtext('in') for c in nest.findall('./media/audio/track/clipitem')],['0','60'])
        self.assertEqual(nest.findall('marker')[1].findtext('in'),'30')
        self.assertEqual([c.findtext('alphatype') for c in tracks[3].findall('clipitem')],['straight','straight'])
        from atomic_json import read
        manifest=read(work/'nle-task.json')['timeline']
        self.assertEqual(manifest['sequenceVersion'],2)
        self.assertTrue(all(s['name'].endswith('-V2') for s in manifest['nestedSequences']))
        self.assertEqual([c['layer_ids'] for c in manifest['video'][3]['clips']],[[4,3],[4,3]])
        with Image.open(next(p for p in (work/'图层').glob('*.png')
                             if p.name in tracks[3].findtext('clipitem/file/name'))) as overlay:
            self.assertEqual(overlay.mode,'RGBA')
            self.assertEqual(overlay.getpixel((0,0))[3],0)
            self.assertEqual(overlay.getpixel((100,90)),(255,0,0,255))

    def test_workbench_delivery_keeps_native_video_and_wraps_pcm_audio_for_browser(self):
        from production_premiere import browser_movie

        source=self.folder/'native.mov'
        output=self.folder/'delivery.mp4'
        ffmpeg=MEDIA_BIN/'ffmpeg.exe'
        run([ffmpeg,'-v','error','-y','-f','lavfi','-i','color=blue:size=64x36:rate=30:duration=1',
             '-f','lavfi','-i','sine=frequency=330:duration=1',
             '-c:v','libx264','-c:a','pcm_s24le',source],30)
        info=browser_movie(source,output,1)
        self.assertEqual({item['codec_name'] for item in info['streams']},{'h264','aac'})
        def bitstream(path):
            return run([ffmpeg,'-v','error','-i',path,'-map','0:v:0','-c:v','copy','-f','h264','pipe:1'],10)
        self.assertEqual(bitstream(source),bitstream(output))

    def test_premiere_project_versions_are_per_lesson_and_include_legacy_deliveries(self):
        from production_premiere import next_premiere_version

        lesson={'artifacts':[]}
        self.assertEqual(next_premiere_version(lesson),1)
        lesson['artifacts']=[
            {'kind':'premiere_video','pr_project':{'path':str(self.folder/'课节.prproj')}},
            {'kind':'premiere_video','pr_project':{'path':str(self.folder/'课节-V2.prproj')}},
            {'kind':'nle_project','path':'unrelated'},
        ]
        self.assertEqual(next_premiere_version(lesson),3)
        lesson['artifacts'].append({'kind':'premiere_video','pr_project':{'path':str(self.folder/'课节-V7.prproj')}})
        self.assertEqual(next_premiere_version(lesson),8)
        self.assertEqual(next_premiere_version(lesson,['课节-V9.prproj','未编号.prproj']),10)

    def test_resuming_approved_native_render_does_not_reopen_premiere(self):
        from decision_service import write_json
        from production_premiere import produce
        from production_store import current_design_signature

        project,lesson,_=side_fixture()
        work=self.folder/'resume'
        saved=work/'premiere-saved'
        saved.mkdir(parents=True)
        movie=saved/'Premiere原生渲染.mp4'
        movie.write_bytes(b'already written by Premiere')
        (saved/'课节.prproj').write_bytes(b'already saved')
        srt=self.folder/'source.srt'
        srt.write_text('字幕',encoding='utf-8')
        write_json(saved/'premiere-task.json',{'timeline':{'durationFrames':90},'matte':{'pedestal':45}})
        write_json(saved/'premiere-ready.json',{
            'design_signature':current_design_signature(lesson),'presenter_clips':1,
            'review':{'model':'fixture','checks':[]},'subtitle_path':str(srt),
        })
        with patch('production_premiere.run') as mcp,patch('production_premiere.await_movie') as ready,patch(
             'production_premiere.browser_movie',return_value={'duration':3}) as delivery:
            result=produce(None,project,lesson,work,lambda *args:None)
        mcp.assert_not_called()
        self.assertEqual(ready.call_args.args[:2],(movie,3))
        delivery.assert_called_once_with(movie,saved/'成片.mp4',3)
        self.assertEqual(result['kind'],'premiere_video')
        self.assertEqual(result['presenter_clips'],1)
        self.assertEqual((saved/'字幕.srt').read_text(encoding='utf-8'),'字幕')

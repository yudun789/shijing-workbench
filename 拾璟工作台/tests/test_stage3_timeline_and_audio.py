"""Stage 3A regression tests with synthetic media and a local Premiere donor."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from atomic_json import read
from core import MEDIA_BIN
from production_approved_timeline import build_audio_plan
from production_asset_registry import (classify_source, is_packaging_source, is_teaching_source,
                                       pr_bitmap_reason, source_role)
from production_layered_design import checked_layer, validate_layers
from production_media import fingerprint, run, sha
from production_nle import export_nle
from production_offline_movie import probe_nvenc_support, render_offline_movie
from production_premiere_offline import NativeTimeline, produce_offline, verify_native_timeline
from production_store import current_design_signature
from production_storyboard_p1 import teaching_layers


def quiet(*args):
    pass


class ApprovedEffectsTests(unittest.TestCase):
    def test_frame_validation_and_grouped_differences(self):
        from production_approved_timeline import build_approved_timeline, summarize_known_differences
        timing = dict(fps=30, body_offset_frames=0, total_frames=60, body_frames=60)
        row = dict(scene_id='B', layer_id=1, match_name='Custom Wipe', category='third_party',
                   edge='head', start_frame=3, end_frame=15, frames=12)
        def snapshot(**kwargs):
            return build_approved_timeline({'kept_spans':[]}, version=1, audio_plan=timing,
                                           encoder={}, objects=[], **kwargs)
        approved = snapshot(transitions=[row,dict(row,scene_id='A'),row])
        diff, = approved['known_differences']
        self.assertEqual((diff['count'],diff['scenes']),(3,['A','B']))
        for change in [dict(start_frame=-1), dict(start_frame=True), dict(end_frame=3),
                       dict(frames=11), dict(end_frame=61,frames=58), dict(start_frame=3.0)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                snapshot(transitions=[dict(row,**change)])
        curve = dict(row,match_name='AE.ADBE Motion',category='builtin',parameter_id='99',
                     keyframes=[dict(frame=3,value=1),dict(frame=15,value=2)])
        self.assertEqual(summarize_known_differences([], [curve])[0]['approximation'], 'static_parameter')
        with self.assertRaises(ValueError):
            snapshot(animations=[dict(curve,keyframes=list(reversed(curve['keyframes'])))])

    def test_segment_cache_uses_local_effects_only(self):
        from production_offline_movie import _render_segment
        from unittest.mock import Mock
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            cache = Mock()
            layer = dict(id='image',kind='image',path='test.png')
            row = dict(scene_id='A',layer_id='image',start_frame=0,end_frame=10)
            def key(effect):
                _render_segment([(layer,0,30)],None,None,folder,folder,1,0,10,0,'A',
                                dict(transitions=[effect]),{},30,cache=cache)
                return cache.get.call_args.args[1]
            self.assertEqual(key(dict(row,scene_id='B')),key(dict(row,start_frame=10,end_frame=20)))
            self.assertNotEqual(key(row),key(dict(row,end_frame=9)))

    def test_preview_controls_and_syntax(self):
        import subprocess
        js = Path(__file__).resolve().parents[1]/'web'/'production.js'
        import shutil
        node = shutil.which('node') or 'C:/Program Files/nodejs/node.exe'
        subprocess.run([node,'--check',str(js)],check=True)
        source = js.read_text(encoding='utf-8')
        for marker in ('离线预览成片','正式交付以 Premiere 宿主渲染为准','known_differences',
                       '编码器已自动回退','fallback_reason','approved_timeline?.path_url','下载已批准时间线'):
            self.assertIn(marker,source)


class RegistryTests(unittest.TestCase):
    def test_t16_design_and_native_bitmap_report(self):
        from test_premiere_fps import PremiereFpsTests

        case = PremiereFpsTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        service, pid, _ = case.delivery_service()
        project = service.store.load(pid)
        lesson = project['lessons'][0]
        scene = lesson['scenes'][0]
        layers = scene['plan']['layers'] = []
        timeline = case.timeline(30)
        roles = ('ppt', 'library', 'shared_library', 'illustration', 'imagegen', 'ai_image')
        for i, role in enumerate(roles, 1):
            source = ('base:' if i % 2 == 0 else '') + role + ':source'
            self.assertEqual(source_role(source), role)
            self.assertTrue(classify_source(source)['allow_bitmap_in_pr'])
            self.assertTrue(is_teaching_source(source))
            self.assertFalse(is_packaging_source(source))
            raw = dict(kind='image', source=source, x=0, y=0, w=1920, h=1080)
            layer = checked_layer(raw, i, {source})
            layers.append(dict(layer, path=str(case.still)))
            timeline['video'].append({'name': role, 'clips': [
                dict(fileId='still', scene_id=scene['id'], layer_id=i, name=role,
                     start=0, end=60, **{'in': 0, 'out': 60})]})
        self.assertEqual(teaching_layers(layers), layers)
        self.assertEqual(validate_layers(project, layers), [])
        self.assertFalse(teaching_layers([dict(layers[0], decoration=True)]))

        def export(name):
            work = case.folder/name
            work.mkdir()
            lesson['design_approval'] = {'signature': current_design_signature(lesson)}
            with patch('production_premiere.build_timeline', return_value=(work, timeline)):
                return produce_offline(service, project, lesson, work, quiet, fps=30, fps_confirmed=True)

        artifact = export('legal')
        self.assertEqual(sha(artifact['path']), artifact['project_sha256'])
        rows = read(artifact['structure_report']['path'])['raster_layers']
        self.assertEqual([row['source'] for row in rows], [layer['source'] for layer in layers])
        for row in rows:
            self.assertTrue(row['reason'])
            self.assertEqual(row['reason'], pr_bitmap_reason(row['source']))
        layers[0]['source'] = 'base:unknown:1'
        with self.assertRaisesRegex(ValueError, '未注册.*unknown'):
            export('illegal')

    def test_t16_packaging_and_unregistered(self):
        for role in ('background', 'full', 'side', 'intro', 'outro', 'namebar', 'teacher_namebar', 'transition'):
            self.assertTrue(is_packaging_source('base:'+role+':item'))
            self.assertFalse(is_teaching_source(role))
            self.assertTrue(pr_bitmap_reason(role))
        self.assertIsNone(classify_source(None))
        self.assertIsNone(pr_bitmap_reason('other:1'))
        with self.assertRaisesRegex(ValueError, '未注册'):
            checked_layer(dict(kind='image', source='other:1', x=0, y=0, w=64, h=36), 1, {'other:1'})


class AudioTests(unittest.TestCase):
    def test_t08_multiple_cuts_and_silent_spans(self):
        lesson = dict(av_offset=-.2, duration=1, kept_spans=[
            dict(source_start=0, output_start=0, output_end=.12),
            dict(source_start=.12, output_start=.12, output_end=.8),
            dict(source_start=4, output_start=.8, output_end=1)])
        args = dict(fps=25, body_offset_frames=10, total_frames=45, voice_path='test.wav',
                    voice_duration_seconds=.4, music_path='music.wav', music_duration_seconds=.3)
        plan = build_audio_plan({}, lesson, **args)
        self.assertEqual([(s['audio_start_frame'], s['leading_silence_frames'], s['source_in_frame'],
                           s['available_frames'], s['trailing_silence_frames']) for s in plan['spans']],
                         [(-5, 5, 0, 0, 0), (-2, 2, 0, 10, 5), (95, 0, 95, 0, 5)])
        self.assertEqual(plan['music']['gain'], 1)
        with self.assertRaisesRegex(ValueError, 'music_scope'):
            build_audio_plan({'output': {'music_scope': 'other'}}, lesson, **args)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir=Path(__file__).parent)))

    def media(self):
        self.picture = self.root/'image.png'
        Image.new('RGB', (160, 90), 'navy').save(self.picture)
        self.main = self.root/'video.mp4'
        self.end = self.root/'bumper.mp4'
        self.voice = self.root/'voice.wav'
        self.music = self.root/'music.wav'
        for source, path in [('color=blue:s=160x90:r=30:d=2', self.main),
                             ('color=red:s=160x90:r=30:d=0.2', self.end),
                             ('sine=frequency=600:sample_rate=48000:duration=0.8', self.voice),
                             ('sine=frequency=1200:sample_rate=48000:duration=0.4', self.music)]:
            run([MEDIA_BIN/'ffmpeg.exe', '-v', 'error', '-f', 'lavfi', '-i', source,
                 *(['-ac', '2'] if path.suffix == '.wav' else ['-c:v', 'libx264']), path])

    def fixture(self, fps, source, offset, scope):
        from test_project_layout_rules import fixture

        project = fixture()
        project.update(workflow_version=2, output=dict(fps=fps, fps_confirmed=True))
        if scope:
            project['output']['music_scope'] = scope
        project['shared'] = {role: {'path': str(path)} for role, path in
                             [('intro', self.end), ('outro', self.end), ('music', self.music)]}
        lesson = project['lessons'][0]
        layer = dict(kind='image', source='library:1', path=str(self.picture), id=1,
                     x=0, y=0, w=1920, h=1080, opacity=1, fingerprint=fingerprint(self.picture))
        lesson.update(assets={'main_video': {'path': str(self.main)}}, duration=1, words=[], cuts=[],
                      selected_audio=dict(path=str(self.voice), stream_index=0, channel='stereo'),
                      av_offset=offset/fps, layered_design={'id': 'test'},
                      kept_spans=[dict(source_start=source/fps, output_start=0, output_end=1)],
                      scenes=[dict(id='A', plan=dict(mode='layered', layers=[layer],
                                                    scene=dict(start=0, end=1, title='A')))])
        return project, lesson

    def test_t08_native_clips_and_decoded_movie_on_same_frames(self):
        from test_premiere_fps import synthetic_donor

        self.media()
        donor = self.root/'donor.prproj'
        synthetic_donor(donor)
        for fps, source, offset, scope, audio_at in [(25, 0, 2, None, 2), (30, 0, -3, 'full', -3),
                                                      (30, .4, .4, 'body', 1)]:
            with self.subTest(fps=fps, offset=offset):
                work = self.root/str(offset)
                work.mkdir()
                project, lesson = self.fixture(fps, source, offset, scope)
                with patch('production_nle.layered_art', return_value={('A', 1): self.picture}):
                    export_nle(None, project, lesson, work, quiet, archive_media=False, offline_native=True, fps=fps)
                timeline = read(work/'nle-task.json')['timeline']
                path = work/'test.prproj'
                NativeTimeline(donor, fps=fps).write(path, timeline)
                verify_native_timeline(path, timeline)
                plan = timeline['audio_plan']
                part = plan['spans'][0]
                self.assertEqual(part['audio_start_frame'], audio_at)
                leading, source_in = max(0, -audio_at), max(0, audio_at)
                available = round(.8*fps)-source_in
                clip, = timeline['nestedSequences'][0]['audio'][0]['clips']
                self.assertEqual([clip[k] for k in ('start', 'end', 'in', 'out')],
                                 [leading, leading+available, source_in, source_in+available])
                self.assertEqual(part['trailing_silence_frames'], fps-leading-available)
                intro, total = fps//5, fps*7//5
                music = next(t for t in timeline['audio'] if t['role'] == 'music')['clips']
                first, last = (0, total) if scope == 'full' else (intro, intro+fps)
                self.assertEqual([(c['start'], c['end']) for c in music],
                                 [(i, min(i+round(.4*fps), last)) for i in range(first, last, round(.4*fps))])
                # A later settings edit must not change the plan already embedded in the PR timeline.
                project['output'].update(music_scope='full', music_gain=0)
                lesson['av_offset'] = 0
                movie = render_offline_movie(None, project, lesson, timeline, None, work, work, quiet, fps=fps)
                self.assertEqual(read(movie['report']['path'])['actual_frames'], total)
                pcm = run([MEDIA_BIN/'ffmpeg.exe', '-v', 'error', '-i', movie['path'], '-map', '0:a:0',
                           '-ar', '48000', '-ac', '1', '-f', 'f32le', 'pipe:1'])
                size = 48000//fps
                frames = np.frombuffer(pcm, '<f4')[:total*size].reshape(total, size)
                amplitudes = np.abs(np.fft.rfft(frames, axis=1))*2/size
                voice = amplitudes[:, 600//fps]
                bgm = amplitudes[:, 1200//fps]
                self.assertEqual(np.flatnonzero(voice > .05).tolist(),
                                 list(range(intro+leading, intro+leading+available)))
                self.assertEqual(np.flatnonzero(bgm > .05).tolist(), list(range(first, last)))
                self.assertAlmostEqual(float(np.median(voice[voice > .05])), .125, delta=.01)

    def test_cache_hits_changed_source_and_bad_checksum(self):
        self.media()
        project, lesson = self.fixture(25, 0, 0, None)
        service = SimpleNamespace(store=SimpleNamespace(folder=lambda pid: self.root))
        first = lesson['scenes'][0]['plan']['layers'][0]
        second = self.root/'second.png'
        Image.new('RGB', (160, 90), 'orange').save(second)
        lesson['scenes'][0]['plan']['layers'].append(dict(first, id=2, path=str(second), reveal_at=.4))

        def render(version):
            work = self.root/str(version)
            movie = render_offline_movie(service, project, lesson, {}, None, work, work, quiet,
                                         version=version, fps=25)
            return read(movie['report']['path'])['cache_stats']

        self.assertEqual(render(1), dict(segment_hits=0, segment_misses=2, intro_outro_hits=0))
        self.assertEqual(render(2), dict(segment_hits=2, segment_misses=0, intro_outro_hits=2))
        Image.new('RGB', (160, 90), 'purple').save(second)
        self.assertEqual(render(3), dict(segment_hits=1, segment_misses=1, intro_outro_hits=2))
        cache = self.root/'cache'/'render'
        next(cache.glob('intro-*.mp4')).write_bytes(b'corrupt')
        self.assertEqual(render(4), dict(segment_hits=2, segment_misses=0, intro_outro_hits=1))

    def test_probe_one_frame_and_delivery_fallback(self):
        from test_premiere_fps import PremiereFpsTests

        with patch('production_offline_movie.run') as command:
            self.assertEqual(probe_nvenc_support()['actual'], 'h264_nvenc')
            args = command.call_args.args[0]
            self.assertEqual(args[args.index('-frames:v')+1], '1')
            self.assertIn('color=black:s=64x36:r=30', args)
            self.assertIn('h264_nvenc', args)
        case = PremiereFpsTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        service, pid, lid = case.delivery_service()
        service.queue(pid, lid, 'premiere_produce', {'fps': 25, 'fps_confirmed': True})
        probes = []

        def no_nvenc(args, *extra, **kwargs):
            if 'h264_nvenc' in args:
                probes.append(args)
                raise ValueError('probe failed')
            return run(args, *extra, **kwargs)

        with patch('production_offline_movie.run', side_effect=no_nvenc):
            service._loop()
        self.assertEqual(len(probes), 1)
        artifact = service.store.load(pid)['lessons'][0]['artifacts'][0]
        record = artifact['approved_timeline']
        self.assertEqual(Path(record['path']).name, '课节-V1-已批准时间线.json')
        self.assertEqual(sha(record['path']), record['sha256'])
        snapshot = read(record['path'])
        self.assertEqual((snapshot['schema_version'], snapshot['renderer_version'], snapshot['delivery_role']),
                         (1, 'stage3-v1', 'offline_preview'))
        self.assertEqual(snapshot['audio_plan']['body_frames'], 50)
        self.assertEqual(snapshot['objects'][0]['end_frame'], 50)
        for field in ('transitions', 'animations', 'known_differences'):
            self.assertEqual(snapshot[field], [])
        movie = artifact['movie']
        report = read(movie['report']['path'])
        self.assertEqual(movie['encoder'], dict(requested='h264_nvenc', actual='libx264',
                                               fallback_reason='probe failed'))
        self.assertEqual(movie['encoder'], report['encoder'])
        self.assertEqual(movie['encoder'], snapshot['encoder'])
        self.assertEqual(report['frame_delta'], 0)

"""Namebar rules: sample learning (position + motion), Case 1 dual-layer, Case 2 teacher-owned single-layer."""
import base64
import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image

from core import MEDIA_BIN
from decision_service import write_json
from production_asset_imports import AssetImports
from production_layered_design import (
    packaging_images, prepare, render_session, verify_opening_namebar,
)
from production_media import fingerprint, run
from production_namebars import effective_instructor, resolve_namebar_spec
from production_premiere_layers import (
    CHAIN, SECOND, Graphics, frame_ticks, index, inspect_sample_namebar,
    read_project, ref, style, verify_namebar_layers, write_project,
)
from production_premiere_offline import produce_offline
from production_service import ProductionService
from production_store import current_design_signature, scene_signature
from production_workflow import REQUIRED_MATERIALS, material_checklist, rough_audio_signature
from sample_pr_evidence import read_parameter
from sample_pr_graphics import text_style
from test_premiere_presenter_audio import synthetic_donor
from test_project_layout_rules import fixture


def add_still_media_templates(root):
    """Add opaque and alpha .png still master templates so NativeTimeline can place layered PNG assets."""
    step = frame_ticks(30)
    for stem, alpha_type in (('still-opaque', '0'), ('still-alpha', '1')):
        name = stem + '.png'
        item = ET.SubElement(root, 'ClipProjectItem', ObjectID=stem + '-item')
        ET.SubElement(ET.SubElement(item, 'ProjectItem'), 'Name').text = name
        ET.SubElement(item, 'MasterClip', ObjectURef=stem + '-master')
        master = ET.SubElement(root, 'MasterClip', ObjectUID=stem + '-master')
        ET.SubElement(master, 'Name').text = name
        clips = ET.SubElement(master, 'Clips')
        ET.SubElement(clips, 'Clip', Index='0', ObjectRef=stem + '-video')
        clip = ET.SubElement(root, 'VideoClip', ObjectID=stem + '-video')
        body = ET.SubElement(clip, 'Clip')
        ET.SubElement(body, 'Source', ObjectRef=stem + '-video-source')
        ET.SubElement(body, 'ClipID').text = stem + '-video-id'
        ET.SubElement(body, 'InPoint').text = '0'
        ET.SubElement(body, 'OutPoint').text = '0'
        source = ET.SubElement(root, 'VideoMediaSource', ObjectID=stem + '-video-source')
        ET.SubElement(ET.SubElement(source, 'MediaSource'), 'Media', ObjectURef=stem + '-media')
        record = ET.SubElement(root, 'Media', ObjectUID=stem + '-media')
        ET.SubElement(record, 'FilePath').text = name
        ET.SubElement(record, 'Title').text = name
        ET.SubElement(record, 'VideoStream', ObjectRef=stem + '-video-stream')
        stream = ET.SubElement(root, 'VideoStream', ObjectID=stem + '-video-stream')
        ET.SubElement(stream, 'AlphaType').text = alpha_type
        ET.SubElement(stream, 'FrameRect').text = '0,0,1920,1080'
        ET.SubElement(stream, 'FrameRate').text = str(step)
        ET.SubElement(stream, 'Duration').text = str(108000 * step)


def build_sample_project_with_namebar(path, *, motion_mode='transition', include_namebar=True):
    """Build a synthetic sample .prproj with measurable namebar geometry, motion, and text slot."""
    synthetic_donor(path, mono=True)
    root = read_project(path)
    add_still_media_templates(root)
    step = frame_ticks(30)
    graphics = Graphics(root, fps=30)
    template_comp = graphics.source[ref(graphics.names[1])]
    template_param = graphics.source[ref(template_comp.find('Component/Params/Param'))]

    # Add a sample font so no font upload is required either.
    next_id = max((int(n.get('ObjectID')) for n in root if (n.get('ObjectID') or '').isdigit()), default=2000)

    def new_id():
        nonlocal next_id
        next_id += 1
        return str(next_id)

    font_param = copy.deepcopy(template_param)
    font_param_id = new_id()
    font_param.set('ObjectID', font_param_id)
    style(font_param, {'align': 'left', 'color': '#FFFFFF', 'size': 40, 'text': '样片讲师名'}, 'SampleNamebarFont')
    root.append(font_param)
    text_comp_id = new_id()
    text_comp = ET.Element('VideoFilterComponent', ObjectID=text_comp_id)
    ET.SubElement(text_comp, 'MatchName').text = 'AE.ADBE Text'
    t_body = ET.SubElement(text_comp, 'Component')
    ET.SubElement(t_body, 'DisplayName').text = 'Text'
    ET.SubElement(t_body, 'InstanceName').text = '样片讲师名'
    ET.SubElement(ET.SubElement(t_body, 'Params'), 'Param', Index='0', ObjectRef=font_param_id)
    root.append(text_comp)

    if not include_namebar:
        write_project(path, root)
        return path

    # Attach 2 video tracks (V1 = bar, V2 = name text) onto existing sequence.
    video_group = root.find('VideoTrackGroup')
    track_group = video_group.find('TrackGroup')
    tracks_el = track_group.find('Tracks')
    if tracks_el is None:
        tracks_el = ET.SubElement(track_group, 'Tracks', Version='1')

    # Bar media (600x120)
    bar_media_uid = 'sample-bar-media-uid'
    bar_stream_id = new_id()
    bar_stream = ET.SubElement(root, 'VideoStream', ObjectID=bar_stream_id)
    ET.SubElement(bar_stream, 'FrameRect').text = '0,0,600,120'
    ET.SubElement(bar_stream, 'FrameRate').text = str(step)
    ET.SubElement(bar_stream, 'AlphaType').text = '1' if motion_mode == 'video_alpha' else '0'
    bar_media = ET.SubElement(root, 'Media', ObjectUID=bar_media_uid)
    ET.SubElement(bar_media, 'FilePath').text = '样片人名条.png'
    ET.SubElement(bar_media, 'VideoStream', ObjectRef=bar_stream_id)
    bar_source_id = new_id()
    bar_source = ET.SubElement(root, 'VideoMediaSource', ObjectID=bar_source_id)
    ET.SubElement(ET.SubElement(bar_source, 'MediaSource'), 'Media', ObjectURef=bar_media_uid)
    bar_clip_src_id = new_id()
    bar_clip_src = ET.SubElement(root, 'VideoClip', ObjectID=bar_clip_src_id)
    bc = ET.SubElement(bar_clip_src, 'Clip')
    ET.SubElement(bc, 'Source', ObjectRef=bar_source_id)
    ET.SubElement(bc, 'InPoint').text = '0'
    ET.SubElement(bc, 'OutPoint').text = str(4 * SECOND)
    bar_sub_id = new_id()
    bar_sub = ET.SubElement(root, 'SubClip', ObjectID=bar_sub_id)
    ET.SubElement(bar_sub, 'Name').text = '样片人名条.png'
    ET.SubElement(bar_sub, 'Clip', ObjectRef=bar_clip_src_id)

    # Bar Motion component: position=(0.25, 0.8), scale=100, anchor=(0.5, 0.5) => x=480-300=180, y=864-60=804, w=600, h=120
    pos_p_id, scl_p_id = new_id(), new_id()
    pos_p = ET.SubElement(root, 'VideoComponentParam', ObjectID=pos_p_id)
    ET.SubElement(pos_p, 'ParameterID').text = '1'
    ET.SubElement(pos_p, 'Name').text = '位置'
    ET.SubElement(pos_p, 'StartKeyframe').text = '0,0.25:0.8,0,0,0,0,0,0'
    scl_p = ET.SubElement(root, 'VideoComponentParam', ObjectID=scl_p_id)
    ET.SubElement(scl_p, 'ParameterID').text = '2'
    ET.SubElement(scl_p, 'Name').text = '缩放'
    ET.SubElement(scl_p, 'StartKeyframe').text = '0,100,0,0,0,0,0,0'
    motion_comp_id = new_id()
    motion_comp = ET.SubElement(root, 'VideoFilterComponent', ObjectID=motion_comp_id)
    ET.SubElement(motion_comp, 'MatchName').text = 'AE.ADBE Motion'
    mc = ET.SubElement(motion_comp, 'Component')
    ET.SubElement(mc, 'DisplayName').text = '运动'
    mc_params = ET.SubElement(mc, 'Params')
    ET.SubElement(mc_params, 'Param', Index='0', ObjectRef=pos_p_id)
    ET.SubElement(mc_params, 'Param', Index='1', ObjectRef=scl_p_id)

    bar_chain_id = new_id()
    bar_chain = ET.SubElement(root, 'VideoComponentChain', ObjectID=bar_chain_id)
    bar_comps = ET.SubElement(ET.SubElement(bar_chain, 'ComponentChain'), 'Components')
    ET.SubElement(bar_comps, 'Component', Index='0', ObjectRef=motion_comp_id)

    if motion_mode == 'keyframes':
        op_p_id = new_id()
        op_p = ET.SubElement(root, 'VideoComponentParam', ObjectID=op_p_id)
        ET.SubElement(op_p, 'ParameterID').text = '1'
        ET.SubElement(op_p, 'Name').text = '不透明度'
        ET.SubElement(op_p, 'StartKeyframe').text = '0,100,0,0,0,0,0,0'
        ET.SubElement(op_p, 'IsTimeVarying').text = 'true'
        # Both entry (0..10f) and exit (110f..120f) on AE.ADBE Opacity
        ET.SubElement(op_p, 'Keyframes').text = (
            f'0,0,0;{10 * step},100,0;{110 * step},100,0;{120 * step},0,0;'
        )
        op_comp_id = new_id()
        op_comp = ET.SubElement(root, 'VideoFilterComponent', ObjectID=op_comp_id)
        ET.SubElement(op_comp, 'MatchName').text = 'AE.ADBE Opacity'
        oc = ET.SubElement(op_comp, 'Component')
        ET.SubElement(oc, 'DisplayName').text = '不透明度'
        ET.SubElement(ET.SubElement(oc, 'Params'), 'Param', Index='0', ObjectRef=op_p_id)
        ET.SubElement(bar_comps, 'Component', Index='1', ObjectRef=op_comp_id)

    bar_item_id = new_id()
    bar_item = ET.SubElement(root, 'VideoClipTrackItem', ObjectID=bar_item_id)
    bti = ET.SubElement(bar_item, 'ClipTrackItem')
    ET.SubElement(ET.SubElement(bti, 'ComponentOwner'), 'Components', ObjectRef=bar_chain_id)
    ET.SubElement(bti, 'SubClip', ObjectRef=bar_sub_id)
    bt = ET.SubElement(bti, 'TrackItem')
    ET.SubElement(bt, 'Start').text = '0'
    ET.SubElement(bt, 'End').text = str(4 * SECOND)

    tr_items = []
    if motion_mode == 'transition':
        for edge, tag, a, b in (('head', 'HeadTransition', 0, 15 * step),
                                ('tail', 'TailTransition', 4 * SECOND - 15 * step, 4 * SECOND)):
            tr_id = new_id()
            tr = ET.SubElement(root, 'VideoTransitionTrackItem', ObjectID=tr_id)
            ti = ET.SubElement(tr, 'TransitionTrackItem')
            ET.SubElement(ti, 'MatchName').text = 'AE.AE_Impact_Push'
            ET.SubElement(ti, 'DisplayName').text = 'Impact Push'
            ET.SubElement(ti, 'HasIncomingClip').text = 'true' if edge == 'head' else 'false'
            ET.SubElement(ti, 'HasOutgoingClip').text = 'true' if edge == 'tail' else 'false'
            ET.SubElement(ti, 'Alignment').text = '0'
            trt = ET.SubElement(ti, 'TrackItem')
            ET.SubElement(trt, 'Start').text = str(a)
            ET.SubElement(trt, 'End').text = str(b)
            ET.SubElement(bti, tag, ObjectRef=tr_id)
            tr_items.append(tr_id)

    # Track V1 (bar)
    v1_uid = 'sample-v1-bar'
    v1 = ET.SubElement(root, 'VideoClipTrack', ObjectUID=v1_uid)
    v1ct = ET.SubElement(v1, 'ClipTrack')
    ET.SubElement(ET.SubElement(ET.SubElement(v1ct, 'ClipItems'), 'TrackItems'), 'TrackItem',
                  Index='0', ObjectRef=bar_item_id)
    v1tr = ET.SubElement(v1ct, 'TransitionItems')
    if tr_items:
        v1tr_list = ET.SubElement(v1tr, 'TrackItems')
        for idx, tid in enumerate(tr_items):
            ET.SubElement(v1tr_list, 'TrackItem', Index=str(idx), ObjectRef=tid)
    ET.SubElement(tracks_el, 'Track', Index='0', ObjectURef=v1_uid)

    # Track V2 (overlapping AE.ADBE Text on top of bar)
    text_chain_id = new_id()
    text_chain = ET.SubElement(root, 'VideoComponentChain', ObjectID=text_chain_id)
    ET.SubElement(ET.SubElement(ET.SubElement(text_chain, 'ComponentChain'), 'Components'),
                  'Component', Index='0', ObjectRef=text_comp_id)
    text_sub_id = new_id()
    text_sub = ET.SubElement(root, 'SubClip', ObjectID=text_sub_id)
    ET.SubElement(text_sub, 'Name').text = '图形 · 姓名'
    text_item_id = new_id()
    text_item = ET.SubElement(root, 'VideoClipTrackItem', ObjectID=text_item_id)
    tti = ET.SubElement(text_item, 'ClipTrackItem')
    ET.SubElement(ET.SubElement(tti, 'ComponentOwner'), 'Components', ObjectRef=text_chain_id)
    ET.SubElement(tti, 'SubClip', ObjectRef=text_sub_id)
    tt = ET.SubElement(tti, 'TrackItem')
    ET.SubElement(tt, 'Start').text = '0'
    ET.SubElement(tt, 'End').text = str(4 * SECOND)

    v2_uid = 'sample-v2-text'
    v2 = ET.SubElement(root, 'VideoClipTrack', ObjectUID=v2_uid)
    v2ct = ET.SubElement(v2, 'ClipTrack')
    ET.SubElement(ET.SubElement(ET.SubElement(v2ct, 'ClipItems'), 'TrackItems'), 'TrackItem',
                  Index='0', ObjectRef=text_item_id)
    ET.SubElement(v2ct, 'TransitionItems')
    ET.SubElement(tracks_el, 'Track', Index='1', ObjectURef=v2_uid)

    write_project(path, root)
    return path


class NamebarRulesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / '核验记录',
                                          prefix='namebar-rules-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plate = self.root / 'plate.png'
        Image.new('RGB', (64, 36), 'white').save(self.plate)
        self.blank_bar = self.root / '公共人名条无字.png'
        Image.new('RGBA', (600, 120), (16, 48, 96, 220)).save(self.blank_bar)
        self.teacher_bar_a = self.root / '张老师专属人名条.png'
        Image.new('RGBA', (600, 120), (32, 96, 64, 230)).save(self.teacher_bar_a)
        self.camera = self.root / 'camera.mp4'
        run([MEDIA_BIN / 'ffmpeg.exe', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=0x16B24F:s=64x36:r=30:d=6',
             '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=6',
             '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', self.camera])
        with patch.object(ProductionService, '_start'):
            self.service = ProductionService(SimpleNamespace(), SimpleNamespace(), SimpleNamespace(), self.root / 'data')
        self.store = self.service.store

    def _make_project(self, sample_prproj):
        project = fixture()
        project['workflow_version'] = 2
        project['output'].update({'fps': 30, 'fps_confirmed': True})
        plate_asset = {'path': str(self.plate), 'fingerprint': fingerprint(self.plate)}
        cam_asset = {'path': str(self.camera), 'fingerprint': fingerprint(self.camera)}
        project['shared'] = {role: (cam_asset if role in {'intro', 'outro'} else plate_asset)
                             for role in (*REQUIRED_MATERIALS, 'sample')}
        project['shared'].pop('font', None)
        project['font_variants'] = []
        project['font_roles'] = {}
        project['regions'] = {'full': {'confirmed': True, 'x': 100, 'y': 100, 'w': 1700, 'h': 880}}
        project['sample_design_rules'] = {
            'source': plate_asset['fingerprint'],
            'frames': [{'mode': 'presenter', 'second': 0, 'frame': {'path': str(self.plate)}}],
        }
        lesson1 = project['lessons'][0]
        lesson1.update(
            scenes=[], composition=None, assets={'main_video': cam_asset}, workflow_started=True,
            cut_reviewed=True, transcript={'source': 'test'}, cuts=[], sync_confirmed=True,
            selected_audio={**cam_asset, 'stream_index': 1, 'channel': 'stereo'},
            duration=6.0, source_duration=6.0,
            kept_spans=[{'source_start': 0.0, 'source_end': 6.0, 'output_start': 0.0, 'output_end': 6.0}],
            words=[{'start': 0.0, 'end': 5.5, 'text': '人名条核验'}],
            keying={'color': '0x16B24F', 'similarity': 0.1, 'blend': 0.05},
        )
        lesson1['rough_audio'] = {**cam_asset, 'signature': rough_audio_signature(lesson1)}
        lesson2 = copy.deepcopy(lesson1)
        lesson2['id'] = 'lesson-2'
        lesson2['name'] = '第二节 · 李老师'
        project['lessons'].append(lesson2)
        saved = self.store.save(project, 'fixture')
        self.service.action({
            'action': 'asset', 'project_id': saved['id'], 'role': 'sample_project',
            'path': str(sample_prproj),
        })
        return self.store.load(saved['id'])

    def _fake_captures(self, project, scenes, folder, versioned=False):
        previews = folder / 'previews'
        previews.mkdir(parents=True, exist_ok=True)
        for s in scenes:
            sig = scene_signature(s)
            png = previews / (s['id'] + ('-' + sig[:16] if versioned else '') + '.png')
            Image.new('RGBA', (1920, 1080), (0, 0, 0, 0)).save(png)
            s['plan']['composition_preview'] = {'path': str(png), 'scene_signature': sig}

    def _fake_layered_art(self, service, project, scenes, work, progress):
        folder = work / '图层'
        folder.mkdir(exist_ok=True)
        assets = {}
        for s in scenes:
            for layer in s['plan']['layers']:
                if layer['kind'] == 'person':
                    continue
                png = folder / f"{s['id']}-{layer['id']}.png"
                im = Image.new('RGBA', (1920, 1080), (0, 0, 0, 0))
                x, y, w, h = (int(layer[k]) for k in ('x', 'y', 'w', 'h'))
                im.paste((30, 80, 120, 255), (x, y, min(1920, x + w), min(1080, y + h)))
                im.save(png)
                assets[(s['id'], layer['id'])] = png
        return assets

    def _run_design_and_offline(self, project, lesson_id, layers, work_name):
        timing = {
            'duration': 6.0, 'source_duration': 6.0,
            'words': [{'start': 0.0, 'end': 5.5, 'text': '人名条核验'}],
            'kept_spans': [{'source_start': 0.0, 'source_end': 6.0, 'output_start': 0.0, 'output_end': 6.0}],
        }
        lesson = self.store.lesson(project, lesson_id)
        with patch('production_layered_design.lesson_timing', return_value=timing), \
                patch('production_layered_design.capture_scenes', side_effect=self._fake_captures):
            session = prepare(self.store, project, lesson)
            folder = Path(session['folder'])
            context = json.loads((folder / 'lesson-context.json').read_text(encoding='utf-8'))
            font_id = next(iter(context['fonts']))
            self.service.action({
                'action': 'register_codex_thread', 'project_id': project['id'],
                'lesson_id': lesson_id, 'session_id': session['id'],
                'thread_id': '6c40164e-f98a-4b18-9417-a4bbeea1247d',
                'cwd': session['project_folder'],
            })
            draft = {
                'fonts': {'title': font_id, 'body': font_id},
                'scenes': [{
                    'start': 0, 'title': '讲师开场', 'visual_mode': 'presenter', 'sample_ref': 'S01',
                    'layers': layers,
                }],
            }
            write_json(folder / 'draft.json', draft)
            renders = render_session(self.store, folder)
            doc = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
            write_json(folder / 'review.json', {
                'approved': True, 'manifest_digest': doc['digest'],
                'scene_ids': [renders[0]['id']],
                'imagegen': {'status': 'skipped', 'sources': [], 'note': '人名条规则测试'},
                'sample_review': [{'scene_id': renders[0]['id'], 'sample_ref': 'S01',
                                   'approved': True, 'note': '对齐样片人名条位置与出入场'}],
                'common_rule_review': [],
            })
            self.service.action({
                'action': 'publish_layered_design', 'project_id': project['id'],
                'lesson_id': lesson_id, 'session_id': session['id'],
            })
        proj = self.store.load(project['id'])
        target_lesson = self.store.lesson(proj, lesson_id)
        scene = target_lesson['scenes'][0]
        self.service.action({
            'action': 'approve_scene', 'project_id': proj['id'], 'lesson_id': lesson_id,
            'scene_id': scene['id'], 'expected_signature': scene_signature(scene),
        })
        proj = self.store.load(project['id'])
        target_lesson = self.store.lesson(proj, lesson_id)
        self.service.action({
            'action': 'approve_design', 'project_id': proj['id'], 'lesson_id': lesson_id,
            'expected_design_signature': current_design_signature(target_lesson),
        })
        proj = self.store.load(project['id'])
        target_lesson = self.store.lesson(proj, lesson_id)
        work = self.root / work_name
        work.mkdir()
        with patch('production_nle.layered_art', side_effect=self._fake_layered_art), \
                patch('production_premiere_compatibility.inspect', return_value={'status': 'ok', 'templates': {}}):
            return produce_offline(self.service, proj, target_lesson, work, lambda *_: None, fps=30), context

    def test_inspect_sample_namebar_learns_position_transitions_keyframes_alpha_and_fallback(self):
        # 1. Track transitions + geometry + text slot
        pr_tr = build_sample_project_with_namebar(self.root / 'sample-tr.prproj', motion_mode='transition')
        learned = inspect_sample_namebar(pr_tr, fps=30)
        self.assertTrue(learned['observed'])
        self.assertEqual(learned['source'], 'pr_project')
        self.assertEqual(learned['bar_box'], {'x': 180.0, 'y': 804.0, 'w': 600.0, 'h': 120.0, 'source': 'pr_project'})
        self.assertAlmostEqual(learned['duration_seconds'], 4.0, places=3)
        self.assertEqual(learned['entry_motion']['kind'], 'track_transition')
        self.assertEqual(learned['entry_motion']['match_name'], 'AE.AE_Impact_Push')
        self.assertEqual(learned['entry_motion']['frames'], 15)
        self.assertEqual(learned['exit_motion']['kind'], 'track_transition')
        self.assertEqual(learned['exit_motion']['frames'], 15)
        self.assertEqual(len(learned['text_slots']), 1)
        self.assertEqual(learned['text_slots'][0]['font'], 'SampleNamebarFont')

        # 2. Keyframe entry + exit on AE.ADBE Opacity (4 keys split cleanly into entry[:2] & exit[-2:])
        pr_kf = build_sample_project_with_namebar(self.root / 'sample-kf.prproj', motion_mode='keyframes')
        kf = inspect_sample_namebar(pr_kf, fps=30)
        self.assertEqual(kf['entry_motion']['kind'], 'keyframes')
        self.assertEqual(kf['entry_motion']['match_name'], 'AE.ADBE Opacity')
        self.assertEqual(len(kf['entry_motion']['keys']), 2)
        self.assertEqual(kf['exit_motion']['kind'], 'keyframes')
        self.assertEqual(kf['exit_motion']['match_name'], 'AE.ADBE Opacity')
        self.assertEqual(len(kf['exit_motion']['keys']), 2)

        # 3. Alpha video detection via Premiere AlphaType=1
        pr_alpha = build_sample_project_with_namebar(self.root / 'sample-alpha.prproj', motion_mode='video_alpha')
        alpha = inspect_sample_namebar(pr_alpha, fps=30)
        self.assertEqual(alpha['entry_motion']['kind'], 'video_alpha')
        self.assertEqual(alpha['exit_motion']['kind'], 'video_alpha')

        # 4. Missing namebar -> honest fallback
        pr_empty = build_sample_project_with_namebar(self.root / 'sample-none.prproj', include_namebar=False)
        empty = inspect_sample_namebar(pr_empty, fps=30)
        self.assertFalse(empty['observed'])
        self.assertEqual(empty['source'], 'fallback')
        self.assertIsNone(empty['bar_box'])

    def test_case1_blank_shared_namebar_outputs_bar_plus_native_text_synced_with_sample_motion(self):
        for mode in ('transition', 'keyframes'):
            with self.subTest(motion_mode=mode):
                sample_pr = build_sample_project_with_namebar(
                    self.root / f'case1-{mode}.prproj', motion_mode=mode,
                )
                proj = self._make_project(sample_pr)
                # Upload blank shared namebar (Case 1) + lesson-scoped instructor
                self.service.action({
                    'action': 'asset', 'project_id': proj['id'], 'role': 'namebar',
                    'path': str(self.blank_bar),
                })
                # V2 forbids marking shared.namebar as teacher-named (contains_name_verified=True)
                with self.assertRaisesRegex(ValueError, '老师专属'):
                    self.service.action({
                        'action': 'instructor', 'project_id': proj['id'], 'lesson_id': 'lesson',
                        'scope': 'lesson', 'name': '王教授', 'verified': True, 'namebar_verified': True,
                    })
                self.service.action({
                    'action': 'instructor', 'project_id': proj['id'], 'lesson_id': 'lesson',
                    'scope': 'lesson', 'name': '王教授', 'unit': '车辆学院', 'title': '博导', 'verified': True,
                })
                proj = self.store.load(proj['id'])
                lesson1 = self.store.lesson(proj, 'lesson')
                lesson2 = self.store.lesson(proj, 'lesson-2')
                self.assertEqual(proj['shared']['namebar']['namebar_mode'], 'blank_shared')
                self.assertEqual(effective_instructor(proj, lesson1)['name'], '王教授')
                self.assertEqual(effective_instructor(proj, lesson2).get('name'), None)
                spec = resolve_namebar_spec(proj, lesson1)
                self.assertEqual(spec['mode'], 'blank_shared_with_text')
                self.assertEqual(spec['status'], 'ready')
                self.assertTrue(spec['requires_text_layer'])
                self.assertTrue(material_checklist(proj, lesson1)['namebar'])

                # Negative checks: missing text layer or text under bar must be rejected
                person = {'kind': 'person', 'x': 0, 'y': 0, 'w': 1920, 'h': 1080}
                bar = {'kind': 'image', 'source': 'namebar', 'namebar_role': 'bar', 'x': 180, 'y': 804, 'w': 600, 'h': 120}
                text = {'kind': 'text', 'role': 'package', 'namebar_role': 'text', 'text': '王教授  车辆学院',
                        'size': 40, 'color': '#FFFFFF', 'x': 210, 'y': 830, 'w': 500, 'h': 60}
                with self.assertRaisesRegex(ValueError, '上方原生文字层'):
                    verify_opening_namebar([{'layers': [person, bar]}], {'namebar_config': spec})
                with self.assertRaisesRegex(ValueError, '上方原生文字层'):
                    verify_opening_namebar([{'layers': [person, text, bar]}], {'namebar_config': spec})

                # Full offline generation + XML byte readback
                artifact, context = self._run_design_and_offline(
                    proj, 'lesson',
                    [{'kind': 'image', 'source': 'background', 'x': 0, 'y': 0, 'w': 1920, 'h': 1080}, person, bar, text],
                    f'work-case1-{mode}',
                )
                self.assertEqual(context['namebar_reference']['bar_box']['x'], 180.0)
                report = json.loads(Path(artifact['structure_report']['path']).read_text(encoding='utf-8'))
                ev = report['namebar_evidence']
                self.assertEqual({row['role'] for row in ev}, {'bar', 'text'})
                bar_row = next(r for r in ev if r['role'] == 'bar')
                text_row = next(r for r in ev if r['role'] == 'text')
                # Both layers must share exact learned 4.0s = 120-frame window after 6.0s intro (180..300)
                self.assertEqual((bar_row['start'], bar_row['end']), (180, 300))
                self.assertEqual((text_row['start'], text_row['end']), (180, 300))
                self.assertEqual(bar_row['end'] - bar_row['start'], 120)
                self.assertNotEqual(bar_row['track'], text_row['track'])
                self.assertIn('王教授', text_row['text'])

                # Verify actual XML bytes in generated .prproj
                out_root = read_project(artifact['pr_project']['path'])
                objs = index(out_root)
                bar_clip = objs[bar_row['clip']]
                text_clip = objs[text_row['clip']]
                if mode == 'transition':
                    self.assertIsNotNone(bar_clip.find('ClipTrackItem/HeadTransition'))
                    self.assertIsNotNone(bar_clip.find('ClipTrackItem/TailTransition'))
                    self.assertIsNotNone(text_clip.find('ClipTrackItem/HeadTransition'))
                    self.assertIsNotNone(text_clip.find('ClipTrackItem/TailTransition'))
                else:
                    # Both entry AND exit keyframes coexist on AE.ADBE Opacity for BOTH bar and text clips
                    for clip_node in (bar_clip, text_clip):
                        chain = objs[ref(clip_node.find(CHAIN))]
                        op_comps = [objs[ref(l)] for l in chain.findall('ComponentChain/Components/Component')
                                    if objs[ref(l)].findtext('MatchName') == 'AE.ADBE Opacity']
                        self.assertEqual(len(op_comps), 1)
                        op_param = objs[ref(op_comps[0].find('Component/Params/Param'))]
                        keys = read_parameter(op_param)['keyframes']
                        self.assertEqual(len(keys), 4)
                        self.assertEqual([k['value'] for k in keys], ['0', '100', '100', '0'])
                # Verify native AE.ADBE Text payload readback
                t_chain = objs[ref(text_clip.find(CHAIN))]
                t_node = next(objs[ref(l)] for l in t_chain.findall('ComponentChain/Components/Component')
                              if objs[ref(l)].findtext('MatchName') == 'AE.ADBE Text')
                t_param = objs[ref(t_node.find('Component/Params/Param'))]
                decoded = text_style(base64.b64decode(t_param.findtext('StartKeyframeValue')))
                self.assertIn('王教授', ''.join(r['text'] for r in decoded['runs']))

                # Fault injection: tamper written .prproj XML and confirm verify_namebar_layers rejects it
                timeline_doc = json.loads(
                    (Path(artifact['pr_project']['path']).parent / 'timeline' / 'nle-task.json').read_text(encoding='utf-8')
                )['timeline']
                tampered_path = Path(artifact['pr_project']['path']).with_name(f'tampered-{mode}.prproj')
                if mode == 'transition':
                    end_node = text_clip.find('ClipTrackItem/TrackItem/End')
                    end_node.text = str(int(end_node.text) + frame_ticks(30))
                    write_project(tampered_path, out_root)
                    with self.assertRaisesRegex(ValueError, '入出点回读'):
                        verify_namebar_layers(tampered_path, proj, self.store.lesson(proj, 'lesson'),
                                              timeline_doc, report['layers'], ev, fps=30)
                else:
                    # Drop HeadTransition or corrupt Opacity keyframe value
                    op_comp = next(objs[ref(l)] for l in t_chain.findall('ComponentChain/Components/Component')
                                   if objs[ref(l)].findtext('MatchName') == 'AE.ADBE Opacity')
                    op_param = objs[ref(op_comp.find('Component/Params/Param'))]
                    op_param.find('Keyframes').text = '0,42,0,0,0,0,0,0;'
                    write_project(tampered_path, out_root)
                    with self.assertRaisesRegex(ValueError, '关键帧回读与预期不符'):
                        verify_namebar_layers(tampered_path, proj, self.store.lesson(proj, 'lesson'),
                                              timeline_doc, report['layers'], ev, fps=30)

    def test_case2_teacher_namebar_is_lesson_scoped_single_layer_and_never_in_shared(self):
        sample_pr = build_sample_project_with_namebar(self.root / 'case2-tr.prproj', motion_mode='transition')
        proj = self._make_project(sample_pr)

        # Upload teacher_namebar via AssetImports to lesson 1
        imports = AssetImports(self.service)
        payload = self.teacher_bar_a.read_bytes()
        token = imports.start({
            'project_id': proj['id'], 'lesson_id': 'lesson', 'role': 'teacher_namebar',
            'files': [{'name': self.teacher_bar_a.name, 'size': len(payload)}],
        })['upload_id']
        imports.chunk(token, 0, 0, payload)
        self.assertTrue(imports.finish(token)['associated'])

        proj = self.store.load(proj['id'])
        lesson1 = self.store.lesson(proj, 'lesson')
        lesson2 = self.store.lesson(proj, 'lesson-2')

        # Strictly lesson-scoped: NOT in project['shared'] and NOT leaked to lesson 2
        self.assertNotIn('teacher_namebar', proj['shared'])
        self.assertNotIn('namebar', proj['shared'])
        self.assertIn('teacher_namebar', lesson1['assets'])
        self.assertNotIn('teacher_namebar', lesson2['assets'])

        spec1 = resolve_namebar_spec(proj, lesson1)
        spec2 = resolve_namebar_spec(proj, lesson2)
        self.assertEqual((spec1['mode'], spec1['scope'], spec1['requires_text_layer']),
                         ('teacher_asset', 'lesson', False))
        self.assertEqual(spec2['mode'], 'none')
        self.assertTrue(material_checklist(proj, lesson1)['namebar'])

        # Negative check: Case 2 MUST reject extra namebar_role='text' layer
        person = {'kind': 'person', 'x': 0, 'y': 0, 'w': 1920, 'h': 1080}
        tbar = {'kind': 'image', 'source': 'teacher_namebar', 'namebar_role': 'bar',
                'x': 180, 'y': 804, 'w': 600, 'h': 120}
        extra_text = {'kind': 'text', 'role': 'package', 'namebar_role': 'text', 'text': '多余名字',
                      'size': 40, 'color': '#FFFFFF', 'x': 210, 'y': 830, 'w': 400, 'h': 60}
        with self.assertRaisesRegex(ValueError, '不得叠加文字层'):
            verify_opening_namebar([{'layers': [person, tbar, extra_text]}], {'namebar_config': spec1})

        # Full offline generation: single teacher_namebar layer + learned transitions + zero AE.ADBE Text layers
        artifact, _ = self._run_design_and_offline(
            proj, 'lesson',
            [{'kind': 'image', 'source': 'background', 'x': 0, 'y': 0, 'w': 1920, 'h': 1080}, person, tbar],
            'work-case2',
        )
        report = json.loads(Path(artifact['structure_report']['path']).read_text(encoding='utf-8'))
        ev = report['namebar_evidence']
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]['role'], 'bar')
        self.assertEqual((ev[0]['start'], ev[0]['end']), (180, 300))
        self.assertEqual(ev[0]['end'] - ev[0]['start'], 120)
        self.assertEqual(report['native_readback']['text'], 0)

        out_root = read_project(artifact['pr_project']['path'])
        objs = index(out_root)
        clip_node = objs[ev[0]['clip']]
        self.assertIsNotNone(clip_node.find('ClipTrackItem/HeadTransition'))
        self.assertIsNotNone(clip_node.find('ClipTrackItem/TailTransition'))
        # Confirm packaging_images resolves teacher_namebar for lesson1 only
        self.assertIn('teacher_namebar', packaging_images(self.store, self.store.load(proj['id']),
                                                          self.store.lesson(self.store.load(proj['id']), 'lesson')))
        self.assertNotIn('teacher_namebar', packaging_images(self.store, self.store.load(proj['id']),
                                                             self.store.lesson(self.store.load(proj['id']), 'lesson-2')))

"""End-to-end sample-project font resolution and missing-font gate tests."""
import base64
import copy
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image

from core import MEDIA_BIN
from course_fonts import (
    inspect_sample_fonts, local_font_library_candidates, postscript_font,
    require_sample_fonts_resolved, resolved_design_fonts, sample_font_status,
)
from decision_engine import FONT
from decision_service import write_json
from production_layered_design import prepare, render_session
from production_media import fingerprint, run
from production_premiere_layers import (
    CHAIN, Graphics, index, read_project, ref, style, write_project,
)
from production_premiere_offline import produce_offline
from production_service import ProductionService
from production_store import current_design_signature, scene_signature
from production_workflow import REQUIRED_MATERIALS, rough_audio_signature
from sample_pr_graphics import text_style
from test_premiere_presenter_audio import synthetic_donor
from test_project_layout_rules import fixture


def add_still_media_templates(root):
    """Add opaque and alpha .png still master templates so NativeTimeline can place layered PNG assets."""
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
        ET.SubElement(stream, 'FrameRate').text = str(254016000000 // 30)
        ET.SubElement(stream, 'Duration').text = str(108000 * (254016000000 // 30))


def donor_with_sample_fonts(path, font_entries):
    """Create a self-contained Premiere donor containing real AE.ADBE Text payloads."""
    synthetic_donor(path, mono=True)
    root = read_project(path)
    add_still_media_templates(root)
    graphics = Graphics(root, fps=30)
    template_comp = graphics.source[ref(graphics.names[1])]
    template_param = graphics.source[ref(template_comp.find('Component/Params/Param'))]
    next_id = max((int(n.get('ObjectID')) for n in root if (n.get('ObjectID') or '').isdigit()), default=2000)
    for label, ps_name, size in font_entries:
        next_id += 1
        param_id = str(next_id)
        param = copy.deepcopy(template_param)
        param.set('ObjectID', param_id)
        style(param, {'align': 'left', 'color': '#112233', 'size': size, 'text': label}, ps_name)
        root.append(param)
        next_id += 1
        comp_id = str(next_id)
        comp = ET.Element('VideoFilterComponent', ObjectID=comp_id)
        ET.SubElement(comp, 'MatchName').text = 'AE.ADBE Text'
        body = ET.SubElement(comp, 'Component')
        ET.SubElement(body, 'DisplayName').text = 'Text'
        ET.SubElement(body, 'InstanceName').text = label
        params = ET.SubElement(body, 'Params')
        ET.SubElement(params, 'Param', Index='0', ObjectRef=param_id)
        root.append(comp)
    write_project(path, root)
    return path


def read_written_text_fonts(prproj_path):
    """Independently unpack every AE.ADBE Text payload attached to active sequence clips in an output .prproj."""
    root = read_project(prproj_path)
    objects = index(root)
    fonts = []
    for clip in root.findall('VideoClipTrackItem'):
        chain_ref = clip.find(CHAIN)
        if chain_ref is None:
            continue
        chain = objects.get(ref(chain_ref))
        if chain is None:
            continue
        for link in chain.findall('ComponentChain/Components/Component'):
            node = objects.get(ref(link))
            if node is None or node.findtext('MatchName') != 'AE.ADBE Text':
                continue
            param = objects[ref(node.find('Component/Params/Param'))]
            payload = base64.b64decode(param.findtext('StartKeyframeValue'))
            data = text_style(payload)
            text = ''.join(r['text'] for r in data['runs']).rstrip('\x00')
            fonts.append((text, data['font_table']))
    return fonts


class SampleFontResolutionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / '核验记录',
                                          prefix='font-res-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.donor = donor_with_sample_fonts(
            self.root / 'sample-project.prproj',
            [('第一章标题', 'SampleTitleFont-Bold', 56), ('知识点正文示例', 'SampleBodyFont-Regular', 32)],
        )
        self.plate = self.root / 'plate.png'
        Image.new('RGB', (64, 36), 'white').save(self.plate)
        self.camera = self.root / 'camera.mp4'
        run([MEDIA_BIN / 'ffmpeg.exe', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=0x16B24F:s=64x36:r=30:d=1',
             '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=1',
             '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', self.camera])
        with patch.object(ProductionService, '_start'):
            self.service = ProductionService(SimpleNamespace(), SimpleNamespace(), SimpleNamespace(), self.root / 'data')
        self.store = self.service.store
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
            'frames': [{'mode': 'full', 'second': 0, 'frame': {'path': str(self.plate)}}],
        }
        lesson = project['lessons'][0]
        lesson.update(
            scenes=[], composition=None, assets={'main_video': cam_asset}, workflow_started=True,
            cut_reviewed=True, transcript={'source': 'test'}, cuts=[], sync_confirmed=True,
            selected_audio={**cam_asset, 'stream_index': 1, 'channel': 'stereo'},
            duration=1.0, source_duration=1.0,
            kept_spans=[{'source_start': 0.0, 'source_end': 1.0, 'output_start': 0.0, 'output_end': 1.0}],
            words=[{'start': 0.0, 'end': 0.8, 'text': '字体核验'}],
            keying={'color': '0x16B24F', 'similarity': 0.1, 'blend': 0.05},
        )
        lesson['rough_audio'] = {**cam_asset, 'signature': rough_audio_signature(lesson)}
        self.project = self.store.save(project, 'fixture')
        self.lesson = self.project['lessons'][0]
        self.service.action({
            'action': 'asset', 'project_id': self.project['id'], 'role': 'sample_project',
            'path': str(self.donor),
        })
        self.project = self.store.load(self.project['id'])
        self.lesson = self.project['lessons'][0]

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
                im.paste((20, 40, 80, 255), (x, y, min(1920, x + w), min(1080, y + h)))
                im.save(png)
                assets[(s['id'], layer['id'])] = png
        return assets

    def _author_and_approve(self, title_id, body_id):
        timing = {
            'duration': 1.0, 'source_duration': 1.0,
            'words': [{'start': 0.0, 'end': 0.8, 'text': '字体核验'}],
            'kept_spans': [{'source_start': 0.0, 'source_end': 1.0, 'output_start': 0.0, 'output_end': 1.0}],
        }
        with patch('production_layered_design.lesson_timing', return_value=timing), \
                patch('production_layered_design.capture_scenes', side_effect=self._fake_captures):
            session = prepare(self.store, self.store.load(self.project['id']),
                              self.store.load(self.project['id'])['lessons'][0])
            folder = Path(session['folder'])
            self.service.action({
                'action': 'register_codex_thread', 'project_id': self.project['id'],
                'lesson_id': self.lesson['id'], 'session_id': session['id'],
                'thread_id': '6c40164e-f98a-4b18-9417-a4bbeea1247d',
                'cwd': session['project_folder'],
            })
            draft = {
                'fonts': {'title': title_id, 'body': body_id},
                'scenes': [{
                    'start': 0, 'title': '字体测试', 'visual_mode': 'presenter', 'sample_ref': 'S01',
                    'layers': [
                        {'kind': 'image', 'source': 'full', 'x': 0, 'y': 0, 'w': 1920, 'h': 1080},
                        {'kind': 'person', 'x': 1200, 'y': 140, 'w': 600, 'h': 940},
                        {'kind': 'text', 'role': 'title', 'text': '标题直用样片字体', 'size': 56,
                         'color': '#112233', 'x': 120, 'y': 140, 'w': 900, 'h': 80},
                        {'kind': 'text', 'role': 'body', 'text': '正文直用样片字体', 'size': 32,
                         'color': '#223344', 'x': 120, 'y': 260, 'w': 900, 'h': 60},
                    ],
                }],
            }
            write_json(folder / 'draft.json', draft)
            renders = render_session(self.store, folder)
            doc = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
            write_json(folder / 'review.json', {
                'approved': True, 'manifest_digest': doc['digest'],
                'scene_ids': [renders[0]['id']],
                'imagegen': {'status': 'skipped', 'sources': [], 'note': '纯文字验证'},
                'sample_review': [{'scene_id': renders[0]['id'], 'sample_ref': 'S01',
                                   'approved': True, 'note': '样片字体直用验证通过'}],
                'common_rule_review': [],
            })
            self.service.action({
                'action': 'publish_layered_design', 'project_id': self.project['id'],
                'lesson_id': self.lesson['id'], 'session_id': session['id'],
            })
        proj = self.store.load(self.project['id'])
        scene = proj['lessons'][0]['scenes'][0]
        self.service.action({
            'action': 'approve_scene', 'project_id': proj['id'], 'lesson_id': self.lesson['id'],
            'scene_id': scene['id'], 'expected_signature': scene_signature(scene),
        })
        proj = self.store.load(self.project['id'])
        self.service.action({
            'action': 'approve_design', 'project_id': proj['id'], 'lesson_id': self.lesson['id'],
            'expected_design_signature': current_design_signature(proj['lessons'][0]),
        })
        return self.store.load(self.project['id'])

    def test_no_font_upload_uses_sample_project_fonts_directly_through_offline_prproj(self):
        ref_data = inspect_sample_fonts(self.donor)
        names = [row['postscript_name'] for row in ref_data['fonts']]
        self.assertEqual(names, ['SampleBodyFont-Regular', 'SampleTitleFont-Bold'])
        self.assertEqual(ref_data['check_status'], 'assumed_available')
        self.assertEqual(ref_data['missing_fonts'], [])

        self.assertNotIn('font', self.project['shared'])
        resolved = resolved_design_fonts(self.project)
        by_ps = {row['postscript_name']: key for key, row in resolved.items()}
        title_id, body_id = by_ps['SampleTitleFont-Bold'], by_ps['SampleBodyFont-Regular']
        self.assertIsNone(resolved[title_id]['path'])
        self.assertEqual(resolved[title_id]['source'], 'sample_project')

        proj = self._author_and_approve(title_id, body_id)
        work = self.root / 'offline-direct'
        work.mkdir()
        with patch('production_nle.layered_art', side_effect=self._fake_layered_art), \
                patch('production_premiere_compatibility.inspect', return_value={'status': 'ok', 'templates': {}}):
            artifact = produce_offline(self.service, proj, proj['lessons'][0], work, lambda *_: None, fps=30)

        written_fonts = read_written_text_fonts(artifact['pr_project']['path'])
        self.assertEqual(len(written_fonts), 2)
        by_text = dict(written_fonts)
        self.assertIn('SampleTitleFont-Bold', by_text['标题直用样片字体'])
        self.assertIn('SampleBodyFont-Regular', by_text['正文直用样片字体'])

        report = json.loads(Path(artifact['structure_report']['path']).read_text(encoding='utf-8'))
        self.assertEqual(len(report['font_resolution']), 2)
        self.assertTrue(all(row['font_source'] == 'sample_project' for row in report['font_resolution']))
        self.assertTrue(all(row['baseline_source'] == 'fallback' for row in report['font_resolution']))

    def test_missing_font_blocks_design_gate_and_offline_until_replaced_by_upload_or_library(self):
        resolved = resolved_design_fonts(self.project)
        by_ps = {row['postscript_name']: key for key, row in resolved.items()}
        title_id, body_id = by_ps['SampleTitleFont-Bold'], by_ps['SampleBodyFont-Regular']
        proj = self._author_and_approve(title_id, body_id)

        # Mark SampleBodyFont-Regular as missing without replacement -> must block everywhere.
        self.service.action({
            'action': 'sample_font_check', 'project_id': proj['id'],
            'expected_revision': proj['revision'],
            'missing_fonts': ['SampleBodyFont-Regular'], 'replacements': {},
        })
        blocked = self.store.load(proj['id'])
        self.assertEqual(sample_font_status(blocked)['check_status'], 'missing_unresolved')
        with self.assertRaisesRegex(ValueError, 'SampleBodyFont-Regular'):
            require_sample_fonts_resolved(blocked)
        with self.assertRaisesRegex(ValueError, 'SampleBodyFont-Regular'):
            prepare(self.store, blocked, blocked['lessons'][0])
        with self.assertRaisesRegex(ValueError, 'SampleBodyFont-Regular'):
            self.service.check_gate(blocked, blocked['lessons'][0], 'premiere_produce')
        with self.assertRaisesRegex(ValueError, 'SampleBodyFont-Regular'):
            produce_offline(self.service, blocked, blocked['lessons'][0], self.root / 'blocked', lambda *_: None, fps=30)

        # Provide replacement from local_font_library (dedicated non-system dir).
        lib_dir = self.root / 'my-font-lib'
        lib_dir.mkdir()
        lib_font = lib_dir / 'replacement.ttf'
        shutil.copy2(FONT, lib_font)
        expected_ps = postscript_font(lib_font)
        with patch.dict(os.environ, {'SHIJING_FONT_LIBRARY_DIR': str(lib_dir)}):
            candidates = local_font_library_candidates()
            self.assertTrue(any(Path(c['path']) == lib_font.resolve() for c in candidates))
            self.service.action({
                'action': 'sample_font_check', 'project_id': blocked['id'],
                'expected_revision': blocked['revision'],
                'missing_fonts': ['SampleBodyFont-Regular'],
                'replacements': {'SampleBodyFont-Regular': {'kind': 'local_library', 'path': str(lib_font.resolve())}},
            })
        resolved_proj = self.store.load(blocked['id'])
        self.assertEqual(sample_font_status(resolved_proj)['check_status'], 'resolved')
        scene = resolved_proj['lessons'][0]['scenes'][0]
        self.service.action({
            'action': 'approve_scene', 'project_id': resolved_proj['id'], 'lesson_id': self.lesson['id'],
            'scene_id': scene['id'], 'expected_signature': scene_signature(scene),
        })
        resolved_proj = self.store.load(blocked['id'])
        self.service.action({
            'action': 'approve_design', 'project_id': resolved_proj['id'], 'lesson_id': self.lesson['id'],
            'expected_design_signature': current_design_signature(resolved_proj['lessons'][0]),
        })
        resolved_proj = self.store.load(blocked['id'])
        work = self.root / 'offline-replaced'
        work.mkdir()
        with patch('production_nle.layered_art', side_effect=self._fake_layered_art), \
                patch('production_premiere_compatibility.inspect', return_value={'status': 'ok', 'templates': {}}):
            artifact = produce_offline(self.service, resolved_proj, resolved_proj['lessons'][0], work, lambda *_: None, fps=30)
        by_text = dict(read_written_text_fonts(artifact['pr_project']['path']))
        self.assertIn(expected_ps, by_text['正文直用样片字体'])
        self.assertIn('SampleTitleFont-Bold', by_text['标题直用样片字体'])

        # Also verify replacement via uploaded project font works cleanly.
        upload_copy = self.root / 'uploaded-rep.ttf'
        shutil.copy2(FONT, upload_copy)
        self.service.action({
            'action': 'font_variants', 'project_id': resolved_proj['id'],
            'paths': [str(upload_copy)], 'import_id': 'rep-upload',
        })
        after_upload = self.store.load(resolved_proj['id'])
        from production_asset_management import catalog
        uploaded_id = catalog(after_upload)['font'][0]['id']
        self.service.action({
            'action': 'sample_font_check', 'project_id': after_upload['id'],
            'expected_revision': after_upload['revision'],
            'missing_fonts': ['SampleBodyFont-Regular'],
            'replacements': {'SampleBodyFont-Regular': {'kind': 'uploaded', 'asset_id': uploaded_id}},
        })
        self.assertEqual(sample_font_status(self.store.load(after_upload['id']))['check_status'], 'resolved')

    def test_system_windows_fonts_directory_and_parent_are_rejected(self):
        for forbidden in (r'C:\Windows\Fonts', r'C:\Windows\Fonts\sub', r'C:\Windows'):
            with self.subTest(path=forbidden), \
                    patch.dict(os.environ, {'SHIJING_FONT_LIBRARY_DIR': forbidden}):
                with self.assertRaisesRegex(ValueError, '禁止扫描系统盘字体目录'):
                    local_font_library_candidates()

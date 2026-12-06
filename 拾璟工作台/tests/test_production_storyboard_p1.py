import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from atomic_json import read
from production_storyboard_p1 import (
    anchor_near_speech, capacity_basis, check_rendered, file_sha, measure_state, multi_decisions, prepare_plan, verify_evidence,
)


def layer(kind, id_, x, y, w, h, **values):
    return dict(kind=kind, id=id_, x=x, y=y, w=w, h=h, opacity=1, **values)


class StoryboardP1Tests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.image = self.picture('horizontal.png', (600, 400), 'white')
        self.full = self.picture('plate.png', (1920, 1080), 'gray')
        self.body = layer('text', 2, 80, 80, 800, 400, text='图解测试', role='body')
        self.board = layer('image', 1, 0, 0, 1920, 1080, source='full', path=self.full)
        self.teaching = layer('image', 3, 900, 80, 600, 400, source='illustration:horizontal.png', path=self.image)
        self.spec = {'origin': 'generated', 'layer_id': 3, 'anchor_frame': 15, 'anchor': '卡尺',
                     'content': '卡尺测量圆柱', 'composition': '器具留余量', 'slot': [900, 80, 600, 400]}
        self.row = {'start_frame': 0, 'visual_mode': 'full', 'reason': '图解卡尺工作方式', 'images': [self.spec],
                    'is_new_pattern': True, 'new_pattern_reason': '使用独立设备图解',
                    'new_pattern_evidence': '实样全屏单图的教学结构'}
        self.document = {'scenes': [self.row], 'jump_reviews': {}}
        self.timing = {'duration': 4, 'kept_spans': [
            dict(source_start=0, source_end=2, output_start=0, output_end=2),
            dict(source_start=4, source_end=6, output_start=2, output_end=4),
        ]}
        obs = {'sample_id': 'example', 'video_sha256': 'v', 'project_sha256': 'p', 'second': 2.0,
               'frame_index': 60, 'frame_sha256': 'frame', 'objects': [], 'mode': 'full', 'content_type': 'process',
               'layout': {'images': [[0, 0, .3, .4]], 'body': [0, 0, .4, .4]}}
        self.library = {'samples': {'example': {'observations': [obs]}},
                        'approved_skin': {'version': 1, 'token': 'isolated', 'image_style': '写实为主'}}
        self.public = {'skeletons': {}}

    def picture(self, name, size, color):
        path = self.folder / name
        Image.new('RGB', size, color).save(path)
        return str(path)

    def lock(self):
        return prepare_plan(self.document, self.library, self.public, self.timing)

    def test_anchor_breath_nine_frames_and_exact_fifteen_frame_boundary(self):
        original_document, original_timing = self.document, self.timing
        for anchor, speech in ((3845, 3854), (6051, 6060), (10203, 10212)):
            self.assertTrue(anchor_near_speech(anchor, [{'start': speech / 30, 'end': (speech + 1) / 30}]))
            self.spec['anchor_frame'] = anchor
            duration = (anchor + 30) / 30
            self.document = {'scenes': [{**self.row, 'images': []},
                                        {**self.row, 'start_frame': anchor, 'images': [self.spec]}],
                             'jump_reviews': {}}
            self.timing = {'duration': duration, 'kept_spans': [
                dict(source_start=0, source_end=duration, output_start=0, output_end=duration)],
                'words': [{'start': speech / 30, 'end': (speech + 1) / 30}]}
            self.lock()
        self.document, self.timing = original_document, original_timing
        self.spec['anchor_frame'] = 45
        for gap in (9, 15):
            for word_start in (self.spec['anchor_frame'] + gap, self.spec['anchor_frame'] - gap):
                with self.subTest(gap=gap, word_start=word_start):
                    self.timing['words'] = [{'start': word_start / 30, 'end': word_start / 30}]
                    self.lock()

    def test_anchor_breath_sixteen_frames_rejected_before_and_after_word(self):
        self.spec['anchor_frame'] = 45
        for word in (self.spec['anchor_frame'] + 16, self.spec['anchor_frame'] - 16):
            self.timing['words'] = [{'start': word / 30, 'end': word / 30}]
            with self.assertRaisesRegex(ValueError, '配图锚点没有对应到剪后口播'):
                self.lock()

    def test_anchor_breath_cannot_cross_scene_boundary(self):
        self.spec['anchor_frame'] = 120
        self.timing['words'] = [{'start': 119 / 30, 'end': 119 / 30}]
        with self.assertRaisesRegex(ValueError, '配图口播锚点须落在该幕实际时间内'):
            self.lock()

    def run_gate(self, columns=None, motion=(), before_color='gray'):
        locked = self.lock()
        scene = {'id': 'fixture', 'plan': {'scene': {'start': 0, 'end': 4}, 'visual_mode': self.row['visual_mode'],
                 'layers': [self.board, self.body, self.teaching] if columns is None else columns,
                 'composition_preview': {'path': self.full}}}
        receipt = {'image_sha256': file_sha(self.teaching['path']), 'backend': 'fixture', 'model': 'fixture',
                   'execution_ref': 'fixture', 'prompt_sha256': locked['scenes'][0]['images'][0]['prompt_sha256']} if self.row['images'] else None

        def capture(project, scenes, folder):
            for s in scenes:
                fill = before_color if s['id'].endswith('before') else 'blue'
                s['plan']['composition_preview'] = {'path': self.picture(s['id'] + '.png', (1920, 1080), fill)}

        source = {name: {'path': path, 'sha256': file_sha(path)}
                  for name, path in (('before', self.image), ('after', self.full))}
        with patch('production_storyboard_p1.source_join_evidence', return_value={'join-60': source}):
            return check_rendered({}, [scene], [{'mid_changes': list(motion)}], locked,
                                  {'plan_digest': locked['digest'], 'image_receipts': {self.teaching['source']: receipt}},
                                  self.image, self.folder, capture)

    def test_full_to_presenter_scene_switch_covers_confirmed_jump(self):
        self.document={'scenes':[self.row,{'start_frame':60,'visual_mode':'presenter',
                                         'reason':'结尾由讲师直接说明，无需配图','images':[],
                                         'is_new_pattern':True,'new_pattern_reason':'讲师收尾',
                                         'new_pattern_evidence':'样片讲师画面'}],
                       'jump_reviews':{'join-60':{'status':'confirmed','observation':'讲师位置跳动'}}}
        locked=self.lock()
        scenes=[{'id':'full','plan':{'scene':{'start':0,'end':2},'visual_mode':'full',
                'layers':[self.board,self.body,self.teaching], 'composition_preview':{'path':self.full}}},
                {'id':'presenter','plan':{'scene':{'start':2,'end':4},'visual_mode':'presenter',
                'layers':[layer('person',10,0,0,1920,1080,source='person',path=self.full)],
                'composition_preview':{'path':self.full}}}]
        receipt={'image_sha256':file_sha(self.image),'backend':'fixture','model':'fixture',
                 'execution_ref':'fixture','prompt_sha256':locked['scenes'][0]['images'][0]['prompt_sha256']}
        source={'before':{'path':self.image,'sha256':file_sha(self.image)},
                'after':{'path':self.full,'sha256':file_sha(self.full)}}
        with patch('production_storyboard_p1.source_join_evidence',return_value={'join-60':source}):
            report=check_rendered({},scenes,[{'mid_changes':[]},{'mid_changes':[]}],locked,
                                  {'plan_digest':locked['digest'],
                                   'image_receipts':{self.teaching['source']:receipt}},
                                  self.image,self.folder,lambda *args:None)
        self.assertEqual(report['issues'],[])
        self.assertEqual(report['jump_cut_coverage'][0]['method'],'scene_switch')
        self.assertEqual(report['jump_cut_coverage'][0]['aligned_frame'],60)

    def test_nonfull_scene_switch_still_rejects_uncovered_jump(self):
        self.document={'scenes':[{'start_frame':0,'visual_mode':'presenter','images':[],
                                  'reason':'讲师引入概念','is_new_pattern':True,
                                  'new_pattern_reason':'讲师说明','new_pattern_evidence':'样片讲师画面'},
                                 {'start_frame':60,'visual_mode':'presenter','images':[],
                                  'reason':'讲师继续说明','is_new_pattern':True,
                                  'new_pattern_reason':'讲师说明','new_pattern_evidence':'样片讲师画面'}],
                       'jump_reviews':{'join-60':{'status':'confirmed','observation':'讲师位置跳动'}}}
        locked=self.lock()
        person=layer('person',1,0,0,1920,1080,source='person',path=self.full)
        scenes=[{'id':str(i),'plan':{'scene':{'start':start,'end':end},
                                    'visual_mode':'presenter','layers':[person],
                                    'composition_preview':{'path':self.full}}}
                for i,(start,end) in enumerate(((0,2),(2,4)))]
        source={'before':{'path':self.image,'sha256':file_sha(self.image)},
                'after':{'path':self.full,'sha256':file_sha(self.full)}}
        with patch('production_storyboard_p1.source_join_evidence',return_value={'join-60':source}):
            with self.assertRaisesRegex(ValueError,'无有效覆盖'):
                check_rendered({},scenes,[{'mid_changes':[]},{'mid_changes':[]}],locked,
                               {'plan_digest':locked['digest'],'image_receipts':{}},
                               self.image,self.folder,lambda *args:None)
        self.assertEqual(read(self.folder/'storyboard-checks.json')['issues'][0]['code'],'uncovered_jump')

    def test_three_prompt_parts_approved_style_and_measured_basis(self):
        plan = self.lock()
        self.assertEqual(plan['capacity_basis']['groups']['full/1']['range'], [.75, .75])
        self.assertEqual(plan['capacity_basis']['minimum_visible_width']['source'], 'fallback')
        prompt = plan['scenes'][0]['images'][0]['prompt']
        self.assertEqual(len(prompt.splitlines()), 3)
        for entry in ('卡尺测量圆柱', '3:2', '写实摄影'):
            self.assertIn(entry, prompt)
        self.library['approved_skin'] = None
        with self.assertRaisesRegex(ValueError, '尚未批准'):
            self.lock()

    def test_nonapproved_skeleton_and_unexplained_text_are_rejected(self):
        self.row['skeleton_id'] = 'unapproved'
        with self.assertRaisesRegex(ValueError, '骨架未批准'):
            self.lock()
        del self.row['skeleton_id']
        self.row.update(images=[], reason='')
        with self.assertRaisesRegex(ValueError, '教学理由'):
            self.lock()

    def test_approved_text_only_skeleton_cannot_acquire_an_image_slot(self):
        self.row.update(skeleton_id='text-bone', skeleton_version=1, is_new_pattern=False)
        self.public['skeletons']['text-bone'] = {
            'mode':'full', 'version':1, 'slots':{'title':1, 'body':1}}
        with self.assertRaisesRegex(ValueError, '没有教学配图槽位'):
            self.lock()

    def test_side_four_and_five_are_automatically_rejected(self):
        plate = {**self.board, 'source': 'side'}
        person = layer('person', 20, 0, 0, 720, 1080, source='person')
        for count in (4, 5):
            with self.subTest(count=count):
                images = [{**self.teaching, 'id': i + 30} for i in range(count)]
                issues = []
                row = {'ratio_targets': {}}
                measure_state(row, [plate, person, self.body, *images],
                              {l['id']: {'role': 'main'} for l in images}, 0, issues, 'side')
                failure = next(entry for entry in issues if entry['code'] == 'person_capacity')
                self.assertIn(str(count), failure['detail'])
                self.assertEqual(failure['adjustments'], ['换全屏板', '拆成多张分镜', '顺序展示'])

    def test_progressive_copy_checks_ratio_at_complete_layout_only(self):
        self.document['jump_reviews']['join-60'] = {'status': 'continuous', 'observation': '相邻讲师画面连续'}
        first = {**self.body, 'h': 200, 'reveal_at': 1}
        second = {**self.body, 'id': 4, 'y': 280, 'h': 200, 'reveal_at': 2}
        report = self.run_gate(columns=[self.board, first, second, self.teaching])
        states = report['scene_checks'][0]['states']
        self.assertEqual([state['frame'] for state in states], [0, 30, 60])
        self.assertIsNone(states[0]['image_to_body'])
        self.assertGreater(states[1]['image_to_body'], states[2]['ratio_target']['range'][1])
        self.assertEqual(states[2]['image_to_body'], .75)
        self.assertEqual(report['issues'], [])

        narrow = [{**first, 'w': 400}, {**second, 'w': 400}]
        with self.assertRaisesRegex(ValueError, '图文比'):
            self.run_gate(columns=[self.board, *narrow, self.teaching])
        issues = read(self.folder / 'storyboard-checks.json')['issues']
        self.assertEqual([(issue['frame'], issue['code']) for issue in issues], [(60, 'ratio_range')])

        with self.assertRaisesRegex(ValueError, '缺少可复核的图文比依据'):
            self.run_gate(columns=[self.board, self.teaching])
        issues = read(self.folder / 'storyboard-checks.json')['issues']
        self.assertEqual([(issue['frame'], issue['code']) for issue in issues], [(0, 'ratio_basis')])

    def test_square_native_file_and_capacity_rejection(self):
        self.teaching['path'] = self.picture('square.png', (400, 400), 'white')
        self.spec['slot'] = [900, 80, 240, 160]
        self.teaching.update(w=240, h=160)
        with self.assertRaisesRegex(ValueError, '宽高比'):
            self.run_gate()
        issues = read(self.folder / 'storyboard-checks.json')['issues']
        self.assertEqual({row['code'] for row in issues}, {'aspect', 'image_size', 'ratio_range'})
        self.assertTrue(all(row['adjustments'] for row in issues))

    def test_full_covers_confirmed_jump_and_real_state_files_are_required(self):
        self.document['jump_reviews']['join-60'] = {'status': 'confirmed', 'observation': '前后讲师位置变化'}
        change = {'frame': 60, 'trigger': '看定位', 'description': '图移到右侧',
                  'layers': [{'layer_id': 3, 'after': {'x': 1010}}]}
        report = self.run_gate(motion=[change])
        self.assertEqual(report['jump_cut_coverage'][0]['method'], 'full_screen_cover')
        event = report['scene_checks'][0]['mid_changes'][0]
        self.assertEqual(event['layers'][0]['before']['x'], 900)
        self.assertNotEqual(event['state_images']['before']['sha256'], event['state_images']['after']['sha256'])
        verify_evidence(report, self.folder)
        Path(event['state_images']['after']['path']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, '取证图已变化|状态图'):
            verify_evidence(report, self.folder)
        with self.assertRaisesRegex(ValueError, '实渲染一致'):
            self.run_gate(motion=[change], before_color='blue')

    def test_missing_cover_no_reason_blocks_but_reasoned_exception_is_logged(self):
        self.row.update(visual_mode='presenter', images=[], reason='本段纯讲师口述，不需要配图')
        self.document['jump_reviews']['join-60'] = {'status': 'confirmed', 'observation': '老师头部跳动'}
        person = layer('person', 1, 0, 0, 1920, 1080, source='person', path=self.full)
        with self.assertRaisesRegex(ValueError, '无有效覆盖'):
            self.run_gate(columns=[person])
        self.document['jump_reviews']['join-60']['exception'] = '仅在段尾保留极小讲师画面供审阅'
        report = self.run_gate(columns=[person])
        self.assertEqual(report['jump_cut_coverage'][0]['method'], 'reasoned_exception')
        self.assertIsNone(report['jump_cut_coverage'][0]['aligned_frame'])

    def test_capacity_measurement_preserves_source_receipts(self):
        row = capacity_basis(self.library)['groups']['full/1']['frames'][0]
        self.assertEqual((row['video_sha256'], row['project_sha256'], row['frame_index']), ('v', 'p', 60))
        self.assertEqual(row['image_widths_1080p'], [576])

    def test_multi_image_decision_checks_layout_and_comparison(self):
        first = {'start_frame': 0, 'end_frame': 45, 'visual_mode': 'full',
                 'images': [{'layer_id': 3, 'anchor_frame': 0}, {'layer_id': 4, 'anchor_frame': 23}]}
        decision = {'mode': 'full_screen', 'reason': '要把两个对象同时对照',
                    'relationship': 'comparison', 'detail': 'normal', 'scene_starts': [0]}
        lock = {'scenes': [first], 'joins': [], 'jump_reviews': {}, 'multi_image_decisions': [decision]}
        a = {'layer_id': 3, 'visible_box': [0, 0, 400, 300]}
        b = {'layer_id': 4, 'visible_box': [500, 0, 400, 300]}
        both = {0: [{'frame': 0, 'image_count': 2, 'images': [a, b]}]}
        issues = []
        self.assertEqual(multi_decisions(lock, both, issues)[0]['duration_seconds'], 1.5)
        self.assertEqual(issues, [])
        sequential = {0: [{'frame': 0, 'image_count': 1, 'images': [a]},
                          {'frame': 23, 'image_count': 1, 'images': [b]}]}
        multi_decisions(lock, sequential, issues)
        self.assertEqual(issues[0]['code'], 'multi_mode')
        first['visual_mode'] = 'side'
        decision.update(mode='lecturer_sequential', relationship='listing', reason='连续讲师口播依序看图')
        issues.clear()
        multi_decisions(lock, sequential, issues)
        self.assertEqual(issues, [])
        lock['joins'] = [{'id': 'join-20', 'frame': 20}]
        multi_decisions(lock, sequential, issues)
        self.assertEqual(issues[0]['code'], 'multi_mode')
        first.update(end_frame=23, images=first['images'][:1])
        lock.update(scenes=[first, {'start_frame': 23, 'end_frame': 45, 'visual_mode': 'full',
                                    'images': [{'layer_id': 4, 'anchor_frame': 23}]}])
        decision.update(mode='split_scenes', scene_starts=[0, 23], reason='两张图分别独立讲解')
        issues.clear()
        multi_decisions(lock, {0: sequential[0][:1], 23: sequential[0][1:]}, issues)
        self.assertEqual(issues, [])

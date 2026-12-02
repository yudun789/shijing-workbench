import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from production_ai_proposals import checked_edit, edit_trial
from production_design_review import body_repair_operations, review_edit_payload
from production_scene_layout import refine
from production_visual_profile import geometry_issues, usable_body_box
from test_review_layout_pptimg import side_fixture
from text_editing import MIN_LINE_HEIGHT, MIN_PARAGRAPH_GAP


class SideFitTests(unittest.TestCase):
    def fixture(self, texts, title='分辨率', gap=20):
        project, lesson, scene = side_fixture()
        plan = scene['plan']
        plan['scene'].update(title=title, points=list(texts))
        layout = plan['layout']
        layout.update(line_height=1.3, group_gap=gap, kind='sample_text_stack')
        original = copy.deepcopy(layout['nodes'][0])
        nodes = []
        y = 390.32
        for index, text in enumerate(texts):
            item = copy.deepcopy(original)
            lines = text.split('\n')
            item.update(id=index, text=text, lines=lines, x=241, y=y, w=735,
                        h=52*len(lines), font_size=40, marker='dot')
            item.pop('line_height', None)
            nodes.append(item)
            y += item['h'] + gap
        layout.update(nodes=nodes, pages=[[n['id'] for n in nodes]])
        return project, lesson, scene

    def assert_safe(self, project, scene, before):
        plan = scene['plan'] if 'plan' in scene else scene
        box = usable_body_box(project, plan)
        issues = geometry_issues(plan, project=project)
        self.assertFalse(any('超出安全框' in issue or '标题区域重叠' in issue for issue in issues), issues)
        for item in plan['layout']['nodes']:
            self.assertGreaterEqual(item['y'], box['y'] - 0.01)
            self.assertLessEqual(item['y'] + item['h'], box['y'] + box['h'] + 0.01)
            self.assertEqual(item['font_size'], 40)
            self.assertGreaterEqual(item.get('line_height', plan['layout']['line_height']), MIN_LINE_HEIGHT)
        self.assertEqual(project['regions'], before['regions'])
        self.assertEqual(project['visual_profile'], before['visual_profile'])
        self.assertEqual(plan['scene']['title'], before['lessons'][0]['scenes'][0]['plan']['scene']['title'])
        self.assertEqual(plan['title_font_size'], 68)
        self.assertNotIn('side', project['visual_profile']['titles'])
        self.assertNotIn('sample_title', plan)

    def repaired(self, texts, title='分辨率', gap=20):
        project, lesson, scene = self.fixture(texts, title, gap)
        before = copy.deepcopy(project)
        result = refine(project, lesson, scene, {'reflow'})
        self.assert_safe(project, result, before)
        proposal = body_repair_operations(project, lesson, scene)
        payload = review_edit_payload(project, scene, '收紧正文')
        checked = checked_edit(proposal, payload)
        trial = edit_trial(project, lesson, scene, checked)
        self.assert_safe(project, trial, before)
        self.assertEqual(project, before)
        return result, proposal, trial

    def test_three_points_with_wrapped_last_point_fit_by_gap_only(self):
        texts = ['模拟仪表：标尺最小刻度的一半', '数字仪表：显示末位的一个单位',
                 '与灵敏度的区别：感知多小的变化，\n而非放大多少']
        result, proposal, trial = self.repaired(texts)
        self.assertEqual([len(n['lines']) for n in result['layout']['nodes']], [1, 1, 2])
        self.assertAlmostEqual(result['layout']['nodes'][0]['y'], 448.32)
        self.assertAlmostEqual(result['layout']['group_gap'], 9.34)
        self.assertTrue(all(n['line_height'] == 1.3 for n in result['layout']['nodes']))
        self.assertTrue(all(op['type'] == 'node' for op in proposal['operations']))
        self.assertEqual(trial['plan']['layout']['nodes'][-1]['text'], texts[-1])

    def test_four_single_line_points_fit_by_gap_only(self):
        examples = [
            ('电测法的主要优点', ['灵敏度与精确度高', '测量范围广', '适用于高频信号的动态测量', '对被测系统的干扰小']),
            ('信号调节器', ['放大', '整形', '滤波', '形成适合记录或显示的电信号']),
        ]
        for title, texts in examples:
            with self.subTest(title=title):
                result, proposal, _ = self.repaired(texts, title)
                self.assertEqual([len(n['lines']) for n in result['layout']['nodes']], [1, 1, 1, 1])
                self.assertAlmostEqual(result['layout']['group_gap'], (236.68 - 10 - 208) / 3)
                self.assertTrue(all(op['type'] == 'node' for op in proposal['operations']))

    def test_three_points_with_explicit_break_preserve_text_and_current_tight_gap(self):
        texts = ['稳态条件下，输出保持输入频率', '幅值与相位可以变化',
                 '利用频率识别有效信号、\n抑制其他干扰']
        result, _, _ = self.repaired(texts, '频率保持性', gap=6)
        self.assertAlmostEqual(result['layout']['group_gap'], 6)
        self.assertEqual([n['text'] for n in result['layout']['nodes']], texts)

    def test_two_points_with_one_wrapped_point_still_fit(self):
        self.repaired(['静态特性：被测量不随时间\n变化或变化缓慢', '动态特性：被测量随时间变化'],
                      '静态特性与动态特性')

    def test_line_height_reduction_is_emitted_as_executable_style_ops(self):
        texts = ['第一项', '第二项', '第三项', '第四项', '第五项']
        result, proposal, trial = self.repaired(texts)
        self.assertTrue(any(op['type'] == 'style' and op['line_height'] < 1.3 for op in proposal['operations']))
        self.assertTrue(all(MIN_LINE_HEIGHT <= n['line_height'] < 1.3 for n in result['layout']['nodes']))
        self.assertEqual([n['line_height'] for n in result['layout']['nodes']],
                         [n['line_height'] for n in trial['plan']['layout']['nodes']])

    def test_extreme_content_explicitly_fails_at_contract_floors_without_mutation(self):
        project, lesson, scene = self.fixture(['必须保留的正文'] * 12)
        before = copy.deepcopy(project)
        for operation in (lambda: refine(project, lesson, scene, {'reflow'}),
                          lambda: body_repair_operations(project, lesson, scene)):
            with self.assertRaisesRegex(ValueError, '段间距最低 0px、行高最低 1.05 倍'):
                operation()
            self.assertEqual(project, before)
        self.assertEqual(MIN_PARAGRAPH_GAP, 0)
        self.assertEqual(MIN_LINE_HEIGHT, 1.05)


if __name__ == '__main__':
    unittest.main()

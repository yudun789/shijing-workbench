import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from production_design_review import normalize_edits
from production_pipeline import execute_job
from production_service import ProductionService
from codex_agent_adapter import task_instruction
from test_project_layout_rules import fixture


class ReviewReworkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.start = patch.object(ProductionService, '_start')
        self.start.start()
        self.addCleanup(self.start.stop)
        self.service = ProductionService(SimpleNamespace(), SimpleNamespace(), SimpleNamespace(), self.temp.name)
        project = self.service.store.create('审核返工测试')
        project = self.service.store.add_lesson(project['id'], '已有四十个画面')
        source = fixture()
        project['typography'] = source['typography']
        project['lessons'][0]['scenes'] = []
        for index in range(40):
            scene = copy.deepcopy(source['lessons'][0]['scenes'][0])
            scene['id'] = f'J-S{index + 1:02d}'
            scene['plan']['scene']['id'] = scene['id']
            project['lessons'][0]['scenes'].append(scene)
        self.project = self.service.store.save(project, 'test_fixture')
        self.lesson = self.project['lessons'][0]
        self.original = copy.deepcopy(self.lesson['scenes'])
        self.proposal = {'summary': '正文右移两像素', 'operations': [{'type': 'move', 'ids': [0], 'dx': 2, 'dy': 0}]}

    def queue(self, options=None):
        return self.service.action({
            'action': 'task', 'project_id': self.project['id'], 'lesson_id': self.lesson['id'],
            'kind': 'design', 'options': options or {'review_only': True},
        })

    def run_review(self, edits):
        job = self.queue()
        verdicts = [
            {'approved': False, 'needs_rework': True, 'edits': edits},
            {'approved': True, 'needs_rework': False},
        ]
        with patch('production_render.build_design') as build, \
                patch.object(self.service, 'require_generation') as require_generation, \
                patch('local_agent.invoke', side_effect=verdicts) as invoke:
            execute_job(self.service, job)
        build.assert_not_called()
        require_generation.assert_not_called()
        self.assertEqual(invoke.call_count, 2)
        return job, self.service.store.load(self.project['id'])['lessons'][0]

    def assert_only_first_changed(self, lesson):
        self.assertEqual(len(lesson['scenes']), 40)
        first = lesson['scenes'][0]
        self.assertEqual(first['plan']['layout']['nodes'][0]['x'],
                         self.original[0]['plan']['layout']['nodes'][0]['x'] + 2)
        self.assertEqual(lesson['scenes'][1:], self.original[1:])
        self.assertIsNone(first['approval'])
        self.assertEqual(len(first['history']), 1)

    def test_list_edits_apply_without_building_or_losing_other_scenes(self):
        job, lesson = self.run_review([{'scene_id': 'J-S01', **self.proposal}])
        self.assert_only_first_changed(lesson)
        self.assertNotIn('preflight_signature', job)
        self.assertEqual(job['execution_path'][0], '审核与返工（已有画面）')
        saved_job = json.loads((self.service.jobdir / (job['id'] + '.json')).read_text(encoding='utf-8'))
        self.assertTrue(saved_job['result']['review_only'])
        self.assertEqual(lesson['design_review_report']['changed_scenes'], ['J-S01'])

    def test_dict_edits_remain_supported(self):
        _, lesson = self.run_review({'J-S01': self.proposal})
        self.assert_only_first_changed(lesson)

    def test_number_and_id_list_locators_normalize(self):
        for locator in ({'scene_number': 1}, {'id': 'J-S01'}):
            self.assertEqual(normalize_edits([{**locator, **self.proposal}], self.original),
                             {'J-S01': self.proposal})
        self.assertEqual(normalize_edits({'1': self.proposal}, self.original), {'J-S01': self.proposal})

    def test_locked_scene_and_approved_review_leave_existing_scenes_identical(self):
        self.project['lessons'][0]['scenes'][0]['locked'] = True
        self.service.store.save(self.project, 'locked_fixture')
        before = self.service.store.load(self.project['id'])['lessons'][0]['scenes']
        job = self.queue()
        with patch('production_render.build_design') as build, patch('local_agent.invoke', return_value={
            'approved': False, 'needs_rework': True, 'edits': {'J-S01': self.proposal},
        }):
            execute_job(self.service, job)
        build.assert_not_called()
        self.assertEqual(self.service.store.load(self.project['id'])['lessons'][0]['scenes'], before)

    def test_two_rework_rounds_and_at_most_three_reviews(self):
        job = self.queue()
        with patch('local_agent.invoke', return_value={
            'approved': False, 'needs_rework': True, 'edits': {'J-S01': self.proposal},
        }) as invoke:
            execute_job(self.service, job)
        self.assertEqual(invoke.call_count, 3)
        scenes = self.service.store.load(self.project['id'])['lessons'][0]['scenes']
        self.assertEqual(scenes[0]['plan']['layout']['nodes'][0]['x'],
                         self.original[0]['plan']['layout']['nodes'][0]['x'] + 4)
        self.assertEqual(scenes[1:], self.original[1:])

    def test_prose_operations_use_existing_refine_contract(self):
        job = self.queue()
        with patch('local_agent.invoke', side_effect=[
            {'approved': False, 'needs_rework': True,
             'edits': [{'scene_id': 'J-S01', 'operations': ['正文右移两像素']}]},
            self.proposal,
            {'approved': True, 'needs_rework': False},
        ]) as invoke:
            execute_job(self.service, job)
        self.assertEqual([call.args[2] for call in invoke.call_args_list],
                         ['review_design', 'refine_layout', 'review_design'])
        self.assert_only_first_changed(self.service.store.load(self.project['id'])['lessons'][0])

    def check_summary_refinement(self, edit):
        job = self.queue()
        with patch('production_render.build_design') as build, patch('local_agent.invoke', side_effect=[
            {'approved': False, 'needs_rework': True, 'edits': {'J-S01': edit}},
            self.proposal,
            {'approved': True, 'needs_rework': False},
        ]) as invoke:
            execute_job(self.service, job)
        build.assert_not_called()
        self.assertEqual([call.args[2] for call in invoke.call_args_list],
                         ['review_design', 'refine_layout', 'review_design'])
        self.assertEqual(invoke.call_args_list[1].args[3]['instruction'], edit['summary'])
        self.assert_only_first_changed(self.service.store.load(self.project['id'])['lessons'][0])

    def test_empty_operations_with_summary_refines_and_applies(self):
        self.check_summary_refinement({'summary': '正文右移两像素', 'operations': []})

    def test_missing_operations_with_summary_refines_and_applies(self):
        self.check_summary_refinement({'summary': '正文右移两像素'})

    def test_empty_operations_and_summary_report_explicit_failure_without_edits(self):
        job = self.queue()
        with patch('production_render.build_design') as build, patch('local_agent.invoke', return_value={
            'approved': False, 'needs_rework': True,
            'edits': {'J-S01': {'summary': '', 'operations': []}},
        }) as invoke:
            execute_job(self.service, job)
        build.assert_not_called()
        self.assertEqual(invoke.call_count, 1)
        self.assertEqual(self.service.store.load(self.project['id'])['lessons'][0]['scenes'], self.original)
        self.assertEqual(job['review_edit_issues'][0]['message'], 'Agent 未提供可执行操作或修改说明')

    def test_unexecutable_summary_remains_a_review_issue(self):
        job = self.queue()
        summary = '讲师姓名尚未核实，需人工核对'
        with patch('local_agent.invoke', side_effect=[
            {'approved': False, 'needs_rework': True,
             'edits': {'J-S01': {'summary': summary, 'operations': []}}},
            {'summary': summary, 'operations': []},
        ]):
            execute_job(self.service, job)
        self.assertEqual(self.service.store.load(self.project['id'])['lessons'][0]['scenes'], self.original)
        self.assertEqual(job['review_edit_issues'][0]['summary'], summary)

    def test_overflow_refinement_receives_confirmed_box_and_moves_only_text(self):
        region = {'x': 223, 'y': 300, 'w': 1400, 'h': 700, 'confirmed': True}
        self.project['regions']['full'] = copy.deepcopy(region)
        scene = self.project['lessons'][0]['scenes'][0]
        scene['plan']['layout']['nodes'][0]['x'] = 200
        self.service.store.save(self.project, 'overflow_fixture')
        before = self.service.store.load(self.project['id'])
        job = self.queue()
        with patch('local_agent.invoke', side_effect=[
            {'approved': False, 'needs_rework': True,
             'edits': {'J-S01': {'summary': '首条正文超出安全框，请收进框内', 'operations': []}}},
            {'summary': '首条正文收进安全框', 'operations': [{'type': 'node', 'id': 0, 'x': 235}]},
            {'approved': True, 'needs_rework': False},
        ]) as invoke:
            execute_job(self.service, job)
        context = invoke.call_args_list[0].args[3]['scenes'][0]['edit_context']
        self.assertIn(0, context['selected_ids'])
        self.assertEqual(context['body_safe_box'], {key: region[key] for key in ('x', 'y', 'w', 'h')})
        self.assertEqual(invoke.call_args_list[1].args[3]['body_safe_box'], context['body_safe_box'])
        after = self.service.store.load(self.project['id'])
        node = after['lessons'][0]['scenes'][0]['plan']['layout']['nodes'][0]
        self.assertGreaterEqual(node['x'], region['x'])
        self.assertLessEqual(node['x'] + node['w'], region['x'] + region['w'])
        self.assertEqual(node['font_size'], scene['plan']['layout']['nodes'][0]['font_size'])
        self.assertEqual(after['regions'], before['regions'])
        self.assertEqual(after['lessons'][0]['scenes'][1:], before['lessons'][0]['scenes'][1:])

    def test_review_prompt_supplies_operation_schema_without_empty_ops_instruction(self):
        prompt = task_instruction('review_design')
        self.assertIn('selected_ids', prompt)
        self.assertIn('body_safe_box', prompt)
        self.assertIn('必须给出可执行 operations', prompt)
        self.assertIn('"type":"node"', prompt)
        self.assertNotIn('不支持的要求返回operations空数组', prompt)
        self.assertNotIn('只返回JSON：{"summary"', prompt)
        refine_prompt = task_instruction('refine_layout')
        self.assertIn('"type":"node"', refine_prompt)
        self.assertIn('保持字号和安全框', refine_prompt)

    def test_unexecutable_summary_does_not_skip_other_scenes_or_next_review(self):
        job = self.queue()
        with patch('local_agent.invoke', side_effect=[
            {'approved': False, 'needs_rework': True, 'edits': {
                'J-S01': self.proposal,
                'J-S02': {'summary': '讲师姓名尚未核实', 'operations': []},
            }},
            {'summary': '讲师姓名需人工核实', 'operations': []},
            {'approved': False, 'needs_rework': True, 'edits': {}},
        ]) as invoke:
            execute_job(self.service, job)
        self.assertEqual(invoke.call_count, 3)
        self.assert_only_first_changed(self.service.store.load(self.project['id'])['lessons'][0])
        self.assertEqual(job['review_edit_issues'][0]['scene_id'], 'J-S02')

    def test_invalid_operations_preserve_scenes_and_report_target(self):
        job = self.queue()
        with patch('local_agent.invoke', return_value={
            'approved': False, 'needs_rework': True,
            'edits': [{'scene_id': 'J-S01', 'operations': [{'type': 'unsupported'}]}],
        }):
            execute_job(self.service, job)
        self.assertEqual(self.service.store.load(self.project['id'])['lessons'][0]['scenes'], self.original)
        self.assertEqual(job['review_edit_issues'][0]['scene_id'], 'J-S01')

    def test_review_only_rejects_ppt_generation_options(self):
        with self.assertRaisesRegex(ValueError, '审核与返工'):
            self.queue({'review_only': True, 'according_to_ppt': True})


if __name__ == '__main__':
    unittest.main()

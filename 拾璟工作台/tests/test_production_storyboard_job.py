import copy
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agent_routing import AgentRouteError, image_route, save_settings
from local_agent import AgentAdapterError
from production_storyboard_images import generated_image
from production_storyboard_job import (agent_instruction, check_request, execute, image_review,
                                       known_jump_reviews, scope_revision, storyboard_failure_guidance)
from production_store import ProjectStore


class StoryboardJobTests(unittest.TestCase):
    def test_plan_instruction_requires_numeric_weight(self):
        self.assertIn('weight（100–900 数字，如 400/500/700）',agent_instruction('storyboard_plan'))

    def test_failure_guidance_exposes_only_clean_value_error_detail(self):
        summary=storyboard_failure_guidance(ValueError('字重超出允许范围'))['summary']
        self.assertIn('字重超出允许范围',summary)
        self.assertIn('设计稿校验未通过',summary)
        for error in (ValueError('C:\\secret\\a.py 失败'),
                      RuntimeError('字重超出允许范围'),
                      ValueError('Traceback (most recent call last):\n  File "secret.py"'),
                      ValueError('ValueError: 字重超出允许范围')):
            with self.subTest(error=repr(error)):
                guidance=storyboard_failure_guidance(error)
                self.assertNotIn('字重超出允许范围',guidance['summary'])
                self.assertNotIn('secret',guidance['summary'])
                self.assertNotIn('Traceback',guidance['summary'])

    def test_plan_instruction_prefers_word_start_frame(self):
        prompt = agent_instruction('storyboard_plan')
        self.assertIn('anchor_frame 优先选 words 中该词播报的起帧', prompt)

    def test_unapproved_skin_stops_before_agent_invoke(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            store = ProjectStore(Path(folder))
            project = store.create('未批准项目')
            project['workflow_version'] = 2
            service = SimpleNamespace(store=store)
            with patch('production_storyboard_job.invoke') as invoke:
                with self.assertRaisesRegex(ValueError, '项目配图风格尚未批准'):
                    check_request(project, {}, {}, store=store)
                with self.assertRaisesRegex(ValueError, '项目配图风格尚未批准'):
                    execute(service, {'options': {}}, project, {}, Path(folder), lambda *_: None)
                invoke.assert_not_called()

    def test_failure_guidance_maps_known_and_strips_unknown_traceback(self):
        skin = storyboard_failure_guidance(ValueError('项目配图风格尚未批准'))
        self.assertEqual((skin['code'], skin['action_target']), ('skin_unapproved', 'project_skin'))
        unknown = storyboard_failure_guidance('Traceback (most recent call last):\n  File "secret.py", line 9\nRuntimeError: private')
        self.assertEqual(unknown['code'], 'unknown')
        self.assertNotIn('Traceback', unknown['summary'])
        self.assertNotIn('secret.py', unknown['summary'])

    def test_failure_guidance_maps_agent_quota(self):
        for error in (AgentAdapterError('usage_limit', '账号达到上限'), 'Agent 用量已达上限', '额度已用尽', 'HTTP 429'):
            with self.subTest(error=str(error)):
                guidance = storyboard_failure_guidance(error)
                self.assertEqual((guidance['code'], guidance['action_target']), ('agent_quota', 'agent_settings'))

    def test_failure_guidance_maps_unavailable_model_and_cli(self):
        for error in (AgentRouteError('model_unavailable', '拒绝所选型号'),
                      AgentAdapterError('cli_missing', '无法启动'), '所选型号不可用', 'Agent CLI 不可用'):
            with self.subTest(error=str(error)):
                guidance = storyboard_failure_guidance(error)
                self.assertEqual((guidance['code'], guidance['action_target']), ('agent_config', 'agent_settings'))

    def test_failure_guidance_maps_timeout_and_invalid_response(self):
        for error in (AgentAdapterError('timeout_without_salvage', '没有完整回复'),
                      AgentAdapterError('invalid_response', '返回内容错误'),
                      '等待超时', '返回无法使用的结果', '缺少 plan 或 draft'):
            with self.subTest(error=str(error)):
                guidance = storyboard_failure_guidance(error)
                self.assertEqual((guidance['code'], guidance['action_target']),
                                 ('agent_timeout_or_format', 'agent_settings'))

    def test_failure_guidance_ignores_keywords_in_raw_traceback_paths(self):
        traceback = 'Traceback (most recent call last):\n  File "素材/文件/额度/模型.py", line 9\nRuntimeError: private'
        guidance = storyboard_failure_guidance(traceback)
        self.assertEqual(guidance['code'], 'unknown')
        self.assertNotIn('素材', guidance['summary'])
    def test_visual_review_requires_actual_images_and_preserves_local_identity(self):
        expected = {'I001': {'image_id': 'I001', 'scene_ids': ['scene-a'], 'path': 'actual.png', 'sha256': 'same'}}
        conclusion = {'image_review': {'consistent': True, 'note': '同一写实摄影风格', 'items': []}}
        with self.assertRaisesRegex(ValueError, '没有覆盖'):
            image_review(conclusion, expected)
        row = {'image_id': 'I001', 'scene_ids': ['wrong'], 'accepted': True, 'note': '光照柔和'}
        conclusion['image_review']['items'] = [row]
        with self.assertRaisesRegex(ValueError, '错误或重复'):
            image_review(conclusion, expected)
        row.update(scene_ids=['scene-a'], path='forged.png', sha256='wrong')
        image = image_review(conclusion, expected)['items'][0]
        self.assertEqual((image['path'], image['sha256']), ('actual.png', 'same'))
        row['accepted'] = False
        self.assertEqual(image_review(conclusion, expected)['status'], 'blocked')

    def test_single_rework_keeps_other_rows_and_rejects_retiming(self):
        old = {'plan': {'scenes': [{'start_frame': 0}, {'start_frame': 90, 'reason': 'old'}]},
               'draft': {'scenes': [{'start': 0, 'title': 'first'}, {'start': 3, 'title': 'second'}]}}
        plan, draft = copy.deepcopy(old['plan']), copy.deepcopy(old['draft'])
        draft['scenes'][0]['title'] = 'changed unintentionally'
        draft['scenes'][1]['title'] = 'requested change'
        scope_revision(plan, draft, old, 1)
        self.assertEqual([row['title'] for row in draft['scenes']], ['first', 'requested change'])
        draft['scenes'][1]['start'] = 4
        with self.assertRaisesRegex(ValueError, '时间切分'):
            scope_revision(plan, draft, old, 1)

    def test_known_cut_evidence_is_scoped_to_the_rough_version(self):
        lesson = {'rough_audio': {'signature': 'r1'}, 'confirmed_rough_jumps': {
            'rough_signature': 'r1', 'points': {'join-90': '已确认的讲师位移', 'join-45': '不在本次保留段'}}}
        joins = [{'id': 'join-90'}]
        self.assertEqual(set(known_jump_reviews(lesson, joins)), {'join-90'})
        lesson['rough_audio']['signature'] = 'r2'
        self.assertEqual(known_jump_reviews(lesson, joins), {})

    def test_cli_recovery_is_scoped_to_reported_session(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            session = '47f161c9-619b-4201-a9f9-671e2e8ef3cc'
            filename = 'exec-47f161c9-619b-4201-a9f9-671e2e8ef3cc.png'
            events = [{'type': 'thread.started', 'thread_id': session}]
            (root / filename).write_bytes(b'outside')
            with self.assertRaisesRegex(ValueError, '不在本次会话'):
                generated_image(events, filename, root)
            target = root / session / filename
            target.parent.mkdir()
            target.write_bytes(b'inside')
            self.assertEqual(generated_image(events, filename, root), (session, target.resolve()))

    def test_image_route_is_optional_separate_and_explicit(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            routes = {'analysis': None, 'design': None}
            with self.assertRaisesRegex(ValueError, '配置分镜生图'):
                image_route(root)
            selected = {'backend': 'codex', 'model': 'config-model', 'reasoning_effort': 'high'}
            save_settings(root, {'routes': routes, 'expected_revision': 0, 'image_generation': selected})
            self.assertEqual(image_route(root), selected)
            with self.assertRaisesRegex(ValueError, 'Codex CLI'):
                save_settings(root, {'routes': routes, 'expected_revision': 1,
                                     'image_generation': {**selected, 'backend': 'antigravity'}})

    def test_plan_instruction_requires_opening_and_ending_namebar(self):
        from production_storyboard_job import agent_instruction
        plan_prompt = agent_instruction('storyboard_plan')
        self.assertIn('首次讲师开场与整课结尾（最后一幕）讲师收束', plan_prompt)
        self.assertIn('讲师图层上方放置对应人名条', plan_prompt)

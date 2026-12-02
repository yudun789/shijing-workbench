import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from agent_routing import AgentRouteError, save_settings, settings
from antigravity_agent_adapter import select_configuration
from codex_agent_adapter import check_available
from local_agent import invoke
from production_common_rules import checked_rules


class AgentRoutingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.codex = {'backend': 'codex', 'model': 'fixture-first', 'reasoning_effort': 'high'}
        self.agy = {'backend': 'antigravity', 'model': 'fixture-second', 'reasoning_effort': 'medium'}
        env = patch.dict(os.environ, {'SHIJING_AGENT_COMMAND': ''})
        env.start()
        self.addCleanup(env.stop)

    def save(self, analysis, design, revision):
        return save_settings(self.root, {'routes': {'analysis': analysis, 'design': design},
                                         'expected_revision': revision})

    def adapter_result(self, command, **_):
        request = json.loads(Path(command[-2]).read_text('utf-8'))
        route = request['agent']
        result = {'version': 1, 'task': request['task'], 'selected_model': route['model']}
        result.update({'rules': self.rules} if request['task'] == 'common_rules' else {'scenes': []})
        Path(command[-1]).write_text(json.dumps(result), 'utf-8')
        self.commands.append((Path(command[1]).name, request))
        return subprocess.CompletedProcess(command, 0, b'', b'')

    def test_routes_are_independent_and_new_calls_use_settings_changes(self):
        self.commands, self.rules = [], []
        with patch('agent_routing.DEFAULT_DIRECTORY', self.root), patch('local_agent.subprocess.run', side_effect=self.adapter_result):
            self.save(self.codex, self.agy, 0)
            invoke(self.root, self.root/'analysis', 'common_rules', {})
            invoke(self.root, self.root/'design', 'plan_design', {})
            changed = {**self.agy, 'model': 'fixture-third', 'reasoning_effort': 'xhigh'}
            self.save(changed, self.agy, 1)
            invoke(self.root, self.root/'analysis-new', 'common_rules', {})
        self.assertEqual([name for name, _ in self.commands],
                         ['codex_agent_adapter.py', 'antigravity_agent_adapter.py', 'antigravity_agent_adapter.py'])
        self.assertEqual([row['agent'] for _, row in self.commands], [self.codex, self.agy, changed])
        final = json.loads((self.root/'agent-logs/analysis-new.jsonl').read_text('utf-8').splitlines()[-1])
        self.assertEqual(final['task_type'], 'analysis')
        self.assertEqual(final['requested_model'], changed['model'])
        self.assertEqual(final['selected_model'], changed['model'])
        self.assertEqual(final['reasoning_effort'], changed['reasoning_effort'])
        self.assertIsNone(final['actual_model'])

    def test_missing_route_does_not_start_subprocess(self):
        with patch('agent_routing.DEFAULT_DIRECTORY', self.root), patch('local_agent.subprocess.run') as run:
            with self.assertRaisesRegex(AgentRouteError, '配置'):
                invoke(self.root, self.root/'job', 'common_rules', {})
            run.assert_not_called()
        self.assertEqual(settings(self.root)['routes'], {'analysis': None, 'design': None})

    def test_model_error_does_not_retry_another_adapter(self):
        failure = subprocess.CompletedProcess([], 1, b'', b'AGENT_ROUTE[model_unavailable]: model not available')
        with patch('local_agent.subprocess.run', return_value=failure) as run:
            with self.assertRaisesRegex(AgentRouteError, 'model not available'):
                invoke(self.root, self.root/'job', 'common_rules', {}, selection=self.agy)
            run.assert_called_once()

    def test_both_backends_use_the_original_structure_category_and_frame_validators(self):
        self.commands = []
        frames = [{'video': 'fixture.mp4', 'second': 2.5}]
        valid = {'category': 'readability', 'instruction': '核对正文层级',
                 'evidence': [{'video': 'fixture.mp4', 'second': 2.5}], 'confidence': 'high'}
        for index, route in enumerate((self.codex, self.agy)):
            with self.subTest(route=route['backend']), patch('local_agent.subprocess.run', side_effect=self.adapter_result):
                for offset, (rules, message) in enumerate((
                    ([valid], None),
                    ('invalid', 'common rules missing'),
                    ([{**valid, 'category': 'project_style'}], '未知类别'),
                    ([{**valid, 'evidence': [{'video': 'fixture.mp4', 'second': 25}]}], '可核验'),
                )):
                    self.rules = rules
                    job = self.root / f'job-{index}-{offset}'
                    if message:
                        with self.assertRaisesRegex(ValueError, message):
                            checked_rules(invoke(self.root, job, 'common_rules', {}, selection=route), frames)
                    else:
                        self.assertEqual(len(checked_rules(invoke(self.root, job, 'common_rules', {}, selection=route), frames)), 1)

    def test_codex_catalog_rejects_unknown_models_and_effort(self):
        rpc = MagicMock()
        rpc.__enter__.return_value.call.side_effect = [{}, {'data': [{
            'id': self.codex['model'], 'supportedReasoningEfforts': [{'reasoningEffort': 'low'}],
        }]}]
        with patch('codex_agent_adapter.StdioRpc', return_value=rpc):
            with self.assertRaisesRegex(AgentRouteError, '推理强度'):
                check_available('fixture.exe', self.codex, self.root, [])
        rpc.__enter__.return_value.call.side_effect = [{}, {'data': [], 'nextCursor': None}]
        with patch('codex_agent_adapter.StdioRpc', return_value=rpc):
            with self.assertRaisesRegex(AgentRouteError, '没有所选型号'):
                check_available('fixture.exe', self.codex, self.root, [])

    def test_acp_rejects_unlisted_model_before_sending_prompt(self):
        session = {'sessionId': 'fixture-session',
                   'configOptions': [{'id': 'model', 'options': [{'value': 'other-model'}]}]}
        rpc = MagicMock()
        with self.assertRaisesRegex(AgentRouteError, '没有所选型号'):
            select_configuration(rpc, session, self.agy)
        rpc.call.assert_not_called()

    def test_settings_save_is_guarded_by_revision(self):
        self.save(self.codex, self.agy, 0)
        with self.assertRaisesRegex(ValueError, '已更新'):
            self.save(None, None, 0)
        self.assertEqual(settings(self.root)['routes']['analysis'], self.codex)

    def test_analysis_budget_survives_route_only_save_and_reaches_both_timeouts(self):
        self.commands, self.rules = [], []
        save_settings(self.root, {'routes': {'analysis': self.agy, 'design': self.codex},
                                 'expected_revision': 0, 'analysis_timeout_seconds': 900})
        self.save(self.agy, self.codex, 1)
        with patch('local_agent.subprocess.run', side_effect=self.adapter_result) as run:
            invoke(self.root, self.root/'analysis', 'common_rules', {}, settings_directory=self.root)
            invoke(self.root, self.root/'design', 'plan_design', {}, settings_directory=self.root)
        self.assertEqual([request['timeout_seconds'] for _, request in self.commands], [900, 360])
        self.assertEqual([call.kwargs['timeout'] for call in run.call_args_list], [1020, 480])

"""Regression and failure-injection checks for isolated CLI sessions."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import agent_routing
import antigravity_agent_adapter as acp
import codex_agent_adapter as codex
from agent_stdio import RpcError, StdioRpc
from atomic_json import read, write
from local_agent import AgentAdapterError, adapter_exit, classify_failure, invoke
from production_activity import collect
from production_storyboard_job import curated_payload


ROUTE = {'backend': 'antigravity', 'model': 'fixture-neon', 'reasoning_effort': 'high'}
ANSWER = '{"version":1,"task":"storyboard_plan","plan":{},"draft":{}}'


class AdapterResilienceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.req = self.root / 'agent-request.json'
        self.out = self.root / 'agent-response.json'
        write(self.req, {'task': 'storyboard_plan', 'payload': {'frames': []}, 'agent': ROUTE})
        self.sessions = []
        self.commands = []
        self.configs = []
        self.prompts = []
        self.responses = []
        self.failure = None
        self.native_error = None
        self.changed_model = None
        self.enterContext(patch.object(acp, 'find_antigravity', return_value='fixture-agy'))
        self.enterContext(patch.object(acp, 'cli_version', return_value='fixture'))
        self.enterContext(patch.object(acp, 'StdioRpc', side_effect=self.open_rpc))

    def open_rpc(self, command, cwd, stderr, update, denied):
        self.commands.append(command)
        session = 'session-' + str(len(self.commands))
        config = {'model': ROUTE['model'], 'thought_level': 'high', 'mode': 'plan'}
        def options():
            return [{'id': k, 'currentValue': v, 'options': [{'value': v}]} for k, v in config.items()]
        def call(method, params, timeout=None):
            if method == 'initialize':
                return {}
            if method == 'session/new':
                self.sessions.append(session)
                if isinstance(self.failure, agent_routing.AgentRouteError):
                    raise self.failure
                return {'sessionId': session, 'configOptions': options()}
            if method == 'session/set_config_option':
                config[params['configId']] = params['value']
                return {'configOptions': options()}
            self.assertEqual(method, 'session/prompt')
            self.configs.append(config.copy())
            self.prompts.append(params['prompt'])
            if self.failure:
                raise self.failure
            if self.native_error:
                stderr.write(self.native_error)
                stderr.flush()
            raw, stop = self.responses.pop(0)
            def emit(kind, **data):
                update({'method': 'session/update', 'params': {'sessionId': session,
                        'update': {'sessionUpdate': kind, **data}}})
            emit('agent_thought_chunk', content={'type': 'text', 'text': '思考'})
            if self.changed_model:
                emit('config_option_update', configOptions=[{'id': 'model', 'currentValue': self.changed_model}])
            emit('tool_call')
            denied({'method': 'session/request_permission', 'id': 17})
            emit('agent_message_chunk', content=[{'type': 'text', 'text': raw[:4]}, {'type': 'image'}])
            emit('agent_message_chunk', content={'type': 'text', 'text': raw[4:]})
            return {'stopReason': stop, 'usage': {'totalTokens': 17}}
        mock = MagicMock()
        mock.__enter__.return_value.call.side_effect = call
        return mock

    def run_cli(self):
        adapter_exit(acp.main, [self.req, self.out])

    def trace(self):
        return read(self.root / 'agent-acp-trace.json')['attempts']

    def test_empty_end_turn_then_valid_in_fresh_identically_configured_session(self):
        self.responses = [('', 'end_turn'), (ANSWER, 'end_turn')]
        self.run_cli()
        self.assertEqual(self.sessions, ['session-1', 'session-2'])
        self.assertEqual(self.configs[0], self.configs[1])
        self.assertEqual(self.configs[1]['model'], ROUTE['model'])
        self.assertEqual(self.configs[1]['thought_level'], 'high')
        self.assertEqual(self.prompts[0], self.prompts[1][:-1])
        self.assertIn('不要调用工具', self.prompts[1][-1]['text'])
        self.assertEqual([r['outcome'] for r in self.trace()], ['invalid_response', 'success'])
        self.assertEqual(read(self.out)['session_id'], self.sessions[1])
        self.assertEqual([(self.root / r['raw_file']).read_text('utf-8') for r in self.trace()], ['', ANSWER])

    def test_list_content_and_permission_and_usage_are_traced(self):
        self.responses = [(ANSWER, 'end_turn')]
        self.run_cli()
        record, = self.trace()
        self.assertEqual((record['message_chars'], record['thought_chars']), (len(ANSWER), 2))
        self.assertEqual(record['event_counts'], {'agent_thought_chunk': 1, 'tool_call': 1, 'agent_message_chunk': 2})
        self.assertEqual(record['denied_requests'], [{'method': 'session/request_permission', 'id': 17}])
        self.assertEqual(record['prompt_result'], {'stopReason': 'end_turn', 'usage': {'totalTokens': 17}})
        self.assertIn('--include-default-customizations=false', self.commands[0])
        self.assertIn(str(self.root / 'agent-acp.log'), self.commands[0])

    def test_invalid_json_and_array_exhaust_exactly_two_attempts(self):
        self.responses = [('bad', 'end_turn'), ('[]', 'end_turn')]
        with self.assertRaisesRegex(SystemExit, r'^AGENT_ERROR\[invalid_response\]:') as error:
            self.run_cli()
        self.assertNotIn('Traceback', str(error.exception))
        self.assertEqual(len(self.sessions), 2)
        self.assertFalse(self.out.exists())
        self.assertEqual((self.root / 'agent-response.antigravity.txt').read_text(), '[]')

    def assert_terminal(self, pattern):
        with self.assertRaisesRegex(SystemExit, pattern):
            self.run_cli()
        self.assertEqual(len(self.sessions), 1)
        self.assertEqual(len(self.trace()), 1)
        self.assertFalse(self.out.exists())

    def test_nonfinite_json_number_retries_then_saves_valid_object(self):
        self.responses = [('{"plan":NaN}', 'end_turn'), (ANSWER, 'end_turn')]
        self.run_cli()
        self.assertEqual(len(self.sessions), 2)
        self.assertEqual(read(self.out)['plan'], {})

    def test_native_quota_with_empty_end_turn_never_retries(self):
        self.native_error = 'RESOURCE_EXHAUSTED quota exceeded'
        self.responses = [('', 'end_turn')]
        self.assert_terminal(r'AGENT_ERROR\[usage_limit\]')

    def test_model_drift_with_empty_end_turn_never_retries(self):
        self.changed_model = 'other'
        self.responses = [('', 'end_turn')]
        self.assert_terminal(r'AGENT_ROUTE\[model_unavailable\]')

    def test_route_failure_never_retries(self):
        self.failure = agent_routing.AgentRouteError('model_unavailable', '型号未列出')
        self.assert_terminal(r'AGENT_ROUTE\[model_unavailable\]')
        self.assertFalse(self.prompts)

    def test_rpc_timeout_never_retries(self):
        self.failure = RpcError('session/prompt timed out')
        self.assert_terminal(r'AGENT_ERROR\[timeout_without_salvage\]')

    def test_rpc_quota_never_retries(self):
        self.failure = RpcError('RESOURCE_EXHAUSTED quota exceeded')
        self.assert_terminal(r'AGENT_ERROR\[usage_limit\]')

    def test_authentication_failure_never_retries(self):
        self.failure = RpcError('401 unauthenticated')
        self.assert_terminal(r'AGENT_ROUTE\[backend_unavailable\]')

    def test_plain_text_quota_at_end_turn_never_retries(self):
        self.responses = [('Usage limit exceeded', 'end_turn')]
        self.assert_terminal(r'AGENT_ERROR\[usage_limit\]')

    def test_cancelled_even_with_valid_json_never_retries(self):
        self.responses = [(ANSWER, 'cancelled')]
        self.assert_terminal(r'AGENT_ERROR\[agent_failed\]')
        self.assertEqual(self.trace()[0]['stop_reason'], 'cancelled')

    def test_wrong_task_object_never_retries(self):
        self.responses = [('{"task":"wrong"}', 'end_turn')]
        self.assert_terminal(r'AGENT_ERROR\[invalid_response\]')

    def test_exhausted_shared_deadline_never_opens_session_two(self):
        self.responses = [('', 'end_turn')]
        with patch.object(acp, 'time') as clock:
            clock.monotonic.side_effect = [0, 1, 2, 361, 362]
            self.assert_terminal(r'AGENT_ERROR\[timeout_without_salvage\]')

    def test_stdio_denies_server_requests_over_actual_pipe(self):
        server = """
import sys,json
q=json.loads(input())
print(json.dumps({'method':'session/request_permission','id':12,'params':{'toolCall':{'kind':'read'}}}),flush=True)
first=json.loads(input())
print(json.dumps({'method':'fs/read_text_file','id':13}),flush=True)
second=json.loads(input())
print(json.dumps({'id':q['id'],'result':{'first':first,'second':second}}),flush=True)
"""
        denied = []
        with StdioRpc([sys.executable, '-B', '-u', '-c', server], str(self.root), on_deny=denied.append) as rpc:
            result = rpc.call('session/prompt', {}, timeout=5)
        self.assertEqual(result['first']['result']['outcome'], {'outcome': 'cancelled'})
        self.assertEqual(result['second']['error']['code'], -32601)
        self.assertEqual([r['method'] for r in denied], ['session/request_permission', 'fs/read_text_file'])
        self.assertEqual(denied[0]['kind'], 'read')

    def test_prompt_reduction_keeps_frame_boundaries_fonts_and_original_file(self):
        payload = {'frames': [{'frame_id': 'a', 'order': ['P1'], 'path': 'C:/private/image.jpg'}],
                   'words': [[0, 3, '一二三四五六'], [14, 16, '七八九十甲乙'], [17, 18, '丙'], [30, 40, '丁']],
                   'rules': {'common': [{'id': 'r', 'instruction': '核对', 'evidence': ['a' * 64] * 80}],
                             'project': ['keep']},
                   'namebar_config': {'mode': 'teacher_asset', 'requires_text_layer': False,
                                      'reference': {'bar_box': {'x': 0}, 'path': 'C:/private/bar'},
                                      'asset': {'path': 'C:/private', 'motion': {'full_canvas': False, 'duration': 3,
                                                'fingerprint': {'path': 'C:/private'}}}},
                   'fonts': {'bold': {}}, 'resolved_design_fonts': {'bold': {'postscript_name': 'Asset-Bold'}}}
        path = self.root / 'lesson-context.json'
        write(path, payload)
        before = path.read_bytes()
        original = copy.deepcopy(payload)
        safe = curated_payload(payload)
        self.assertEqual(payload, original)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(safe['words'], [[0, 16, '一二三四五六七八九十甲乙'], [17, 18, '丙'], [30, 40, '丁']])
        self.assertEqual(safe['namebar_config']['reference'], {'bar_box': {'x': 0}})
        self.assertEqual(safe['fonts'], {'bold': {'postscript_name': 'Asset-Bold'}})
        self.assertEqual(safe['namebar_config']['motion'], {'duration': 3, 'full_canvas': False})
        self.assertEqual(safe['rules']['project'], ['keep'])
        prompt = json.dumps(safe)
        for marker in ('C:/private', 'fingerprint', '"evidence"'):
            self.assertNotIn(marker, prompt)
        self.assertLess(len(prompt), len(json.dumps(original)) / 2)
        for task in ('storyboard_plan', 'storyboard_review'):
            self.assertIn('不要调用任何工具或读写文件', codex.prepare_prompt(task, payload))

    def test_timeout_defaults_and_saved_design_override_reach_normal_entry(self):
        routes = {'design': ROUTE, 'analysis': None}
        settings = {'routes': routes, 'expected_revision': 0}
        requests = []
        def complete(command, **kwargs):
            req = read(command[-2])
            requests.append((req['timeout_seconds'], kwargs['timeout']))
            write(command[-1], dict(version=1, task=req['task'], scenes=[], plan={}, draft={}, approved=True, image_review={}))
            return subprocess.CompletedProcess(command, 0, b'', b'')
        with patch('local_agent.subprocess.run', side_effect=complete):
            agent_routing.save_settings(self.root, settings)
            for task in ('plan_design', 'storyboard_plan', 'storyboard_review'):
                invoke(self.root, self.root / task, task, {}, settings_directory=self.root)
            agent_routing.save_settings(self.root, {**settings, 'expected_revision': 1, 'design_timeout_seconds': 610})
            saved = agent_routing.save_settings(self.root, {**settings, 'expected_revision': 2})
            self.assertEqual(saved['design_timeout_seconds'], 610)
            invoke(self.root, self.root / 'custom', 'storyboard_review', {}, settings_directory=self.root, adapter_timeout=900)
        self.assertEqual(requests, [(360, 480), (900, 1020), (900, 1020), (610, 730)])
        with self.assertRaises(ValueError):
            agent_routing.save_settings(self.root, {**settings, 'expected_revision': 3, 'design_timeout_seconds': False})

    def test_storyboard_job_records_resolved_backend_before_planning(self):
        import production_storyboard_job as job_module
        job = {'id': 'job', 'options': {'according_to_ppt': False}}
        with patch.object(job_module, 'check_request'), patch.object(job_module, 'required_route', return_value=ROUTE), \
             patch('production_layered_design.prepare', side_effect=RuntimeError('fixture stop')):
            with self.assertRaisesRegex(RuntimeError, 'fixture stop'):
                job_module.execute(MagicMock(), job, {}, {'scenes': []}, self.root, MagicMock())
        self.assertEqual(job['execution_path'], ['antigravity · fixture-neon · high'])

    def test_queue_ignores_auto_design_and_preserves_manual_and_revision(self):
        session = {'id': 'manual', 'folder': str(self.root)}
        auto = {'id': 'auto', 'name': '自动课', 'layered_session': {**session, 'storyboard_job': 'job'},
                'premiere_revisions': [{**session, 'id': 'revision', 'status': 'published'}]}
        manual = {'id': 'manual-lesson', 'name': '手工课', 'layered_session': session}
        rows = collect({'lessons': [auto, manual]})
        self.assertCountEqual([(r['kind'], r['stage']) for r in rows],
                              [('design_session', 'prepared'), ('premiere_revision', 'done')])

    def test_legacy_traceback_is_hidden_and_full_stderr_survives_in_both_files(self):
        job = self.root / 'job'
        raw = b'first diagnostic\n' + b'x' * 4000 + b'\nTraceback (most recent call last):\n File "secret.py"\nValueError: invalid JSON\n'
        with patch('local_agent.subprocess.run', return_value=subprocess.CompletedProcess([], 1, b'', raw)):
            with self.assertRaises(AgentAdapterError) as error:
                invoke(self.root, job, 'plan_design', {}, selection=ROUTE, settings_directory=self.root)
        self.assertEqual(classify_failure(error.exception), 'invalid_response')
        self.assertNotIn('Traceback', str(error.exception))
        self.assertNotIn('secret.py', str(error.exception))
        self.assertIn('agent-error.txt', str(error.exception))
        for file in ('agent-cli-stderr.txt', 'agent-error.txt'):
            self.assertIn(raw, (job / file).read_bytes())

    def test_structured_reason_wins_and_existing_cli_stderr_is_preserved(self):
        job = self.root / 'job'
        def fail(command, **kwargs):
            (job / 'agent-cli-stderr.txt').write_bytes(b'native stderr\n')
            return subprocess.CompletedProcess([], 1, b'', 'AGENT_ERROR[usage_limit]: 请稍后继续'.encode())
        with patch('local_agent.subprocess.run', side_effect=fail):
            with self.assertRaisesRegex(AgentAdapterError, '^请稍后继续$') as error:
                invoke(self.root, job, 'plan_design', {}, selection=ROUTE, settings_directory=self.root)
        self.assertEqual(classify_failure(error.exception), 'usage_limit')
        self.assertIn(b'native stderr\nAGENT_ERROR', (job / 'agent-error.txt').read_bytes())

    def test_codex_empty_invalid_and_unsalvaged_timeout_use_structured_exit(self):
        write(self.req, {'task': 'storyboard_plan', 'payload': {'frames': []}, 'agent': {**ROUTE, 'backend': 'codex'}})
        with patch.object(codex, 'check_available'), patch.object(codex, 'cli_version'), patch.object(codex, 'find_codex'):
            codex.cli_version.return_value = 'fixture'
            codex.find_codex.return_value = 'fixture-codex'
            for raw, reason in [('', 'invalid_response'), ('[', 'invalid_response'), (None, 'timeout_without_salvage')]:
                def invoke_codex(*args, **kwargs):
                    if raw is None:
                        raise subprocess.TimeoutExpired('codex', 360)
                    self.out.with_suffix('.codex.txt').write_text(raw, encoding='utf-8')
                    return subprocess.CompletedProcess([], 0, b'', b'')
                with self.subTest(raw=raw), patch.object(codex, 'run_codex', side_effect=invoke_codex) as run:
                    with self.assertRaisesRegex(SystemExit, rf'^AGENT_ERROR\[{reason}\]:'):
                        adapter_exit(codex.main, [self.req, self.out])
                    run.assert_called_once()

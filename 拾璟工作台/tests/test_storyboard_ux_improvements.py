import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agent_routing import save_settings
from production_service import ProductionService


ROOT = Path(__file__).resolve().parents[1]
JS_FILES = ('production.js', 'production_agent_workflow.js', 'production_project_rules.js',
            'production_queue_context.js', 'production_agent_settings.js', 'production_settings.js')


class StoryboardUxImprovementsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temporary.cleanup)
        with patch.object(ProductionService, '_start'):
            self.service = ProductionService(SimpleNamespace(), SimpleNamespace(), SimpleNamespace(),
                                             Path(temporary.name))

    def test_state_exposes_agent_settings_and_handles_read_error(self):
        route = {'backend': 'antigravity', 'model': 'gemini-4-neon', 'reasoning_effort': 'high'}
        saved = save_settings(self.service.store.directory,
                              {'routes': {'analysis': route, 'design': route}, 'expected_revision': 0})
        self.assertEqual(self.service.state()['agent_settings'], saved)
        with patch('agent_routing.settings', side_effect=ValueError('bad settings')):
            self.assertIsNone(self.service.state()['agent_settings'])

    def test_storyboard_unexpected_traceback_is_cleaned_on_disk_only_for_storyboard(self):
        project = self.service.store.create('隔离项目')
        project = self.service.store.add_lesson(project['id'], '隔离课节')
        pid, lid = project['id'], project['lessons'][0]['id']
        for kind in ('storyboard', 'inspect'):
            job = {'id': kind, 'project_id': pid, 'lesson_id': lid, 'kind': kind,
                   'created': 1 if kind == 'storyboard' else 2, 'status': 'queued', 'options': {}}
            (self.service.jobdir / (kind + '.json')).write_text(json.dumps(job), encoding='utf-8')
        traceback_text = 'Traceback (most recent call last):\n  File "secret.py", line 19\nRuntimeError: hidden'
        with patch('production_pipeline.execute_job', side_effect=RuntimeError(traceback_text)):
            self.service._loop()
        storyboard = json.loads((self.service.jobdir / 'storyboard.json').read_text(encoding='utf-8'))
        other = json.loads((self.service.jobdir / 'inspect.json').read_text(encoding='utf-8'))
        self.assertEqual(storyboard['raw_error'], traceback_text)
        self.assertNotIn('Traceback', storyboard['error'])
        self.assertEqual(storyboard['message'], storyboard['failure_guidance']['summary'])
        self.assertEqual(other['error'], traceback_text)
        self.assertNotIn('failure_guidance', other)

    def test_changed_javascript_syntax_and_fixed_codex_copy(self):
        node = (shutil.which('node') or
                next((str(path) for path in (
                    Path('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node.exe'),
                    Path('C:/Program Files/nodejs/node.exe')) if path.is_file()), None))
        self.assertIsNotNone(node, 'node is required for the planned JavaScript syntax check')
        for name in JS_FILES:
            with self.subTest(file=name):
                path = ROOT / 'web' / name
                result = subprocess.run([node, '--check', str(path)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
        markup = (ROOT / 'web' / 'production_project_rules.js').read_text(encoding='utf-8')
        self.assertNotIn("report?.agent_backend==='codex'", markup)
        self.assertIn('template-study-use-imported', markup)
        self.assertIn('template-skin-section', markup)
        page = (ROOT / 'web' / 'production.html').read_text(encoding='utf-8')
        self.assertIn('Codex CLI', page)

import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app
from decision_engine import PlanningEngine
from production_pipeline import typography_plan, validate_scene
from production_service import ProductionService


class ProductionStateMissingTitleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temporary.cleanup)
        with patch.object(ProductionService, '_start'):
            self.service = ProductionService(
                SimpleNamespace(), SimpleNamespace(), SimpleNamespace(),
                Path(self.temporary.name),
            )
        project = self.service.store.create('缺少侧板标题的隔离测试')
        project = self.service.store.add_lesson(project['id'], '测试课节')
        self.project_id = project['id']
        self.project_file = self.service.store.folder(self.project_id) / 'project.json'
        project['shared']['sample'] = {'path': str(Path(self.temporary.name) / 'sample.mp4'), 'fingerprint': {'test': 1}}
        project['regions'] = {
            'side': {'x': 185, 'y': 355, 'w': 815, 'h': 320, 'confirmed': True},
            'full': {'x': 190, 'y': 162, 'w': 1557, 'h': 731, 'confirmed': True},
        }
        self.full_title = {
            'x': 217, 'y': 180, 'w': 1085, 'h': 67, 'color': '#234596',
            'align': 'left', 'weight': 700, 'background': '', 'radius': 0,
        }
        project['visual_profile'] = {
            'sample_source': {'test': 1}, 'title_theme': 'project_sample',
            'titles': {'full': self.full_title},
        }
        project['typography'] = {
            'confirmed': True,
            'roles': {mode + '.' + role: size
                      for mode in ('side', 'full')
                      for role, size in (('title', 52), ('body', 40), ('label', 44), ('caption', 32))},
        }
        scenes = []
        for index in range(40):
            mode = 'side' if index < 18 else 'full'
            scene_id = f'T{index:02d}'
            plan = PlanningEngine().evaluate(
                {'id': scene_id, 'title': '测试标题', 'points': ['实际口播'], 'start': 0, 'end': 10},
                profile={'project': project['name']},
                facts={'needs_detail': True, 'first_presenter_appearance': False},
                overrides=[{'scope': 'manual', 'scope_key': project['name'], 'mode': mode}],
            )
            plan = typography_plan(plan, project['typography'])
            plan['title_theme'] = 'project_sample'
            if mode == 'full':
                plan['sample_title'] = copy.deepcopy(self.full_title)
            scenes.append({'id': scene_id, 'plan': plan, 'approval': None, 'locked': False, 'history': []})
        project['lessons'][0]['scenes'] = scenes
        self.project = self.service.store.save(project, 'test_fixture')

    def test_validate_side_reports_missing_title_without_mutating_data(self):
        original = copy.deepcopy(self.project)
        issues = validate_scene(self.project, self.project['lessons'][0]['scenes'][0])
        self.assertIn('本项目尚未确认侧板标题样式，请在项目规则中核对', issues)
        self.assertEqual(self.project, original)

    def test_existing_full_title_still_requires_matching_sample_style(self):
        scene = copy.deepcopy(self.project['lessons'][0]['scenes'][-1])
        self.assertNotIn('当前画面标题与本项目样片样式不符，请重新生成', validate_scene(self.project, scene))
        scene['plan']['sample_title']['color'] = '#000000'
        self.assertIn('当前画面标题与本项目样片样式不符，请重新生成', validate_scene(self.project, scene))

    def test_production_state_http_200_preserves_all_scenes_and_full_only_titles(self):
        before = self.project_file.read_bytes()
        # Exercise the real GET handler and state assembly without opening a server.
        with patch.object(app, 'DecisionService'), patch.object(app, 'ExecutionReview'), \
                patch.object(app, 'SemanticService'), \
                patch.object(app, 'ProductionService', return_value=self.service):
            handler_class = app.make_handler(SimpleNamespace(), 18744)
        handler = handler_class.__new__(handler_class)
        handler.path = '/api/production-state?project=' + self.project_id
        handler.headers = {'Host': '127.0.0.1:18744'}
        handler.wfile = io.BytesIO()
        handler.send_response = lambda status: setattr(handler, 'response_status', status)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None
        handler.do_GET()

        self.assertEqual(handler.response_status, 200, handler.wfile.getvalue().decode('utf-8'))
        project = json.loads(handler.wfile.getvalue())['project']
        scenes = project['lessons'][0]['scenes']
        self.assertEqual(len(scenes), 40)
        self.assertEqual(sum(scene['plan']['mode'] == 'side' for scene in scenes), 18)
        self.assertEqual(project['visual_profile']['titles'], {'full': self.full_title})
        self.assertEqual(project['regions'], self.project['regions'])
        self.assertTrue(all('preview_svg' in scene for scene in scenes))
        for scene in scenes[:18]:
            self.assertNotIn('sample_title', scene['plan'])
            self.assertIn('本项目尚未确认侧板标题样式，请在项目规则中核对', scene['review_blockers'])
        self.assertEqual(self.project_file.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import Workbench
from decision_service import DecisionService
from production_common_rules import approved_baseline, current_rules


class ResetStartupTests(unittest.TestCase):
    def test_empty_store_does_not_open_old_rule_or_course_files(self):
        original = Path.read_text

        def read_text(path, *args, **kwargs):
            self.assertFalse({'参考提炼', '素材核验'} & set(path.parts), str(path))
            return original(path, *args, **kwargs)

        with tempfile.TemporaryDirectory() as folder, patch.object(Path, 'read_text', read_text):
            store = Workbench(Path(folder) / 'data', folder)
            decisions = DecisionService(store)
            self.assertEqual(decisions.engine.catalog, {})
            self.assertEqual(decisions.public_scenes()['scenes'], [])
            self.assertEqual(decisions.examples(), [])
            self.assertEqual(store.sources(), [])

    def test_only_the_versioned_approved_baseline_is_visible_to_production(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / 'common_rules_v2.json').write_text('retired data', encoding='utf-8')
            self.assertIsNone(approved_baseline(path))
            baseline = path / '通用规则基线' / 'current.json'
            baseline.parent.mkdir()
            report = {'status':'ready', 'baseline_version':'test-only', 'active_rules':[{'id':'fixture'}]}
            baseline.write_text(json.dumps(report), encoding='utf-8')
            self.assertEqual(current_rules(path), [])
            report['approval_status'] = 'approved'
            baseline.write_text(json.dumps(report), encoding='utf-8')
            self.assertEqual(current_rules(path), report['active_rules'])

    def test_planning_uses_only_approved_catalog_entries(self):
        from decision_engine import PlanningEngine
        from production_design_rules import snapshot
        from planning_fixtures import write_approved_fixture

        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            active = {'id': 'G01', 'title': '测试规则'}
            write_approved_fixture(directory, {
                'created': 'test-v2', 'active_rules': [active],
                'catalogs': {'semantic': {'rules': [active, {'id': 'G02'}]},
                             'layout': {'rules': [{'id': 'P01'}]}}})
            self.assertEqual(PlanningEngine(directory=directory).catalog, {'G01': active})
            rules = snapshot(directory, {'id': 'project'}, {'id': 'lesson', 'scenes': []})
            self.assertEqual(rules['common'][0]['source_version'], 'test-v2')

    def test_portable_rule_catalog_preserves_partial_approval(self):
        import zipfile
        from core import ROOT
        from production_packages import import_bundle

        with tempfile.TemporaryDirectory(dir=ROOT/'拾璟工作台/核验记录') as folder:
            directory = Path(folder)
            archive = directory / 'rules.zip'
            for case, ids in [('empty', []), ('partial', ['G08']), ('duplicate', ['G08', 'G08']),
                              ('unknown', ['unknown'])]:
                with self.subTest(case=case):
                    catalogs = {'semantic': {'rules': [{'id': rid} for rid in ids]}, 'layout': {'rules': []}}
                    manifest = {'format': 'shijing-style-bundle-v1', 'catalogs': catalogs, 'assets': {}}
                    with zipfile.ZipFile(archive, 'w') as zipped:
                        zipped.writestr('manifest.json', json.dumps(manifest))
                    if case in ('duplicate', 'unknown'):
                        with self.assertRaisesRegex(ValueError, '不兼容'):
                            import_bundle(archive, directory/case)
                    else:
                        self.assertEqual(import_bundle(archive, directory/case)['catalogs'], catalogs)

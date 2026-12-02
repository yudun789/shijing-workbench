"""Explicit synthetic inputs for tests that exercise configured planning rules."""
from atomic_json import write
from decision_engine import ENGINE_REVISION, PlanningEngine


def planning_engine():
    def catalog(prefix, count):
        return {'rules': [{'id': f'{prefix}{index:02d}', 'title': f'测试 {prefix}{index:02d}'}
                          for index in range(1, count + 1)]}

    return PlanningEngine(catalog('G', 11), catalog('P', 12))


def rule_bundle(engine):
    return {'manifest': {'binding_engine_revision': ENGINE_REVISION,
                         'compiled_catalog_hash': engine.policy_hash,
                         'catalogs': {'semantic': engine.semantic, 'layout': engine.layout}}}


def write_approved_fixture(directory, report):
    write(directory / '通用规则基线' / 'current.json',
          {**report, 'status': 'ready', 'approval_status': 'approved',
           'baseline_version': str(report.get('created', 'synthetic-test-only'))})

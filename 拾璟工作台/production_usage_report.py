"""Human-readable and machine-readable records of decisions actually used in an output."""
import json
from pathlib import Path


def write_records(folder, name, rows):
    folder = Path(folder)
    encoded = json.dumps(rows, ensure_ascii=False, indent=2)
    (folder / (name + '.json')).write_text(encoded + '\n', encoding='utf-8')
    lines = ['# ' + name, '', f'共 {len(rows)} 项。', '']
    for row in rows:
        label = ' / '.join(str(row[key]) for key in ('scene', 'layer', 'edge', 'field') if row.get(key))
        lines.extend(['## ' + (label or '工程'), ''])
        for key, value in row.items():
            lines.append(f'- {key} = {json.dumps(value, ensure_ascii=False)}')
        lines.append('')
    (folder / (name + '.md')).write_text('\n'.join(lines) + '\n', encoding='utf-8')


def write_layout_evidence(folder, scenes):
    from production_visual_profile import title_geometry

    rows = []
    for scene in scenes:
        plan = scene['plan']
        def visit(node, path):
            if isinstance(node, dict):
                if node.get('source') == 'fallback':
                    rows.append({**node, 'scene': scene.get('id'), 'location': path})
                    return
                for key, value in node.items():
                    visit(value, path + '.' + key)
            elif isinstance(node, list):
                for index, value in enumerate(node):
                    visit(value, f'{path}[{index}]')
        visit(plan, 'plan')
        if plan.get('mode') in ('full', 'side') and (plan.get('scene') or {}).get('title'):
            existing = [row for row in rows if row['scene'] == scene.get('id')]
            for item in title_geometry(plan)['fallbacks']:
                if not any(old.get('field') == item['field'] and old.get('value') == item['value'] for old in existing):
                    visit(item, 'render.title')
    write_records(folder, '画面兜底依据', rows)

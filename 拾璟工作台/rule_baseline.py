"""One local source for approved cross-project rules; analysis drafts live separately."""
import json
from pathlib import Path


def approved_baseline(directory):
    path = Path(directory) / '通用规则基线' / 'current.json'
    if not path.is_file():
        return None
    report = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(report, dict) or report.get('approval_status') != 'approved':
        return None
    if not report.get('baseline_version') or report.get('status') != 'ready':
        return None
    return report if isinstance(report.get('active_rules'), list) else None

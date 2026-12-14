'''Local Codex dispatch guard. No network calls or model selection.'''
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import time


DEFAULT_QUOTA_THRESHOLDS = {'min_5h_percent': 20.0, 'min_weekly_percent': 10.0}


def _percent(value, name):
    try:
        if not isinstance(value, bool) and 0 <= float(value) <= 100:
            return float(value)
    except (ValueError, TypeError, OverflowError):
        pass
    raise ValueError(f'{name} 必须是 0 到 100 之间的百分比')


def quota_thresholds(project=None, settings_dir=None):
    if 'quota_guard' in (project or {}):
        raw = project['quota_guard']
    elif settings_dir is not None:
        path = Path(settings_dir) / 'quota_guard.json'
        try:
            raw = json.loads(path.read_text(encoding='utf-8-sig'))
        except FileNotFoundError:
            return DEFAULT_QUOTA_THRESHOLDS.copy()
        except (ValueError, OSError) as exc:
            raise ValueError('无法读取本机额度保护设置') from exc
    else:
        return DEFAULT_QUOTA_THRESHOLDS.copy()
    if not isinstance(raw, dict):
        raise ValueError('额度保护设置必须是对象')
    return {k: _percent(raw.get(k, default), k) for k, default in DEFAULT_QUOTA_THRESHOLDS.items()}


def _reverse_lines(path):
    # Avoid loading multi-megabyte transcripts for every state poll.
    with path.open('rb') as stream:
        pos = stream.seek(0, 2)
        tail = b''
        while pos:
            size = min(pos, 65536)
            pos -= size
            stream.seek(pos)
            parts = (stream.read(size) + tail).split(b'\n')
            tail = parts[0]
            yield from reversed(parts[1:])
        yield tail


def _latest(root):
    if not root.is_dir():
        raise ValueError('未找到本机 Codex 会话日志目录')
    files = sorted(root.rglob('*.jsonl'), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    for path in files[:30]:
        for line in _reverse_lines(path):
            if b'token_count' not in line or b'rate_limits' not in line:
                continue
            try:
                obj = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            payload = obj.get('payload') if isinstance(obj, dict) else None
            if isinstance(payload, dict) and payload.get('type') == 'token_count':
                limits = payload.get('rate_limits')
                if isinstance(limits, dict) and (limits.get('primary') or limits.get('secondary')):
                    return str(path), obj.get('timestamp'), limits
    raise ValueError('本机 Codex 会话日志中无有效 rate_limits 记录')


def _local(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).astimezone().isoformat(timespec='seconds')


def _window(data, now, label):
    if not isinstance(data, dict):
        raise ValueError(f'额度日志缺少{label}窗口')
    used = _percent(data.get('used_percent'), label + '用量')
    reset = data.get('resets_at')
    elapsed = False
    until = '未知'
    if reset is not None:
        try:
            if isinstance(reset, bool) or not math.isfinite(float(reset)):
                raise ValueError
            reset = float(reset)
        except (TypeError, ValueError, OverflowError):
            raise ValueError('额度重置时间无效') from None
        if reset < 0:
            raise ValueError('额度重置时间无效')
        elapsed = now >= reset
        hours, remainder = divmod(max(0, round(reset - now)), 3600)
        until = '已过重置时间（预计已刷新）' if elapsed else f'{hours}小时{remainder // 60}分{remainder % 60}秒'
    return {'remaining_percent': 100.0 if elapsed else round(100 - used, 10),
            'resets_at': reset, 'resets_at_local': _local(reset) if reset is not None else None,
            'until_reset_text': until, 'reset_elapsed': elapsed}


def quota_summary(quota):
    def describe(key):
        window = quota.get(key) or {}
        percent = window.get('remaining_percent')
        value = f'{percent:g}%' if percent is not None else '未知'
        return f"{value}（重置 {window.get('resets_at_local') or '未知'}）"
    return '，'.join([f"5 小时剩余 {describe('five_hour')}", f"每周剩余 {describe('weekly')}",
                     f"查询时间 {quota.get('checked_at') or '未知'}", *quota.get('reasons', [])])


class QuotaGuardPaused(ValueError):
    def __init__(self, quota):
        self.quota = quota
        self.category = 'low_quota' if quota.get('status') == 'low_quota' else 'quota_unreadable'
        super().__init__('Codex 配图已暂停，' + quota_summary(quota) + '。请确认额度后重试')


def check_codex_quota(*, project=None, settings_dir=None, sessions_dir=None, now=None):
    now = time.time() if now is None else now.timestamp() if isinstance(now, datetime) else float(now)
    result = dict(status='unreadable', ok=False, checked_at=_local(now), thresholds=None,
                  five_hour=None, weekly=None, session_file=None, event_timestamp=None, reasons=[])
    try:
        thresholds = result['thresholds'] = quota_thresholds(project, settings_dir)
        if sessions_dir is None:
            sessions_dir = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'sessions'
        result['session_file'], result['event_timestamp'], limits = _latest(Path(sessions_dir))
        for key, window, label, threshold in (
                ('five_hour', 'primary', '5 小时', 'min_5h_percent'),
                ('weekly', 'secondary', '每周', 'min_weekly_percent')):
            result[key] = _window(limits.get(window), now, label)
            if result[key]['remaining_percent'] < thresholds[threshold]:
                result['reasons'].append(f'{label}余量低于阈值 {thresholds[threshold]:g}%')
        result.update(ok=not result['reasons'], status='low_quota' if result['reasons'] else 'ok')
    except (OSError, ValueError, TypeError, OverflowError, RecursionError) as exc:
        detail = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError) else ''
        result['reasons'].append('额度日志或配置不可读，请人工核对' + ('，' + detail if detail else ''))
    result['summary'] = quota_summary(result)
    return result

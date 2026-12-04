#!/usr/bin/env python3
"""Codex CLI quota preflight check based on ~/.codex/sessions JSONL logs.

Exit codes:
  0: Sufficient quota in both 5-hour and weekly windows (safe to dispatch Codex).
  2: Insufficient quota in either window (defer Codex; delegate to Grok or wait).
  1: No usable rate_limits entry found or unreadable session directory.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path


def format_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days > 0:
        return f'{days}天{hours}小时{minutes}分'
    if hours > 0:
        return f'{hours}小时{minutes}分'
    if minutes > 0:
        return f'{minutes}分{secs}秒'
    return f'{secs}秒'


def format_local_time(epoch: float) -> str:
    return dt.datetime.fromtimestamp(epoch).astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')


def inspect_window(window: dict | None, now: float, label: str) -> dict | None:
    if not isinstance(window, dict) or 'used_percent' not in window:
        return None
    used = float(window['used_percent'])
    resets_at = window.get('resets_at')
    window_minutes = window.get('window_minutes')
    reset_elapsed = resets_at is not None and now >= float(resets_at)
    effective_used = 0.0 if reset_elapsed else used
    remaining = max(0.0, round(100.0 - effective_used, 1))
    return {
        'label': label,
        'window_minutes': window_minutes,
        'reported_used_percent': used,
        'effective_used_percent': effective_used,
        'remaining_percent': remaining,
        'resets_at': resets_at,
        'resets_at_local': format_local_time(float(resets_at)) if resets_at is not None else None,
        'seconds_until_reset': max(0, int(round(float(resets_at) - now))) if resets_at is not None else None,
        'until_reset_text': ('已过重置时间（预计已刷新）' if reset_elapsed
                             else format_duration(float(resets_at) - now) if resets_at is not None else '未知'),
        'reset_elapsed': reset_elapsed,
    }


def latest_rate_limits(sessions_dir: Path, max_files: int = 30) -> dict | None:
    if not sessions_dir.is_dir():
        return None
    files = sorted(sessions_dir.rglob('*.jsonl'), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in files[:max_files]:
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            if 'rate_limits' not in line or 'token_count' not in line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            payload = obj.get('payload') if isinstance(obj, dict) else None
            if not isinstance(payload, dict) or payload.get('type') != 'token_count':
                continue
            rl = payload.get('rate_limits')
            if not isinstance(rl, dict):
                continue
            primary = rl.get('primary')
            secondary = rl.get('secondary')
            if isinstance(primary, dict) or isinstance(secondary, dict):
                return {
                    'session_file': str(path),
                    'event_timestamp': obj.get('timestamp'),
                    'limit_id': rl.get('limit_id'),
                    'plan_type': rl.get('plan_type'),
                    'primary': primary,
                    'secondary': secondary,
                    'credits': rl.get('credits'),
                }
    return None


def evaluate(sessions_dir: Path, min_5h: float, min_weekly: float, now: float | None = None) -> tuple[int, dict]:
    now = time.time() if now is None else float(now)
    raw = latest_rate_limits(sessions_dir)
    if raw is None:
        return 1, {
            'status': 'NO_DATA',
            'ok': False,
            'message': f'未在 {sessions_dir} 找到包含有效 rate_limits 的 Codex 会话日志',
        }
    w5h = inspect_window(raw.get('primary'), now, '5小时窗口')
    w7d = inspect_window(raw.get('secondary'), now, '每周窗口')
    reasons = []
    if w5h is not None and w5h['remaining_percent'] < min_5h:
        reasons.append(f'5小时余量 {w5h["remaining_percent"]:.1f}% < 阈值 {min_5h:.1f}%（{w5h["until_reset_text"]}后重置）')
    if w7d is not None and w7d['remaining_percent'] < min_weekly:
        reasons.append(f'每周余量 {w7d["remaining_percent"]:.1f}% < 阈值 {min_weekly:.1f}%（{w7d["until_reset_text"]}后重置）')
    ok = not reasons
    w5h_text = (f'{w5h["remaining_percent"]:.1f}%（重置 {w5h["resets_at_local"]}，{w5h["until_reset_text"]}）'
                if w5h else '无数据')
    w7d_text = (f'{w7d["remaining_percent"]:.1f}%（重置 {w7d["resets_at_local"]}，{w7d["until_reset_text"]}）'
                if w7d else '无数据')
    decision = '可派发 Codex' if ok else '暂缓派发 Codex（建议改派 Grok 或等待刷新）'
    report_line = (
        f'Codex 额度预检：5小时剩余 {w5h_text}；每周剩余 {w7d_text}；'
        f'结论：{decision}' + (f'（原因：{"；".join(reasons)}）' if reasons else '')
    )
    result = {
        'status': 'OK' if ok else 'LOW_QUOTA',
        'ok': ok,
        'checked_at': format_local_time(now),
        'session_file': raw['session_file'],
        'event_timestamp': raw['event_timestamp'],
        'limit_id': raw['limit_id'],
        'thresholds': {'min_5h_percent': min_5h, 'min_weekly_percent': min_weekly},
        'five_hour': w5h,
        'weekly': w7d,
        'reasons': reasons,
        'decision': decision,
        'report_line': report_line,
    }
    return (0 if ok else 2), result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='检查本机 Codex 5小时/每周剩余额度并给出派发建议')
    parser.add_argument('--sessions-dir', type=Path, default=Path.home() / '.codex' / 'sessions',
                        help='Codex 会话日志目录（默认 ~/.codex/sessions）')
    parser.add_argument('--min-5h', type=float, default=20.0,
                        help='派发 Codex 所需的 5 小时窗口最低剩余百分比（默认 20）')
    parser.add_argument('--min-weekly', type=float, default=10.0,
                        help='派发 Codex 所需的每周窗口最低剩余百分比（默认 10）')
    parser.add_argument('--json', action='store_true', help='以 JSON 格式输出')
    args = parser.parse_args(argv)

    code, data = evaluate(args.sessions_dir, args.min_5h, args.min_weekly)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return code
    if code == 1:
        print(data['message'], file=sys.stderr)
        return code
    print(data['report_line'])
    print(f'日志来源: {data["session_file"]}（记录时间 {data["event_timestamp"]}）')
    return code


if __name__ == '__main__':
    raise SystemExit(main())

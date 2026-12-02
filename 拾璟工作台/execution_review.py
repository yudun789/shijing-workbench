"""Per-scene review snapshots for the independent speech-timed trial."""
import copy
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import threading
from urllib.parse import unquote, urlsplit, parse_qs, urlencode, urlunsplit
import uuid
from datetime import datetime, timezone
from rule_execution_project import DIRECTORY, PROJECT
from core import ROOT, within


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class ClipParser(HTMLParser):
    def __init__(self, text):
        super().__init__(); self.clips = {}; self.sources = []; self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'iframe' and attrs.get('id'):
            self.clips[attrs['id']] = attrs
        if attrs.get('src'):
            self.sources.append(attrs['src'])


class ExecutionReview:
    def __init__(self, project=PROJECT, directory=DIRECTORY, validator=None):
        self.project = Path(project); self.directory = Path(directory)
        self.lock = threading.RLock(); self.validator = validator or self._validate

    def _record(self):
        p = self.directory / '执行方案.json'
        if not p.exists():
            return None
        return json.loads(p.read_text(encoding='utf-8'))

    def _snapshot(self, sid):
        record = self._record()
        if not record or sid not in [p['scene']['id'] for p in record['plans']]:
            raise ValueError('规则执行片段不存在')
        timeline = (self.project / 'film.html').read_text(encoding='utf-8')
        parser = ClipParser(timeline)
        attrs = parser.clips[sid]
        candidates = re.finditer(r'''<iframe\b(?:[^>"']|"[^"]*"|'[^']*')*>\s*</iframe>''', timeline, re.I)
        fragment = next((m for m in candidates if sid in ClipParser(m.group()).clips), None)
        if not fragment:
            raise ValueError('未找到可安全还原的片段')
        page_file = within(self.project / unquote(urlsplit(attrs['src']).path), self.project)
        page = page_file.read_text(encoding='utf-8')
        canonical = copy.deepcopy(attrs)
        for key in ('at', 'speed', 'volume'):
            if key in canonical:
                canonical[key] = float(canonical[key])
        canonical.setdefault('at', 0.0)
        src = urlsplit(canonical['src'])
        if src.fragment.startswith('t='):
            canonical['src'] = src.path + '#t=' + ','.join(str(round(float(t), 3)) for t in src.fragment[2:].split(','))
        if 'overrides' in canonical:
            canonical['overrides'] = json.loads(canonical['overrides'])
        resources = {}
        for source in ClipParser(page).sources + ['../assets/Course.ttf', '../assets/rough.mp4']:
            parsed = urlsplit(source)
            if parsed.scheme or parsed.netloc:
                raise ValueError('规则执行审核只读取项目内资源')
            file = within(page_file.parent / unquote(parsed.path), self.project)
            if not file.is_file():
                raise ValueError('片段素材缺失：' + file.name)
            s = file.stat(); resources[str(file.relative_to(self.project))] = [s.st_size, s.st_mtime_ns]
        signature = digest({'clip': canonical, 'page': page, 'resources': resources})
        return {'signature': signature, 'clip_html': fragment.group(), 'page': page, 'page_file': str(page_file.relative_to(self.project)), 'resources': resources}

    def _write(self, value):
        self.directory.mkdir(parents=True, exist_ok=True)
        p = self.directory / '审核记录.json'; temp = p.with_suffix('.tmp')
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8'); temp.replace(p)

    def _load(self):
        p = self.directory / '审核记录.json'
        if p.exists():
            return json.loads(p.read_text(encoding='utf-8'))
        record = self._record()
        state = {'version': 1, 'scenes': {}}
        for plan in record['plans']:
            sid = plan['scene']['id']; snapshot = self._snapshot(sid)
            state['scenes'][sid] = {'approved_signature': None, 'locked': False, 'history': [self._history(snapshot, 'initial_generation')], 'undo_stack': [0], 'events': [], 'validation': None}
        self._write(state)
        return state

    def _history(self, snapshot, action):
        return {'id': uuid.uuid4().hex[:12], 'time': datetime.now(timezone.utc).isoformat(), 'action': action, 'snapshot': snapshot}

    def state(self):
        with self.lock:
            record = self._record()
            if not record:
                return {'available': False}
            saved = self._load(); scenes = []
            for plan in record['plans']:
                sid = plan['scene']['id']; snapshot = self._snapshot(sid); item = saved['scenes'][sid]
                approved = item['approved_signature'] == snapshot['signature']
                scenes.append({'id': sid, 'title': plan['scene']['title'], 'signature': snapshot['signature'], 'locked': item['locked'],
                               'status': 'approved' if approved else 'needs_review', 'changed_since_approval': bool(item['approved_signature'] and not approved),
                               'unsaved_checkpoint': item['history'][item['undo_stack'][-1]]['snapshot']['signature'] != snapshot['signature'],
                               'history_count': len(item['history']), 'validation': item['validation'], 'timing': plan['reveal_timing'],
                               'start': plan['scene']['start'] - record['plans'][0]['scene']['start'], 'end': plan['scene']['end'] - record['plans'][0]['scene']['start']})
            entry_file = self.project / '编辑器入口.json'
            entry = json.loads(entry_file.read_text(encoding='utf-8')) if entry_file.exists() else {}
            current_entry = self.project.parent.parent / 'runtime/editor-entry.json'
            if entry.get('project', {}).get('id') and current_entry.exists():
                active = json.loads(current_entry.read_text(encoding='utf-8'))
                u = urlsplit(active['url']); query = parse_qs(u.query); query['to'] = ['/projects/' + entry['project']['id']]
                entry['url'] = urlunsplit((u.scheme, u.netloc, u.path, urlencode(query, doseq=True), u.fragment))
            return {'available': True, 'version': saved['version'], 'scenes': scenes, 'all_scenes_approved': all(s['status'] == 'approved' for s in scenes),
                    'editor_url': entry.get('url'), 'boundary': record.get('boundary'),
                    'formal_design_approved': False, 'formal_sample_approved': False, 'review_scope': '本轮两段规则执行测试，不替代整课正式设计审核'}

    def _validate(self, sid):
        node = 'C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
        p = subprocess.run([node, str(ROOT / '拾璟工作台/rule_execution_check.mjs'), sid], capture_output=True, timeout=90,
                           creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0)
        if p.returncode:
            raise ValueError('画面检查未完成：' + p.stderr.decode('utf-8', errors='replace')[-400:])
        return json.loads(p.stdout)['checks'][0]

    def action(self, payload):
        with self.lock:
            sid = payload.get('scene_id'); current = self._snapshot(sid); saved = self._load(); item = saved['scenes'][sid]
            if payload.get('expected') != current['signature']:
                raise ValueError('画面刚有新修改，请刷新后再操作，未覆盖任何内容')
            action = payload.get('action')
            if item['locked'] and action != 'unlock':
                raise ValueError('这段已锁定，请先解锁')
            if action in ('checkpoint', 'approve', 'validate'):
                validation = self.validator(sid)
                if self._snapshot(sid)['signature'] != current['signature']:
                    raise ValueError('检查期间画面有变化，请刷新后重试')
                item['validation'] = {**validation, 'signature': current['signature']}
                if action == 'approve' and validation['status'] != 'passed':
                    self._write(saved)
                    raise ValueError('有遮挡或越界问题，修正后才能通过本段')
                if action != 'validate' and item['history'][item['undo_stack'][-1]]['snapshot']['signature'] != current['signature']:
                    item['history'].append(self._history(current, action))
                    item['undo_stack'].append(len(item['history']) - 1)
                if action == 'approve':
                    item['approved_signature'] = current['signature']
            elif action == 'undo':
                history = item['history']
                stack = item['undo_stack']
                if current['signature'] == history[stack[-1]]['snapshot']['signature']:
                    if len(stack) == 1:
                        raise ValueError('暂无可撤销的修改')
                    stack.pop()
                restore = history[stack[-1]]['snapshot']
                if current['resources'] != restore['resources']:
                    raise ValueError('素材文件已变化，本段撤销不覆盖素材；请先核对素材版本')
                timeline = self.project / 'film.html'; text = timeline.read_text(encoding='utf-8')
                timeline.write_text(text.replace(current['clip_html'], restore['clip_html'], 1), encoding='utf-8')
                within(self.project / restore['page_file'], self.project).write_text(restore['page'], encoding='utf-8')
                item['validation'] = None
                history.append(self._history(restore, 'undo'))
            elif action in ('lock', 'unlock'):
                if action == 'lock' and item['approved_signature'] != current['signature']:
                    raise ValueError('先检查并通过本段，再锁定')
                timeline = self.project / 'film.html'; text = timeline.read_text(encoding='utf-8')
                pattern = r'<section\b[^>]*\bid=["\']scene-' + re.escape(sid) + r'["\'][^>]*>'
                found = re.search(pattern, text)
                if not found:
                    raise ValueError('未找到独立片段轨道，未修改锁定')
                tag = re.sub(r'\slocked\b', '', found.group())
                if action == 'lock': tag = tag[:-1] + ' locked>'
                timeline.write_text(text[:found.start()] + tag + text[found.end():], encoding='utf-8')
                item['locked'] = action == 'lock'
            else:
                raise ValueError('审核操作无效')
            item.setdefault('events', []).append({'action': action, 'time': datetime.now(timezone.utc).isoformat(), 'input_signature': current['signature']})
            saved['version'] += 1; self._write(saved)
            return self.state()

"""Local reference analysis and versioned rule storage. No network/model calls."""
from __future__ import annotations
import hashlib
import json
import math
import os
import shutil
import sqlite3
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path
from xml.sax.saxutils import escape
from urllib.parse import urlparse

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
def resolve_tools_root():
    configured = os.environ.get('SHIJING_TOOLS_DIR', '').strip()
    if configured:
        path = Path(configured).resolve()
        if not path.is_dir():
            raise ValueError(f'SHIJING_TOOLS_DIR 指向的工具目录不存在：{path}')
        return path
    for path in (ROOT / '工具', ROOT.parent / '工具'):
        if path.is_dir():
            return path.resolve()
    return (ROOT / '工具').resolve()


TOOLS_ROOT = resolve_tools_root()


def resolve_media_bin():
    configured = os.environ.get('SHIJING_MEDIA_BIN', '').strip()
    if configured:
        path = Path(configured).resolve()
        if not path.is_dir():
            raise ValueError(f'SHIJING_MEDIA_BIN 指向的媒体工具目录不存在：{path}')
        return path
    bundled = TOOLS_ROOT / 'ffmpeg-portable/ffmpeg-9.0.2-essentials_build/bin'
    if any((bundled / name).is_file() for name in ('ffmpeg.exe', 'ffmpeg')):
        return bundled
    executable = shutil.which('ffmpeg')
    if executable:
        path = Path(executable).resolve().parent
        if any((path / name).is_file() for name in ('ffprobe.exe', 'ffprobe')):
            return path
    return bundled


def resolve_font_path():
    configured = os.environ.get('SHIJING_FONT_PATH', '').strip()
    if configured:
        path = Path(configured).resolve()
        if not path.is_file():
            raise ValueError(f'SHIJING_FONT_PATH 指向的字体文件不存在：{path}')
        return path
    return TOOLS_ROOT / 'PR文字工程字体/ShijingCourseSC-Body.ttf'


DATA = ROOT / '拾璟数据'
REFERENCE_DIR = ROOT / '素材' / '通用规则学习视频'
MEDIA_BIN = resolve_media_bin()
MODES = {'unknown', 'presenter', 'side', 'full'}
TYPES = {'unassigned', 'intro', 'definition', 'classification', 'comparison', 'process', 'chart', 'summary', 'other'}
RANK = {'general': 1, 'style': 2, 'project': 3, 'manual': 4}


def now():
    return datetime.now(timezone.utc).isoformat()


def unpack(value):
    return json.loads(value) if value else None


def encode(value):
    return json.dumps(value, ensure_ascii=False)


_DEFAULT_PARENT = object()


def within(path, parent=_DEFAULT_PARENT):
    path = Path(path).resolve()
    if parent is _DEFAULT_PARENT:
        allowed = path.is_relative_to(ROOT.resolve()) or (TOOLS_ROOT.is_dir() and path.is_relative_to(TOOLS_ROOT.resolve()))
    else:
        allowed = path.is_relative_to(Path(parent).resolve())
    if not allowed:
        raise ValueError('文件必须位于本项目目录内')
    return path


class Workbench:
    def __init__(self, data=DATA, workspace=ROOT):
        self.data = Path(data)
        self.workspace = Path(workspace).resolve()
        self.data.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data / 'workbench.sqlite3'
        self.busy = threading.Lock()
        with self.db() as db:
            db.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY,path TEXT UNIQUE,name TEXT,
              fingerprint TEXT,duration REAL,width INTEGER,height INTEGER,status TEXT,
              progress REAL DEFAULT 0,error TEXT,analysis TEXT,created TEXT);
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,source_id TEXT,status TEXT,
              created TEXT,finished TEXT,error TEXT);
            CREATE TABLE IF NOT EXISTS evidence(id TEXT PRIMARY KEY,source_id TEXT,start REAL,
              end REAL,sample_time REAL,image TEXT,cluster INTEGER,details TEXT);
            CREATE TABLE IF NOT EXISTS rules(id TEXT PRIMARY KEY,title TEXT,status TEXT,version INTEGER,
              scope TEXT,scope_key TEXT,content_type TEXT,condition TEXT,action TEXT,evidence TEXT,
              origin TEXT,created TEXT,updated TEXT);
            CREATE TABLE IF NOT EXISTS rule_versions(rule_id TEXT,version INTEGER,document TEXT,
              created TEXT,PRIMARY KEY(rule_id,version));
            CREATE TABLE IF NOT EXISTS applications(id TEXT PRIMARY KEY,document TEXT,created TEXT);
            ''')
            db.execute("UPDATE jobs SET status='interrupted',error='上次运行中断，可重新分析' WHERE status IN ('queued','running')")
            db.execute("UPDATE sources SET status='interrupted',error='上次运行中断，可重新分析' WHERE status IN ('queued','running')")

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.db_path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def sources(self):
        with self.db() as db:
            rows = [dict(r) for r in db.execute('SELECT * FROM sources ORDER BY name')]
        for row in rows:
            row['analysis'] = unpack(row['analysis'])
            p = Path(row['path'])
            row['file_available'] = p.is_file()
            if p.is_file():
                row['file_changed'] = self.fingerprint(p) != row['fingerprint']
            else:
                row['file_changed'] = True
        return rows

    @staticmethod
    def fingerprint(path):
        stat = path.stat()
        return hashlib.sha256(f'{path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}'.encode()).hexdigest()

    def import_folder(self, folder):
        folder = within(folder, self.workspace)
        if not folder.is_dir():
            raise ValueError('没有找到这个文件夹')
        files = sorted(p for p in folder.rglob('*') if p.suffix.lower() in {'.mp4', '.mov', '.mkv', '.webm', '.avi'} and p.is_file())
        added, errors = [], []
        for file in files:
            try:
                within(file, self.workspace)
                fingerprint = self.fingerprint(file)
                with self.db() as db:
                    existing = db.execute('SELECT * FROM sources WHERE path=?', (str(file),)).fetchone()
                if existing:
                    if existing['fingerprint'] != fingerprint:
                        errors.append({'file': file.name, 'error': '文件已变化；请先保留旧规则证据，再以新文件名导入'})
                    continue
                result = subprocess.run([str(MEDIA_BIN / 'ffprobe.exe'), '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(file)], capture_output=True, timeout=90, creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0)
                if result.returncode:
                    raise ValueError('媒体检查失败：' + result.stderr.decode('utf-8', 'replace')[-200:])
                meta = json.loads(result.stdout)
                video = next(x for x in meta['streams'] if x['codec_type'] == 'video')
                duration = float(meta['format']['duration'])
                if not math.isfinite(duration) or duration <= 0:
                    raise ValueError('无法读取有效时长')
                sid = uuid.uuid4().hex[:16]
                with self.db() as db:
                    db.execute('INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', (sid, str(file), file.name, fingerprint, duration, video['width'], video['height'], 'imported', 0, None, None, now()))
                added.append(sid)
            except Exception as exc:
                errors.append({'file': file.name, 'error': str(exc)})
        return {'added': added, 'errors': errors, 'found': len(files)}

    def queue_analysis(self, source_ids):
        if not isinstance(source_ids, list) or not source_ids:
            raise ValueError('请先选择参考视频')
        queued = []
        with self.db() as db:
            for sid in dict.fromkeys(source_ids):
                row = db.execute('SELECT * FROM sources WHERE id=?', (sid,)).fetchone()
                if not row:
                    raise ValueError('参考视频不存在')
                if row['status'] in ('queued', 'running', 'sampled'):
                    continue
                p = within(row['path'], self.workspace)
                if not p.is_file() or self.fingerprint(p) != row['fingerprint']:
                    raise ValueError('原参考文件已移动或变化，不能复用旧证据')
                jid = uuid.uuid4().hex
                db.execute("INSERT INTO jobs VALUES (?,?,'queued',?,NULL,NULL)", (jid, sid, now()))
                db.execute("UPDATE sources SET status='queued',error=NULL,progress=0 WHERE id=?", (sid,))
                queued.append(jid)
        threading.Thread(target=self.worker, daemon=True).start()
        return queued

    def worker(self):
        if not self.busy.acquire(blocking=False):
            return
        try:
            while True:
                with self.db() as db:
                    job = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
                    if not job:
                        break
                    source = dict(db.execute('SELECT * FROM sources WHERE id=?', (job['source_id'],)).fetchone())
                    db.execute("UPDATE jobs SET status='running' WHERE id=?", (job['id'],))
                    db.execute("UPDATE sources SET status='running' WHERE id=?", (source['id'],))
                try:
                    self.analyze(source, job['id'])
                    with self.db() as db:
                        db.execute("UPDATE jobs SET status='done',finished=? WHERE id=?", (now(), job['id']))
                except Exception as exc:
                    with self.db() as db:
                        db.execute("UPDATE jobs SET status='failed',finished=?,error=? WHERE id=?", (now(), str(exc), job['id']))
                        db.execute("UPDATE sources SET status='failed',error=? WHERE id=?", (str(exc), source['id']))
        finally:
            self.busy.release()
            # A submitter may have queued between the empty check and lock release.
            with self.db() as db:
                more = db.execute("SELECT 1 FROM jobs WHERE status='queued' LIMIT 1").fetchone()
            if more:
                threading.Thread(target=self.worker, daemon=True).start()

    def analyze(self, source, job_id):
        sid = source['id']
        directory = self.data / 'samples' / sid / job_id
        directory.mkdir(parents=True, exist_ok=True)
        interval = 2.0
        expected = max(1, math.ceil(source['duration'] / interval))
        resumed = False
        for marker in sorted(directory.parent.glob('*/decode_complete.json'), reverse=True):
            saved = unpack(marker.read_text(encoding='utf-8'))
            if saved['fingerprint'] == source['fingerprint'] and len(list(marker.parent.glob('*.jpg'))) == saved['sample_count']:
                directory = marker.parent
                resumed = True
                break
        if not resumed:
            command = [str(MEDIA_BIN / 'ffmpeg.exe'), '-hide_banner', '-loglevel', 'error', '-threads', '2', '-i', source['path'], '-an', '-sn', '-vf', 'fps=1/2:start_time=0:round=up,scale=512:288:force_original_aspect_ratio=decrease,pad=512:288:(ow-iw)/2:(oh-ih)/2', '-q:v', '5', str(directory / '%06d.jpg')]
            log = directory / 'decode.log'
            with log.open('wb') as stderr:
                proc = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=stderr, creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0)
                deadline = time.monotonic() + 3600
                try:
                    while proc.poll() is None:
                        if time.monotonic() > deadline:
                            raise TimeoutError('视频分析超过一小时，已停止，可重试')
                        count = sum(1 for _ in directory.glob('*.jpg'))
                        with self.db() as db:
                            db.execute('UPDATE sources SET progress=? WHERE id=?', (min(.90, count / expected * .90), sid))
                        time.sleep(.7)
                    if proc.returncode:
                        raise RuntimeError('视频分析失败：' + log.read_text(encoding='utf-8', errors='replace')[-500:])
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
            (directory/'decode_complete.json').write_text(encode({'fingerprint':source['fingerprint'],'sample_count':len(list(directory.glob('*.jpg'))),'completed':now()}),encoding='utf-8')
        images = sorted(directory.glob('*.jpg'))
        if not images:
            raise ValueError('没有得到有效画面')
        # Coarse spatial RGB features retain composition/color, suppress local text detail.
        def feature(p):
            with Image.open(p) as im:
                return np.asarray(im.convert('RGB').resize((16, 9)),dtype=np.float32).reshape(-1)/255
        features = np.array([feature(p) for p in images])
        # Deterministic online clustering; groups are visual similarity, not semantic labels.
        centers, counts, assignments = [], [], []
        for feature in features:
            distances = [float(np.mean(np.abs(feature - center))) for center in centers]
            if not centers or (min(distances) > .105 and len(centers) < 12):
                centers.append(feature.copy()); counts.append(1); assignments.append(len(centers) - 1)
            else:
                group = int(np.argmin(distances))
                counts[group] += 1
                centers[group] += (feature - centers[group]) / counts[group]
                assignments.append(group)
        # Reassign against final centers so early-frame bias does not define the report.
        distances = np.stack([np.mean(np.abs(features - center), axis=1) for center in centers], axis=1)
        assignments = np.argmin(distances, axis=1).tolist()
        changes = np.mean(np.abs(np.diff(features, axis=0)), axis=1)
        boundaries = [0] + [i + 1 for i, value in enumerate(changes) if value > .16] + [len(images)]
        runs = []
        start = 0
        for i in range(1, len(assignments) + 1):
            if i == len(assignments) or assignments[i] != assignments[start]:
                runs.append({'start': start * interval, 'end': min(i * interval, source['duration']), 'cluster': assignments[start], 'frames': i-start})
                start = i
        stable = [r['end'] - r['start'] for r in runs if r['frames'] >= 2]
        groups = []
        evidence = []
        for group in sorted(set(assignments), key=lambda g: assignments.count(g), reverse=True):
            indices = [i for i, label in enumerate(assignments) if label == group]
            group_runs = [r for r in runs if r['cluster'] == group]
            # Keep time-ordered examples across the reference, not just its opening.
            choices = sorted(set(indices[int(round(i))] for i in np.linspace(0, len(indices)-1, min(4, len(indices)))))
            medoid = min(indices, key=lambda i: distances[i, group])
            choices = sorted(set(choices + [medoid]))
            eids = []
            for index in choices:
                t = min(index * interval, max(0, source['duration'] - .01))
                run = next((r for r in group_runs if r['start'] <= t < r['end']), None)
                begin = max(0, t - 4)
                end = min(source['duration'], t + 6)
                eid = f'{sid}-{job_id[:6]}-{index}'
                details = {'sampling_interval': interval, 'boundary_precision': '约±2秒；非精确切点', 'run': run, 'visual_only': True}
                evidence.append((eid, sid, begin, end, t, str(images[index].relative_to(self.data)), group, encode(details)))
                eids.append(eid)
            groups.append({'cluster': group, 'samples': len(indices), 'share': round(len(indices) / len(images), 4), 'evidence_ids': eids, 'representative': str(images[medoid].relative_to(self.data)), 'label': '待确认构图'})
        report = {'method': '全片每两秒视觉采样＋空间颜色相似度分组', 'started': 0, 'ended': source['duration'], 'sample_count': len(images), 'sample_interval_seconds': interval, 'estimated_boundary_precision_seconds': 2, 'groups': groups, 'visual_change_candidates': [round(i*interval, 3) for i in boundaries[1:-1]], 'stable_visual_run_median_seconds': round(float(np.median(stable)), 2) if stable else None, 'semantic_analysis': '未执行；画面内容、教学意图与切换条件需结合连续视频确认', 'general_learning_complete': False, 'sample_directory': str(directory.relative_to(self.data)), 'completed': now()}
        with self.db() as db:
            for row in evidence:
                db.execute('INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?)', row)
            db.execute("UPDATE sources SET status='sampled',progress=1,error=NULL,analysis=? WHERE id=?", (encode(report), sid))

    def evidence(self, sid=None):
        with self.db() as db:
            rows = db.execute('SELECT e.*,s.name AS source_name FROM evidence e JOIN sources s ON e.source_id=s.id' + (' WHERE source_id=?' if sid else '') + ' ORDER BY source_name,sample_time', (sid,) if sid else ()).fetchall()
        return [{**dict(row), 'details': unpack(row['details'])} for row in rows]

    def rule_list(self):
        with self.db() as db:
            rows = db.execute('SELECT * FROM rules ORDER BY updated DESC,id').fetchall()
        annotations = self.policy_annotations()
        return [{**dict(row), 'action': unpack(row['action']), 'evidence': unpack(row['evidence']), **annotations.get(row['origin'], {})} for row in rows]

    def policy_annotations(self):
        path = self.data / 'semantic' / 'policy_annotations.json'
        if not path.is_file():
            return {}
        return json.loads(path.read_text(encoding='utf-8'))

    def draft_candidates(self, source_ids):
        created = []
        for source in self.sources():
            if source['id'] not in source_ids or not source['analysis'] or source['file_changed']:
                continue
            for group in source['analysis']['groups']:
                if group['share'] < .05:
                    continue
                origin = f"visual:{source['id']}:{group['cluster']}:{source['analysis']['completed']}"
                with self.db() as db:
                    exists = db.execute('SELECT 1 FROM rules WHERE origin=?', (origin,)).fetchone()
                if exists:
                    continue
                candidate = {'title': f"{source['name']} · 构图{group['cluster']+1}", 'status': 'pending', 'scope': 'general', 'scope_key': '', 'content_type': 'unassigned', 'condition': f"该构图占本片两秒采样画面的约{round(group['share']*100)}%。使用条件、人物/侧板/全屏分类和文字区域尚待确认；不能从频率推断教学意图。", 'action': {'mode': 'unknown', 'text_box': None, 'max_chars': 20, 'font_size': 44}, 'evidence': group['evidence_ids'], 'origin': origin}
                created.append(self.save_rule(candidate)['id'])
        return created

    def save_rule(self, payload, rule_id=None):
        title = str(payload.get('title', '')).strip()
        status, scope = payload.get('status', 'pending'), payload.get('scope', 'general')
        content_type = payload.get('content_type', 'unassigned')
        scope_key = str(payload.get('scope_key', '')).strip()
        condition = str(payload.get('condition', '')).strip()
        action = payload.get('action', {})
        evidence = payload.get('evidence', [])
        # Written references have URLs/sections, not invented video timecodes.
        with self.db() as db:
            prior = db.execute('SELECT origin FROM rules WHERE id=?', (rule_id,)).fetchone() if rule_id else None
        registered_origin = prior['origin'] if prior else str(payload.get('origin', 'user'))
        annotation=self.policy_annotations().get(registered_origin,{})
        document_sources = annotation.get('document_sources', [])
        has_user_source=bool(annotation.get('instruction_sources')) and annotation.get('rule_origin')=='explicit_user_requirement'
        policy_only=annotation.get('policy_only') is True
        has_document_source = bool(document_sources) and all(
            isinstance(item, dict) and urlparse(str(item.get('url', ''))).scheme in {'https', 'http'}
            and bool(urlparse(str(item.get('url', ''))).netloc) and bool(item.get('title'))
            for item in document_sources)
        if not title or len(title) > 180 or not condition:
            raise ValueError('请填写规则名称和使用条件')
        if status not in {'pending', 'confirmed', 'disabled'} or scope not in RANK or content_type not in TYPES or action.get('mode') not in MODES:
            raise ValueError('规则设置无效')
        if not isinstance(evidence, list) or (not evidence and not has_document_source and not has_user_source) or len(evidence) > 200:
            raise ValueError('规则必须关联原片证据或已登记的文章来源')
        with self.db() as db:
            valid = {r['id'] for r in db.execute('SELECT id FROM evidence')}
            if any(eid not in valid for eid in evidence):
                raise ValueError('证据不存在，请重新选择')
        box = action.get('text_box')
        if box is not None:
            try:
                box = {k: float(box[k]) for k in ('x', 'y', 'w', 'h')}
            except (KeyError, TypeError, ValueError):
                raise ValueError('文字区域需要完整的横向、纵向、宽和高设置')
            if any(not math.isfinite(v) for v in box.values()) or min(box.values()) < 0 or box['w'] < .05 or box['h'] < .05 or box['x'] + box['w'] > 1.00001 or box['y'] + box['h'] > 1.00001:
                raise ValueError('文字区域必须位于画面内，宽高至少为5%')
        try:
            font_size, max_chars = int(action.get('font_size', 44)), int(action.get('max_chars', 20))
        except (ValueError, TypeError):
            raise ValueError('字号和每行字数应为整数')
        if not 24 <= font_size <= 100 or not 4 <= max_chars <= 40:
            raise ValueError('字号范围24—100，每行字数范围4—40')
        action = {'mode': action['mode'], 'text_box': box, 'font_size': font_size, 'max_chars': max_chars}
        if status == 'confirmed':
            if not policy_only and (content_type == 'unassigned' or action['mode'] == 'unknown'):
                raise ValueError('确认前请选择内容类型与画面类型')
            if not policy_only and action['mode'] != 'presenter' and box is None:
                raise ValueError('侧板或全屏规则需要明确文字区域')
            if scope != 'general' and not scope_key:
                raise ValueError('请填写这条规则适用的项目或风格名称')
        rid = rule_id or uuid.uuid4().hex[:16]
        stamp = now()
        with self.db() as db:
            previous = db.execute('SELECT * FROM rules WHERE id=?', (rid,)).fetchone()
            if rule_id and not previous:
                raise ValueError('规则不存在')
            if previous and int(payload.get('version', 0)) != previous['version']:
                raise ValueError('规则已被其他页面修改，请刷新后再保存')
            origin = previous['origin'] if previous else str(payload.get('origin', 'user'))
            if status == 'confirmed' and not policy_only and origin.startswith(('semantic-review:', 'layout-review:')):
                raise ValueError('这是组合条件规则，请进入条件判定试验；不能将它直接作为单一固定版式启用')
            version = previous['version'] + 1 if previous else 1
            document = {'id': rid, 'title': title, 'status': status, 'version': version, 'scope': scope, 'scope_key': scope_key, 'content_type': content_type, 'condition': condition, 'action': action, 'evidence': evidence, 'origin': previous['origin'] if previous else payload.get('origin', 'user'), 'created': previous['created'] if previous else stamp, 'updated': stamp}
            db.execute('INSERT OR REPLACE INTO rules VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', (rid,title,status,version,scope,scope_key,content_type,condition,encode(action),encode(evidence),document['origin'],document['created'],stamp))
            db.execute('INSERT INTO rule_versions VALUES (?,?,?,?)', (rid,version,encode(document),stamp))
        return {**document, **self.policy_annotations().get(document['origin'], {})}

    def history(self, rid):
        with self.db() as db:
            return [unpack(r['document']) for r in db.execute('SELECT document FROM rule_versions WHERE rule_id=? ORDER BY version DESC', (rid,))]

    def apply(self, payload):
        kind = payload.get('content_type', 'other')
        if kind not in TYPES - {'unassigned'}:
            raise ValueError('请选择内容类型')
        project, style = str(payload.get('project', '')).strip(), str(payload.get('style', '')).strip()
        title = str(payload.get('title', '')).strip()
        points = [str(p).strip() for p in payload.get('points', []) if str(p).strip()]
        if not title or not points or len(title) > 40 or len(points) > 12 or sum(map(len, points)) > 1000:
            raise ValueError('请输入标题及一至十二条要点；总字数最多一千')
        rules = self.rule_list()
        candidates, excluded = [], []
        with self.db() as db:
            evidence_sources = {r['id']: dict(r) for r in db.execute('SELECT e.id,s.path,s.fingerprint FROM evidence e JOIN sources s ON s.id=e.source_id')}
        for rule in rules:
            if rule.get('policy_only') or rule['status'] != 'confirmed' or rule['content_type'] != kind:
                continue
            matches_scope = rule['scope']=='general' or (rule['scope']=='style' and rule['scope_key']==style) or (rule['scope'] in {'project','manual'} and rule['scope_key']==project)
            if not matches_scope:
                continue
            stale = False
            for eid in rule['evidence']:
                item = evidence_sources[eid]; p = Path(item['path'])
                if not p.is_file() or self.fingerprint(p) != item['fingerprint']:
                    stale = True; break
            if stale:
                excluded.append({'id':rule['id'],'reason':'来源文件已变化或缺失'})
            else:
                candidates.append(rule)
        if not candidates:
            raise ValueError('该内容类型暂无可用的已确认规则。请先在规则库确认适用规则；待确认或停用规则不会自动生效。')
        rank = max(RANK[r['scope']] for r in candidates)
        top = [r for r in candidates if RANK[r['scope']] == rank]
        if len(top)>1 and len({encode(r['action']) for r in top})>1:
            raise ValueError('存在同优先级的不同规则，请调整适用范围或停用冲突规则后再应用：'+'、'.join(r['title'] for r in top))
        rule = sorted(top, key=lambda r:r['updated'], reverse=True)[0]
        action = rule['action']
        box = action['text_box']
        issues, lines = [], []
        if action['mode'] != 'presenter':
            available_width = box['w'] * 1920 - 10
            # Conservative full-CJK measurement; final font rendering is verified separately.
            limit = min(action['max_chars'], int(available_width // action['font_size']))
            if limit < 1:
                issues.append('文字区域过窄')
                limit = 1
            for point in points:
                lines.extend([point[i:i+limit] for i in range(0,len(point),limit)])
                lines.append('')
            if lines:
                lines.pop()
            if len(lines)*action['font_size']*1.5 > box['h']*1080:
                issues.append('文字超出所选区域高度，请减少内容、扩大文字区域或调整规则')
            # Automotive project's title stays at its existing fixed location.
            title_rect = (.098,.143,.78,.081) if action['mode']=='full' else (.091,.306,.406,.056)
            if box['x']<title_rect[0]+title_rect[2] and box['x']+box['w']>title_rect[0] and box['y']<title_rect[1]+title_rect[3] and box['y']+box['h']>title_rect[1]:
                issues.append('正文区域与固定标题重叠，请调整正文区域')
            title_width = 1450 if action['mode']=='full' else 780
            title_size = 52 if action['mode']=='full' else 48
            if len(title)*title_size > title_width:
                issues.append('标题超出固定区域，请精简标题内容；标题样式未自动改动')
            if action['mode']=='side' and box['x']+box['w']>.609 and box['x']<.886 and box['y']+box['h']>.194:
                issues.append('正文区域与本测试中固定的人物区域重叠')
        result = {'id':uuid.uuid4().hex[:16],'created':now(),'input':{'content_type':kind,'project':project,'style':style,'title':title,'points':points},'rule':rule,'overridden':[{'id':r['id'],'title':r['title'],'version':r['version'],'scope':r['scope']} for r in candidates if r['id']!=rule['id']], 'excluded':excluded,'issues':issues,'passed':not issues,'title_locked':True,'preview_kind':'规则应用示意；非正式设计稿或成片','lines':lines}
        result['svg'] = self.svg(result)
        with self.db() as db:
            db.execute('INSERT INTO applications VALUES (?,?,?)', (result['id'], encode(result), now()))
        return result

    @staticmethod
    def svg(result):
        mode=result['rule']['action']['mode']; box=result['rule']['action']['text_box']; font=result['rule']['action']['font_size']
        parts=['<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080"><rect width="1920" height="1080" fill="#edf4f8"/><g font-family="Course,Noto Sans SC,Microsoft YaHei,sans-serif">']
        if mode in {'side','presenter'}:
            parts.append('<rect x="1170" y="210" width="530" height="870" rx="120" fill="#d0dfe6"/><circle cx="1435" cy="305" r="95" fill="#a9c0cb"/><text x="1435" y="680" text-anchor="middle" font-size="38" fill="#577581">人物区域</text>')
        if mode!='presenter':
            if mode=='full':
                parts.append('<rect x="188" y="155" width="1490" height="88" rx="38" fill="#62a6de"/>')
                parts.append(f'<text x="222" y="219" font-size="52" font-weight="800" fill="white">{escape(result["input"]["title"])}</text>')
            else:
                parts.append(f'<text x="175" y="378" font-size="48" font-weight="850" fill="#153e7a">{escape(result["input"]["title"])}</text>')
            x,y,w,h=[box[k]*s for k,s in [('x',1920),('y',1080),('w',1920),('h',1080)]]
            parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="white" stroke="#087e8b" stroke-width="3" stroke-dasharray="12 8"/><clipPath id="body"><rect x="{x}" y="{y}" width="{w}" height="{h}"/></clipPath><g clip-path="url(#body)">')
            for i,line in enumerate(result['lines']):
                parts.append(f'<text x="{x+5}" y="{y+font+(i*font*1.5)}" font-size="{font}" fill="#153e7a">{escape(line)}</text>')
            parts.append('</g>')
        parts.append('<text x="70" y="1040" font-size="24" fill="#607580">规则应用示意 · 当前汽车实验学项目标题保持固定 · 非正式设计稿</text></g></svg>')
        return ''.join(parts)

    def snapshot(self):
        sources = self.sources(); rules = self.rule_list()
        with self.db() as db:
            jobs = [dict(r) for r in db.execute('SELECT * FROM jobs ORDER BY created DESC LIMIT 20')]
        return {'sources': sources, 'rules': rules, 'jobs': jobs, 'default_folder': str(REFERENCE_DIR), 'data_folder': str(self.data), 'general_learning_complete':False, 'capabilities':{'visual_sampling':True,'semantic_video_model':False,'online_calls':False,'rule_versions':True,'application_test':True,'conditional_trial_planning':True,'autonomous_defect_detection':False,'formal_video_generation':False}}

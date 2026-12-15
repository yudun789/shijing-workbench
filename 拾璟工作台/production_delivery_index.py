"""Delivery receipts outlive project revisions. Only the service's committed saves advance them."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import re

from atomic_json import read, write
from production_store import ProjectStore

KINDS = {'premiere_project', 'premiere_video'}
_FIELDS = ('created fps design_signature input_version style_version delivery_status host_review '
           'pr_project movie approved_timeline structure_report movie_failure_report subtitle_file '
           'path project_sha256 known_differences project_dependencies').split()
_LABELS = {'current': '当前版本', 'historical': '历史版本', 'newer_than_restored': '恢复后保留的较新交付'}
_DEVICE = re.compile(r'^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]) *$', re.I)


def sanitize_download_component(name, *, fallback='课节', max_len=64):
    def clean(value):
        value = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', '－', str(value or ''))
        return re.sub(r'\s+', ' ', value).strip(' .')[:max_len].rstrip(' .')
    base = clean(name) or clean(fallback) or '课节'[:max_len]
    stem, dot, rest = base.partition('.')
    if _DEVICE.fullmatch(stem):
        base = (stem.rstrip() + '_文件' + dot + rest)[:max_len].rstrip(' .')
        if _DEVICE.fullmatch(base):
            base = ('_' + base)[:max_len]
    return base


def sanitize_download_filename(name, *, max_len=112):
    value = str(name or '').strip(' .')
    suffix = re.search(r'\.[a-zA-Z0-9]{1,12}$', value)
    ext = suffix.group() if suffix and len(suffix.group()) < max_len else ''
    return sanitize_download_component(value[:-len(ext)] if ext else value,
                                       fallback='下载', max_len=max_len-len(ext)) + ext


def _hash(path):
    if not path or not Path(path).is_file():
        return None
    h = sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def freeze_delivery_names(lesson_name, version, artifact):
    name = artifact.setdefault('lesson_name_at_delivery', lesson_name)
    base = artifact.setdefault('download_basename', f'{sanitize_download_component(name)}_v{version}')
    artifact['version'] = version
    files = artifact.setdefault('download_files', {})
    video = artifact.get('kind') == 'premiere_video'
    movie = artifact.get('movie') or {}
    roles = {
        'prproj': ('prproj', '', artifact.get('pr_project') or ({} if video else artifact)),
        'mp4': ('mp4', '', artifact if video else movie),
        'srt': ('srt', '', artifact.get('subtitle_file')),
        'structure_report': ('json', '-工程回读', artifact.get('structure_report')),
        'movie_report': ('json', '-成片回读', artifact.get('movie_failure_report') or movie.get('report')),
        'approved_timeline': ('json', '-已批准时间线', artifact.get('approved_timeline')),
    }
    for key, (ext, suffix, record) in roles.items():
        entry = files.setdefault(key, dict(filename=base + suffix + '.' + ext, ext=ext, sha256=None))
        if record and record.get('path'):
            # A successful retry replaces the failed render receipt, never its download name.
            if not entry.get('sha256') or key in ('mp4', 'movie_report') and record.get('sha256'):
                entry['sha256'] = record.get('sha256') or _hash(record['path'])
    return artifact


def _path(store, pid):
    return store.folder(pid) / 'deliveries_index.json'


def _deliveries(project):
    for lesson in project['lessons']:
        for a in lesson.get('artifacts', []):
            if a.get('kind') in KINDS:
                yield lesson, a


def _key(lesson, artifact):
    identity = artifact.get('id') or artifact.get('artifact_id')
    if not identity:
        source = (artifact.get('pr_project') or {}).get('path') or artifact.get('path')
        identity = 'legacy-' + sha256(str((lesson['id'],artifact['kind'],source)).encode()).hexdigest()[:24]
    return lesson['id'], identity


def delivery_keys(project):
    return {_key(lesson, a) for lesson, a in _deliveries(project)}


def _put(index, lesson, artifact, *, update=False):
    artifact['id'] = _key(lesson,artifact)[1]
    if artifact['kind']=='premiere_project':
        if not artifact.get('pr_project'):
            artifact['pr_project'] = {'path':artifact.get('path')}
        artifact.setdefault('path', artifact['pr_project'].get('path'))
    rows = index['entries']
    previous = next((r for r in rows if (r['lesson_id'], r['artifact_id']) == _key(lesson, artifact)), None)
    if previous:
        for field in ('lesson_name_at_delivery', 'download_basename', 'download_files'):
            artifact[field] = deepcopy(previous[field])
        if not update:
            artifact['version'] = previous['version']
            return
    version = (previous or {}).get('version') or (artifact.get('pr_project') or {}).get('version') or artifact.get('version')
    if not version:
        match = re.search(r'-V(\d+)\.prproj$', (artifact.get('pr_project') or {}).get('path') or '', re.I)
        version = int(match[1]) if match else 1 + max(
            (r['version'] for r in rows if r['lesson_id'] == lesson['id']), default=0)
    if artifact.get('pr_project'):
        artifact['pr_project'].setdefault('version', version)
    freeze_delivery_names(lesson.get('name') or '课节', version, artifact)
    receipt = dict.fromkeys(_FIELDS)
    if previous:
        receipt.update(previous)
    receipt.update(deepcopy(artifact), lesson_id=lesson['id'], artifact_id=artifact['id'])
    # A host review may target the restored PR-only revision of an already rendered version.
    if previous and previous.get('movie') and not artifact.get('movie') and artifact.get('delivery_status') != 'movie_failed':
        receipt['movie'] = previous['movie']
        review = (artifact.get('host_review') or {}).get('status')
        receipt['delivery_status'] = 'host_'+review if review in ('passed','failed') else previous['delivery_status']
    if receipt.get('movie') and receipt.get('delivery_status') != 'movie_failed':
        receipt['movie_failure_report'] = None
    if not receipt['project_sha256']:
        receipt['project_sha256'] = receipt['download_files']['prproj']['sha256']
    if not receipt['known_differences']:
        receipt['known_differences'] = (receipt.get('movie') or {}).get('known_differences', [])
    if previous:
        previous.update(receipt)
    else:
        rows.append(receipt)


def load_index(store, pid):
    """Build legacy mappings in revision order without rewriting snapshots or writing on preview."""
    with store.lock:
        path = _path(store, pid)
        if path.exists():
            saved = read(path)
            if saved['project_id'] != pid:
                raise ValueError('交付索引不属于本项目')
            return saved
        index = {'schema': 1, 'project_id': pid, 'entries': []}
        current = path.parent / 'project.json'
        if not current.exists():
            return index
        stamp = current.stat().st_mtime_ns
        cache = vars(store).setdefault('_legacy_delivery_cache', {})
        if pid in cache and cache[pid][0] == stamp:
            return deepcopy(cache[pid][1])
        prior = {}
        for file in [*sorted((path.parent / 'versions').glob('*.json')), current]:
            project = read(file)
            if project['id'] != pid:
                raise ValueError('交付快照不属于本项目')
            restoring = (project.get('events') or [{}])[-1].get('event','').startswith('restore_version_')
            deliveries = {_key(l, a):(l,a) for l,a in _deliveries(project)}
            for key, (lesson, a) in deliveries.items():
                if prior.get(key) != a:
                    _put(index, lesson, deepcopy(a), update=key in prior and not restoring)
            prior = {key:a for key, (_,a) in deliveries.items()}
        cache[pid] = stamp, deepcopy(index)
        return index


def record_delivery(store, project, lesson, artifact):
    with store.lock:
        pid = project['id']
        index = load_index(store, pid)
        _put(index, lesson, artifact, update=True)
        write(_path(store, pid), index)
        return artifact


def sync_project_deliveries(store, project):
    with store.lock:
        pid = project['id']
        index = load_index(store, pid)
        for lesson, a in _deliveries(project):
            _put(index, lesson, a)
        write(_path(store, pid), index)
        return index


class DeliveryStore(ProjectStore):
    """Capture both legacy exports and the pipeline's partial movie merges under the save lock."""
    def save(self, data, event, expected=None, design=None, *, client_op_id=None):
        with self.lock:
            pid = data['id']
            repeated = self.repeated_save(pid, client_op_id)
            if repeated is not None:
                return repeated
            changed = False
            if not event.startswith('restore_version_') and any(_deliveries(data)):
                old = self.load(pid) if (self.folder(pid)/'project.json').exists() else {'lessons':[]}
                prior = {_key(l, a): a for l, a in _deliveries(old)}
                index = load_index(self, pid)
                for lesson, a in _deliveries(data):
                    key = _key(lesson, a)
                    if prior.get(key) != a:
                        _put(index, lesson, a, update=key in prior)
                        changed = True
            saved = super().save(data, event, expected, design, client_op_id=client_op_id)
            if changed:
                write(_path(self, pid), index)
            return saved


def merged_lesson_deliveries(store, project, lesson, *, index=None):
    from production_workflow import current_artifact
    if index is None:
        index = load_index(store, project['id'])
    rows = {r['artifact_id']: r for r in index['entries'] if r['lesson_id'] == lesson['id']}
    local = {_key(lesson,a)[1]: a for a in lesson.get('artifacts', []) if a.get('kind') in KINDS}
    current = {_key(lesson, a)[1] for kind in {a['kind'] for a in local.values()}
               if (a := current_artifact(project, lesson, kind))}
    result = []
    for key, row in {**local, **rows}.items():
        entry = deepcopy(row)
        if key not in rows:
            _put({'entries': list(rows.values())}, lesson, entry)
        relation = ('newer_than_restored' if key not in local else
                    'current' if key in current else 'historical')
        entry.update(delivery_relation=relation, delivery_relation_label=_LABELS[relation])
        result.append(entry)
    return result


def indexed_media_paths(store, pid):
    def paths(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in ('path', 'srt', 'source_srt') and isinstance(item, str):
                    yield item
                else:
                    yield from paths(item)
        elif isinstance(value, list):
            for item in value:
                yield from paths(item)
    return set(paths(load_index(store, pid)['entries']))

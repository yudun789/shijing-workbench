"""Read-only project inventory. Cleanup accepts inventory IDs, never client paths."""
from collections import defaultdict
import gzip
import hashlib
import json
import os
from pathlib import Path
import stat
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

from atomic_json import read
from production_delivery_index import load_index
from production_store import now, require_active_project


PROTECTED = 'protected_delivery'
CACHE = 'rebuildable_cache'
TEMP = 'orphan_temp'
CACHE_DIRS = {'layer-previews', 'render-cache', 'audio-previews', 'cut-previews',
              'region-previews', 'namebar-previews', 'background-previews', 'transcode-cache'}
AUDIT = 'storage-cleanup.jsonl'


def _digest(value):
    return hashlib.sha256(json.dumps(value, separators=(',', ':')).encode()).hexdigest()


def _link(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0)
                                             & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _inventory(folder):
    # Never descend through symlinks, junctions or other Windows reparse points.
    children = sorted(folder.iterdir(), key=lambda p: p.name)
    if not children:
        yield folder, folder.lstat()
    for path in children:
        info = path.lstat()
        if _link(info):
            yield path, info
        elif stat.S_ISDIR(info.st_mode):
            yield from _inventory(path)
        elif stat.S_ISREG(info.st_mode):
            yield path, info


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _strings(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _strings(child)


def _media_paths(path):
    with path.open('rb') as stream:
        compressed = stream.read(2) == b'\x1f\x8b'
        stream.seek(0)
        with gzip.GzipFile(fileobj=stream) if compressed else stream as xml:
            for _, node in ElementTree.iterparse(xml):
                if node.tag.split('}')[-1] in {'FilePath', 'ActualMediaFilePath', 'RelativePath'} and node.text:
                    yield node.text.strip()
                node.clear()


def _references(root, project, index, files, active):
    refs = defaultdict(set)
    versions = defaultdict(set)
    warnings = []

    def record(raw, source, version=None, base=root):
        if not raw or '\0' in raw or '\n' in raw:
            return
        if raw.lower().startswith('file:'):
            uri = urlsplit(raw)
            raw = unquote(uri.path)
            if uri.netloc and uri.netloc != 'localhost':
                raw = '//' + uri.netloc + raw
            elif os.name == 'nt':
                raw = raw.lstrip('/')
        path = Path(raw.replace('\\', '/'))
        for parent in {base, root}:
            candidate = Path(os.path.normpath(parent / path))
            if candidate == root or not candidate.is_relative_to(root):
                continue
            refs[candidate].add(source)
            if version is not None:
                versions[candidate].add(str(version))

    def collect(obj, source, version=None):
        for value in _strings(obj):
            if '/' in value or '\\' in value or '.' in value or value in CACHE_DIRS:
                record(value, source, version)

    collect(project, 'project.json', project['revision'])
    for row in index['entries']:
        collect(row, 'deliveries_index.json', row.get('version'))
    for job in active:
        collect(job, '活动任务')
        if isinstance(job, dict) and job.get('id'):
            record('work/' + job['id'], '活动任务')
        elif isinstance(job, Path):
            record(str(job), '活动任务')
    projects = set()
    for path, info in files:
        if _link(info):
            warnings.append(f'存在链接，无法核对全部引用：{path.relative_to(root)}')
        elif path.suffix.lower() == '.prproj':
            projects.add(path)
        elif path.parent == root/'versions' and path.suffix.lower() == '.json':
            snapshot = read(path)
            collect(snapshot, path.relative_to(root).as_posix(), snapshot.get('revision', path.stem))
    for row in index['entries']:
        registered = (row.get('pr_project') or {}).get('path') or row.get('path')
        if registered and str(registered).lower().endswith('.prproj'):
            if Path(os.path.normpath(root / registered)) not in projects:
                warnings.append(f'无法在本项目内核对已登记的工程：{registered}')
    for path in sorted(projects):
        source = path.relative_to(root).as_posix()
        affected = tuple(versions.get(path, ()))
        try:
            for value in _media_paths(path):
                record(value, source, base=path.parent)
                for version in affected:
                    record(value, source, version, path.parent)
        except (OSError, EOFError, ElementTree.ParseError, ValueError) as exc:
            warnings.append(f'工程引用无法核对：{source}（{exc}）')
    return refs, versions, warnings


def _classify(rel, info, sources, uncertain, active):
    parts = [s.lower() for s in rel.parts]
    dirs = parts[:-1]
    if sources:
        return PROTECTED, '项目、版本、交付或活动任务仍在引用'
    if uncertain or _link(info) or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1):
        return PROTECTED, '引用或文件归属未能安全核实'
    if parts[0] == 'versions' or rel.suffix.lower() == '.prproj':
        return PROTECTED, '历史快照或 Premiere 工程'
    if any('.pending' in s or s.endswith('.tmp') for s in parts):
        if active:
            return PROTECTED, '存在活动任务，临时文件暂时保留'
        return TEMP, '未发现引用的临时项'
    if stat.S_ISREG(info.st_mode) and (
            parts[0] in CACHE_DIRS or dirs[:2] in (['cache','render'], ['cache','transcode'])
            or (parts[0] == 'work' and any(s in CACHE_DIRS | {'cache', 'intermediate', 'temp'} for s in dirs))):
        return CACHE, '未被项目和历史交付引用的可重建缓存'
    return PROTECTED, '正式交付、项目资料或未确认能重建的文件'


def scan_project_storage(store, pid, active_jobs=()):
    with store.lock:
        root = store.folder(pid).resolve(strict=True)
        project = store.load(pid)
        if project['id'] != pid or root != store.directory.resolve()/pid:
            raise ValueError('项目目录归属不符')
        active = list(active_jobs)
        files = list(_inventory(root))
        index = load_index(store, pid)
        refs, versions, warnings = _references(root, project, index, files, active)
        items, stamps = [], []
        categories = {k:dict(bytes=0, file_count=0) for k in (PROTECTED, CACHE, TEMP)}
        for path, info in files:
            rel = path.relative_to(root)
            sources, affected = set(), set()
            for parent in (rel, *rel.parents):
                key = root / parent
                sources.update(refs.get(key, ()))
                affected.update(versions.get(key, ()))
            category, reason = _classify(rel, info, sources, warnings, active)
            directory = stat.S_ISDIR(info.st_mode)
            size = 0 if directory else info.st_size
            categories[category]['bytes'] += size
            categories[category]['file_count'] += int(not directory)
            name = rel.as_posix()
            items.append(dict(id=_digest([pid, name]), path=str(path), rel_path=name, category=category,
                              bytes=size, cleanable=category != PROTECTED, is_dir=directory,
                              referenced_by=sorted(sources), affected_versions=sorted(affected), reason=reason))
            stamps.append((name, category, size, info.st_mtime_ns, info.st_ino, info.st_mode))
        total = sum(c['bytes'] for c in categories.values())
        protected = categories[PROTECTED]['bytes']
        totals = dict(total_bytes=total, protected_bytes=protected, reclaimable_bytes=total-protected,
                      file_count=sum(c['file_count'] for c in categories.values()))
        token = _digest([pid, project['revision'], stamps])
        return dict(project_id=pid, revision=project['revision'], scanned_at=now(), scan_token=token,
                    totals=totals, categories=categories, items=items, has_active_jobs=bool(active),
                    warnings=warnings)


def clean_project_storage(store, pid, *, scan_token, item_ids, confirmed=False, active_jobs=()):
    if confirmed is not True:
        raise ValueError('请二次确认清理所选缓存')
    if active_jobs:
        raise ValueError('仍有活动任务，暂不能清理')
    if not isinstance(item_ids, list) or not item_ids or not all(isinstance(i, str) for i in item_ids):
        raise ValueError('请勾选要清理的缓存')
    with store.lock:
        require_active_project(store.load(pid))
        report = scan_project_storage(store, pid)
        if scan_token != report['scan_token']:
            raise ValueError('项目或磁盘内容已变化，请重新扫描')
        root = store.folder(pid).resolve(strict=True)
        by_id = {item['id']:item for item in report['items']}
        selected = []
        for key in dict.fromkeys(item_ids):
            item = by_id.get(key)
            if not item or not item['cleanable'] or item['category'] not in {CACHE, TEMP}:
                raise ValueError('所选项不存在或受保护，请重新扫描')
            path = Path(item['path'])
            if (path == root or not path.is_relative_to(root) or path != root/item['rel_path']
                    or path.resolve(strict=True) != path or _link(path.lstat())):
                raise ValueError('目录越界或路径已变化，请重新扫描')
            selected.append((path, item))

        # Separate audit trail: no new design version or mutation of historical delivery data.
        audit = root/AUDIT
        if audit.exists() and (_link(audit.lstat()) or audit.stat().st_nlink != 1):
            raise ValueError('清理日志路径异常')
        deleted, freed = [], 0
        with audit.open('a', encoding='utf-8') as log:
            try:
                for path, item in selected:
                    if item['is_dir']:
                        path.rmdir()  # only an explicitly selected, still-empty directory
                    else:
                        path.unlink()
                    deleted.append(str(path))
                    freed += item['bytes']
            finally:
                result = dict(deleted_count=len(deleted), freed_bytes=freed, deleted_paths=deleted,
                              scan_token=scan_token)
                log.write(json.dumps(dict(result, event='clean_storage', at=now(), project_id=pid,
                                          revision=report['revision']), ensure_ascii=False) + '\n')
        return result

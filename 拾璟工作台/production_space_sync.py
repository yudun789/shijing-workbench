"""Explicit Space handoff files and reviewable changes held separately from production."""
import math
import re

from atomic_json import read, write
from decision_engine import digest
from production_common_rules import current_rules
from production_knowledge import (
    design_counts, design_entries, decisions, folder, lesson_line,
    lesson_summary, line, review_checks, scope_name,
)
from project_layout_rules import KINDS, active, summary as rule_summary
from production_store import now, project_status


SECTIONS={'summary':'课节和交付','decisions':'历史决策','design_review':'设计复盘','rules':'已启用的制作规则'}
OPAQUE_DIGEST=re.compile(r'[0-9a-f]{64}')
SENSITIVE=re.compile(
    r'(?i)(?:\b[a-z]:[/\\]|\\\\|(?:file|https?|vscode|codex):|(?:^|\s)/(?:[\w.-]+/)+'
    r'|[\w.+-]+@[\w.-]+\.[a-z]{2,}|\b(?:sk|rk|pk)-[\w-]{8,}|\bBearer\s|'
    r'\b(?:password|passphrase|token|secret|api[_ -]?key)\b|密钥|密码|访问令牌|\b1[3-9]\d{9}\b)'
)


def _require_project(project):
    if project_status(project)=='deleted':
        raise ValueError('请先恢复项目再整理资料')


def _selected_sections(sections):
    if not isinstance(sections,list) or not sections or any(not isinstance(item,str) or item not in SECTIONS for item in sections):
        raise ValueError('请选择要交接的资料范围')
    return [key for key in SECTIONS if key in sections]


def _decision_lines(project):
    return [f"- {row['date']} · 项目版本 {row['revision']} · {row['name']}"
            for row in reversed(decisions(project)[-60:])]


def _review_lines(project):
    entries=design_entries(project)
    return ([f'- {kind} {count} 条' for kind,count in sorted(design_counts(entries).items())]
            + [f"- {step['name']} · {step['instruction']}" for step in review_checks(entries)])


def _rule_lines(store,project):
    lines=[]
    aliases={}
    for rule in current_rules(store.directory):
        fields=[str(rule.get(field) or '') for field in ('instruction','condition','exception')]
        if not fields[0]:
            continue
        if any(SENSITIVE.search(field) for field in fields):
            lines.append('- 一条通用方法含需人工脱敏的内容，已从文档省略。')
            continue
        text=' · '.join(f'{label} {line(value)}' for label,value in zip(('方法','适用','例外'),fields) if value)
        proof=[]
        for row in rule.get('evidence',[]):
            name,second=row.get('video'),row.get('second')
            if not isinstance(name,str) or type(second) not in (int,float) or not math.isfinite(second) or second<0:
                continue
            alias=aliases.setdefault(name,f'参考视频 {len(aliases)+1}')
            proof.append(f'{alias} {second:g} 秒')
        source=' · 证据 '+ '、'.join(dict.fromkeys(proof)) if proof else ''
        lines.append(f'- 通用 · {text}{source}')
    for rule in active(project):
        spec=rule['spec']
        if spec.get('kind') in KINDS:
            lines.append(f"- 项目排版 · {line(rule_summary(spec))} · {scope_name(spec['scope'])}")
    return lines


def preview(store,project,sections):
    _require_project(project)
    selected=_selected_sections(sections)
    groups={
        'summary':lambda:[lesson_line(lesson_summary(project,lesson),f'课节 {index}')
                          for index,lesson in enumerate(project['lessons'],1)],
        'decisions':lambda:_decision_lines(project),
        'design_review':lambda:_review_lines(project),
        'rules':lambda:_rule_lines(store,project),
    }
    lines=['# 拾璟工作台 · 制作资料交接','',f"项目版本 {project['revision']}",
           '课节使用编号，素材及返工原文保存在本机。发布前可在工作台查看本次文档。']
    for key in selected:
        lines.extend(['',f'## {SECTIONS[key]}',''])
        lines.extend(groups[key]() or ['该范围暂时没有记录。'])
    payload={'sections':selected,'revision':project['revision'],'markdown':'\n'.join(lines)+'\n'}
    return {**payload,'digest':digest({'project':project['id'],**payload})}


def _snapshot_path(store,project,identity):
    if not isinstance(identity,str) or not OPAQUE_DIGEST.fullmatch(identity):
        raise ValueError('资料交接版本无效')
    return folder(store,project)/'space'/'snapshots'/f'{identity}.json'


def _candidate_path(store,project,identity):
    if not isinstance(identity,str) or not OPAQUE_DIGEST.fullmatch(identity):
        raise ValueError('反馈候选编号无效')
    return folder(store,project)/'space'/'candidates'/f'{identity}.json'


def save_snapshot(store,project,sections,expected_digest):
    with store.lock:
        current=store.load(project['id'])
        result=preview(store,current,sections)
        if expected_digest!=result['digest']:
            raise ValueError('项目或交接内容已更新，请重新预览后保存')
        path=_snapshot_path(store,current,result['digest'])
        if path.is_file():
            return read(path)
        record={**result,'created':now()}
        write(path,record)
        return record


def load_snapshot(store,project,identity):
    _require_project(project)
    path=_snapshot_path(store,project,identity)
    if not path.is_file():
        raise ValueError('当前项目中没有该交接快照')
    return read(path)


def _proposed_data(payload):
    page=payload.get('page_id')
    sequence=payload.get('sequence')
    markdown=payload.get('markdown')
    if not isinstance(page,str) or not page.strip() or len(page)>200 or any(ord(char)<32 for char in page):
        raise ValueError('请提供资料空间页面编号')
    if type(sequence) is not int or not 0<=sequence<=2**53-1:
        raise ValueError('请提供有效的页面变更序号')
    if not isinstance(markdown,str) or not markdown.strip() or len(markdown)>16000:
        raise ValueError('请填写一万六千字以内的资料空间修改意见')
    return {'page_id':page,'sequence':sequence,'markdown':markdown.strip()}


def _candidate_view(record,project):
    return {**record,'stale':record['base_revision']!=project['revision']}


def save_candidate(store,project,payload):
    with store.lock:
        current=store.load(project['id'])
        snapshot=load_snapshot(store,current,payload.get('snapshot_digest'))
        proposed=_proposed_data(payload)
        identity=digest([snapshot['digest'],proposed])
        path=_candidate_path(store,current,identity)
        if path.is_file():
            return _candidate_view(read(path),current)
        record={**proposed,'id':identity,'base_revision':snapshot['revision'],'snapshot_digest':snapshot['digest'],
                'created':now(),'status':'pending'}
        write(path,record)
        return _candidate_view(record,current)


def load_candidate(store,project,identity):
    _require_project(project)
    path=_candidate_path(store,project,identity)
    if not path.is_file():
        raise ValueError('当前项目中没有该反馈候选')
    return _candidate_view(read(path),project)


def review_candidate(store,project,identity,decision):
    if decision not in ('keep','dismiss'):
        raise ValueError('请选择保留意见或忽略意见')
    with store.lock:
        current=store.load(project['id'])
        record=load_candidate(store,current,identity)
        stale=record.pop('stale')
        status='kept' if decision=='keep' else 'dismissed'
        if record['status']==status:
            return {**record,'stale':stale}
        if record['status']!='pending':
            raise ValueError('该反馈候选已完成复核')
        record.update(status=status,reviewed=now())
        write(_candidate_path(store,current,identity),record)
        return {**record,'stale':stale}


def indexes(store,project):
    _require_project(project)
    root=folder(store,project)/'space'
    snapshots=[{key:value for key,value in read(path).items() if key!='markdown'}
               for path in (root/'snapshots').glob('*.json')]
    candidates=[{key:value for key,value in _candidate_view(read(path),project).items() if key!='markdown'}
                for path in (root/'candidates').glob('*.json')]
    return {'snapshots':sorted(snapshots,key=lambda row:row['created'],reverse=True),
            'candidates':sorted(candidates,key=lambda row:row['created'],reverse=True)}

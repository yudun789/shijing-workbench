"""Project summaries and decision records backed by the local production history."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import re

from atomic_json import read, write
from core import within
from production_design_history import CHECKS
from production_store import current_design_signature, project_status
from production_workflow import current_artifact
from project_layout_rules import KINDS, active, summary as rule_summary


HISTORY_LABELS={
    'approve_scene':'分镜通过', 'approve_all_scenes':'全部分镜通过并确认整课',
    'approve_design':'整课设计通过', 'prepare_layered_feedback':'提交整课返工',
    'project_design_feedback':'记录设计意见', 'project_rule_save':'编辑项目规则草稿',
    'project_rule_apply':'应用项目规则', 'project_rule_disable':'停用项目规则',
    'sample_rules_confirm':'确认样片规则', 'cuts_confirm':'确认删剪',
    'import_codex_layered_design':'接回 Codex 设计稿', 'produce_premiere_video':'发布 Premiere 成片',
    'prepare_premiere_feedback':'提交 Premiere 修改', 'publish_premiere_feedback':'发布 Premiere 修改版',
    'archive_project':'归档项目', 'restore_project':'恢复项目',
}


def folder(store,project):
    root=store.folder(project['id'])
    return within(root/'knowledge',root)


def line(value):
    """Keep source strings as plain Markdown text on a single line."""
    return ' '.join(re.sub(r'[`<>\[\]{}#|*_!~\u202a-\u202e\u2066-\u2069]', ' ', str(value)).split())


def date(at):
    return datetime.fromtimestamp(at,timezone(timedelta(hours=8))).strftime('%Y-%m-%d')


def decisions(project):
    rows=[]
    for event in project.get('events',[]):
        kind=event.get('event','')
        title=HISTORY_LABELS.get(kind)
        if kind.startswith('restore_version_'):
            title='恢复历史项目版本'
        if title and isinstance(event.get('revision'),int) and isinstance(event.get('at'),(int,float)):
            rows.append({'name':title,'revision':event['revision'],'date':date(event['at'])})
    return rows


def design_entries(project):
    entries=[]
    for event in project.get('events',[]):
        entries.extend({**row,'revision':event.get('revision')} for row in event.get('design',[]))
    known={(r.get('lesson'),r.get('detail')) for r in entries if r.get('kind')=='用户意见'}
    for row in project.get('project_design_feedback',[]):
        if (row.get('lesson_name'),row.get('text')) not in known:
            entries.append({'lesson':row.get('lesson_name'),'detail':row.get('text'),'kind':'用户意见'})
    return entries


def review_checks(entries):
    return [{'name':name,'instruction':instruction} for name,instruction,pattern in CHECKS
            if any(re.search(pattern,str(row.get('detail') or '')) for row in entries)]


def design_counts(entries):
    categories={'用户意见','设计检查未通过','设计修改','已整改','项目规则'}
    return Counter(row['kind'] for row in entries if row.get('kind') in categories)


def lesson_summary(project,lesson):
    artifacts=[row for row in lesson.get('artifacts',[]) if row.get('kind')=='premiere_video']
    delivered=current_artifact(project,lesson,'premiere_video') if artifacts else None
    version_numbers=[]
    for artifact in artifacts:
        # Read only the filename's version marker, regardless of where media lives.
        match=re.search(r'-V(\d+)\.prproj$',str((artifact.get('pr_project') or {}).get('path','')),re.I)
        if match:
            version_numbers.append(int(match[1]))
    return {
        'name':lesson['name'], 'designs':len(lesson.get('scenes',[])),
        'design_approved':bool((lesson.get('design_approval') or {}).get('signature')==current_design_signature(lesson)),
        'deliveries':len(artifacts),'versions':sorted(set(version_numbers)),
        'current_delivery':bool(delivered),
    }


def summarize(project):
    entries=design_entries(project)
    rules=[{'name':KINDS[r['spec']['kind']],'text':rule_summary(r['spec']),'scope':r['spec']['scope']}
           for r in active(project) if r['spec'].get('kind') in KINDS]
    return {
        'format':'shijing-project-summary-v1','revision':project['revision'],'project':project['name'],
        'archived_at':project.get('archived_at'),'lessons':[lesson_summary(project,l) for l in project['lessons']],
        'decisions':decisions(project),'design_counts':dict(design_counts(entries)),
        'design_entries':entries,'checks':review_checks(entries),'rules':rules,
    }


def template_deliveries(store, project):
    """Bind closing candidates to bytes of the currently approved Premiere delivery."""
    from production_template_learning import verified_file
    records = {}
    for lesson in project['lessons']:
        signature = current_design_signature(lesson)
        if not lesson.get('scenes') or (lesson.get('design_approval') or {}).get('signature') != signature:
            continue
        result = current_artifact(project, lesson, 'premiere_video')
        if not result or not result.get('path') or not (result.get('pr_project') or {}).get('path'):
            continue
        video = store.owned_path(project['id'],result['path'])
        pr = store.owned_path(project['id'],result['pr_project']['path'])
        if not video.is_file() or not pr.is_file():
            continue
        pair = verified_file(video), verified_file(pr)
        records[pair] = {'lesson_id':lesson['id'], 'artifact_id':result['id'], 'design_signature':signature,
                         'video_sha256':pair[0], 'project_sha256':pair[1]}
    return records


def lesson_line(lesson,label):
    version=' · '+', '.join(f'V{n}' for n in lesson['versions']) if lesson['versions'] else ''
    approval='已确认设计' if lesson['design_approved'] else '设计待确认'
    current=' · 有当前版本交付记录' if lesson['current_delivery'] else ''
    return f"- {label} · {lesson['designs']} 个分镜 · {approval} · {lesson['deliveries']} 次 Premiere 交付{version}{current}"


def summary_markdown(report):
    lessons=report['lessons']
    lines=[f"# {line(report['project'])} · 项目总结",'',f"项目版本 {report['revision']}"]
    if report['archived_at']:
        lines.append('归档日期 '+date(report['archived_at']))
    lines.extend(['','## 课节与交付',''])
    lines.extend(lesson_line(lesson,line(lesson['name'])) for lesson in lessons)
    if not lessons:
        lines.append('目前没有课节记录。')
    lines.extend(['','## 历史决策',''])
    lines.extend(f"- {row['date']} · 项目版本 {row['revision']} · {row['name']}"
                 for row in reversed(report['decisions'][-60:]))
    if not report['decisions']:
        lines.append('目前没有决策记录。')
    lines.extend(['','## 设计复盘',''])
    lines.extend(f"- {kind} {count} 条" for kind,count in sorted(report['design_counts'].items()))
    for row in reversed(report['design_entries'][-30:]):
        detail=line(row.get('detail') or '')[:500]
        label=line(row.get('lesson') or '整项目')
        version=f" · 项目版本 {row['revision']}" if row.get('revision') else ''
        if detail:
            lines.append(f'- {label}{version} · {detail}')
    if not report['design_entries']:
        lines.append('目前没有设计返工记录。')
    lines.extend(['','## 已启用的项目排版规则',''])
    lines.extend(f"- {line(rule['text'])} · {scope_name(rule['scope'])}" for rule in report['rules'])
    if not report['rules']:
        lines.append('目前没有已启用的项目排版规则。')
    return '\n'.join(lines)+'\n'


def scope_name(scope):
    return {'project':'项目范围','lesson':'课节范围','scene':'分镜范围'}.get(scope,'已有范围')


def archive(store,project):
    if project_status(project)!='archived':
        raise ValueError('请先归档项目')
    with store.lock:
        path=folder(store,project)/'archives'/f"{project['revision']:06d}.json"
        if path.is_file():
            return read(path)
        report=summarize(project)
        record={'revision':report['revision'],'archived_at':report['archived_at'],'markdown':summary_markdown(report)}
        write(path,record)
        return record


def status(store,project):
    from production_space_sync import indexes
    root=folder(store,project)
    files=sorted((root/'archives').glob('*.json'),key=lambda path:int(path.stem) if path.stem.isdigit() else -1)
    latest=read(files[-1]) if files else None
    summary=latest if latest and latest['revision']==project['revision'] else {
        'revision':project['revision'],'markdown':summary_markdown(summarize(project)),
    }
    return {'archive':latest,'summary':summary,**indexes(store,project)}

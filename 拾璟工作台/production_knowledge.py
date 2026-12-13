"""Project summaries and decision records backed by the local production history."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import re
from functools import lru_cache
from pathlib import Path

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


DELIVERY_KINDS={'premiere_video','premiere_project'}


@lru_cache(maxsize=128)
def _display_sha(path,identity):
    # Only polling views reuse an unchanged file. Closing and candidate review always rehash.
    from production_template_learning import verified_file
    return verified_file(path)


def resolve_delivery(store,project,lesson,*,display=False):
    from production_template_learning import verified_file
    reasons=[]
    result={'status':'needs_reverify','missing_reasons':reasons,'pr_path':None,'pr_sha256':None,
            'movie_path':None,'movie_sha256':None,'artifact_id':None,'kind':None}
    latest=next((a for a in reversed(lesson.get('artifacts',[])) if a.get('kind') in DELIVERY_KINDS),None)
    if not latest:
        reasons.append('尚无 Premiere 交付记录')
        return result
    # Never substitute an older accepted version for a newer incomplete delivery.
    kind=latest['kind']
    if current_artifact(project,lesson,kind) is not latest:
        reasons.append('交付与当前设计、素材或输出设置不一致，请重新核验')
        return result
    result.update(artifact_id=latest.get('id'),kind=kind)
    native=kind=='premiere_project'
    pr=latest.get('pr_project') or {}
    movie=(latest.get('movie') or {}) if native else latest
    stages=latest.get('delivery_stages') or {}
    host=latest.get('host_review') or {}

    def verify(key,label,record,expected):
        raw=record.get('path')
        result[key+'_path']=raw
        if not raw:
            reasons.append(label+'未登记')
            return False
        try:
            path=store.owned_path(project['id'],raw) if store else Path(raw)
            if not path.is_file():
                reasons.append(label+'文件缺失')
                return False
            if display:
                stat=path.stat()
                checksum=_display_sha(path,(stat.st_ino,stat.st_mtime_ns,stat.st_size))
            else:
                checksum=verified_file(path)
        except (OSError,ValueError,TypeError):
            reasons.append(label+'文件归属或指纹无法核验')
            return False
        result[key+'_sha256']=checksum
        if native and not expected:
            reasons.append(label+'缺少登记的 SHA-256')
            return False
        if expected and checksum!=expected:
            reasons.append(label+' SHA-256 与登记不一致')
            return False
        return True

    pr_ok=verify('pr','工程',pr,pr.get('sha256') or latest.get('project_sha256'))
    movie_ok=verify('movie','成片',movie,movie.get('sha256') or latest.get('movie_sha256'))
    if not native:
        if movie_ok:
            result['status']='accepted' if pr_ok else 'movie_ready'
        return result
    for key,label in (('pr_written','工程写入'),('pr_verified','工程回读'),
                      ('movie_rendered','成片渲染'),('movie_verified','成片回读')):
        step=stages.get(key)
        if stages and (not step or step.get('status')!='passed'):
            reasons.append(label+('未通过' if step else '缺少记录'))
            if key.startswith('pr_'):pr_ok=False
            else:movie_ok=False
    if any(value and value!=result['pr_sha256'] for value in
           (latest.get('project_sha256'),host.get('project_sha256'))):
        reasons.append('工程指纹与交付或宿主回执不一致')
        pr_ok=False
    if latest.get('movie_sha256') and latest['movie_sha256']!=result['movie_sha256']:
        reasons.append('成片指纹与交付登记不一致')
        movie_ok=False
    if latest.get('delivery_status')=='movie_failed' or (movie.get('report') or {}).get('status')=='failed':
        reasons.append('成片制作失败，请重试本版成片')
        movie_ok=False
    review=host.get('status')
    if review!='passed':
        reasons.append('宿主验收未通过' if review=='failed' else '待宿主验收')
    if pr_ok and not movie.get('path'):
        result['status']='project_ready'
    elif pr_ok and movie_ok:
        if review=='passed':result['status']='accepted'
        elif review=='pending':result['status']='awaiting_host_review'
        elif not review:result['status']='movie_ready'
    return result


def lesson_summary(project,lesson,store=None,*,display=False):
    artifacts=[row for row in lesson.get('artifacts',[]) if row.get('kind') in DELIVERY_KINDS]
    delivery=resolve_delivery(store,project,lesson,display=display)
    version_numbers=[]
    for artifact in artifacts:
        pr=artifact.get('pr_project') or {}
        version=pr.get('version')
        match=re.search(r'-V(\d+)\.prproj$',str(pr.get('path','')),re.I)
        if type(version) is int:version_numbers.append(version)
        elif match:version_numbers.append(int(match[1]))
    return {
        'name':lesson['name'], 'designs':len(lesson.get('scenes',[])),
        'design_approved':bool((lesson.get('design_approval') or {}).get('signature')==current_design_signature(lesson)),
        'deliveries':len(artifacts),'versions':sorted(set(version_numbers)),
        'current_delivery':delivery['status']=='accepted','delivery_status':delivery['status'],
        'missing_reasons':delivery['missing_reasons'],
    }


def summarize(project,store=None,*,display=False):
    entries=design_entries(project)
    rules=[{'name':KINDS[r['spec']['kind']],'text':rule_summary(r['spec']),'scope':r['spec']['scope']}
           for r in active(project) if r['spec'].get('kind') in KINDS]
    return {
        'format':'shijing-project-summary-v1','revision':project['revision'],'project':project['name'],
        'archived_at':project.get('archived_at'),'lessons':[lesson_summary(project,l,store,display=display) for l in project['lessons']],
        'decisions':decisions(project),'design_counts':dict(design_counts(entries)),
        'design_entries':entries,'checks':review_checks(entries),'rules':rules,
    }


def template_deliveries(store,project,*,missing=None):
    """Bind closing candidates to bytes of the currently approved Premiere delivery."""
    records={}
    for lesson in project['lessons']:
        signature=current_design_signature(lesson)
        delivery=resolve_delivery(store,project,lesson)
        reasons=delivery['missing_reasons']
        if not lesson.get('scenes') or (lesson.get('design_approval') or {}).get('signature')!=signature:
            reasons.append('整课设计稿尚未批准')
        if not delivery['artifact_id'] and delivery['status']=='accepted':
            reasons.append('缺少交付编号')
        if reasons or delivery['status']!='accepted':
            if missing is not None:missing[lesson['id']]=reasons
            continue
        pair=delivery['movie_sha256'],delivery['pr_sha256']
        records[pair]={'lesson_id':lesson['id'],'artifact_id':delivery['artifact_id'],'design_signature':signature,
                       'video_sha256':pair[0],'project_sha256':pair[1]}
    return records


def lesson_line(lesson,label):
    version=' · '+', '.join(f'V{n}' for n in lesson['versions']) if lesson['versions'] else ''
    approval='已确认设计' if lesson['design_approved'] else '设计待确认'
    current=' · 已验收交付' if lesson['current_delivery'] else ' · '+line('；'.join(lesson['missing_reasons']))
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
        report=summarize(project,store)
        record={'revision':report['revision'],'archived_at':report['archived_at'],'markdown':summary_markdown(report)}
        write(path,record)
        return record


def status(store,project):
    from production_space_sync import indexes
    root=folder(store,project)
    files=sorted((root/'archives').glob('*.json'),key=lambda path:int(path.stem) if path.stem.isdigit() else -1)
    latest=read(files[-1]) if files else None
    summary=latest if latest and latest['revision']==project['revision'] else {
        'revision':project['revision'],'markdown':summary_markdown(summarize(project,store,display=True)),
    }
    return {'archive':latest,'summary':summary,**indexes(store,project)}

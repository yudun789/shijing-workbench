"""Evidence from external Codex steps for the existing production queue view."""
from pathlib import Path
from time import time

from atomic_json import read, write


LABELS={
    'prepared':'等待在 Codex 中开始',
    'authoring':'Codex 已登记，正在准备修改',
    'rendering':'正在生成设计预览',
    'review':'预览已生成，等待核对并回传',
    'blocked':'需要处理',
    'done':'已回传',
    'cancelled':'已结束',
}
ACTIVE={'authoring','rendering'}


def record(folder,stage,detail=None):
    item={'stage':stage,'at':time()}
    if detail:
        item['detail']=str(detail)[:1200]
    write(Path(folder)/'activity.json',item)
    return item


def evidence(folder):
    try:
        row=read(Path(folder)/'activity.json')
    except (OSError,ValueError):
        return {}
    return row if isinstance(row,dict) else {}


def item(lesson,session,kind,stage=None):
    if not session:
        return None
    last=evidence(session['folder'])
    at=last.get('at',session.get('created',0))
    value=stage or last.get('stage') or 'prepared'
    if value=='prepared' and kind=='design_session':
        try:
            at=(Path(session['folder'])/'manifest.json').stat().st_mtime
        except FileNotFoundError:
            pass
        else:
            value='review'
    stale=value in ACTIVE and time()-at>20*60
    route='output' if kind=='premiere_revision' else 'design' if lesson.get('layered_design') else 'cuts'
    return {'id':session['id'],'kind':kind,'lesson_id':lesson['id'],'lesson_name':lesson['name'],
            'route':route,'stage':value,'label':'等待 Codex 回报' if stale else LABELS.get(value,'等待处理'),
            'detail':session.get('error') or last.get('detail'),'at':at}


def collect(project):
    rows=[]
    for lesson in project['lessons']:
        design=lesson.get('layered_session')
        published=(lesson.get('layered_design') or {}).get('id')
        if design and not design.get('storyboard_job'):
            rows.append(item(lesson,design,'design_session','done' if design['id']==published else None))
        elif not design and published and lesson['layered_design'].get('folder'):
            saved=lesson['layered_design']
            rows.append(item(lesson,{**saved,'created':saved.get('at',0)},'design_session','done'))
        for revision in lesson.get('premiere_revisions',[])[-20:]:
            stage={'published':'done','cancelled':'cancelled'}.get(revision['status'])
            if revision.get('error') and stage is None:
                stage='blocked'
            rows.append(item(lesson,revision,'premiere_revision',stage))
    return sorted(rows,key=lambda row:row['at'],reverse=True)

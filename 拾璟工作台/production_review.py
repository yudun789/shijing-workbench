"""Reuse a static PPT design without merging the lesson's timeline segments."""
from copy import deepcopy

from production_store import scene_signature


def reuse_key(scene):
    """Same static PPT page shares one overview card — including editable-object pages."""
    plan=scene['plan'];ppt=plan.get('ppt_layout') or {};layout=plan.get('layout') or {}
    if (plan['mode']!='full' or ppt.get('source')!='provided_ppt' or not ppt.get('page')
        or plan.get('presenter_inset') or plan.get('namebar',{}).get('required')
        or not layout):
        return None
    kind=layout.get('kind')
    # Editable nodes used to break grouping; same page+title is still one design.
    if kind in ('native_ppt_layout','ppt_editable_objects') or ppt.get('object_split') or not layout.get('nodes'):
        return [ppt['page'], plan['scene']['title']]
    return None


def reuse_priority(scene):
    if scene.get('design_reuse_signature') and scene['design_reuse_signature']==scene_signature(scene):
        return [False,0,0,-1]
    adopted=(scene['plan'].get('local_instruction') or {}).get('adopted_at') or 0
    manual=bool((scene.get('manual_edits') or {}).get('layout'))
    return [bool(adopted) or manual,adopted,len(scene.get('history',[])) if manual else 0,scene['plan']['scene']['start']]


def merge_scenes(lesson,scene_ids):
    if (not isinstance(scene_ids,list) or len(scene_ids)<2
        or any(not isinstance(sid,str) for sid in scene_ids) or len(set(scene_ids))!=len(scene_ids)):
        raise ValueError('请选择至少两个不同的时段合并')
    members=[s for s in lesson['scenes'] if s['id'] in scene_ids]
    if len(members)!=len(scene_ids):raise ValueError('合并时段不在当前课节')
    key=reuse_key(members[0])
    if not key or any(reuse_key(s)!=key for s in members):raise ValueError('只可合并本课使用同一张静态 PPT 画面的时段')
    if {s['id'] for s in lesson['scenes'] if reuse_key(s)==key}!=set(scene_ids):raise ValueError('复用时段已变化，请刷新后合并')
    source=max(members,key=reuse_priority);design=source['plan'];changed=False
    from production_visual_profile import geometry_issues,recorded_blockers
    for target in members:
        if target is source:continue
        previous=target['plan'];plan=deepcopy(previous)
        for field in ('layout','ppt_layout','title_theme','sample_title','title_font_size','typography','font_signature',
                      'figure_path','figure_identity','figure_typography','formula','background_choices'):
            if field in design:plan[field]=deepcopy(design[field])
            else:plan.pop(field,None)
        for role in ('full','figure'):
            urls=plan.setdefault('asset_urls',{})
            if role in design.get('asset_urls',{}):urls[role]=design['asset_urls'][role]
            else:urls.pop(role,None)
        if 'figure' in design['scene']:plan['scene']['figure']=design['scene']['figure']
        else:plan['scene'].pop('figure',None)
        before_geometry=set(geometry_issues(previous));after_geometry=geometry_issues(plan)
        plan['blockers']=list(dict.fromkeys([b for b in recorded_blockers(previous) if b not in before_geometry or b in after_geometry]+after_geometry))
        if scene_signature({**target,'plan':plan})==scene_signature(target):continue
        if target.get('locked'):raise ValueError('合并会修改已锁定的画面，请先解锁对应时段')
        target.setdefault('history',[]).append({k:deepcopy(v) for k,v in target.items() if k!='history'})
        plan.pop('local_instruction',None)
        target.update(plan=plan,approval=None,design_reuse_source=source['id'])
        target.setdefault('manual_edits',{})['layout']=True
        target['design_reuse_signature']=scene_signature(target)
        changed=True
    if changed:lesson['design_approval']=None

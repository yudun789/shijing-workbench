"""Design feedback with project revision evidence and reusable review checks."""
import re
from datetime import datetime, timezone, timedelta

from atomic_json import read


EDITS={'edit','edit_layer','relayout_scene','natural','confirm_skill_layout','undo','restore_history',
       'set_figure','merge_design_pages','reapply_typography','import_codex_layered_design',
       'generate_design','review_and_rework_existing_design','analyze_actual_teaching_tasks',
       'apply_design_instruction','project_rule_save','project_rule_apply','project_rule_delete',
       'apply_local_instruction','apply_ai_instruction'}
CHECKS=(
    ('口播与时间','按剪后口播顺序布置图文，逐项核对入场、清晰时刻和退场。',
     r'出场|入场|退场|口播顺序|顺序|揭示|动画|播放时机|时间点'),
    ('构图与人物','按内容选版式。全屏加讲师时使用出镜框并检查脸部居中、边界和遮挡。',
     r'构图|排版|居中|出镜框|遮挡|重叠|裁切|侧板|全屏'),
    ('配图与样片','核对图文关系、图像来源和文字可读性，按样片风格调整当前内容的版式。',
     r'配图|图片|样片|清晰|对比|颜色|字体|字号|留白|底板'),
    ('图层与交付','检查图层素材存在且可编辑，逐幕核对预览、引用及最后一幕的覆盖。',
     r'预览|图层|素材|结尾|标记|越界|合成'),
)


def capture(old,project,event):
    if not old:
        return []
    seen={item['id'] for item in old.get('project_design_feedback',[])}
    rows=[{'lesson':item['lesson_name'],'detail':item['text'],'kind':'用户意见'}
          for item in project.get('project_design_feedback',[]) if item['id'] not in seen]
    if event not in EDITS and not event.startswith('restore_version_'):
        return rows
    from production_store import scene_signature
    previous={lesson['id']:lesson for lesson in old['lessons']}
    for lesson in project['lessons']:
        prior=previous.get(lesson['id']) or {}
        design=lesson.get('layered_design') or {}
        if event=='import_codex_layered_design':
            before_design=prior.get('layered_design') or {}
            if design.get('digest')!=before_design.get('digest'):
                rows.extend({'lesson':lesson['name'],'detail':text,'kind':'已整改'}
                            for text in design.get('design_issues',[]))
        generation=lesson.get('design_generation') or {}
        if generation!=prior.get('design_generation'):
            for item in generation.get('agent_review',{}).get('issues',[]):
                detail=item.get('message') if isinstance(item,dict) else item
                if detail:
                    rows.append({'lesson':lesson['name'],'detail':str(detail)[:1000],'kind':'设计检查未通过'})
        old_scenes={s['id']:s for s in prior.get('scenes',[])}
        new_scenes={s['id']:s for s in lesson.get('scenes',[])}
        for key in dict.fromkeys((*new_scenes,*old_scenes)):
            before,after=old_scenes.get(key),new_scenes.get(key)
            if before and after and scene_signature(before)==scene_signature(after):
                continue
            if not before and not old_scenes:
                continue
            scene=after or before
            log=(after or {}).get('edit_log') or []
            title=scene['plan']['scene'].get('title') or key
            label='移除分镜' if not after else (log[-1].get('label') or event) if log else event
            if before and after:
                changes=changed_components(before['plan'],after['plan'])
                if changes:label+=' · '+'、'.join(changes)
            rows.append({'lesson':lesson['name'],'scene':title,'detail':label,'kind':'设计修改'})
    if event.startswith('project_rule_'):
        rows.append({'detail':'项目规则已变更。各版本以该项目的规则记录为准。','kind':'项目规则'})
    return rows


def changed_components(before,after):
    fields={'visual_mode':'版式','mode':'版式','layout':'排版','reveal_timing':'出字时间',
            'figure_path':'配图','typography':'字号','scene':'文案或分镜时间'}
    changes=[label for field,label in fields.items() if before.get(field)!=after.get(field)]
    layers_before={item['id']:item for item in before.get('layers',[])}
    layers_after={item['id']:item for item in after.get('layers',[])}
    kinds={'text':'文字','image':'图片','person':'讲师','rect':'装饰'}
    for key in dict.fromkeys((*layers_before,*layers_after)):
        old,new=layers_before.get(key),layers_after.get(key)
        if old==new:
            continue
        label=kinds.get((new or old).get('kind'),'图层')
        if not old or not new:
            changes.append(f'{label}{key}'+('新增' if new else '移除'))
            continue
        editable={'text':'文案','x':'位置','y':'位置','w':'尺寸','h':'尺寸','frame':'出镜框',
                  'source':'素材','reveal_at':'出字时间','size':'字号','color':'颜色'}
        aspects=list(dict.fromkeys(name for field,name in editable.items() if old.get(field)!=new.get(field)))
        if aspects:changes.append(f'{label}{key}'+ '、'.join(aspects))
    return list(dict.fromkeys(changes))[:12]


def record_failure(store,project_id,lesson_id,operation,error):
    with store.lock:
        project=store.load(project_id)
        lesson=store.lesson(project,lesson_id)
        row={'lesson':lesson['name'],'detail':str(error)[:1000],'kind':'设计检查未通过'}
        last=project['events'][-1] if project['events'] else {}
        if last.get('event')!=operation or last.get('design')!=[row]:
            store.save(project,operation,design=[row])


def _plain(value):
    return re.sub(r'[`<>\[\]{}\\#|]', ' ', str(value)).replace('\r',' ').replace('\n',' ')


def markdown(store,*,max_per_project=None,context_project=None):
    lines=['# 拾璟工作台设计返工记录','',
           '每条记录关联项目版本。意见和错误是回查依据，仅已生效的项目规则用于具体课节。','']
    checks=set()
    for path in sorted(store.directory.glob('*/project.json')):
        project=read(path)
        if project.get('purpose') or project.get('deleted_at'):
            continue
        entries=[(event,item) for event in project.get('events',[]) for item in event.get('design',[])]
        recorded={(item.get('lesson'),item['detail']) for _,item in entries if item['kind']=='用户意见'}
        entries.extend(({'at':item['created']},{'lesson':item['lesson_name'],'detail':item['text'],'kind':'用户意见'})
                       for item in project.get('project_design_feedback',[]) if (item['lesson_name'],item['text']) not in recorded)
        entries.sort(key=lambda entry:entry[0]['at'],reverse=True)
        for _,item in entries:
            checks.update(name for name,_,pattern in CHECKS if re.search(pattern,item['detail']))
        if context_project and project['id']!=context_project:
            continue
        if entries:
            lines.extend(['## '+_plain(project['name']),''])
        for event,item in entries[:max_per_project]:
            date=datetime.fromtimestamp(event['at'],timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M')
            location=' · '.join(_plain(item[key]) for key in ('lesson','scene') if item.get(key))
            version=f" · 项目版本 {event['revision']}" if 'revision' in event else ' · 历史意见'
            lines.append(f"- {date}{version} · {_plain(item['kind'])}"+(f' · {location}' if location else '')
                         +' — '+_plain(item['detail']))
        if entries:
            lines.append('')
    lines.extend(['## 跨课复核项',''])
    lines.extend(f'- {name}。{instruction}' for name,instruction,_ in CHECKS if name in checks)
    if not checks:
        lines.append('- 暂无已触发的通用复核项。')
    return '\n'.join(lines)+'\n'

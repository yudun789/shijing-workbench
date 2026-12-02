"""Render each current revision before Agent review, keeping scene/image identity explicit."""
import copy
from pathlib import Path
from decision_service import write_json


def captures(project, scenes, work, progress):
    from production_design_skills import static_page
    from production_media import run
    from production_render import NODE
    work.mkdir(parents=True, exist_ok=True)
    tasks=[]; frames=[]
    for index, scene in enumerate(scenes):
        plan=scene['plan']; timing=plan.get('reveal_timing') or {}
        times=sorted({float(i['reveal_at']) for i in timing.get('items',[]) if i.get('reveal_at') is not None})
        states=[('全部内容',None)]
        if times:
            states += [('首次出字',times[0]),('后续出字',times[len(times)//2])]
        for state_index,(label,second) in enumerate(states):
            preview=copy.deepcopy(plan)
            if second is not None and preview.get('layout'):
                visible={i['point_id'] for i in timing['items'] if i.get('reveal_at') is not None and i['reveal_at']<=second}
                preview['layout']['nodes']=[n for n in preview['layout']['nodes'] if n['id'] in visible]
            page=work/f'{index}-{state_index}.html'; picture=work/f'{index}-{state_index}.png'
            static_page(project,preview,page)
            tasks.append({'static':True,'scene_id':scene['id'],'page':str(page),'states':[{'time':0,'path':str(picture)}]})
            frames.append({'scene_id':scene['id'],'state':label,'second':second,'path':str(picture)})
    if tasks:
        task=work/'capture.json';write_json(task,{'scenes':tasks,'result':str(work/'capture-result.json')})
        progress('agent_render','渲染本轮设计稿与出字状态，交给 Codex 检查')
        run([NODE,Path(__file__).with_name('production_capture.mjs'),task],timeout=max(90,15*len(tasks)))
    return frames


def review(service, project, lesson, scenes, inputs, work, progress, round_number):
    from local_agent import invoke
    from production_design_review import normalize_edits
    from production_visual_profile import geometry_issues
    from production_common_rules import current_rules
    folder=work/f'visual-review-{round_number+1}';folder.mkdir(exist_ok=True)
    editable=[s for s in scenes if not s.get('locked')]
    frames=captures(project,editable,folder,progress)
    samples=[{'path':(f.get('frame') or {}).get('path'),'second':f.get('second'),'source':'本项目样片'}
             for f in (project.get('sample_design_rules') or {}).get('frames',[])][:6]
    result={'version':1,'task':'review_design','approved':True,'needs_rework':False,'edits':{},'issues':[],'model':''}
    for start in range(0,len(inputs),4):
        batch=inputs[start:start+4]; ids={row['id'] for row in batch}
        payload={'rules':(project.get('sample_design_rules') or {}).get('agent_rules'),
                 'common_rules':current_rules(service.store.directory), 'round':round_number,
                 'scenes':batch,'frames':samples+[f for f in frames if f['scene_id'] in ids],
                 'instruction':'逐张查看本轮实际渲染图，对照本项目样片。检查拥挤、信息密度、配图、层次、越框和出字状态。人物占位用于表示画面类型，抠像、人物位置及尚未提供的已核实人名条由 Premiere 后期完成；这些情况无需拦截设计稿。不能仅凭节点坐标通过。需要改变文案、删去重复信息、换画面类型或拆幕时，在 issues 对应条目填 action:replan；需人工核实人名、确认资料时填 action:manual。不要把可通过换画面类型解决的样式缺项归为 manual。'}
        verdict=invoke(service.store.folder(project['id']),folder/f'batch-{start//4+1}','review_design',payload,progress)
        result['approved'] &= verdict['approved']
        result['needs_rework'] |= verdict['needs_rework']
        result['edits'].update(normalize_edits(verdict.get('edits'),[s for s in editable if s['id'] in ids]))
        result['issues'].extend(verdict.get('issues') or [])
        result['model']=verdict.get('model') or result['model']
    for scene in editable:
        problems=geometry_issues(scene['plan'],project=project)
        if problems:
            result.update(approved=False,needs_rework=True)
            result['edits'].setdefault(scene['id'],{'summary':'；'.join(problems)+'。调整正文或图片位置，避开底板装饰，保留标题区与字号。','operations':[]})
    if result['issues']:result['approved']=False
    if result['approved']:result['needs_rework']=False
    write_json(folder/'verdict.json',result)
    return result


def review_single(project, lesson, scene, work, progress, context=None):
    from local_agent import invoke
    from production_design_review import review_edit_payload
    images=captures(project,[scene],work/'refine-visual',progress)
    result=invoke(work.parent.parent,work/'refine-check','review_design',{
        'frames':images+[{'path':(f.get('frame') or {}).get('path'),'source':'本项目样片'} for f in (project.get('sample_design_rules') or {}).get('frames',[])][:18],
        'rules':(project.get('sample_design_rules') or {}).get('agent_rules'),
        'scenes':[{'id':scene['id'],'plan':scene['plan'],'edit_context':review_edit_payload(project,scene,'检查精修结果')}],
        'context':context or {}},progress)
    return {'status':'reviewed' if result['approved'] and not result['needs_rework'] else 'needs_visual_review',
            'visual_review':result,'review_task':str(work/'refine-check'/'agent-response.json'),
            'reason':'Codex Agent 已检查实际渲染图','planning_model':result.get('model','Codex')}


def review_and_replan(service,project,lesson,scenes,work,progress,job,path_step,options,preview=False):
    """Review rendered drafts and replan at most two persistent geometry failures."""
    from production_design_review import review_scenes
    from production_agent_design import build
    from production_visual_profile import geometry_issues

    reviewed=review_scenes(service,job,project,lesson,scenes,work,progress,path_step,max_rounds=2)
    verdict=job['review_result']
    by_scene={}
    for entry in verdict.get('issues',[]):
        if isinstance(entry,dict):by_scene.setdefault(entry.get('scene_id'),[]).append(entry)
    failures=[]
    for index,scene in enumerate(reviewed):
        if scene.get('locked'):continue
        observations=by_scene.get(scene['id'],[])
        if any(entry.get('action')=='manual' for entry in observations):continue
        issues=geometry_issues(scene['plan'],project=project)
        issues+= [entry.get('message','需重排') for entry in observations if entry.get('action')=='replan']
        if issues:failures.append((index,scene,issues))
    replaced=set()
    for index,scene,issues in reversed(failures[:2]):
        source=scene['plan']['scene']
        preview=work/f"visual-review-{verdict['review_rounds']}"/f'{index}-0.png'
        repair={'scene_id':scene['id'],'start':source['start'],'end':source['end'],
                'title':source['title'],'issues':issues,
                'frames':[{'path':str(preview),'source':'需要修正的实际渲染图'}] if preview.is_file() else [],
                'instruction':'只重做这个时间范围。保持知识内容和口播依据；可删去标题与正文的重复表述、调整画面类型、配图或拆幕。需要未确认的侧板样式时改用已有样片支持的画面类型。'}
        folder=work/f'design-replan-{index+1}'
        folder.mkdir(exist_ok=True)
        progress('agent_replan','Codex 重排需要修正的画面：'+source['title'])
        try:
            replacements=build(service,project,lesson,folder,progress,options,repair=repair)
            replacements=review_scenes(service,job,project,lesson,replacements,folder,progress,path_step,max_rounds=1)
        except ValueError as exc:
            if 'Codex Agent 未完成任务' in str(exc):raise
            continue
        if job['review_result']['approved'] and not any(geometry_issues(s['plan'],project=project) for s in replacements):
            reviewed[index:index+1]=replacements
            replaced.add(scene['id'])
    remaining=[entry if isinstance(entry,dict) else {'message':str(entry)}
               for entry in verdict.get('issues',[]) if not isinstance(entry,dict) or entry.get('scene_id') not in replaced]
    affected={s['id'] for _,s,_ in failures}
    complete=not remaining and (verdict['approved'] or bool(affected) and affected==replaced)
    job['review_result']={**verdict,'approved':complete,'needs_rework':not complete,'issues':remaining,
                          'preflight_replanned' if preview else 'replanned_scenes':sorted(replaced)}
    if not preview:
        if complete:
            for scene in reviewed:
                if scene.get('locked'):continue
                plan=scene['plan']
                plan['blockers']=[b for b in plan.get('blockers',[]) if not b.startswith('Codex 画面审核未通过')]
                if plan.get('agent_visual_review'):plan['agent_visual_review'].update(approved=True,needs_rework=False,issues=[])
        return reviewed
    messages=[str(entry.get('message')) for entry in remaining if entry.get('message')]
    if not complete and not messages:messages.append('Codex 画面审核仍有问题，请核对标出的画面。')
    return reviewed,messages

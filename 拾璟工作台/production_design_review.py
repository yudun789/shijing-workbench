"""Apply bounded Agent review rounds to an existing scene list."""
import copy

from production_ai_proposals import checked_edit, edit_trial, payload_for_edit


def normalize_edits(edits, scenes):
    identifiers = {scene['id']: scene['id'] for scene in scenes}
    identifiers.update({str(index): scene['id'] for index, scene in enumerate(scenes, 1)
                        if str(index) not in identifiers})
    if isinstance(edits, dict):
        entries = edits.items()
    elif isinstance(edits, list):
        entries = [(item.get('scene_id', item.get('id', item.get('scene_number'))), item)
                   for item in edits if isinstance(item, dict)]
    else:
        return {}
    result = {}
    for identifier, proposal in entries:
        scene_id = identifiers.get(str(identifier))
        if scene_id and isinstance(proposal, dict):
            result[scene_id] = {
                'summary': proposal.get('summary') or '',
                'operations': proposal.get('operations', []),
            }
    return result


def review_edit_payload(project, scene, instruction):
    from production_visual_profile import usable_body_box
    payload = payload_for_edit(project, scene, instruction, None)
    payload['body_safe_box'] = usable_body_box(project,scene['plan'])
    payload['layout_constraints'] = '正文和分点标识须在 body_safe_box 内，避开标题保留带，保持字号与安全框。'
    return payload


def body_overflow(project,scene):
    from production_visual_profile import geometry_issues
    return [issue for issue in geometry_issues(scene['plan'],project=project)
            if any(text in issue for text in ('正文超出安全框','分点标识超出安全框','正文与标题区域重叠'))]


def body_repair_operations(project,lesson,scene):
    """Translate the existing measured reflow into checked, editable node ops."""
    from production_scene_layout import refine
    arranged=refine(project,lesson,scene,{'reflow'})
    old_nodes={node['id']:node for node in scene['plan']['layout']['nodes']}
    operations=[]
    leading_groups={}
    for node in arranged['layout']['nodes']:
        old=old_nodes[node['id']]
        old_leading=old.get('line_height',scene['plan']['layout']['line_height'])
        new_leading=node.get('line_height',arranged['layout']['line_height'])
        if new_leading!=old_leading:
            leading_groups.setdefault(new_leading,[]).append(node['id'])
    for leading,ids in leading_groups.items():
        operations.append({'type':'style','ids':ids,'line_height':leading})
    for node in arranged['layout']['nodes']:
        old=old_nodes[node['id']]
        if node['text']!=old['text'] or node['font_size']!=old['font_size']:
            raise ValueError('返工不能修改文字内容或字号')
        values={key:node[key] for key in ('x','y','w') if node[key]!=old[key]}
        # A node operation also refreshes wrapped lines and height when only those
        # cached measurements were stale.
        if not values and node['h']!=old['h']:values={'x':node['x']}
        if values:operations.append({'type':'node','id':node['id'],**values})
    return {'summary':'按确认安全框和标题保留带重排正文及分点标识','operations':operations}


def review_scenes(service, job, project, lesson, scenes, work, progress, path_step, max_rounds=3):
    from local_agent import (invoke, AgentRouteError, FallbackConfirmRequired, classify_failure,
                             fallback_message, REASON_LABELS)
    from project_sample_rules import accepted

    scenes = copy.deepcopy(scenes)
    sample_rules = project.get('sample_design_rules') or {}
    rules = sample_rules.get('agent_rules') or {'accepted': sorted(accepted(project))}
    allow_fallback = bool(job.get('allow_fallback') or job['options'].get('allow_fallback'))
    from production_agent_policy import active,stopped
    agent_only=active(project)
    for round_number in range(max_rounds):
        review_inputs = []
        for scene in scenes:
            if scene.get('locked'):
                continue
            entry = {'id': scene['id'], 'plan': scene['plan']}
            layout = scene['plan'].get('layout') or {}
            if layout.get('nodes') and layout.get('box'):
                entry['edit_context'] = review_edit_payload(project, scene, '按审核意见返工')
                entry['geometry_issues'] = body_overflow(project,scene)
            review_inputs.append(entry)
        try:
            payload = {
                'sample_path': (project.get('shared', {}).get('sample') or {}).get('path'),
                'frames': [{'second': frame.get('second'), 'path': (frame.get('frame') or {}).get('path')}
                           for frame in sample_rules.get('frames', [])],
                'rules': rules,
                'round': round_number,
                'checks': ['sample_similarity', 'text_overflow_and_contrast', 'speech_reveal', 'asset_reuse'],
                'scenes': review_inputs,
            }
            if agent_only:
                from production_agent_review import review
                verdict=review(service,project,lesson,scenes,review_inputs,work,progress,round_number)
            else:
                verdict = invoke(service.store.folder(project['id']), work, 'review_design', payload, progress)
        except (OSError, ValueError, RuntimeError) as exc:
            if isinstance(exc, AgentRouteError):raise
            if agent_only:raise stopped(exc) from exc
            if not allow_fallback:
                reason = classify_failure(exc)
                path_step('本机 Codex Agent：' + REASON_LABELS.get(reason, reason))
                raise FallbackConfirmRequired(fallback_message('design', reason), reason) from exc
            path_step('本机 Codex Agent 未能完成 → 工作台校验')
            break
        label = '本机 Codex Agent'
        version = (verdict.get('cli_version') or '').replace('codex-cli ', '').strip()
        if version:
            label += ' ' + version
        if verdict.get('model'):
            label += ' · ' + verdict['model']
        path_step(label + ' 审核与返工')
        if verdict['approved'] or not verdict['needs_rework']:
            break
        edits = normalize_edits(verdict.get('edits'), scenes)
        if round_number == max_rounds - 1 or not edits:
            break
        changed = False
        for index, scene in enumerate(scenes):
            proposal = edits.get(scene['id'])
            if not proposal or scene.get('locked'):
                continue
            summary = proposal['summary']
            instruction = summary.strip() if isinstance(summary, str) else ''
            try:
                payload = review_edit_payload(project, scene, '按审核意见返工')
                operations = proposal['operations']
                if isinstance(operations, list) and operations and all(isinstance(op, str) for op in operations):
                    instruction = '\n'.join(operations).strip()
                if not operations or (isinstance(operations, list) and all(isinstance(op, str) for op in operations)):
                    if not instruction:
                        raise ValueError('Agent 未提供可执行操作或修改说明')
                    payload['instruction'] = instruction
                    proposal = invoke(service.store.folder(project['id']),
                                      work / f'rework-{round_number}-{index}', 'refine_layout', payload, progress)
                    proposal = {'summary': proposal.get('summary') or '按审核意见返工',
                                'operations': proposal.get('operations')}
                elif not instruction:
                    proposal['summary'] = '按审核意见返工'
                checked = checked_edit(proposal, payload)
                trial = edit_trial(project, lesson, scene, checked)
                if body_overflow(project,trial):
                    repair=checked_edit(body_repair_operations(project,lesson,trial),payload)
                    trial=edit_trial(project,lesson,trial,repair)
                    if body_overflow(project,trial):raise ValueError('正文仍超出可用区域')
                    job.setdefault('review_applied_operations',[]).append({'scene_id':scene['id'],**repair})
                trial['approval'] = None
                trial['history'] = copy.deepcopy(scene.get('history', [])) + [
                    copy.deepcopy({key: value for key, value in scene.items() if key != 'history'})]
                trial['plan']['blockers'] = [issue for issue in trial['plan'].get('blockers', [])
                                           if issue != '本机 Agent 审核要求人工核对样片偏差']
                scenes[index] = trial
                changed = True
            except AgentRouteError:
                raise
            except (KeyError, TypeError, ValueError, OSError, RuntimeError):
                if body_overflow(project,scene):
                    try:
                        payload=review_edit_payload(project,scene,'收回正文与分点标识')
                        repair=checked_edit(body_repair_operations(project,lesson,scene),payload)
                        trial=edit_trial(project,lesson,scene,repair)
                        if body_overflow(project,trial):raise ValueError('正文仍超出可用区域')
                        trial['approval']=None
                        trial['history']=copy.deepcopy(scene.get('history',[]))+[
                            copy.deepcopy({key:value for key,value in scene.items() if key!='history'})]
                        scenes[index]=trial
                        changed=True
                        job.setdefault('review_applied_operations',[]).append({'scene_id':scene['id'],**repair})
                        continue
                    except (KeyError,TypeError,ValueError):
                        pass
                # Record the failure in the job, preserving the original scene.
                job.setdefault('review_edit_issues', []).append({
                    'scene_id': scene['id'], 'round': round_number,
                    'message': ('Agent 未提供可执行操作或修改说明' if not proposal.get('operations') and not instruction
                                else 'Agent 返工操作未通过校验，请人工核对'),
                    'summary': instruction[:600],
                })
        progress('agent_rework', '本机 Agent 已返工第 ' + str(round_number + 1) + ' 轮')
        if not changed:
            break
    job['review_result'] = {
        'approved': verdict['approved'], 'needs_rework': verdict['needs_rework'],
        'review_rounds': round_number + 1,
    } if 'verdict' in locals() else {'approved': False, 'needs_rework': True, 'review_rounds': 0}
    if agent_only:
        job['review_result']['issues']=verdict.get('issues',[]) if 'verdict' in locals() else []
        for scene in scenes:
            if scene.get('locked'):continue
            scene['plan']['blockers']=[b for b in scene['plan'].get('blockers',[]) if not b.startswith('Codex 画面审核未通过')]
            if not job['review_result']['approved']:
                scene['plan'].setdefault('blockers',[]).append('Codex 画面审核未通过，请查看审核记录并调整')
            scene['plan']['agent_visual_review']={**job['review_result'],'model':verdict.get('model','Codex') if 'verdict' in locals() else '', 'at':__import__('time').time()}
    return scenes

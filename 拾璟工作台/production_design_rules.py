"""Resolve a versioned lesson rule snapshot and verify its use against rendered layers."""

from decision_engine import digest
from production_common_rules import approved_baseline
from project_layout_rules import KINDS, active


def snapshot(directory,project,lesson):
    common=approved_baseline(directory) or {}
    general=[]
    if common.get('status')=='ready':
        for row in common.get('active_rules',[]):
            general.append({**{key:row[key] for key in ('id','title','category','instruction','condition','check',
                                                        'exception','evidence','confidence','evidence_strength')
                              if key in row},
                            'source':row.get('source','通用规则学习'),'source_version':common['baseline_version']})
    scenes={scene['id']:scene['plan']['scene'] for scene in lesson['scenes']}
    layout=[]
    for row in active(project):
        spec=row['spec']
        scope=spec['scope']
        if scope!='project' and spec['lesson_id']!=lesson['id']:
            continue
        anchor=scenes.get(spec['scene_id']) if scope=='scene' else None
        if scope=='scene' and anchor is None:
            continue
        layout.append({'id':row['id'],'kind':spec['kind'],'label':KINDS[spec['kind']],
                       'scope':scope,'modes':spec['modes'],'values':spec['values'],
                       'source':'项目已确认排版规则','source_version':row.get('activated',row.get('created',0)),
                       'scene_id':spec['scene_id'],
                       'scene_interval':[anchor['start'],anchor['end']] if anchor else None})
    return {'version':1,'project_id':project['id'],'lesson_id':lesson['id'],'common':general,'project':layout}


def check_snapshot(directory,project,lesson,session,data):
    expected=session.get('rules_digest')
    if expected is None:
        return
    if digest(data)!=expected or digest(snapshot(directory,project,lesson))!=expected:
        raise ValueError('本课制作规则已更新，请从工作台重新准备 Codex 会话')


def scope_applies(rule,scene,mode):
    if mode not in rule['modes']:
        return False
    if rule['scope']!='scene':
        return True
    interval=scene['plan']['scene']
    return (rule['scene_id']==scene['id']
            and all(abs(interval[key]-value)<=.001 for key,value in zip(('start','end'),rule['scene_interval'])))


def measure(kind,layers):
    visible=[layer for layer in layers if layer['kind']=='text' and layer.get('opacity',1)>0]
    body=[layer for layer in visible if layer['role']=='body']
    if not body:
        return []
    if kind in {'text_align','line_height'}:
        field={'text_align':'align','line_height':'line_height'}[kind]
        return [{'layer_ids':[layer['id']],'value':layer[field]} for layer in body]
    if kind=='title_gap':
        title=[layer for layer in visible if layer['role']=='title']
        if not title:
            return []
        top=min(body,key=lambda layer:layer['y'])
        bottom=max(title,key=lambda layer:layer['y']+layer['h'])
        return [{'layer_ids':[bottom['id'],top['id']],'value':round(top['y']-bottom['y']-bottom['h'],3)}]
    if kind=='paragraph_gap':
        rows=[]
        ordered=sorted(body,key=lambda layer:(layer['y'],layer['x']))
        for index,upper in enumerate(ordered[:-1]):
            for lower in ordered[index+1:]:
                if lower['y']<=upper['y']:
                    continue
                right=min(upper['x']+upper['w'],lower['x']+lower['w'])
                if right-max(upper['x'],lower['x'])>=min(upper['w'],lower['w'])/2:
                    rows.append({'layer_ids':[upper['id'],lower['id']],
                                 'value':round(lower['y']-upper['y']-upper['h'],3)})
                    break
        return rows
    return []


def project_checks(rules,scenes):
    results=[]
    for scene in scenes:
        plan=scene['plan']
        mode='full' if plan.get('visual_mode')=='full_presenter' else plan.get('visual_mode')
        applicable=[rule for rule in rules if scope_applies(rule,scene,mode)]
        effective={rule['kind']:rule for rule in applicable}
        for rule in applicable:
            kind=rule['kind']
            target=rule['values'][mode]
            checks=measure(kind,plan['layers'])
            if effective[kind]['id']!=rule['id']:
                status='superseded'
            elif kind=='letter_spacing' and any(layer['kind']=='text' and layer['role']=='body'
                                                 and layer.get('opacity',1)>0 for layer in plan['layers']):
                status='unsupported'
            elif not checks:
                status='not_applicable'
            elif kind=='text_align':
                status='compliant' if all(item['value']==target for item in checks) else 'needs_adjustment'
            elif kind=='title_gap':
                status='compliant' if all(item['value']>=target-.5 for item in checks) else 'needs_adjustment'
            else:
                tolerance=.002 if kind=='line_height' else .5
                status='compliant' if all(abs(item['value']-target)<=tolerance for item in checks) else 'needs_adjustment'
            result={'rule_id':rule['id'],'scene_id':scene['id'],'status':status,'target':target,
                    'measurements':checks if status not in {'superseded','unsupported'} else []}
            if kind=='line_height':
                result['verification']='design_preview'
            results.append(result)
    assessed={row['rule_id'] for row in results}
    results.extend({'rule_id':rule['id'],'scene_id':None,'status':'not_applicable','measurements':[]}
                   for rule in rules if rule['id'] not in assessed)
    return results


def checked_application(data,scenes,review):
    scene_ids={scene['id'] for scene in scenes}
    common_ids={row['id'] for row in data['common']}
    rows=review.get('common_rule_review',[])
    if not isinstance(rows,list) or len(rows)!=len(common_ids):
        raise ValueError('请在 review.json 的 common_rule_review 逐条核对本课通用规则')
    common=[]
    remaining=set(common_ids)
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get('rule_id'),str) or row['rule_id'] not in remaining:
            raise ValueError('通用规则审核引用了无效或重复的规则')
        status,note,refs=row.get('status'),row.get('note'),row.get('scene_ids')
        if (status not in ('adopted','exception','not_applicable') or not isinstance(note,str)
                or not note.strip() or len(note)>500 or not isinstance(refs,list) or len(refs)>len(scene_ids)
                or any(not isinstance(ref,str) or ref not in scene_ids for ref in refs)
                or (status=='adopted' and not refs)):
            raise ValueError(f'请填写通用规则 {row["rule_id"]} 的结论、依据及有效分镜编号')
        common.append({'rule_id':row['rule_id'],'status':status,'note':note.strip(),'scene_ids':list(dict.fromkeys(refs))})
        remaining.remove(row['rule_id'])

    checks=project_checks(data['project'],scenes)
    issues={(row['rule_id'],row['scene_id']):row for row in checks if row['status']=='needs_adjustment'}
    exceptions=review.get('project_rule_exceptions',[])
    if not isinstance(exceptions,list) or len(exceptions)>len(issues):
        raise ValueError('请核对 project_rule_exceptions 中的规则例外')
    for row in exceptions:
        if not isinstance(row,dict) or not all(isinstance(row.get(key),str) for key in ('rule_id','scene_id','reason')):
            raise ValueError('项目规则例外须说明规则、分镜及原因')
        issue=issues.pop((row['rule_id'],row['scene_id']),None)
        reason=row['reason'].strip()
        if not issue or not reason or len(reason)>500:
            raise ValueError('项目规则例外与当前检查结果不一致')
        issue.update(status='exception',reason=reason)
    if issues:
        rule,scene=next(iter(issues))
        raise ValueError(f'分镜 {scene} 的项目规则 {rule} 未符合，请修正或记录例外原因')
    return {'snapshot':data,'digest':digest(data),'common':common,'project':checks}

"""Traceable Premiere animation cases, project review and host preflight."""
from collections import defaultdict
from fractions import Fraction
from pathlib import Path
import math

from atomic_json import read, write
from decision_engine import digest
from production_store import current_design_signature, now, require_active_project
from production_template_learning import verified_file
from sample_pr_instances import flatten

SECOND = 254016000000
OUTPUT_RATE = 30
PHASES = {'entry', 'exit', 'cross_clip', 'mid'}
MOVEMENT = 'AE.ADBE Motion'
KINDS = {'track_transition', 'layer_effect', 'keyframes', 'effect_and_keyframes'}


def ticks(seconds):
    return round(seconds*SECOND)


def output_duration_frames(duration_ticks, fps=OUTPUT_RATE):
    from production_premiere_layers import validate_fps
    validate_fps(fps)
    if type(duration_ticks) is not int or duration_ticks <= 0:
        raise ValueError('动画时长或时基无效')
    return max(1, round(Fraction(duration_ticks*fps, SECOND)))


def _duration(span):
    return ticks(span[1])-ticks(span[0])


def _role(layer, components):
    if layer['track'].startswith('A'):
        return 'audio'
    name = layer.get('name') or ''
    if '人名条' in name:
        return 'namebar'
    if '侧板' in name or '小标题' in name:
        return 'side'
    if '遮罩' in name:
        return 'media_overlay'
    if layer.get('nested_sequence_id'):
        return 'nested'
    names = {components[key]['match_name'] for key in flatten(layer['components'],components)}
    if 'AE.ADBE Text' in names or 'AE.ADBE Shape' in names:
        return 'graphic'
    if Path(name).suffix.lower() in {'.jpg','.jpeg','.png','.webp','.bmp','.tif'}:
        return 'picture'
    return 'video'


def _component(key, components):
    part=components[key]
    return {'object_id':key, **{k:part[k] for k in ('match_name','display_name','instance_name','parameters')}}


def _key_interval(item, fps):
    """Premiere curves use media time. An out-of-range curve is evidence only."""
    span=item['span']
    source=item['media_in_seconds']
    values=[f['ticks'] for p in item['parameters'] for f in p['keyframes'] if 'ticks' in f]
    if None in span or source is None or len(set(values))<2:
        return None
    local=[min(values)-ticks(source), max(values)-ticks(source)]
    duration=_duration(span)
    frame=ticks(1/fps)
    if local[0]<0 or local[1]>duration:
        return None
    phase='entry' if local[0]<frame else 'exit' if duration-local[1]<frame else 'mid'
    return {'local_ticks':local,'sequence_ticks':[ticks(span[0])+x for x in local],
            'duration_ticks':local[1]-local[0],'phase':phase}


def extract(analysis, sample):
    """Catalogue native track edits and executable curve evidence separately."""
    components=analysis['components']
    sequences={seq['id']:seq for seq in analysis['sequences']}
    layers={(seq['id'],row['id']):row for seq in sequences.values()
            for row in seq['layers']+seq.get('audio_layers',[])}
    cases={}
    observations=[]

    def add(kind, location, phase, span, identifiers, payload, required):
        seq=sequences[location['sequence_id']]
        if not seq.get('fps') or location['track'].startswith('A'):
            return
        layer=layers.get((seq['id'],location['object_id']))
        seconds=sum(span)/2
        context={'role':_role(layer,components) if layer else 'video',
                 'visible_roles':sorted({_role(x,components) for x in seq['layers']
                                         if None not in x['span'] and x['span'][0]<=seconds<x['span'][1]}),
                 'layout':None,'trigger':None,
                 'active_layer_name':layer['name'] if layer else None}
        source={'sample_id':sample['sample_id'],'video_sha256':sample['video_sha256'],
                'project_sha256':sample['project_sha256'],'project_file':sample['project_file'],
                'main_sequence_uid':sample['sequence_uid'],'sequence':seq['name'], **location}
        key=digest([source['project_sha256'],location,kind,phase,identifiers])[:24]
        cases[key]={'id':key,'version':1,'kind':kind,'phase':phase,'status':'candidate',
                    'source':source,'span_seconds':span,'source_fps':seq['fps'],
                    'source_frames':round((span[1]-span[0])*seq['fps'],6),
                    'context':context,'payload':payload,'requires':required}

    for transition in analysis['instances']['transitions']:
        loc=transition['source_ref']
        owners=transition['owners']
        span=transition['span']
        if (transition['phase'] not in PHASES or not transition['match_name'] or not owners
                or None in span or span[0]>=span[1] or loc['track'].startswith('A')):
            observations.append({'kind':'unresolved_or_audio_transition','source_ref':loc,'phase':transition['phase']})
            continue
        owner=next((o for o in owners if o['edge']=='head'),owners[0]) if transition['phase']=='cross_clip' else owners[0]
        publisher={**loc,'object_id':owner['object_id']}
        detail={key:transition[key] for key in ('id','name','match_name','owners','component') if key in transition}
        if transition.get('component') in components:
            detail['component_data']=_component(transition['component'],components)
        detail['duration_ticks']=_duration(span)
        add('track_transition',publisher,transition['phase'],span,[transition['id']],detail,
            [{'kind':'transition','match_name':transition['match_name']}])

    overlaps={(r['location']['sequence_id'],r['location']['object_id']):r
              for r in analysis['instances']['effect_with_keys_candidates']}
    for keyed in analysis['instances']['keyframed_components']:
        loc=keyed['location']
        sequence=sequences[loc['sequence_id']]
        duration=_key_interval(keyed,sequence['fps']) if sequence.get('fps') else None
        if loc['track'].startswith('A') or not duration:
            observations.append({'kind':'audio_or_unresolved_curve','source_ref':loc,'keyed':keyed})
            continue
        start,end=[t/SECOND for t in duration['sequence_ticks']]
        part=_component(keyed['component_id'],components)
        payload={'keyed':keyed,'component':part,'timing':duration}
        ids=[keyed['component_id']]
        if keyed['match_name']==MOVEMENT:
            add('keyframes',loc,duration['phase'],[start,end],ids,payload,[])
            bound=overlaps.get((loc['sequence_id'],loc['object_id']),{})
            effects=[_component(k,components) for k in bound.get('attached_effects',[])]
            # Track transitions are separate evidence even when the same clip has keys.
            static_effects=[p for p in effects if not any(x.get('keyframes') for x in p['parameters'])]
            for effect in static_effects:
                add('effect_and_keyframes',loc,duration['phase'],[start,end],ids+[effect['object_id']],
                    {**payload,'attached_effect':effect},
                    [{'kind':'layer','match_name':effect['match_name']}])
        elif part['match_name'] and not components[keyed['component_id']]['intrinsic'] and not part['match_name'].startswith(
                ('AE.ADBE Text','AE.ADBE Shape','AE.ADBE AEMask','AE.ADBE Graphic Group')):
            add('layer_effect',loc,duration['phase'],[start,end],ids,payload,
                [{'kind':'layer','match_name':part['match_name']}])
        else:
            observations.append({'kind':'unsupported_curve','source_ref':loc,'keyed':keyed})

    incidental=defaultdict(list)
    for (seqid,_),layer in layers.items():
        if not layer['track'].startswith('V'):
            continue
        ids=flatten(layer['components'],components)
        role=_role(layer,components)
        if role=='media_overlay':
            incidental['media_overlay'].append({'source_ref':layer['source_ref'],'span':layer['span'],'name':layer['name']})
        for key in ids:
            part=components[key]
            name=part['match_name']
            if not part['intrinsic'] and name and not any(p.get('keyframes') for p in part['parameters']):
                if not name.startswith(('AE.ADBE Text','AE.ADBE Shape','AE.ADBE Graphic Group')):
                    incidental['continuous_effect'].append({'source_ref':layer['source_ref'],
                        'span':layer['span'],'match_name':name,'component_id':key})
    return {'cases':cases,'observations':observations,'incidental':dict(incidental),
            'dependencies':analysis['dependencies'],'project_sha256':sample['project_sha256']}


def _folder(store,pid):
    return store.folder(pid)/'_工作台库'


def catalogue(store,pid):
    file=_folder(store,pid)/'animation_cases.json'
    return read(file) if file.is_file() else {'schema':1,'cases':{},'sources':{},'reviews':[]}


def build(store,pid,supplied):
    from production_template_learning import register
    from sample_pr_evidence import inspect_project
    samples=register(store,pid,supplied)
    results={}
    for sample in samples:
        analysis=inspect_project(sample['project_file'],inventory={'status':'host_not_queried'})
        if sample['sequence_uid'] not in {row['id'] for row in analysis['sequences']}:
            raise ValueError('请登记已核对的样片主序列 UID')
        result=extract(analysis,sample)
        verified_file(sample['project_file'],sample['project_sha256'])
        results[sample['sample_id']]=result
    with store.lock:
        require_active_project(store.load(pid))
        data=catalogue(store,pid)
        for sample_id,result in results.items():
            data['sources'][sample_id]={k:v for k,v in result.items() if k!='cases'}
            for key,case in result['cases'].items():
                if key in data['cases'] and data['cases'][key]['status']!='candidate':
                    continue
                data['cases'][key]=case
        _save_catalogue(store,pid,data)
    return {'samples':len(samples),'cases':len(data['cases'])}


def _save_catalogue(store,pid,data):
    folder=_folder(store,pid)
    write(folder/'animation_cases.json',data)
    write(folder/'effect_dependencies.json',{'schema':1,'sources':{
        key:{'project_sha256':source['project_sha256'],'requirements':source['dependencies']}
        for key,source in data['sources'].items()}})


def review(store,pid,payload):
    with store.lock:
        require_active_project(store.load(pid))
        data=catalogue(store,pid)
        row=data['cases'].get(payload.get('case_id'))
        if not row or payload.get('token')!=digest(row) or row['status']!='candidate':
            raise ValueError('案例已变化或已审核，请刷新')
        decision=payload.get('decision')
        if decision=='approve':
            layout=str(payload.get('layout') or '').strip()
            trigger=str(payload.get('trigger') or '').strip()
            frames=payload.get('frames')
            if not layout or not trigger or not isinstance(frames,list) or len(frames)<2:
                raise ValueError('批准案例需要版式、触发条件以及至少两帧实样证据')
            from core import within
            proof=[]
            for frame in frames:
                if (not isinstance(frame,dict) or frame.get('video_sha256')!=row['source']['video_sha256']
                        or type(frame.get('second')) not in (int,float) or not math.isfinite(frame['second'])):
                    raise ValueError('画面证据须来自同一已登记样片')
                path=store.owned_path(pid,frame.get('path') or '')
                hash_value=verified_file(path,frame.get('sha256'))
                proof.append({'second':frame['second'],'sha256':hash_value,'path':str(within(path)),
                              'video_sha256':frame['video_sha256']})
            start,end=row['span_seconds']
            frame_window=1/row['source_fps']+1e-8
            if (len({f['second'] for f in proof})<2 or min(x['second'] for x in proof)>start+frame_window
                    or max(x['second'] for x in proof)<end-frame_window):
                raise ValueError('画面证据未覆盖触发区间')
            row['context'].update(layout=layout,trigger=trigger)
            row['evidence_frames']=proof
        elif decision!='reject' or not str(payload.get('reason') or '').strip():
            raise ValueError('否决需要理由')
        row['status']='approved' if decision=='approve' else 'rejected'
        data['reviews'].append({'id':row['id'],'decision':decision,'at':now(),'reason':payload.get('reason')})
        _save_catalogue(store,pid,data)
        return row


def public_status(store,pid):
    data=catalogue(store,pid)
    return {'cases':[{**row,'token':digest(row)} for row in data['cases'].values()],
            'sample_count':len(data['sources']),'reviews':data['reviews']}


def _design_layers(lesson):
    return {(scene['id'],layer['id']) for scene in lesson['scenes'] for layer in scene['plan']['layers']}


def prepare_plan(lesson,intents,cases,*,fps=OUTPUT_RATE):
    from production_premiere_layers import validate_fps
    validate_fps(fps)
    if not isinstance(intents,list):
        raise ValueError('动画意图须按分镜图层提供')
    designed=_design_layers(lesson)
    edges=set()
    selections=[]
    issues=[]
    for row in intents:
        if not isinstance(row,dict):
            raise ValueError('动画意图条目无效')
        layer=(row.get('scene_id'),row.get('layer_id'))
        phase=row.get('phase')
        key=(*layer,phase)
        if layer not in designed or phase not in PHASES or key in edges:
            raise ValueError('动画意图引用无效分镜／图层或阶段重复')
        edges.add(key)
        base={'scene_id':layer[0],'layer_id':layer[1],'phase':phase}
        mode=row.get('source')
        reason=str(row.get('reason') or '').strip()
        if mode in {'static','fallback'} and reason and phase in {'entry','exit'}:
            selections.append({**base,'source':mode,'reason':reason,'action':'cut'})
            continue
        if mode!='sample_case':
            issues.append({**base,'reason':'需明确样品案例、静态设计或经批准的直接剪切'})
            continue
        if phase=='mid' and (type(row.get('at_frame')) is not int or row['at_frame']<0):
            issues.append({**base,'reason':'中途关键帧需要已确认的场景相对起始帧'})
            continue
        compatible=[c for c in cases.values() if c['status']=='approved' and c['phase']==phase
                    and c['context']['role']==row.get('role') and c['context']['layout']==row.get('layout')
                    and c['context']['trigger']==row.get('trigger')]
        if row.get('case_id'):
            compatible=[c for c in compatible if c['id']==row['case_id']]
        if not compatible:
            issues.append({**base,'reason':'没有匹配的已批准同情境案例'})
            continue
        if len(compatible)>1:
            issues.append({**base,'reason':'多个同情境案例，需明确选择案例 ID'})
            continue
        case=compatible[0]
        length=case['payload'].get('duration_ticks') or case['payload']['timing']['duration_ticks']
        selections.append({**base,'source':'sample_case','case_id':case['id'],'case_token':digest(case),
                           'reason':'图层角色、版式、阶段与触发条件一致','frames':output_duration_frames(length,fps=fps),
                           'at_frame':row.get('at_frame'),'case_kind':case['kind']})
    for scene,layer in sorted(designed):
        for phase in ('entry','exit'):
            if (scene,layer,phase) not in edges:
                issues.append({'scene_id':scene,'layer_id':layer,'phase':phase,'reason':'入／出场意图未确认'})
    return {'signature':current_design_signature(lesson),'entries':selections,'issues':issues,'fps':fps}


def current_plan(lesson):
    plan=lesson.get('animation_plan')
    if plan and plan.get('signature')!=current_design_signature(lesson):
        raise ValueError('设计版本已变化，请重新确认动画意图')
    return plan


def resolve_plan(store,project,lesson,*,fps=None):
    plan=current_plan(lesson)
    if not plan:
        if catalogue(store,project['id'])['cases'] and lesson.get('layered_design'):
            raise ValueError('已建立动画案例库，请先审核当前版设计的逐层动画意图')
        return None,{}
    if plan.get('issues'):
        raise ValueError('当前设计有待处理的动画意图')
    data=catalogue(store,project['id'])
    cases={}
    for row in plan['entries']:
        case_id=row.get('case_id')
        if case_id is None or case_id in cases:
            continue
        case=data['cases'].get(case_id)
        if not case or case['status']!='approved' or digest(case)!=row['case_token']:
            raise ValueError('动画案例已变化或不再适用，请重新审核')
        source=case['source']
        path=store.owned_path(project['id'],source['project_file'])
        verified_file(path,source['project_sha256'])
        cases[case_id]=case
    if fps is not None:
        from production_premiere_layers import validate_fps
        validate_fps(fps)
        plan={**plan,'fps':fps,'entries':[dict(row) for row in plan['entries']]}
        for row in plan['entries']:
            if row.get('source')=='sample_case':
                case=cases[row['case_id']]
                length=case['payload'].get('duration_ticks') or case['payload']['timing']['duration_ticks']
                row['frames']=output_duration_frames(length,fps=fps)
    return plan,cases


def preflight(plan,cases,inventory):
    from sample_pr_evidence import installation
    dependencies=[]
    for row in plan['entries']:
        case=cases.get(row.get('case_id'))
        for requirement in case['requires'] if case else ():
            status,_=installation(requirement['match_name'],[requirement['kind']],inventory)
            dependencies.append({**requirement,'status':status,'case_id':case['id'],'scene_id':row['scene_id'],
                'layer_id':row['layer_id'],'phase':row['phase'],'reason':(
                    '宿主目录命中' if status=='installed' else '宿主目录未列此标识' if status=='missing'
                    else '当前宿主目录不完整或不可用')})
    return {'host':inventory.get('status'),'checked_at':inventory.get('checked_at'),
            'bridge_version':inventory.get('bridge_version'),'dependencies':dependencies,
            'blocked':[row for row in dependencies if row['status']!='installed']}


def animated_targets(lesson):
    plan=lesson.get('animation_plan') or {}
    return {(row['scene_id'],row['layer_id']) for row in plan.get('entries',[]) if row.get('case_id')}


def _component_chain(graphics,clip):
    from production_premiere_layers import CHAIN,index,ref
    objects=index(graphics.root)
    link=clip.find(CHAIN)
    if link is None or ref(link) not in objects:
        raise ValueError('目标片段缺 Premiere 视频组件链')
    chain=objects[ref(link)].find('ComponentChain')
    if chain is None:
        raise ValueError('目标 Premiere 组件链无效')
    return chain,objects


def _attach(graphics,clip,component,source):
    from xml.etree import ElementTree as ET
    from production_premiere_layers import ref
    chain,objects=_component_chain(graphics,clip)
    items=chain.find('Components')
    if items is None:
        items=ET.SubElement(chain,'Components',{'Version':'1'})
    match=component.findtext('MatchName')
    if any(objects[ref(link)].findtext('MatchName')==match for link in items):
        raise ValueError('目标片段已有相同效果，需人工确认叠加顺序')
    new=graphics.clone(component,{},source)
    ET.SubElement(items,'Component',{'Index':str(len(items)),'ObjectRef':new.get('ObjectID')})
    return new


def _curves(graphics,component,data,first,duration,move=False,frame_step=None):
    from xml.etree import ElementTree as ET
    from production_premiere_layers import FRAME,index,ref
    frame_step=FRAME if frame_step is None else frame_step
    objects=index(graphics.root)
    curves=data['keyed']['parameters']
    refs=component.findall('Component/Params/Param')
    nodes={objects[ref(link)].findtext('ParameterID'):objects[ref(link)] for link in refs}
    clip_seconds=data['keyed']['media_in_seconds']
    first_raw=ticks(clip_seconds)+data['timing']['local_ticks'][0]
    source_duration=data['timing']['duration_ticks']
    receipt=[]
    for curve in curves:
        key=curve['parameter_id']
        target=nodes.get(key)
        if target is None:
            raise ValueError('目标效果不支持样品参数的原生关键帧')
        if move and key!='1':
            raise ValueError('当前 Motion 写入仅接受已验证的二维位置关键帧')
        node=target.find('Keyframes')
        if node is None:
            node=ET.SubElement(target,'Keyframes')
        if move and (node.text or '').strip('; \n'):
            raise ValueError('目标 Motion 已有位置关键帧')
        frames=curve['keyframes']
        if any('ticks' not in f for f in frames):
            raise ValueError('源曲线存在无法解码的关键帧')
        if move:
            first_value=[float(v) for v in frames[0]['value'].split(':')]
            base=[float(v) for v in target.findtext('StartKeyframe').split(',')[1].split(':')]
            if len(first_value)!=2 or len(base)!=2:
                raise ValueError('位置关键帧不是二维坐标')
        records=[]
        for frame in frames:
            scale=Fraction((frame['ticks']-first_raw)*(duration//frame_step),source_duration)
            scaled=round(scale)*frame_step
            position=first+scaled
            value=frame['value']
            if move:
                positions=[float(n) for n in value.split(':')]
                if len(positions)!=2:
                    raise ValueError('位置关键帧不是二维坐标')
                value=':'.join(format(x+y-z,'.17g') for x,y,z in zip(base,positions,first_value,strict=True))
            records.append([str(position),value,frame['interpolation_code'],*frame['curve_fields']])
        if len({r[0] for r in records})!=len(records):
            raise ValueError('输出时基上存在互相覆盖的关键帧')
        node.text=';'.join(','.join(r) for r in records)+';'
        varying=target.find('IsTimeVarying')
        if varying is None:
            varying=ET.Element('IsTimeVarying')
            target.insert(0,varying)
        varying.text='true'
        receipt.append({'component_id':component.get('ObjectID'),'parameter_id':key,
                        'keyframes':[{'ticks':int(f[0]),'value':f[1],'interpolation_code':f[2]} for f in records]})
    return receipt


def _media_in(graphics,clip):
    from production_premiere_layers import index,ref
    objects=index(graphics.root)
    sub=objects[ref(clip.find('ClipTrackItem/SubClip'))]
    return int(objects[ref(sub.find('Clip'))].findtext('Clip/InPoint','0'))


def apply_case(graphics,clip,action,case,start,end,donors,previous=None,*,fps=OUTPUT_RATE):
    """Write one approved instance. Returns actual object IDs for readback."""
    from xml.etree import ElementTree as ET
    from production_premiere_layers import frame_ticks,index,read_project,ref
    FRAME=frame_ticks(fps)
    source_path=case['source']['project_file']
    if source_path not in donors:
        donors[source_path]=index(read_project(source_path))
    source=donors[source_path]
    payload=case['payload']
    duration=action['frames']*FRAME
    phase=action['phase']
    first=start if phase=='entry' else end-duration if phase=='exit' else action.get('target_tick')
    if case['kind']=='track_transition':
        donor=source[payload['id']]
        if phase=='cross_clip':
            if previous is None:
                raise ValueError('跨片段转场缺少同轨前一片段')
            previous_time=previous.find('ClipTrackItem/TrackItem')
            old_end=int(previous_time.findtext('End'))
            old_start=int(previous_time.findtext('Start','0'))
            if old_end!=start:
                raise ValueError('跨片段转场要求同轨片段连续')
            head=round(duration/FRAME/2)*FRAME
            original_cut=next((ticks(item['span'][0]) for item in payload['owners']
                               if item['edge']=='head' and item['span'][0] is not None),None)
            if original_cut is not None:
                donor_start=ticks(case['span_seconds'][0])
                head=round(Fraction((original_cut-donor_start)*action['frames'],payload['duration_ticks']))*FRAME
            first=start-head
            last=first+duration
            if not (old_start<=first<start<last<=end):
                raise ValueError('跨片段转场超出两侧的可用区间')
            refs=((previous,'TailTransition'),(clip,'HeadTransition'))
            if any(clip_node.find('ClipTrackItem/'+name) is not None for clip_node,name in refs):
                raise ValueError('目标剪接点已存在转场')
            new=graphics.clone(donor,{},source)
            item=new.find('TransitionTrackItem')
            period=item.find('TrackItem')
            for tag,value in (('Start',first),('End',last)):
                node=period.find(tag)
                if node is None: node=ET.SubElement(period,tag)
                node.text=str(value)
            item.find('Alignment').text=str(head)
            for clip_node,name in refs:
                ET.SubElement(clip_node.find('ClipTrackItem'),name,{'ObjectRef':new.get('ObjectID')})
            link=(first,new.get('ObjectID'))
        else:
            if not 0<duration<=((end-start)//(2*FRAME))*FRAME:
                raise ValueError('图层时长不足以保持样品转场时长')
            link=graphics.transition(clip,'head' if phase=='entry' else 'tail',
                                      start,end,donor,source,action['frames'])
            if link is None:
                raise ValueError('目标图层头尾已有其他转场')
        return {'transition':link,'effect_objects':[{'id':link[1],'match_name':payload['match_name']}],
                'start_ticks':link[0],'end_ticks':link[0]+duration,
                'previous_clip':previous.get('ObjectID') if phase=='cross_clip' else None}
    if first is None or first<start or first+duration>end:
        raise ValueError('动画区间不在当前图层可见时段')
    effects=[]
    if case['kind']=='layer_effect':
        new=_attach(graphics,clip,source[payload['component']['object_id']],source)
        effects.append({'id':new.get('ObjectID'),'match_name':payload['component']['match_name']})
        move=False
    else:
        chain,objects=_component_chain(graphics,clip)
        matches=[objects[ref(link)] for link in chain.findall('Components/Component')
                 if objects[ref(link)].findtext('MatchName')==MOVEMENT]
        if len(matches)!=1:
            raise ValueError('目标图层缺可复核的唯一原生 Motion 组件')
        new=matches[0]
        move=True
        if case['kind']=='effect_and_keyframes':
            effect=payload['attached_effect']
            cloned=_attach(graphics,clip,source[effect['object_id']],source)
            effects.append({'id':cloned.get('ObjectID'),'match_name':effect['match_name']})
    actual=_curves(graphics,new,payload,_media_in(graphics,clip)+first-start,duration,move=move,frame_step=FRAME)
    return {'effect_objects':effects,'curves':actual,'start_ticks':first,'end_ticks':first+duration}


def verify_application(path,entries):
    from production_premiere_layers import index,read_project,ref
    from sample_pr_evidence import read_parameter
    objects=index(read_project(path))
    for row in entries:
        if row['source']!='sample_case':
            continue
        clip=objects.get(row['output_clip'])
        if clip is None:
            raise ValueError('动画回读未找到目标片段')
        detail=row['output']
        chain=_component_readback(clip,objects) if 'transition' not in detail else set()
        for item in detail.get('effect_objects',[]):
            effect=objects.get(item['id'])
            if effect is None or effect.findtext('.//MatchName')!=item['match_name']:
                raise ValueError('动画回读的效果标识与批准案例不一致')
            if 'transition' not in detail and item['id'] not in chain:
                raise ValueError('效果回读未绑定目标片段')
        if 'transition' in detail:
            transition=objects[detail['transition'][1]].find('TransitionTrackItem/TrackItem')
            if (int(transition.findtext('Start','0')),int(transition.findtext('End')))!=(
                    detail['start_ticks'],detail['end_ticks']):
                raise ValueError('转场回读的帧区间与写入计划不一致')
            edges={ref(node) for node in clip.findall('ClipTrackItem/HeadTransition')+
                   clip.findall('ClipTrackItem/TailTransition')}
            if detail['transition'][1] not in edges:
                raise ValueError('转场回读未绑定目标片段')
            previous_id=detail.get('previous_clip')
            if previous_id:
                outgoing=objects[previous_id].find('ClipTrackItem/TailTransition')
                if outgoing is None or ref(outgoing)!=detail['transition'][1]:
                    raise ValueError('跨片段转场回读未绑定前一片段')
        if detail.get('curves'):
            for curve in detail['curves']:
                component=objects[curve['component_id']]
                if curve['component_id'] not in chain:
                    raise ValueError('关键帧未绑定目标片段的组件')
                parameter=next((objects[ref(p)] for p in component.findall('Component/Params/Param')
                                if objects[ref(p)].findtext('ParameterID')==curve['parameter_id']),None)
                frames=read_parameter(parameter).get('keyframes',[]) if parameter is not None else []
                if [{k:f.get(k) for k in ('ticks','value','interpolation_code')} for f in frames]!=curve['keyframes']:
                    raise ValueError('关键帧回读的数据与写入计划不一致')
    return {'entries':len(entries),'sample_written':sum(r['source']=='sample_case' for r in entries),
            'fallbacks':sum(r['source']=='fallback' for r in entries)}


def _component_readback(clip,objects):
    from production_premiere_layers import CHAIN,ref
    chain=objects[ref(clip.find(CHAIN))]
    return {ref(link) for link in chain.findall('ComponentChain/Components/Component')}

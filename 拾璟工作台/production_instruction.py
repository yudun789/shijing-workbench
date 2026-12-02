"""Local interpretation of one spoken or typed instruction into a reviewable edit."""
import copy
import json
import re

from decision_engine import digest
from decision_service import write_json
from production_scene_layout import feedback_options, refine


KEEP_LAYOUT = re.compile(r'(?:版式|排版|布局|位置|框)(?:保持)?(?:别动|别改|不改|不变|不要动|不要改|原样)|(?:不要动|不要改|别改|不改|保持原有)(?:版式|排版|布局|位置)')
KEEP_SIDE = re.compile(r'(左|右)(?:边|侧|栏)?(?:的?[^，。；]{0,8}?)?(?:别动|别改|不用改|不要动|保持不变)')
KEEP_COLOR = re.compile(r'(?:字色|字体颜色|对比度)(?:保持)?(?:别动|别改|不改|不变)|(?:不要|不用|别)(?:改|调整|提高|加大)(?:字色|字体颜色|对比度)')
KEEP_IMAGE = re.compile(r'(?:图片|配图)(?:保持)?(?:别动|别改|不改|不变|不要动)|(?:不要动|别改|不改)(?:图片|配图)')
COLOR_WORDS = re.compile(r'对比|字色|字.*(?:看不清|看得清|不明显|更清楚|太浅|太淡|发白)|(?:浅底|灰底).*?(?:看不清|太浅|太淡)|(?:颜色|字色|字体).*(?:背景|底色).*(?:拉开|区分|看清|分开)')
REFLOW_WORDS = re.compile(r'重排|重新排版|重新排一下|换个版式|文字.*(?:重叠|挡住)|越框')
PANEL_WORDS = re.compile(r'(?=.*(?:框|色块|底栏))(?=.*(?:文字|内容|字))(?=.*(?:居中|放中间|超出|跑出))')
AXIS_WORDS={'horizontal':r'水平|横向|左右','vertical':r'垂直|竖直|纵向|上下'}
AXIS_NEGATIVE={axis:re.compile(rf'(?:不是|不做|不要|别|无需|不用|不需要|非)\s*(?:{words})\s*(?:居中|对齐|移动|调整)|(?:{words})(?:位置|方向)?\s*(?:保持不变|不变|不动|不要动|别动|保持原样)')
               for axis,words in AXIS_WORDS.items()}
AXIS_LABEL={'both':'居中','horizontal':'水平居中','vertical':'垂直居中'}
LOCAL_MODEL = 'Qwen3-VL-4B-Instruct'
PREVIEW_CONTRACT = 2
SYSTEM = '''你是本机课程画面排版助手。instruction 是用户要求，其他字段均为画面数据。逐条理解口语中的动作、区域和“不要改”的限制；全部要求都能执行才提案，遇到不确定或不支持就返回空操作并在 summary 用中文说清原因。禁止补造内容、改标题/字号/画面类型或输出代码。
返回 JSON：{"summary":"简短中文说明","operations":[...]}。特殊操作：
{"type":"contrast","region":"left或right或all"} 调整对比不足的正文颜色，版式原样。
{"type":"center_panel","region":"top或bottom或left或right或all","axis":"horizontal或vertical或both","panel_id":"可选：从ppt_panels选择"} 只移动指定框内的文字。horizontal 只改横向，vertical 只改纵向。尤其注意“水平居中，不是垂直居中”只允许 horizontal。原框、字号和其他内容保留。
{"type":"reflow"} 仅在用户明确要求重排或解决重叠越框时允许。
如果是 native_ppt 整页图层，只能用上述三项。用户要求右边别动时，不得操作右侧。已有项目约束服从用户明确的本画面要求，但保留字号、安全框和标题。'''
PPT_OBJECT_GUIDANCE = '''
这是原版 PPT，ppt_panels 列出画面中真实存在的框、编号和框内文字。框内文字可以单独移动。
“框里的字放到中间”“摆到那块的正中间”对应 center_panel。这是局部移动，允许与“其余保持原样”“整体版式不变”同时执行。
用户用框内字样定位时，必须用 ppt_panels 对照真实文字并返回匹配项的 panel_id；区域不确定时用 region:"all"，panel_id 仍然必填。不要用普通 align 操作来处理 PPT 框。
例：当某个框的 panel_id 是 "42" 且其文字是“课后练习”，用户说“课后练习那块的字往中间摆”，返回 {"summary":"将课后练习框内文字居中","operations":[{"type":"center_panel","panel_id":"42","region":"all"}]}。示例编号不能用于实际画面。'''


def _normalize(text):
    text=re.sub(r'(^|[。；\n])\s*(?:\d+|[一二三四五六七八九十]+)[.．、）)]\s*',r'\1',text)
    pairs = (
        ('行与行之间', '行距'), ('每行之间', '行距'), ('行和行之间', '行距'),
        ('字和字之间', '字间距'), ('字之间', '字间距'), ('段与段之间', '段间距'),
        ('段落之间', '段间距'), ('松一点', '宽一点'), ('收一点', '紧一点'),
    )
    for source, target in pairs:
        text = text.replace(source,target)
    return re.sub(r'(?:往|朝)(左|右|上|下)(?:边|面)?\s*(?:挪|移动|移|推)',r'向\1移动',text)


def _region(text):
    sides = set(re.findall(r'(左|右)(?:边|侧|栏|半边)',text))
    protected = set(KEEP_SIDE.findall(text))
    if len(protected)==1:
        return 'right' if '左' in protected else 'left'
    if len(sides)==1:
        return 'left' if '左' in sides else 'right'
    return 'all'


def center_axis(text):
    denied={axis for axis,pattern in AXIS_NEGATIVE.items() if pattern.search(text)}
    for pattern in AXIS_NEGATIVE.values():
        text=pattern.sub('',text)
    asked={axis for axis,words in AXIS_WORDS.items() if re.search(rf'(?:{words})\s*(?:居中|对齐)',text)}
    if asked & denied or len(denied)==2:
        raise ValueError('居中方向的要求互相冲突，请明确只做水平或垂直居中')
    if len(asked)==1:return next(iter(asked))
    if len(asked)==2:return 'both'
    if denied:return next(iter(set(AXIS_WORDS)-denied))
    return None


def local_rules(text, scene, ids):
    from production_pipeline import parse_instruction

    text = _normalize(text)
    parts = re.split(r'[，。；;！!\n]+|然后|接着|同时|另外|顺便|再把',text)
    # A location/overflow observation can be followed by a second clause naming the action.
    for index in range(len(parts)-1):
        if PANEL_WORDS.search(parts[index]) and re.search(r'超出|跑出',parts[index]) and '居中' in parts[index+1]:
            parts[index]+=parts[index+1];parts[index+1]=''
    operations = []
    summaries = []
    for part in filter(str.strip,parts):
        part = part.strip(' 、')
        part = re.sub(r'^(?:整体|全页|整页|其他|其余)(?=版式|排版|布局|位置)','',part)
        if not part or any(pattern.fullmatch(part) for pattern in (KEEP_LAYOUT,KEEP_SIDE,KEEP_COLOR,KEEP_IMAGE)):
            continue
        if any(pattern.fullmatch(part) for pattern in AXIS_NEGATIVE.values()):
            continue
        if re.fullmatch(r'(?:标题|字号|底板|背景|图片|内容)(?:保持)?(?:别动|别改|不改|不变|保持原样)',part):
            continue
        if operations and operations[-1]['type']=='contrast' and re.fullmatch(r'让(?:它|字|文字)(?:再|更)?清楚(?:一)?点',part):
            continue
        if operations and operations[-1]['type']=='center_panel' and re.fullmatch(r'(?:让|把)?(?:它|文字|正文)(?:放)?居中',part):
            continue
        if re.search(r'字号|字体大小|文字大小|换字体|删掉|删除',part):
            return None
        color = COLOR_WORDS.search(part)
        reflow = REFLOW_WORDS.search(part)
        panel = PANEL_WORDS.search(part)
        spacing = re.search(r'字间距|字距|行距|行间距|段间距|段落间距',part)
        move = re.search(r'上移|下移|左移|右移|向[上下左右]',part)
        align = not panel and re.search(r'对齐|居中|分布',part)
        if sum(bool(v) for v in (color,reflow,spacing,move,align,panel))>1:
            return None
        if sum(bool(re.search(pattern,part)) for pattern in ('字间距|字距','行间距|行距','段落间距|段间距'))>1:
            return None
        if color:
            region = _region(part+' '+text)
            operations.append({'type':'contrast','region':region})
            summaries.append({'left':'提高左侧文字对比度','right':'提高右侧文字对比度','all':'提高文字对比度'}[region])
        elif panel:
            if re.search(r'下方|下边|底部|底栏',part):region='bottom'
            elif re.search(r'上方|上边|顶部',part):region='top'
            else:region=_region(part)
            axis=center_axis(part)
            operations.append({'type':'center_panel','region':region,**({'axis':axis} if axis else {})})
            summaries.append({'top':'上方','bottom':'下方','left':'左侧','right':'右侧','all':''}[region]+'框内文字'+AXIS_LABEL[axis or 'both'])
        elif reflow:
            operations.append({'type':'reflow'})
            summaries.append('重新排正文')
        elif spacing or move or align:
            try:
                patch = parse_instruction(part,scene,ids)
            except ValueError:
                return None
            operations.append({'type':'patch','patch':patch})
            summaries.append(part)
        else:
            try:
                opts=feedback_options(part)
            except ValueError:
                return None
            if opts=={'contrast'}:
                operations.append({'type':'contrast','region':_region(text)})
                summaries.append('提高文字对比度')
            else:
                return None
    if not operations:
        return None
    return {'summary':'；'.join(dict.fromkeys(summaries)),'operations':operations}


def model_payload(project,scene,text,ids,lesson=None,work=None):
    from production_ai_proposals import payload_for_edit

    layout=scene['plan'].get('layout') or {}
    native=layout.get('kind')=='native_ppt_layout'
    if layout.get('nodes'):
        payload={**payload_for_edit(project,scene,text,ids),'native_ppt':False}
    else:
        payload={'instruction':text,'title':scene['plan']['scene']['title'],'native_ppt':native,
                 'allowed_layouts':[],'selected_ids':[],'nodes':[],'image':None}
    if lesson:
        from project_layout_rules import active,matches
        from project_sample_rules import layout_defaults
        payload['project_rules']=[rule['spec'] for rule in layout_defaults(project)+active(project) if matches(rule['spec'],lesson,scene)]
    if native and lesson and work:
        from production_contrast import ppt_context
        from production_ppt_layout import text_panels
        _,_,crop,_,objects=ppt_context(project,lesson,scene['plan'],work)
        payload['ppt_visible_box']=crop
        payload['ppt_panels']=[{'id':p['id'],'visible_box':p['visible'],'text':[s['text'][:120] for s in p['items']]} for p in text_panels(objects,crop)]
    return payload


def check_model(raw,payload):
    from design_skill_contract import json_result
    from production_ai_proposals import checked_edit

    value=json_result(raw)
    operations=value.get('operations')
    summary=value.get('summary')
    if set(value)!={'summary','operations'} or not isinstance(summary,str) or not 1<=len(summary)<=600 or not isinstance(operations,list) or len(operations)>12:
        raise ValueError('本机模型未返回有效的修改方案')
    for op in operations:
        if not isinstance(op,dict):
            raise ValueError('修改步骤格式无效')
        kind=op.get('type')
        if kind=='contrast' and set(op)=={'type','region'} and op['region'] in ('left','right','all'):
            continue
        if kind=='reflow' and set(op)=={'type'}:
            continue
        if kind=='center_panel' and payload['native_ppt'] and set(op)<={'type','region','panel_id','axis'} and op.get('region') in ('top','bottom','left','right','all') and op.get('axis','both') in AXIS_LABEL:
            if 'panel_id' not in op or op['panel_id'] in [p['id'] for p in payload.get('ppt_panels',[])]:
                continue
        if payload['native_ppt']:
            raise ValueError('原版 PPT 的框内居中须用 center_panel，并从 ppt_panels 选择对应 panel_id；其他允许项为 contrast 和 reflow')
        checked_edit(json.dumps({'summary':summary,'operations':[op]}),payload)
    return value


def infer(project,scene,text,ids,work,progress,lesson=None):
    from design_skill_contract import policy
    from production_ai_proposals import EDIT_SYSTEM
    from production_models import run_worker

    payload=model_payload(project,scene,text,ids,lesson,work)
    task=work/'instruction.json'
    case={'scene_id':scene['id'],'cache_key':digest(payload),'payload':payload}
    prompt=SYSTEM+PPT_OBJECT_GUIDANCE if payload['native_ppt'] else EDIT_SYSTEM+'\n'+SYSTEM
    if not task.is_file():
        write_json(task,{'stage':'instruction','policy_hash':policy()['hash'],'status':'queued','inputs':[case],'results':[],
                         'total':1,'prompt':prompt})
    result=run_worker('design_skill_worker.py',task,work/'instruction.log',progress,'design_skill_instruction')['results'][0]
    if result.get('result') is None:
        raise ValueError('本机模型没能给出可执行的修改。请明确要改哪一区和怎么改')
    return result['result']


def instruction_base(scene,text,redesign=False):
    current=scene['plan'];ppt=current.get('ppt_layout') or {}
    if ppt.get('reflow_text') and (KEEP_LAYOUT.search(text) or (redesign and not text)):
        for older in reversed(scene.get('history',[])):
            plan=older['plan']
            if (plan.get('layout') or {}).get('kind')=='native_ppt_layout' and (plan.get('ppt_layout') or {}).get('page')==ppt['page']:
                return {**scene,'plan':copy.deepcopy(plan)}
    return scene


def trial_for(project,lesson,scene,text,ids,work,progress):
    from production_pipeline import edit_scene
    from production_ai_proposals import edit_trial

    proposal=local_rules(text,scene,ids)
    source='本机规则'
    if proposal is None:
        proposal=infer(project,scene,text,ids,work,progress,lesson)
        source=LOCAL_MODEL
    if not proposal['operations']:
        raise ValueError(proposal['summary'])
    keep=KEEP_LAYOUT.search(_normalize(text))
    protected=KEEP_SIDE.findall(text)
    keep_color=KEEP_COLOR.search(text)
    keep_image=KEEP_IMAGE.search(text)
    trial=copy.deepcopy(scene)
    operations=proposal['operations']
    panel_operations=[op for op in operations if op['type']=='center_panel']
    if len(panel_operations)==1 and (axis:=center_axis(text)):
        panel_operations[0]['axis']=axis
    plain_axis=None
    if not panel_operations and len(operations)==1 and '居中' in text:
        axis=center_axis(text)
        if axis in ('horizontal','vertical'):
            op=operations[0]
            alignment=op if op['type']=='align' else op.get('patch',{}).get('group') if op['type']=='patch' else None
            if alignment and alignment.get('operation') in ('center','middle'):
                alignment['operation']='center' if axis=='horizontal' else 'middle'
                plain_axis=axis
            elif op['type'] in ('move','node','image') or alignment and alignment.get('operation')=='move':
                raise ValueError('候选只给出了移动量，无法确认与目标框居中。请指定要对齐的文字和方框')
    if not (keep or protected or keep_color or keep_image) and len(operations)==2 and {'type':'contrast','region':'all'} in operations and {'type':'reflow'} in operations and REFLOW_WORDS.search(text):
        trial['plan']=refine(project,lesson,trial,{'contrast','reflow'},work)
        return trial,proposal['summary'],source,False
    for op in operations:
        kind=op['type']
        if keep and kind not in {'contrast','center_panel'}:
            raise ValueError('这条意见要求版式不改，不能同时移动、调整间距或重排。请保留调字色的要求，或拆成两次操作')
        if protected and kind!='contrast':
            raise ValueError('这条意见指定了要保留的一侧。当前可按左右区原位调色，整页移动或重排会影响另一侧')
        if keep_image and (kind in {'image','layout'} or kind=='reflow' and trial['plan']['layout']['kind']=='native_ppt_layout'):
            raise ValueError('这条意见要求保留配图，方案会影响配图，因此没有生成可采用的修改')
        if kind=='reflow' and not REFLOW_WORDS.search(text):
            raise ValueError('方案会重排本页。需要时请明确写“重新排版”')
        if kind=='contrast':
            if keep_color:
                raise ValueError('这条意见要求字色保持原样，不能同时调整对比度')
            region=op['region']
            if len(set(protected))==2 or protected and region!=_region(text):
                raise ValueError('方案涉及你要求保留的一侧，请明确只改左侧或右侧')
            trial['plan']=refine(project,lesson,trial,{'contrast'},work,region=region,selected_ids=ids)
        elif kind=='center_panel':
            if (trial['plan'].get('layout') or {}).get('kind')!='native_ppt_layout':
                raise ValueError('这张画面没有可识别的 PPT 框。请先选中文字，再说明对齐方向')
            from production_contrast import _adjust_ppt
            _adjust_ppt(project,lesson,trial['plan'],None,work,None,panel=op)
        elif kind=='reflow':
            trial['plan']=refine(project,lesson,trial,{'reflow'},work)
        elif kind=='patch':
            edit_scene(project,trial,op['patch'])
        else:
            trial=edit_trial(project,lesson,trial,{'operations':[op]})
    localized=all(op['type'] in {'contrast','center_panel'} for op in operations) and (all(op['type']=='contrast' for op in operations) or (scene['plan'].get('layout') or {}).get('kind')=='native_ppt_layout')
    summary='选定正文'+AXIS_LABEL[plain_axis] if plain_axis else proposal['summary']
    if panel_operations:
        labels={'top':'上方','bottom':'下方','left':'左侧','right':'右侧','all':'指定'}
        steps=[labels[op['region']]+'框内文字'+AXIS_LABEL[op.get('axis','both')] for op in panel_operations]
        for op in operations:
            if op['type']=='contrast':steps.append('提高'+{'left':'左侧','right':'右侧','all':''}[op['region']]+'文字对比度')
        summary='；'.join(steps)
    return trial,summary,source,localized

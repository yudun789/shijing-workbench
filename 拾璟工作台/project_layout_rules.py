"""Project-scoped, declarative layout rules. Preview is a read-only operation."""
import copy,re,statistics
from decision_engine import digest,render_plan_svg,wrap_text
from production_store import now,uid,scene_signature
from semantic_layout_feedback import font_at,validate_layout

KINDS={'title_gap':'标题与正文最小间距','letter_spacing':'正文字间距','line_height':'正文行距','paragraph_gap':'正文段间距','text_align':'正文对齐'}
RANGES={'title_gap':(0,400),'letter_spacing':(-2,20),'line_height':(1.05,2.2),'paragraph_gap':(0,300)}

from production_visual_profile import title_bottom

def normalize(d,value):
    if not isinstance(value,dict):raise ValueError('规则内容无效')
    kind=value.get('kind');scope=value.get('scope','project');modes=value.get('modes',['side','full'])
    if kind not in KINDS:raise ValueError('请选择已支持的排版规则类型')
    if scope not in {'project','lesson','scene'}:raise ValueError('规则范围无效')
    if not isinstance(modes,list) or not modes or len(modes)!=len(set(modes)) or not set(modes)<= {'side','full'}:raise ValueError('请选择侧板或全屏')
    lesson_id=value.get('lesson_id') if scope!='project' else None
    lesson=next((l for l in d['lessons'] if l['id']==lesson_id),None)
    scene_id=value.get('scene_id') if scope=='scene' else None
    if scope!='project' and not lesson:raise ValueError('请选择有效课节')
    if scope=='scene' and not any(s['id']==scene_id for s in lesson['scenes']):raise ValueError('请选择有效画面')
    values={}
    for mode in modes:
        v=(value.get('values') or {}).get(mode)
        if kind=='text_align':
            if v not in {'left','center','right'}:raise ValueError('请选择左对齐、居中或右对齐')
        else:
            from text_editing import number
            v=number(v,*RANGES[kind],KINDS[kind])
        values[mode]=v
    description=str(value.get('description','')).strip()
    if len(description)>500:raise ValueError('规则描述请控制在五百字以内')
    return {'kind':kind,'scope':scope,'modes':sorted(modes),'values':values,'lesson_id':lesson_id,'scene_id':scene_id,'description':description}

def matches(spec,lesson,scene):
    return scene['plan']['mode'] in spec['modes'] and (spec['scope']=='project' or spec['lesson_id']==lesson['id']) and (spec['scope']!='scene' or spec['scene_id']==scene['id'])

def measurement(plan,kind):
    layout=plan.get('layout') or {};nodes=layout.get('nodes',[])
    if not nodes:return None
    if kind=='title_gap':return min(n['y'] for n in nodes)-title_bottom(plan)
    if kind=='paragraph_gap':
        gaps=[]
        for page in sorted({n.get('page',0) for n in nodes}):
            ordered=sorted((n for n in nodes if n.get('page',0)==page),key=lambda n:n['y'])
            gaps += [b['y']-a['y']-a['h'] for a,b in zip(ordered,ordered[1:])]
        return statistics.median(gaps) if gaps else None
    key=kind;default={'letter_spacing':0,'line_height':layout.get('line_height',1.3),'text_align':'left'}[kind]
    vals=[n.get(key,default) for n in nodes]
    return vals[0] if kind=='text_align' else statistics.median(vals)

def interpret(d,p):
    text=str(p.get('description','')).strip()
    if not text or len(text)>500:raise ValueError('请填写五百字以内的规则描述')
    if re.search(r'不要|不用|不需要|别改|别动|字号|字体大小|文字大小',text):raise ValueError('请直接描述间距或对齐要求；字号继续采用已确认基准')
    def chinese_number(m):
        digits={'零':0,'〇':0,'一':1,'二':2,'两':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9}
        integer,_,fraction=m[0].partition('点');total=0;current=0
        for c in integer:
            if c in digits:current=digits[c]
            else:total+=(current or 1)*{'十':10,'百':100}[c];current=0
        return str(total+current)+('.'+''.join(str(digits[c]) for c in fraction) if fraction else '')
    text=re.sub(r'[零〇一二两三四五六七八九十百]+(?:点[零〇一二三四五六七八九]+)?(?=\s*(?:像素|倍))',chinese_number,text)
    categories=[bool('标题' in text and '正文' in text and '间距' in text),bool(re.search('字间距|字距',text)),bool(re.search('行间距|行距',text)),bool(re.search('段落间距|段间距',text)),bool(re.search('左对齐|右对齐|居中',text))]
    if sum(categories)>1:raise ValueError('请一次保存一条规则，分别设置不同间距或对齐要求')
    if '标题' in text and '正文' in text and '间距' in text:kind='title_gap'
    elif '字间距' in text or '字距' in text:kind='letter_spacing'
    elif '行间距' in text or '行距' in text:kind='line_height'
    elif '段落间距' in text or '段间距' in text:kind='paragraph_gap'
    elif re.search(r'左对齐|右对齐|居中',text):
        if '标题' in text or '图片' in text:raise ValueError('目前项目对齐规则用于正文；标题样式沿用模板')
        kind='text_align'
    else:raise ValueError('目前支持标题与正文间距、字间距、行距、段间距及正文对齐；也可以直接选择类型和数值')
    raw={**p,'kind':kind,'values':{m:('left' if kind=='text_align' else RANGES[kind][0]) for m in p.get('modes',['side','full'])}}
    spec=normalize(d,raw)
    amount=re.search(r'(-?\d+(?:\.\d+)?)\s*(?:像素|px|倍)',text,re.I)
    relative=bool(re.search(r'增加|减少|加大|增大|减小|调大|调小|大一点|小一点|多一点|少一点|宽一点|紧一点',text))
    if kind!='text_align' and not amount and not relative:raise ValueError('请说明增大、减小，或填写具体像素／倍数')
    refs={}
    for mode in spec['modes']:
        if kind=='text_align':v='right' if '右对齐' in text else 'left' if '左对齐' in text else 'center'
        else:
            examples=[measurement(s['plan'],kind) for l in d['lessons'] for s in l['scenes'] if s['plan']['mode']==mode and matches(spec,l,s)]
            examples=[n for n in examples if n is not None]
            baseline=statistics.median(examples) if examples else {'title_gap':60,'letter_spacing':0,'line_height':1.3,'paragraph_gap':24}[kind]
            delta=float(amount[1]) if amount else {'title_gap':20,'letter_spacing':1,'line_height':.1,'paragraph_gap':8}[kind]
            if re.search(r'减少|减小|调小|小一点|少一点|紧一点',text):delta=-abs(delta)
            v=baseline+delta if relative else delta
            if kind=='title_gap' and relative and v<0:v=0
            refs[mode]=round(baseline,2)
            v=round(v,2)
        spec['values'][mode]=v
    spec=normalize(d,spec)
    return {'spec':spec,'basis':refs,'explanation':'相对描述已按范围内画面的中位数转成固定数值，重复生成不会逐次累加；请检查候选值。'}

def summary(spec):
    align={'left':'左对齐','center':'居中','right':'右对齐'}
    return KINDS[spec['kind']]+'：'+'；'.join(('侧板' if m=='side' else '全屏')+' '+(align[v] if spec['kind']=='text_align' else str(round(v,2))+('倍' if spec['kind']=='line_height' else '像素')) for m,v in spec['values'].items())

def find(d,rid):
    row=next((r for r in d.get('project_layout_rules',[]) if r['id']==rid),None)
    if not row:raise ValueError('项目规则不存在，请刷新')
    return row

def save(d,p):
    spec=normalize(d,p['spec']);rid=p.get('rule_id')
    if rid:
        row=find(d,rid);row['draft']=spec;row['updated']=now()
    else:
        if len(d.get('project_layout_rules',[]))>=200:raise ValueError('项目规则最多二百条，请编辑现有规则')
        row={'id':uid(),'draft':spec,'enabled':False,'created':now(),'updated':now()};d.setdefault('project_layout_rules',[]).append(row)
    return row

def active(d,candidate=None):
    rows=[copy.deepcopy(r) for r in d.get('project_layout_rules',[]) if r.get('enabled') and r.get('spec') and (not candidate or r['id']!=candidate['id'])]
    if candidate:rows.append(candidate)
    return sorted(rows,key=lambda r:({'project':0,'lesson':1,'scene':2}[r['spec']['scope']],r.get('activated',0),r['id']))

def generation_signature(d):
    from project_sample_rules import signature
    from production_visual_profile import signature as visual_signature
    rows=[{'id':r['id'],'spec':r['spec'],'activated':r.get('activated',0)} for r in active(d)]
    sample=signature(d);visual=visual_signature(d)
    return digest({'layout':rows,'sample':sample,'visual':visual} if visual else {'layout':rows,'sample':sample} if sample else rows)

def portable_rules(d):
    # Lesson and scene identifiers belong to this project and must not leak into
    # another project as non-matching, apparently enabled rules.
    return [{'spec':normalize(d,r['spec']),'enabled':True} for r in active(d) if r['spec']['scope']=='project']

def import_portable(rows):
    if not isinstance(rows,list) or len(rows)>200:raise ValueError('分享包项目排版规则无效')
    out=[]
    for row in rows:
        spec=normalize({'lessons':[]},row.get('spec'))
        if spec['scope']!='project':raise ValueError('分享包仅支持整个项目范围的排版规则')
        if row.get('enabled') is not True:continue
        out.append({'id':uid(),'spec':spec,'enabled':True,'created':now(),'updated':now(),'activated':now()})
    return out

def apply_to_plan(d,lesson,scene,rules,manual=False):
    """Absolute constraints only. Never change title style, font size or source text."""
    if manual:return []
    plan=scene['plan'];layout=plan.get('layout')
    if not layout or not layout.get('nodes'):return []
    effective={}
    for r in rules:
        spec=normalize(d,r['spec'])
        if r['id']=='sample-side_center' and (layout.get('image') or len(layout['nodes'])>3):continue
        if matches(spec,lesson,scene):effective[spec['kind']]=r
    if not effective:return []
    nodes=layout['nodes'];mode=plan['mode']
    for kind in ('letter_spacing','line_height','text_align'):
        if kind in effective:
            v=effective[kind]['spec']['values'][mode]
            for n in nodes:n[kind]=v
    from production_pipeline import typography_plan
    scene['plan']=plan=typography_plan(plan,d['typography']);layout=plan['layout'];nodes=layout['nodes']
    if 'paragraph_gap' in effective:
        gap=effective['paragraph_gap']['spec']['values'][mode]
        for page in sorted({n.get('page',0) for n in nodes}):
            ordered=sorted((n for n in nodes if n.get('page',0)==page),key=lambda n:(n['y'],n['x']))
            for a,b in zip(ordered,ordered[1:]):b['y']=a['y']+a['h']+gap
    if 'title_gap' in effective:
        gap=effective['title_gap']['spec']['values'][mode];minimum=title_bottom(plan)+gap
        for page in sorted({n.get('page',0) for n in nodes}):
            page_nodes=[n for n in nodes if n.get('page',0)==page];delta=max(0,minimum-min(n['y'] for n in page_nodes))
            for n in page_nodes:n['y']+=delta
    previous=plan['layout'].get('issues',[])
    plan['blockers']=[b for b in plan.get('blockers',[]) if b not in previous]
    from production_visual_profile import layout_for_validation
    layout['issues']=validate_layout(layout_for_validation(plan,d));plan['blockers']=list(dict.fromkeys(plan['blockers']+layout['issues']))
    ids={r['id'] for r in d.get('project_layout_rules',[])}|{r['id'] for r in rules}
    plan['rule_trace']=[r for r in plan.get('rule_trace',[]) if r.get('id') not in ids]
    for r in effective.values():plan.setdefault('rule_trace',[]).append({'id':r['id'],'title':summary(r['spec']),'reason':'项目排版规则；人工修改与样片字号优先','scope':r['spec']['scope']})
    return list(effective)

def generation_rules(d,l,s,manual=False):
    from project_sample_rules import layout_defaults
    return apply_to_plan(d,l,s,layout_defaults(d)+active(d),manual)

def preview(d,p,images=True):
    row=find(d,p.get('rule_id'));spec=normalize(d,row.get('draft') or row.get('spec'));override=p.get('override_manual') is True
    candidate={'id':row['id'],'spec':spec,'enabled':True,'activated':1e30}
    from project_sample_rules import layout_defaults
    rules=layout_defaults(d)+active(d,candidate);rows=[]
    from production_pipeline import validate_scene
    from production_render import has_manual_geometry
    from production_visual_profile import layout_for_validation
    for l in d['lessons']:
        for s in l['scenes']:
            if not matches(spec,l,s):continue
            key=l['id']+':'+s['id'];before=s['plan'];trial=copy.deepcopy(s)
            status='ready';reason='';changed=False
            if s.get('locked'):status='locked';reason='已锁定，请先解锁后再预览'
            elif has_manual_geometry(s) and not override:status='manual';reason='保留人工调整；勾选允许调整人工画面后可重新预览'
            elif not before.get('layout') or not before['layout'].get('nodes'):status='empty';reason='本画面没有可调整正文'
            else:
                apply_to_plan(d,l,trial,rules)
                issues=validate_scene(d,trial)
                safety=validate_layout(layout_for_validation(trial['plan'],d))
                safety += [b for b in issues if '标题区域重叠' in b or '字号' in b]
                changed=scene_signature(s)!=scene_signature(trial)
                if safety:status='blocked';reason='；'.join(dict.fromkeys(safety))
                elif not changed:status='unchanged';reason='当前画面已符合规则'
            item={'key':key,'lesson_id':l['id'],'lesson_name':l['name'],'scene_id':s['id'],'title':before['scene']['title'],'status':status,'reason':reason,'changed':changed,'before_value':measurement(before,spec['kind']),'after_value':measurement(trial['plan'],spec['kind']),'issues':validate_scene(d,trial)}
            if images:item.update(before_svg=render_plan_svg({**before,'project_media':True}),after_svg=render_plan_svg({**trial['plan'],'project_media':True}))
            else:item['scene']=trial
            rows.append(item)
    token=digest({'revision':d['revision'],'rule_id':row['id'],'spec':spec,'override_manual':override})
    return {'rule_id':row['id'],'revision':d['revision'],'spec':spec,'summary':summary(spec),'token':token,'override_manual':override,'rows':rows,'counts':{status:sum(r['status']==status for r in rows) for status in ('ready','unchanged','locked','manual','blocked','empty')}}

def apply_preview(d,p):
    result=preview(d,p,False)
    if p.get('token')!=result['token']:raise ValueError('项目或规则已变化，请重新生成批量预览再应用')
    keys=p.get('selected_keys',[])
    if not isinstance(keys,list) or len(keys)!=len(set(keys)):raise ValueError('画面选择无效')
    available={r['key']:r for r in result['rows'] if r['status']=='ready'}
    if any(k not in available for k in keys):raise ValueError('所选画面已锁定、需调整或未通过预览，请重新预览')
    row=find(d,result['rule_id']);row.update(spec=result['spec'],enabled=True,activated=now(),updated=now());row.pop('draft',None)
    for l in d['lessons']:
        changed=False
        for i,s in enumerate(l['scenes']):
            key=l['id']+':'+s['id']
            if key not in keys:continue
            trial=available[key]['scene'];trial.setdefault('history',[]).append(copy.deepcopy({k:v for k,v in s.items() if k!='history'}));trial['approval']=None;trial['project_rule_managed']=True
            if result['override_manual']:trial.setdefault('manual_edits',{})['layout']=True
            l['scenes'][i]=trial;changed=True
        if changed:l['design_approval']=None
    d['project_rule_last_apply']={'rule_id':row['id'],'at':now(),'selected_keys':keys,'preview_revision':result['revision'],'skipped_counts':result['counts']}
    return result

def save_feedback(d,lesson_id,description):
    lesson=next((l for l in d['lessons'] if l['id']==lesson_id),None)
    if not lesson or not lesson['scenes']:raise ValueError('先打开已有设计稿的课节')
    text=str(description or '').strip()
    if not text or len(text)>3000:raise ValueError('请填写不超过三千字的整体意见')
    if len(d.get('project_design_feedback',[]))>=100:raise ValueError('项目已保存一百条整体意见，请使用现有规则')
    entries=[{'text':line} for line in map(str.strip,text.splitlines()) if line]
    d.setdefault('project_design_feedback',[]).append({'id':uid(),'lesson_id':lesson_id,'lesson_name':lesson['name'],
                                                        'text':text,'entries':entries,'created':now()})


def draft_feedback_entry(d,note_id,index):
    note=next((row for row in d.get('project_design_feedback',[]) if row['id']==note_id),None)
    if not note or type(index) is not int or not 0<=index<len(note['entries']):raise ValueError('这条意见已变化，请刷新后再操作')
    entry=note['entries'][index]
    if entry.get('rule_id'):raise ValueError('这条意见已有项目规则草稿')
    line=entry['text'];modes=['side','full']
    if '全屏' in line and '侧板' not in line:modes=['full']
    elif '侧板' in line and '全屏' not in line:modes=['side']
    spec=interpret(d,{'description':line,'scope':'project','modes':modes})['spec']
    entry['rule_id']=save(d,{'spec':spec})['id'];entry.pop('reason',None)

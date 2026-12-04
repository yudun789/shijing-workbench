"""Explainable trial planning for the existing G/P rules.

Text heuristics are labelled estimates. This is not a video-language model or a
defect detector. Production approval is separate from evaluating a draft policy.
"""
from __future__ import annotations
import copy
import hashlib
import json
import math
import re
from pathlib import Path
from xml.sax.saxutils import escape
from PIL import ImageFont
from core import ROOT, resolve_font_path
from rule_baseline import approved_baseline

FONT=resolve_font_path()
MODE_LABEL={'presenter':'人物画面','side':'人物＋侧板','full':'全屏内容'}
RANK={'general':1,'style':2,'project':3,'manual':4}
BOOL_FACTS={'teacher_led','needs_comparison','needs_relationship','needs_process','needs_detail',
            'visual_primary','visual_supporting','side_legible','continuing_visual_task',
            'visual_task_complete','teacher_transition','new_visual_task','first_presenter_appearance',
            'presenter_defect_verified','relevant_full_content','fullscreen_available',
            'style_allows_inset','inset_clear','locked'}
PROFILE={'project':'','style':'','body_font_size':44,'line_height':1.3,
         'instructor':{'name':'','unit':'','title':'','verified':False},
         'namebar':{'role':'none','contains_name_verified':False},'style_allows_inset':False}
ENGINE_REVISION=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
# The optional, confirmed per-mode sizes do not change the rule bundle bindings.
COMPATIBLE_BINDING_REVISIONS={ENGINE_REVISION,'946885b2d6d786f92b8328a03dcef347f01ac36ccd50f65ec2e636876813686a','0433921b61add83f1e5d6d45b5d32502411c273337bf3813b84d9a0377db6c8e','e3c7042e92baeb46a6376b1f7d3701586cccae3675adc73a8aaaa473b3271057',
                              '8a0c58a879f692f4ad32a6fe7be1d80f18824942adbc898f6193b6fc29e59d18'}


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode('utf-8')).hexdigest()


def point_text(point):
    return '：'.join(map(str,point)) if isinstance(point,(list,tuple)) else str(point)


def clean_scene(scene):
    """Explicit allowlist: never feed the old mode/layout into new inference."""
    allowed=('id','course','lesson','title','points','figure','ppt_pages','start','end','source_kept_spans','note')
    result={key:copy.deepcopy(scene[key]) for key in allowed if key in scene}
    result.setdefault('title','');result.setdefault('points',[]);result.setdefault('start',0);result.setdefault('end',0)
    return result


def wrap_text(text,width,font,offset=0):
    """Font-measured wrapping. This is body text, not SRT's 15-character rule."""
    lines=[];line='';measure=getattr(font,'getlength_at',None)
    for char in text:
        if char=='\n':lines.append(line);offset+=len(line)+1;line='';continue
        if line and (measure(line+char,offset) if measure else font.getlength(line+char))>width:
            # Prefer an earlier separator, while keeping every source character.
            split=max(line.rfind(' '),line.rfind('，'),line.rfind('、'),line.rfind('；'))
            if split>=max(2,len(line)//2):
                lines.append(line[:split+1]);offset+=split+1;line=line[split+1:]+char
            else:lines.append(line);offset+=len(line);line=char
        else:line+=char
    if line:lines.append(line)
    return lines or ['']


def layout_body(scene,mode,relation,profile):
    confirmed=profile.get('confirmed_body_sizes',{})
    project_size=confirmed.get(mode)
    low,high=(10,160) if project_size is not None else (28,80)
    size=float(profile['body_font_size'] if project_size is None else project_size)
    leading=float(profile['line_height'])
    if not low<=size<=high or not 1.05<=leading<=2.2:
        raise ValueError(f'正文字号范围{low}—{high}，行距范围1.05—2.2')
    size=int(round(size))
    from course_fonts import active_font
    font=ImageFont.truetype(str(active_font(FONT)),size)
    if hasattr(font,'set_variation_by_axes'):
        try:font.set_variation_by_axes([550])
        except (ValueError,OSError):pass
    line=size*leading;gap=max(22,line-size+14)
    region=profile.get('confirmed_regions',{}).get(mode)
    title_size=profile.get('title_sizes',{}).get(mode,size)
    fallbacks=[]
    if region:
        box={k:region[k] for k in ('x','y','w','h')}
    else:
        # Nominal trial geometry, derived from canvas and type size.
        margin=size
        top=round(title_size*leading)+2*margin
        width=(1920//2 if mode=='side' else 1920)-2*margin
        box={'x':margin,'y':top,'w':width,'h':max(1,1080-margin-top)}
        fallbacks.append({'source':'fallback','field':'body.box','value':dict(box),'reason':'未登记项目正文框','usage':'trial_layout'})
    if project_size is None:
        fallbacks.append({'source':'fallback','field':'body.size','value':size,'reason':'未登记正文角色字号','usage':'trial_layout'})
    image=None
    copy_box=dict(box)
    if scene.get('figure'):
        available=max(2,box['w']-gap)
        img_width=available//2
        image={**box,'w':img_width}
        copy_box.update(x=box['x']+img_width+gap,w=available-img_width)
        fallbacks.append({'source':'fallback','field':'image.box','value':dict(image),'reason':'初排尚未指定图文比例','usage':'trial_layout'})
    nodes=[];pages=[[]];y=copy_box['y'];issues=[]
    points=scene.get('points',[])
    layout='image_explanation' if image else 'comparison' if relation=='comparison' and mode=='full' else 'sequence' if relation=='sequence' else 'grouped_text'
    if mode=='presenter':
        return {'kind':'presenter','box':None,'image':None,'nodes':[],'pages':[[]],'font_size':size,'line_height':leading,'issues':[],'split_review_required':False}
    for i,point in enumerate(points):
        text=point_text(point)
        if layout=='comparison':
            col=i%2;row=i//2
            from paragraph_markers import has_inline_marker
            gutter=32 if profile.get('paragraph_markers') and len(points)>1 and not has_inline_marker(text) else 0
            width=(copy_box['w']-52)/2
            lines=wrap_text(text,width-gutter-16,font)
            nodes.append({'id':i,'text':text,'lines':lines,'x':copy_box['x']+col*(width+52)+gutter,'y':0,'w':width-gutter,'h':len(lines)*line,'pair_row':row,**({'marker':'dot','marker_rule':'P12'} if gutter else {})})
        else:
            from paragraph_markers import has_inline_marker
            inset=0 if has_inline_marker(text) else 46 if layout=='sequence' else 32 if profile.get('paragraph_markers') and len(points)>1 else 0
            width=copy_box['w']-inset-12
            lines=wrap_text(text,width,font);height=len(lines)*line
            if height>copy_box['h']:
                issues.append('单项内容高于可用区域，需拆分或精简并审核')
            if y+height>copy_box['y']+copy_box['h'] and pages[-1]:
                pages.append([]);y=copy_box['y']
            node={'id':i,'text':text,'lines':lines,'x':copy_box['x']+inset,'y':y,'w':width,'h':height,'page':len(pages)-1}
            if inset:node.update(marker='number' if layout=='sequence' else 'dot',marker_rule='P12' if profile.get('paragraph_markers') else None)
            nodes.append(node);pages[-1].append(i);y+=height+gap
    if layout=='comparison':
        pages=[[]];y=copy_box['y'];page=0
        for row in sorted({n['pair_row'] for n in nodes}):
            pair=[n for n in nodes if n['pair_row']==row];height=max(n['h'] for n in pair)
            if y+height>copy_box['y']+copy_box['h'] and pages[-1]:
                pages.append([]);page+=1;y=copy_box['y']
            if height>copy_box['h']:issues.append('比较项高于可用区域，需重组后审核')
            for node in pair:node['y']=y;node['page']=page;pages[-1].append(node['id'])
            y+=height+gap
    for node in nodes:
        if node['x']<box['x'] or node['x']+node['w']>box['x']+box['w']+.1 or node['y']+node['h']>box['y']+box['h']+.1:
            issues.append('正文存在区域越界')
        if any(font.getlength(line_text)>node['w']+.1 for line_text in node['lines']):issues.append('正文行宽超出区域')
    return {'kind':layout,'fallbacks':fallbacks,'box':box,'copy_box':copy_box,'image':image,'nodes':nodes,'pages':pages,'font_size':size,'line_height':leading,'group_gap':gap,'issues':list(dict.fromkeys(issues)),'split_review_required':len(pages)>1}


def infer_facts(scene,profile):
    text=' '.join([scene.get('title','')]+[point_text(p) for p in scene.get('points',[])])
    facts={'teacher_led':True,'needs_comparison':False,'needs_relationship':False,'needs_process':False,'needs_detail':False,'visual_primary':False,'visual_supporting':bool(scene.get('figure')),'continuing_visual_task':False,'visual_task_complete':None,'teacher_transition':False,'new_visual_task':False,'first_presenter_appearance':bool(scene.get('start')==0),'presenter_defect_verified':False,'relevant_full_content':bool(scene.get('points') or scene.get('figure')),'fullscreen_available':True,'style_allows_inset':bool(profile.get('style_allows_inset')),'inset_clear':True,'locked':False}
    evidence=[];uncertain=[];relation='plain'
    patterns=[('needs_comparison',r'对照|比较|区别|差异|上行.*下行|相同输入|两种.*不同'),('needs_process',r'步骤|流程|完整过程|先后|依次|第一步|第二步'),('needs_relationship',r'关系|结构关系|连接示意|层级|本质.*职能|已知.*求|传感器.*中间变换'),('needs_detail',r'公式|方程|传递函数|频率响应函数|数学模型|频率特性|曲线')]
    for key,pattern in patterns:
        match=re.search(pattern,text)
        if match:
            facts[key]=True;evidence.append({'feature':key,'source':'text_heuristic','clue':match.group(),'certainty':'候选线索，需核对实际阅读任务'})
    figure=scene.get('figure')
    if figure and not re.fullmatch(r'[XJ]/\d+/\d+',str(figure)):
        facts['needs_detail']=True;evidence.append({'feature':'needs_detail','source':'provided_formula','clue':str(figure),'certainty':'输入含公式，未新增数值'})
    if facts['needs_comparison']:relation='comparison'
    elif facts['needs_process']:relation='sequence'
    elif facts['needs_relationship']:relation='hierarchy'
    elif '分类' in text or '类型' in text:relation='classification'
    if figure:uncertain.append('配图主次及标注可读性尚未由视觉模型判定；本轮先用原图对应与文字线索')
    if evidence:uncertain.append('文字线索只提供候选阅读任务，需核对是否确有比较、关系或细节阅读要求')
    if not evidence:uncertain.append('未发现强关系线索，按讲师主导生成候选；不代表已理解完整语义')
    facts['relation']=relation
    side=layout_body(scene,'side',relation,profile)
    facts['side_legible']=not side['issues'] and len(side['pages'])==1
    evidence.append({'feature':'side_legible','source':'font_measurement','clue':{'font_size':side['font_size'],'pages':len(side['pages']),'issues':side['issues']},'certainty':'仅检验文字容量，不证明图片细节可读'})
    return facts,evidence,uncertain


class PlanningEngine:
    def __init__(self,semantic=None,layout=None,*,directory=None):
        if semantic is None and layout is None:
            baseline=approved_baseline(directory if directory is not None else ROOT/'拾璟数据/制作项目_v1') or {}
            catalogs=baseline.get('catalogs',{})
            approved_ids={r['id'] for r in baseline.get('active_rules',[]) if isinstance(r,dict) and 'id' in r}
            def active_catalog(key):
                catalog=catalogs.get(key,{})
                return {**catalog,'rules':[r for r in catalog.get('rules',[]) if r.get('id') in approved_ids]}
            semantic,layout=active_catalog('semantic'),active_catalog('layout')
        self.semantic=semantic if semantic is not None else {'rules':[]}
        self.layout=layout if layout is not None else {'rules':[]}
        self.catalog={r['id']:r for r in self.semantic['rules']+self.layout['rules']}
        self.policy_hash=digest({'semantic':self.semantic,'layout':self.layout})

    def evaluate(self,scene,profile=None,facts=None,overrides=None,trial=True,rule_states=None):
        if type(trial) is not bool or (facts is not None and not isinstance(facts,dict)) or (overrides is not None and (not isinstance(overrides,list) or len(overrides)>32)):
            raise ValueError('试验开关、条件或覆盖设置格式无效')
        scene=clean_scene(scene);profile={**copy.deepcopy(PROFILE),**copy.deepcopy(profile or {})}
        if not isinstance(scene['title'],str) or not scene['title'] or len(scene['title'])>80 or not isinstance(scene['points'],list) or len(scene['points'])>24 or sum(len(point_text(p)) for p in scene['points'])>5000:
            raise ValueError('请输入标题及不超过24条、合计不超过五千字的正文要点')
        inferred,feature_evidence,uncertain=infer_facts(scene,profile)
        for key,value in (facts or {}).items():
            if key in BOOL_FACTS:
                if value is not None and type(value) is not bool:raise ValueError('条件应为是、否或待核对：'+key)
                inferred[key]=value;feature_evidence.append({'feature':key,'source':'explicit_fact_input','clue':value,'certainty':'输入声明，需保留核对来源'})
            elif key=='current_mode':
                if value not in MODE_LABEL:raise ValueError('当前画面类型无效')
                inferred[key]=value
            elif key=='relation':
                if value not in {'plain','comparison','sequence','hierarchy','classification'}:raise ValueError('正文关系类型无效')
                inferred[key]=value
        if any(key in (facts or {}) for key in ('teacher_led','needs_comparison','needs_relationship','needs_process','needs_detail','visual_primary')):
            uncertain=[s for s in uncertain if not s.startswith('未发现强关系线索') and not s.startswith('文字线索只提供')]
        if any(key in (facts or {}) for key in ('visual_primary','visual_supporting')):
            uncertain=[s for s in uncertain if not s.startswith('配图主次及标注')]
            if scene.get('figure'):uncertain.append('配图主次按本次明确输入处理，标注细节仍需结合原图核对')
        f=inferred;hits=[];blockers=[];notes=[];states=rule_states or {}
        def hit(rid,reason):
            state=states.get(rid,{})
            if state.get('status')=='disabled':notes.append(rid+'已停用，本次未采用');return False
            if state.get('binding_changed'):blockers.append(rid+'内容已变更，执行映射需重新核对');return False
            if rid not in self.catalog:return False
            rule=self.catalog[rid]
            knowledge=state.get('knowledge_status',rule.get('knowledge_status','pending_user_review'))
            hits.append({'id':rid,'title':rule['title'],'reason':reason,'knowledge_status':knowledge,'library_version':state.get('version'),'scope':'general','source_evidence':rule.get('evidence',[]),'document_section':rule.get('source_section')})
            if not trial and knowledge!='user_confirmed' and state.get('status')!='confirmed':blockers.append(rid+'尚为候选，不能作为正式制作已批准规则')
            return True
        mode=None
        defect=bool(f.get('presenter_defect_verified'))
        if defect:
            if not f.get('relevant_full_content') or not f.get('fullscreen_available'):
                blockers.append('已核实讲师画面异常，但缺少相关全屏内容或必选底板')
            elif hit('G11','已核实的讲师画面异常优先由相关全屏覆盖，人物小窗同步隐藏'):
                mode='full'
                if f.get('locked'):blockers.append('影响已锁定画面，请先解锁')
        if mode is None and f.get('continuing_visual_task') and f.get('current_mode')=='full' and f.get('visual_task_complete') is not True:
            if f.get('new_visual_task'):blockers.append('输入同时声明视觉任务继续与新任务开始，请核对边界')
            if hit('G04','当前视觉任务仍未完成，保持完整上下文'):mode='full'
        if mode is None and any(f.get(k) for k in ('needs_comparison','needs_relationship','needs_process','needs_detail')):
            if hit('G02','当前输入要求比较、关系、过程或细节阅读'):mode='full'
        if mode is None and f.get('visual_primary'):
            if hit('G03','视觉素材本身承担主要学习任务，字数不单独决定画面'):mode='full'
        if mode is None and f.get('visual_task_complete') and f.get('teacher_transition'):
            if hit('G05','原视觉任务已结束，后续转由讲师解释或承接'):mode='side' if scene['points'] or f.get('visual_supporting') else 'presenter'
        if mode is None and f.get('teacher_led') and f.get('side_legible') and not f.get('visual_primary') and not any(f.get(k) for k in ('needs_comparison','needs_relationship','needs_process','needs_detail')):
            if hit('G01','讲师主导，辅助内容在侧板文字区可清楚承载'):mode='side' if scene['points'] or scene.get('figure') else 'presenter'
        if mode is None and not f.get('side_legible'):
            if hit('G02','测量显示侧板不能完整承载，试排全屏并复核原意'):mode='full'
        chosen_override=None;applicable=[]
        for item in overrides or []:
            if item.get('scope') not in RANK or item.get('mode') not in MODE_LABEL:raise ValueError('覆盖设置的层级或画面类型无效')
            if item.get('enabled',True) is not True:continue
            scope=item['scope'];key=str(item.get('scope_key',''))
            if scope in {'project','manual'} and key!=profile['project']:continue
            if scope=='style' and key!=profile.get('style'):continue
            when=item.get('when',{})
            if not isinstance(when,dict) or any(k not in BOOL_FACTS for k in when):raise ValueError('覆盖条件只能使用已支持的明确条件')
            if all(f.get(k)==v for k,v in when.items()):applicable.append(item)
        if applicable:
            rank=max(RANK[x['scope']] for x in applicable)
            top=[x for x in applicable if RANK[x['scope']]==rank]
            if len({x['mode'] for x in top})>1:blockers.append('同优先级覆盖规则冲突，需先处理')
            else:
                chosen_override=top[0];mode=chosen_override['mode']
                notes.append('采用'+{'manual':'人工明确修改','project':'项目样片','style':'风格/课程','general':'通用'}[chosen_override['scope']]+'覆盖')
                if defect and mode!='full':blockers.append('覆盖选择仍露出已核实的讲师异常，需明确处理画面问题')
        if mode is None:
            blockers.append('可用条件不足或相关规则已停用，无法确定画面类型')
        if mode=='full' and not f.get('fullscreen_available'):blockers.append('缺少必选全屏底板，不能继续生成')
        if f.get('locked'):blockers.append('画面已锁定，本次仅提供建议；应用改动前需解锁')
        marker_enabled=bool(mode and mode!='presenter' and len(scene['points'])>1 and 'P12' in self.catalog and hit('P12','各独立要点段首添加图形标记，预留缩进并检查安全框'))
        profile['paragraph_markers']=marker_enabled
        body=layout_body(scene,mode,f['relation'],profile) if mode else None
        if body:
            blockers.extend(body['issues'])
            if body['split_review_required']:uncertain.append('正文需分成多页，是否保持原意需审核；未静默缩小字号')
            if f.get('side_legible') and mode=='side' and (body['issues'] or body['split_review_required']):
                blockers.append('声明的侧板可读性与实际测量冲突，请核对')
        if mode:hit('G08','根据当前阅读任务与容量判定，没有按定义/总结等标签固定套版')
        if mode and f.get('relation') in {'sequence','hierarchy','comparison','classification'}:hit('G06','生成逐项建立顺序；精确入点待与提炼后要点对齐，不均分口播时间')
        inset=mode=='full' and bool(f.get('style_allows_inset')) and bool(f.get('inset_clear')) and not defect
        if inset:hit('G07','项目允许且未遮挡内容，可保留人物小窗')
        namebar={'required':False,'action':'none','status':'not_applicable'}
        if f.get('first_presenter_appearance'):
            hit('G10','首个正式讲师出镜段，先检查提供的人名条是否已有姓名')
            bar=profile.get('namebar',{});teacher=profile.get('instructor',{})
            namebar={'required':True,'action':'none','status':'needs_information'}
            if bar.get('role')=='project_namebar' and bar.get('contains_name_verified') is True:
                namebar.update(action='reuse_provided_asset',status='ready',asset=bar.get('path'),full_canvas=bar.get('full_canvas',True),name_source='provided_namebar')
            elif teacher.get('verified') is True and str(teacher.get('name','')).strip():
                namebar.update(action='render_text',status='ready',name=str(teacher['name']).strip(),unit=str(teacher.get('unit','')),title=str(teacher.get('title','')),name_source='user_provided')
                for role in ('name','detail'):
                    px=(profile.get('namebar_sizes') or {}).get(role)
                    if not px:
                        from production_visual_profile import record_fallback
                        px=record_fallback(namebar,'namebar.'+role+'.size',profile['body_font_size'],'姓名条缺项目字号，预览继承当前正文字号')
                    namebar[role+'_font_size']=px
            else:blockers.append('提供的人名条尚无可复用姓名，需用户提供讲师姓名；样片和PPT姓名仅作线索')
            if mode=='full':blockers.append('开场当前为全屏，需安排首次讲师出镜与人名条或明确开场例外')
            namebar['timing']='首次稳定出镜后按模板留足阅读时间；尚未生成精确退出时刻'
        if mode:hit('G09','使用输入片段的语义边界提出画面方案；本轮未自动检测新语义切点')
        for rid in ['P01','P02','P03','P04','P05','P06','P07','P08','P09','P10']:
            if mode and mode!='presenter':hit(rid,'正文按当前项目基准试排；检查结果见版面计划')
        if not 1.2<=float(profile['line_height'])<=1.4:notes.append('使用所选正文行距，未将文章建议1.2—1.4倍当作硬阈值')
        return {'kind':'conditional_trial_plan','trial':bool(trial),'scene':scene,'mode':mode,'mode_label':MODE_LABEL.get(mode,'待处理'),'features':f,'feature_evidence':feature_evidence,'rule_trace':hits,'override':chosen_override,'overridden':applicable,'layout':body,'paragraph_markers_enabled':marker_enabled,'presenter_inset':inset,'namebar':namebar,'title_style_locked':True,'blockers':list(dict.fromkeys(blockers)),'review_notes':list(dict.fromkeys(uncertain)),'notes':notes,'policy_hash':self.policy_hash,'formal_design_approved':False,'formal_sample_generated':False,'precise_reveal_timing_generated':False,'autonomous_semantic_model_used':False,'autonomous_defect_detection_used':False}


def plan_defect_coverages(scenes,findings):
    """Map reviewed source discontinuities to existing semantic segment boundaries."""
    plans=[]
    for finding in findings:
        if finding.get('verified') is not True:
            plans.append({'finding':finding,'status':'unverified_not_used','mapped_ranges':[]});continue
        if finding.get('kind')=='cut_boundary':
            moment=float(finding['output_time']);course=finding.get('course')
            if course not in {'X','J'} or not math.isfinite(moment) or moment<0:raise ValueError('删剪接口位置无效')
            if course not in {s.get('course') for s in scenes}:
                plans.append({'finding':finding,'status':'not_in_selected_course','mapped_ranges':[]});continue
            affected=[s for s in scenes if s.get('course')==course and float(s['start'])-1e-5<=moment<=float(s['end'])+1e-5]
            if not affected:raise ValueError('删剪接口不在当前课节范围内')
            plans.append({'finding':finding,'status':'coverage_planned','mapped_ranges':[[moment,moment]],'cover_start':min(s['start'] for s in affected),'cover_end':max(s['end'] for s in affected),'scene_ids':[s['id'] for s in affected],'hide_presenter_inset':True,'boundary_source':'现有分段边界；经输入确认的删剪接口','source_audio_changed':False});continue
        if finding.get('source_id') not in {'C9549','C9552'}:raise ValueError('目前只支持两节课已选主机位的源时间问题记录')
        expected_course='X' if finding['source_id']=='C9549' else 'J'
        if expected_course not in {s.get('course') for s in scenes}:
            plans.append({'finding':finding,'status':'not_in_selected_course','mapped_ranges':[]});continue
        begin=float(finding['start']);end=float(finding['end'])
        if not math.isfinite(begin) or not math.isfinite(end) or begin<0 or end<=begin:raise ValueError('异常源时间范围无效')
        mapped=[];affected=[]
        for scene in scenes:
            expected='C9549' if scene.get('course')=='X' else 'C9552'
            if finding.get('source_id')!=expected:continue
            cursor=float(scene['start'])
            for span in scene.get('source_kept_spans',[]):
                a=float(span['source_start']);b=float(span['source_end']);lo=max(begin,a);hi=min(end,b)
                if lo<hi:
                    mapped.append([cursor+lo-a,cursor+hi-a]);affected.append(scene)
                cursor+=b-a
        if not affected:
            plans.append({'finding':finding,'status':'not_in_retained_material','mapped_ranges':[]});continue
        start=min(float(s['start']) for s in affected);stop=max(float(s['end']) for s in affected)
        plans.append({'finding':finding,'status':'coverage_planned','mapped_ranges':mapped,'cover_start':start,'cover_end':stop,'scene_ids':list(dict.fromkeys(s['id'] for s in affected)),'hide_presenter_inset':True,'boundary_source':'现有口播对应分段，非新模型自动检测','source_audio_changed':False})
    return plans


def render_plan_svg(result,page=0):
    if result.get('mode')=='layered':
        from production_layered_design import render_svg
        return render_svg(result)
    from production_visual_profile import side_box,title_geometry
    scene=result['scene'];mode=result['mode'];layout=result.get('layout');parts=['<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080"><rect width="1920" height="1080" fill="#edf4f8"/>']
    sid=str(scene.get('id','custom'));urls=dict(result.get('asset_urls',{}));project_media=result.get('project_media')
    if not project_media:
        if re.fullmatch(r'[XJ]-S\d{2}',sid) or urls:urls.setdefault('portrait',f'/api/decision-assets/portrait/{sid}')
        urls.setdefault('full','/api/decision-assets/full/plate');urls.setdefault('side','/api/decision-assets/side/plate')
    if mode in {'presenter','side'} and urls.get('portrait'):parts.append(f'<image href="{escape(urls["portrait"])}" width="1920" height="1080"/>')
    elif mode in {'presenter','side'} and result.get('premiere_finishing'):
        if urls.get('person_background'):
            parts.append(f'<image href="{escape(urls["person_background"])}" width="1920" height="1080"/>')
        parts.append('<rect x="1230" y="425" width="530" height="70" rx="12" fill="#edf4f8" fill-opacity=".95"/>'
                     '<text x="1495" y="470" text-anchor="middle" font-size="32" fill="#23354b" font-family="Course,sans-serif">讲师 · Premiere 后期构图</text>')
    elif mode in {'presenter','side'}:
        parts.append('<rect x="1210" y="330" width="480" height="750" rx="120" fill="#c8dce6"/><circle cx="1450" cy="280" r="104" fill="#a7c3d0"/><text x="1450" y="680" text-anchor="middle" font-size="32" fill="#51788e" font-family="Course,sans-serif">人物区域（条件示意）</text>')
    elif mode=='full' and urls.get('full'):parts.append(f'<image href="{escape(urls["full"])}" width="1920" height="1080"/>')
    if mode=='side' and urls.get('side'):
        x,y,w,h=side_box(result)
        parts.append(f'<image href="{escape(urls["side"])}" x="{x}" y="{y}" width="{w}" height="{h}"/>')
    if mode not in MODE_LABEL:return ''.join(parts)+'</svg>'
    if mode!='presenter':
        title=title_geometry(result);x,y,w,h=(title[k] for k in ('x','y','w','h'))
        style=f'{title["css"]};font-size:{title["size"]}px'
        if marker:=title.get('marker'):
            parts.append(f'<rect x="{marker["x"]}" y="{marker["y"]}" width="{marker["w"]}" height="{marker["h"]}" fill="{marker["color"]}"/>')
        parts.append(f'<foreignObject data-element="title" x="{x}" y="{y}" width="{w}" height="{h}"><div xmlns="http://www.w3.org/1999/xhtml" style="font-family:CourseTitle,Course,\'Noto Sans SC\',sans-serif"><h1 class="decision-title" style="{style}">{escape(scene["title"])}</h1></div></foreignObject>')
        # ppt_editable_objects may draw a de-texted underlay (glyphs cleared); text-bearing PNG must not ghost.
        if layout['image']:
            b=layout['image']
            if result.get('formula'):
                from formula_markup import html as formula_html
                parts.append(f'<foreignObject data-element="figure" x="{b["x"]}" y="{b["y"]}" width="{b["w"]}" height="{b["h"]}"><div xmlns="http://www.w3.org/1999/xhtml" style="height:100%">'+formula_html(result['formula'])+'</div></foreignObject>')
            elif urls.get('figure') or (not project_media and urls.get('portrait') and not result.get('figure_missing') and scene.get('figure') and re.fullmatch(r'[XJ]/\d+/\d+',str(scene['figure']))):
                parts.append(f'<image data-element="figure" href="{escape(urls.get("figure",f"/api/decision-assets/figure/{sid}"))}" x="{b["x"]}" y="{b["y"]}" width="{b["w"]}" height="{b["h"]}" preserveAspectRatio="xMidYMid meet"/>')
            else:parts.append(f'<foreignObject x="{b["x"]}" y="{b["y"]}" width="{b["w"]}" height="{b["h"]}"><div xmlns="http://www.w3.org/1999/xhtml" style="font:52px Course,sans-serif;color:#153e7a;display:flex;align-items:center;justify-content:center;height:100%">{escape(str(scene.get("figure","")))}</div></foreignObject>')
        for decoration in layout.get('decorations',[]):
            parts.append(f'<rect x="{decoration["x"]}" y="{decoration["y"]}" width="{decoration["w"]}" height="{decoration["h"]}" fill="{decoration["fill"]}"/>')
        from body_markup import node_svg
        for node in layout['nodes']:
            if node['page']!=page:continue
            parts.append(f'<g class="body-item" data-body-id="{node["id"]}">'+node_svg(node,layout)+'</g>')
    namebar=result.get('namebar',{})
    if namebar.get('status')=='ready' and namebar['action']=='render_text':
        from namebar_markup import svg as namebar_svg
        parts.append(namebar_svg(namebar))
    elif namebar.get('status')=='ready' and namebar['action']=='reuse_provided_asset' and (urls.get('namebar') or not project_media):
        from namebar_markup import asset_box
        x,y,w,h=asset_box(namebar.get('full_canvas'),namebar.get('asset_box'))
        parts.append(f'<image href="{escape(urls.get("namebar","/api/decision-assets/namebar/current"))}" x="{x}" y="{y}" width="{w}" height="{h}" preserveAspectRatio="xMidYMid meet"/>')
    if result.get('presenter_inset') and urls.get('portrait'):
        parts.append(f'<defs><clipPath id="presenter-inset"><circle cx="1660" cy="929" r="76"/></clipPath></defs><image clip-path="url(#presenter-inset)" href="{escape(urls["portrait"])}" x="1215" y="875" width="600" height="337.5"/>')
    return ''.join(parts)+'</svg>'

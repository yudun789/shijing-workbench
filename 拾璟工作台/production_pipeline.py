"""Course stages, shared by the UI and the persistent local queue."""
import copy,difflib,json,math,re,subprocess,sys,time,zipfile
from pathlib import Path
from core import ROOT,MEDIA_BIN,within
from decision_engine import PlanningEngine,point_text,wrap_text,digest,render_plan_svg
from decision_service import write_json
from rule_execution import safe_layout,anchor_points
from production_store import uid,now,scene_signature,current_design_signature
from production_libraries import LIBRARY_ROLES
from production_media import probe,run,document,detect_region,cut_candidates,text_differences,kept_spans,sha,fingerprint,audition,sync_offset
from semantic_layout_feedback import ParagraphFont,font_at,part_font,validate_layout
from course_fonts import font_signature,part_font_role

def material_issues(d,l,allow_recordings=False):
    from production_workflow import REQUIRED_MATERIALS,recording_groups
    missing=[]
    for role,label in REQUIRED_MATERIALS.items():
        if not d['shared'].get(role):missing.append('缺少必选素材：'+label)
    groups=recording_groups(l) if allow_recordings else []
    if not l['assets'].get('main_video') and not groups:missing.append('缺少正机位人物视频')
    for g in groups:
        for path in (g.get('main'),g.get('side'),g.get('audio')):
            if path and not Path(path).is_file():missing.append('录制素材不存在：'+Path(path).name)
    inputs=[a for assets in (d['shared'],l['assets']) for role,a in assets.items() if role not in LIBRARY_ROLES]
    for a in [*inputs,*(d.get('font_roles',{}).values())]:
        if isinstance(a,dict) and a.get('path'):
            if not (Path(a['path']).is_dir() if a.get('is_directory') else Path(a['path']).is_file()):missing.append('文件不存在：'+a['path'])
            elif a.get('fingerprint') and a['fingerprint']!=fingerprint(a['path']):missing.append('素材内容变化，请重新关联：'+Path(a['path']).name)
    return list(dict.fromkeys(missing))
def validate_scene(d,s,explain_image=False):
    from production_visual_profile import geometry_issues,scrub_image_geometry_blockers
    plan=s['plan']
    if plan.get('mode')=='layered':
        from production_layered_design import validate_layers
        issues=validate_layers(d,plan['layers'])
        for layer in plan['layers']:
            if layer.get('path') and not Path(layer['path']).is_file():
                issues.append('图层素材已不存在，请重新关联')
        return list(dict.fromkeys(issues))
    issues=list(scrub_image_geometry_blockers(plan))
    if plan.get('background_choices'):
        from production_background_variants import asset
        roles=['full'] if plan['mode']=='full' else ['side','person_background'] if plan['mode']=='side' else ['person_background']
        for role in roles:
            if role not in plan['background_choices']:continue
            try:asset(d,plan,role)
            except ValueError as exc:issues.append(str(exc))
    if not d['typography'].get('confirmed'):issues.append('项目样片字号基准尚未确认')
    elif plan.get('layout'):
        roles=d['typography']['roles'];mode=plan['mode']
        if plan.get('title_font_size')!=roles.get(mode+'.title'):issues.append('标题字号未使用当前样片层级基准，请重新应用字号')
        ppt_objects=(plan.get('layout') or {}).get('kind')=='ppt_editable_objects'
        for n in plan['layout']['nodes']:
            if ppt_objects or n.get('manual_font_size'):
                pass
            elif n.get('font_size')!=roles.get(mode+'.'+n.get('text_role','body')):issues.append('正文字号偏离样片对应层级')
            for part in n.get('parts') or []:
                if ppt_objects or n.get('manual_font_size'):continue
                role='label' if part_font_role(part)=='emphasis' else 'body'
                if part['font_size']!=roles.get(mode+'.'+role):issues.append('分层文字字号偏离样片基准')
    issues+=geometry_issues(plan,explain_image=explain_image,project=d)
    if plan.get('figure_path'):
        path=Path(plan['figure_path'])
        if not path.is_file():issues.append('配图文件已不存在')
        elif plan.get('figure_identity') and fingerprint(path)!=plan['figure_identity']:issues.append('配图文件内容变化，请重新关联审核')
    chart=plan.get('figure_typography')
    if chart and plan.get('layout'):
        box=plan['layout'].get('image') or {}
        if box.get('w')!=chart['width'] or box.get('h')!=chart['height']:issues.append('P11：生成图表需保持原始尺寸，缩放会改变约定字号')
    if plan.get('formula') and plan['mode'] in {'side','full'}:
        formula=plan['formula'];box=plan['layout'].get('image') or {}
        if formula['font_size']!=d['typography']['roles'][plan['mode']+'.body']:issues.append('P11：公式文字须采用对应正文层级字号')
        if len(formula.get('lines',[]))*formula['font_size']*1.3>box.get('h',0):issues.append('公式超出图示区域，请调整文字框，不能缩小字号')
    if plan['mode'] in {'side','full'}:
        from production_visual_profile import profile
        visual=profile(d)
        if visual:
            from production_agent_policy import active
            titles=visual.get('titles') or {}
            expected_title=titles.get(plan['mode'])
            if visual.get('title_theme')=='project_sample' and not expected_title:
                label='侧板' if plan['mode']=='side' else '全屏'
                if not active(d):issues.append(f'本项目尚未确认{label}标题样式，请在项目规则中核对')
            elif plan.get('title_theme')!=visual['title_theme'] or (expected_title and plan.get('sample_title')!=expected_title):
                issues.append('当前画面标题与本项目样片样式不符，请重新生成')
    from production_agent_policy import active
    if not active(d) and plan.get('namebar',{}).get('required') and plan['namebar']['status']!='ready':
        issues.append('开场缺少已核实讲师姓名或人名条')
    bar=plan.get('namebar',{})
    if bar.get('video'):
        asset=d['shared'].get('namebar') or {}
        if not asset.get('contains_name_verified') or asset['path']!=bar['video']['path']:
            issues.append('视频人名条已更换，请重新核对素材并刷新开场画面')
    if bar.get('required') and plan['mode']=='full' and not plan.get('presenter_inset'):issues.append('开场需安排讲师与人名条，当前全屏看不到讲师')
    if bar.get('status')=='ready' and bar.get('action')=='render_text':
        roles=d['typography']['roles']
        if not {'namebar.name','namebar.detail'}.issubset(roles) or bar.get('name_font_size')!=roles.get('namebar.name') or bar.get('detail_font_size')!=roles.get('namebar.detail'):issues.append('人名条字号未使用样片对应层级')
        else:
            if font_at(bar['name_font_size'],700).getlength(bar['name'])>360:issues.append('人名条姓名超出固定文字框，请使用合适的人名条素材或修订基准框')
            detail=' '.join(t for t in [bar.get('unit'),bar.get('title')] if t)
            if font_at(bar['detail_font_size'],550).getlength(detail)>890:issues.append('人名条单位职称过长，请精简显示内容')
    return list(dict.fromkeys(issues))
def parse_instruction(text,s,selected_ids=None):
    text=str(text).strip();patch={}
    # Text replacement takes precedence over words inside the replacement value.
    replacement=re.fullmatch(r'第\s*(\d+)\s*(?:项|条|段)(?:文字)?改为[：:]?\s*(.+)',text,re.S)
    if replacement:return {'text':{'id':int(replacement[1])-1,'value':replacement[2]}}
    if re.search(r'不要|不需要|不用|别改|别动',text):raise ValueError('请直接描述要达到的结果，例如“字间距增加1像素”；否定式指令暂不自动执行')
    from text_editing import paragraph_instruction
    paragraph=paragraph_instruction(text,s,selected_ids)
    if paragraph:return paragraph
    mode=re.fullmatch(r'(?:请)?(?:改为|改成|换成|切换为|切到|使用|仅显示|只显示)?\s*(全屏|侧板|人物|讲师|仅讲师)[。！!\s]*',text)
    if mode:patch['mode']={'全屏':'full','侧板':'side','人物':'presenter','讲师':'presenter','仅讲师':'presenter'}[mode[1]]
    match=re.search(r'第\s*(\d+)\s*(?:项|条).*?(上移|下移|左移|右移)\s*(\d+(?:\.\d+)?)',text)
    if match:
        i=int(match[1])-1;node=next((n for n in s['plan']['layout']['nodes'] if n['id']==i),None)
        if node is None:raise ValueError('找不到该分点')
        axis='y' if match[2] in {'上移','下移'} else 'x';sign=-1 if match[2] in {'上移','左移'} else 1
        patch['node']={'id':i,axis:node[axis]+sign*float(match[3])}
    match=re.fullmatch(r'第\s*(\d+)\s*(?:项|条)(?:文字)?改为[：:]?\s*(.+)',text)
    if match:patch['text']={'id':int(match[1])-1,'value':match[2]}
    if not patch:raise ValueError('可描述“正文字间距大一点”“选中的段落左对齐”“段间距增加8像素”“第2项上移20像素”；未识别的要求不会自动修改')
    return patch
def typography_plan(plan,typography):
    p=copy.deepcopy(plan);roles=typography.get('roles',{});mode=p['mode'];layout=p.get('layout')
    signature=font_signature()
    if signature:p['font_signature']=signature
    if not typography.get('confirmed'):
        message='P11：项目样片对应层级字号尚未确认，禁止正式导出'
        if message not in p['blockers']:p['blockers'].append(message)
        return p
    old_issues=(layout or {}).get('issues',[])
    p['blockers']=[b for b in p['blockers'] if b not in old_issues and b!='P11：项目样片对应层级字号尚未确认，禁止正式导出']
    p['typography']={'roles':roles,'strict':True}
    if not any(r['id']=='P11' for r in p.get('rule_trace',[])):
        p.setdefault('rule_trace',[]).append({'id':'P11','title':'严格采用项目样片对应层级字号','reason':'采用用户已确认的项目字号表，预览与导出使用同一映射','knowledge_status':'user_confirmed','scope':'general'})
    if mode=='presenter':return p
    if mode not in {'side','full'}:
        message='画面类型待核对，请选择人物、侧板或全屏'
        if message not in p['blockers']:p['blockers'].append(message)
        return p
    p['title_font_size']=roles[mode+'.title']
    if p.get('formula') and layout and layout.get('image'):
        p['formula']['font_size']=roles[mode+'.body'];p['formula']['lines']=wrap_text(p['formula']['text'],layout['image']['w'],font_at(p['formula']['font_size'],550))
    if not layout:return p
    size=roles[mode+'.body'];layout['font_size']=size
    from paragraph_markers import ensure
    ensure(p)
    # PPT replica pages already carry shape-aligned boxes/fonts; rewrapping with project
    # body size would desync text from the de-texted underlay panels.
    if layout.get('kind')=='ppt_editable_objects':
        p['paragraph_markers_enabled']=False
        from production_visual_profile import layout_for_validation,recorded_blockers
        layout['issues']=validate_layout(layout_for_validation(p));p['blockers']=recorded_blockers(p)+layout['issues'];return p
    from text_editing import pretty_wrap
    wrap=pretty_wrap if layout.get('typography_polish') else wrap_text
    for n in layout['nodes']:
        role='caption' if layout['kind']=='image_caption' else 'body';n['text_role']=role
        if not n.get('manual_font_size'):n['font_size']=roles[mode+'.'+role]
        leading=n.get('line_height',layout['line_height']);spacing=n.get('letter_spacing',0)
        if n.get('parts'):
            y=0
            for part in n['parts']:
                role='label' if part_font_role(part)=='emphasis' else 'body';part['font_size']=roles[mode+'.'+role]
                original=part.setdefault('text',''.join(part['lines']));part['lines']=wrap(original,part['w'],part_font(part,spacing))
                part['y']=y;part['h']=len(part['lines'])*part['font_size']*leading;y+=part['h']
            n['h']=y if 'line_height' in n else max(n['h'],y)
        else:n['lines']=wrap(n['text'],n['w'],ParagraphFont(n,n['font_size']));n['h']=len(n['lines'])*n['font_size']*leading
    from production_visual_profile import layout_for_validation,recorded_blockers
    layout['issues']=validate_layout(layout_for_validation(p));p['blockers']=recorded_blockers(p)+layout['issues'];return p
def edit_scene(d,s,patch):
    plan=s['plan']
    mode_changed='mode' in patch and patch['mode']!=plan['mode']
    if 'font_size' in patch:raise ValueError('请用精修里的字号控件调整选中文字，不能改整页字号基准')
    if 'title' in patch:
        title=str(patch['title']).strip()
        if not title or len(title)>80:raise ValueError('标题须为一至八十字')
        plan['scene']['title']=title
    if mode_changed:
        if patch['mode'] not in {'full','side','presenter'}:raise ValueError('画面类型无效')
        from production_rules import project_engine,project_profile
        engine,states=project_engine(d)
        prior=plan;plan=engine.evaluate(plan['scene'],project_profile(d),plan['features'],[{'scope':'manual','scope_key':d['name'],'mode':patch['mode']}],rule_states=states);plan['layout']=safe_layout(plan) if plan['layout'] else None
        plan['blockers']=[b for b in plan['blockers'] if b!='可用条件不足或相关规则已停用，无法确定画面类型']
        plan['blockers']+=[b for b in prior.get('blockers',[]) if any(t in b for t in ['引用','语义判断待核'])]
        for key in ('figure_path','figure_identity','figure_typography','formula','asset_urls','reveal_timing','namebar','namebar_path','background_choices'):
            if key in prior:plan[key]=copy.deepcopy(prior[key])
    if 'text' in patch:
        change=patch['text'];n=next(n for n in plan['layout']['nodes'] if n['id']==int(change['id']));text=str(change['value']).strip()
        if not text or len(text)>500:raise ValueError('正文为空或过长')
        if text!=n['text']:n.update(text=text,parts=None,emphasis_prefix='');plan['scene']['points'][n['id']]=text
    if 'point_time' in patch:
        timing=plan.get('reveal_timing')
        if not timing:raise ValueError('当前画面没有逐项时机，请先生成设计稿')
        value=patch['point_time'];at=float(value['time'])
        if not math.isfinite(at) or not 0<=at<plan['scene']['end']-plan['scene']['start']:raise ValueError('出现时机须位于本段内')
        from production_timing import manual_source_time
        item=next(i for i in timing['items'] if i['point_id']==int(value['id']));item.update(reveal_at=at,status='user_set',user_source_time=manual_source_time(plan['scene'],at),method='用户明确指定出现时机')
        timing['unmatched_count']=sum(i['reveal_at'] is None for i in timing['items'])
        if not timing['unmatched_count']:plan['blockers']=[b for b in plan['blockers'] if '未找到口播锚点' not in b]
    if 'node' in patch:
        v=patch['node'];n=next(n for n in plan['layout']['nodes'] if n['id']==int(v['id']))
        for k in ('x','y','w'):
            if k in v:
                value=float(v[k])
                if not math.isfinite(value):raise ValueError('坐标无效')
                n[k]=value
    from text_editing import group_edit,style_edit
    if 'group' in patch:group_edit(plan,patch['group'])
    if 'text_style' in patch:style_edit(plan,patch['text_style'])
    if 'image' in patch and plan['layout'].get('image'):
        for k,v in patch['image'].items():
            if k in {'x','y','w','h'} and math.isfinite(float(v)):plan['layout']['image'][k]=float(v)
    if 'formula' in patch:
        value=str(patch['formula']).strip()
        if not plan.get('formula') or not value or len(value)>200:raise ValueError('公式须为已提供内容的一至二百字文本')
        plan['formula']['text']=value;plan['scene']['figure']=value
    plan['blockers']=[b for b in plan['blockers'] if not any(t in b for t in ['正文','行宽','配图超出','P11','新增配图'])]
    if plan['mode']=='presenter':
        plan['reveal_timing']={'items':[],'unmatched_count':0,'matched_count':0,'fps':30};plan['blockers']=[b for b in plan['blockers'] if '未找到口播锚点' not in b]
    plan=typography_plan(plan,d['typography'])
    if mode_changed:
        from production_visual_profile import profile,use_project_layout
        if profile(d):
            use_project_layout(d,{},plan,{})
            plan.pop('figure_path',None);plan.pop('figure_identity',None);plan.pop('formula',None)
            plan.get('asset_urls',{}).pop('figure',None)
    from production_visual_profile import layout_for_validation,recorded_blockers
    if plan.get('layout'):
        plan['layout']['issues']=validate_layout(layout_for_validation(plan,d))
        plan['blockers']=recorded_blockers(plan)+plan['layout']['issues']
    plan['blockers']=list(dict.fromkeys(plan['blockers']));s['plan']=plan

def document_fingerprints(lesson):
    assets=lesson.get('assets',{})
    return {role:fingerprint(assets[role]['path']) for role in ('script','ppt') if role in assets}


def recompute_script_differences(lesson):
    script=(lesson.get('documents') or {}).get('script')
    words=lesson.get('source_words',lesson.get('words',[]))
    audio=lesson.get('selected_audio') or {}
    if not script or not words:
        lesson.update(script_differences=[],script_diff_basis=None,script_diff_dirty=bool(script))
        return
    basis={'transcript_signature':digest(words),'av_offset':lesson.get('av_offset',0),
           'audio_path':audio.get('path'),'stream_index':audio.get('stream_index'),'channel':audio.get('channel'),
           'script_fingerprint':lesson.get('document_fingerprints',{}).get('script') or digest(script.get('text',''))}
    lesson.update(script_differences=text_differences(words,script.get('text','')),
                  script_diff_basis=basis,script_diff_dirty=False)


def execute_job(service,j):
    from course_fonts import using_project_font
    d=service.store.load(j['project_id'])
    from production_agent_policy import active,require_task
    require_task(d,j['kind'],j.get('options'))
    if not active(d):d=service.store.with_online_ai(d)
    with using_project_font(d):return _execute_job(service,j,d)
def _execute_job(service,j,d):
    l=service.store.lesson(d,j['lesson_id']) if j['lesson_id'] else None
    from production_workflow import require_main_audio
    audio_tasks={'agent_keying','prepare_editing','transcribe','cuts','rough_audio','rough_video','compose'}
    rendered_tasks={'sample','full','export','export_nle','premiere_produce','premiere_movie_retry'}
    output_tasks=rendered_tasks|{'export_pr'}
    style_tasks=output_tasks|{'design','semantic','compose'}
    kind=j['kind']
    premiere=kind in {'premiere_produce','premiere_movie_retry'}
    def frozen_output(project):
        if not premiere:return project['output']
        return {**project['output'],'fps':j['target_fps'],'fps_confirmed':True}
    if premiere:
        options=j.get('options') or {}
        confirmation=j.get('fps_confirmation') or {}
        if (j.get('target_fps') not in (25,30) or j.get('target_fps')!=options.get('fps')
                or options.get('fps_confirmed') is not True or j.get('fps_confirmed') is not True
                or not j.get('target_version') or j['target_version']!=options.get('target_version')
                or kind=='premiere_produce' and (confirmation.get('lesson_id')!=l['id']
                    or confirmation.get('target_version')!=j['target_version']
                    or confirmation.get('fps')!=j['target_fps'] or not confirmation.get('confirmed_at'))):
            raise ValueError('请重新确认本版工程的目标帧率')
        d={**d,'output':frozen_output(d)}
    review_only=kind=='design' and j['options'].get('review_only') is True
    from production_agent_policy import active
    from production_agent_flow import style_signature
    agent_design=active(d) and kind=='design' and not review_only
    if agent_design:
        from project_sample_rules import source_key
        if j.get('sample_rules_source') != source_key(d):
            raise ValueError('样片已变化，请重新排队生成设计稿')
    if kind in audio_tasks:require_main_audio(l)
    inputs=[*d['shared'].values(),*(d.get('font_roles') or {}).values()]
    if l:inputs.extend([*l.get('assets',{}).values(),l.get('selected_audio'),l.get('composition')])
    for asset in inputs:
        if isinstance(asset,dict) and asset.get('path'):service.store.owned_path(d['id'],asset['path'])
    from project_layout_rules import generation_signature
    rule_kinds=output_tasks|{'design_preflight','design','semantic'}
    from design_skill_contract import policy as design_skill_policy
    if j.get('design_skill_policy_hash') and j['design_skill_policy_hash']!=design_skill_policy()['hash']:raise ValueError('设计技能资料已变化，请重新排队')
    if not agent_design and j['kind'] in rule_kinds and j.get('project_rules_signature',generation_signature(d))!=generation_signature(d):raise ValueError('项目排版规则已变化，请重新排队')
    folder=service.store.folder(d['id']);work=folder/'work'/j['id'];work.mkdir(parents=True,exist_ok=True)
    from production_ai import Runtime,signature as ai_signature
    if j.get('production_ai_signature') and j['production_ai_signature']!=ai_signature(d):raise ValueError('在线AI配置已改变，请按新配置重新排队')
    ai_runtime=Runtime(service,j,work,lambda phase,message:service.progress(j,phase,message)) if j['kind'] in {'design','semantic','ai_content','ai_instruction','ai_probe','sample_rules'} and not __import__('production_agent_policy').active(d) else None
    if l and l['input_version']!=j['input_version']:raise ValueError('输入已经变化，请用当前版本重新排队')
    if l and kind in rule_kinds and current_design_signature(l)!=j['design_signature']:raise ValueError('设计已变化，请用当前版本重新排队')
    if kind in style_tasks and not agent_design and style_signature(d)!=j['style_signature']:raise ValueError('风格或字号基准已变化，请重新排队')
    if kind in rendered_tasks and j.get('output_signature',digest(d['output']))!=digest(d['output']):raise ValueError('输出设置已变化，请重新排队')
    def check_rough_input(lesson):
        if kind in {'rough_audio','rough_video'}:
            from production_workflow import rough_audio_signature
            if j.get('rough_signature')!=rough_audio_signature(lesson):
                raise ValueError('删剪依据已更新，请使用新版粗剪')
    check_rough_input(l)
    def update(fn,event):
        def apply(current):
            if j.get('production_ai_signature') and j['production_ai_signature']!=ai_signature(service.store.with_online_ai(current)):raise ValueError('任务期间在线AI配置改变，结果保留但未覆盖当前项目')
            if j.get('design_skill_policy_hash') and j['design_skill_policy_hash']!=design_skill_policy()['hash']:raise ValueError('任务期间设计技能改变，结果保留但未覆盖当前项目')
            if j['kind'] in rule_kinds and j.get('project_rules_signature',generation_signature(current))!=generation_signature(current):raise ValueError('任务期间项目排版规则改变，结果保留但未覆盖当前项目')
            lesson=service.store.lesson(current,l['id']) if l else None
            if lesson and lesson['input_version']!=j['input_version']:raise ValueError('任务期间输入变化，已保留结果但未覆盖当前课节')
            if kind in style_tasks and style_signature(current)!=j['style_signature']:raise ValueError('任务期间风格改变，结果保留但未覆盖当前项目')
            if kind in rendered_tasks and j.get('output_signature',digest(current['output']))!=digest(frozen_output(current)):raise ValueError('任务期间输出设置改变，结果已保留，请按新设置重新制作')
            if lesson and j['kind'] in {'design_preflight','design','semantic','compose'}:
                if current_design_signature(lesson)!=j['design_signature']:raise ValueError('任务期间画面被修改，未覆盖人工结果')
                if j['kind']=='design' and {s['id'] for s in lesson['scenes'] if s.get('locked')}!={s['id'] for s in l['scenes'] if s.get('locked')}:
                    raise ValueError('任务期间画面锁定状态已变化，请重新排队')
                if j['kind']=='compose' and any(s.get('locked') for s in lesson['scenes']):raise ValueError('合成影响锁定画面，请先解锁')
            if j.get('preflight_signature') and not active(current):
                from production_preflight import require_design,signature
                if j['preflight_signature']!=signature(current,lesson):raise ValueError('任务期间预检条件变化，请用当前版本重新排队')
                require_design(current,lesson,preview=j['kind']=='design_preflight')
            if kind in output_tasks:
                if current_design_signature(lesson)!=j['design_signature']:
                    raise ValueError('任务期间画面被修改，结果未加入当前课节')
                if premiere:
                    service.check_gate({**current,'output':frozen_output(current)},lesson,'premiere_produce',j['options'])
                else:
                    service.check_gate(current,lesson,'export' if kind=='export_pr' else kind)
            check_rough_input(lesson)
            fn(current,lesson)
        with service.lock:
            service.require_live(j)
            return service.store.mutate(d['id'],event,apply)
    def progress(phase,message):service.progress(j,phase,message)
    def path_step(label):
        steps=j.setdefault('execution_path',[])
        if label not in steps:steps.append(label)
        service.save_progress(j)
    def prepare_audio_preview():
        a=l.get('selected_audio')
        if not a:raise ValueError('先选择主收音')
        filters=[] if a['channel']=='stereo' else ['-af','pan=stereo|c0=c'+('0' if a['channel']=='left' else '1')+'|c1=c'+('0' if a['channel']=='left' else '1')]
        out=work/'selected-voice.wav';run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',a['path'],'-map',f'0:{a["stream_index"]}',*filters,'-vn','-ac','2','-ar','48000','-c:a','pcm_s16le',out])
        update(lambda p,x:x['selected_audio'].update(preview={'path':str(out)}),'prepare_selected_track_full_playback')
    def read_documents():
        stamps=document_fingerprints(l)
        signature=digest(stamps)
        docs={}
        for role,stamp in stamps.items():
            if (role in (l.get('documents') or {}) and (signature==l.get('documents_cache_signature')
                    or stamp==l.get('document_fingerprints',{}).get(role))):
                docs[role]=l['documents'][role]
            else:
                docs[role]=document(stamp['path'],work/role)
        media=[{'path':path,'label':'PPT 第'+str(page['page'])+'页','origin':'provided_ppt'} for page in docs.get('ppt',{}).get('pages',[]) for path in page['images']]
        from production_libraries import lesson_images
        media.extend(lesson_images(l))
        def adopt_documents(project,lesson):
            if document_fingerprints(lesson)!=stamps:raise ValueError('解析期间文稿或 PPT 已更新，请重新读取')
            lesson.update(documents=docs,media_library=media,documents_cache_signature=signature,
                          document_fingerprints=stamps,documents_ready=True)
            recompute_script_differences(lesson)
        update(adopt_documents,'read_script_and_ppt')
    def identify_cuts():
        if not l['words']:raise ValueError('先完成本地转写')
        from production_agent_policy import active
        if active(d):
            from production_local_cuts import propose
            candidates=propose(l,work,progress);path_step('本机 Qwen3-VL · 粗剪候选')
        else:candidates=cut_candidates(l.get('source_words',l['words']))
        update(lambda p,x:x.update(cut_candidates=candidates),'detect_redundancy_candidates')
    def transcribe_audio():
        audio=l['selected_audio'];wav=work/'analysis.wav'
        filters=[]
        if audio['channel']!='stereo':filters=['-af','pan=mono|c0=c'+('0' if audio['channel']=='left' else '1')]
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',audio['path'],'-map',f'0:{audio["stream_index"]}',*filters,'-ac','1','-ar','16000','-c:a','pcm_s16le',wav])
        task=work/'asr.json';data=json.loads(task.read_text(encoding='utf-8')) if task.exists() else {'audio':str(wav),'status':'waiting','chunks':[]};write_json(task,data)
        from production_models import run_worker
        result=run_worker('production_asr_worker.py',task,work/'asr.log',progress,'transcribe')
        words=result['words']
        offset=l.get('av_offset',0)
        for w in words:w['start']-=offset;w['end']-=offset
        def adopt_transcript(p,x):
            if any(s.get('locked') for s in x['scenes']):raise ValueError('转写更新影响锁定画面，请先解锁')
            x.update(source_words=words,words=words,source_srt=None,composition=None,design_approval=None,cut_reviewed=False,transcript={'source':'Qwen3-ASR-1.7B+ForcedAligner','review_status':'needs_review'})
            x.pop('cut_candidates',None)
            if x.get('documents_cache_signature') and x['documents_cache_signature']!=digest(document_fingerprints(x)):
                x.update(documents_ready=False,script_differences=[],script_diff_basis=None,script_diff_dirty=True)
            else:
                recompute_script_differences(x)
            if x['scenes']:x.update(workflow_design_dirty='口播转写已更新',workflow_refresh_content=True)
            for s in x['scenes']:s['approval']=None
        update(adopt_transcript,'local_transcription')
    kinds_for_editing={'audio_preview':prepare_audio_preview,'documents':read_documents,
                       'cuts':identify_cuts,'transcribe':transcribe_audio}
    progress(kind,'正在处理 '+kind)
    if kind=='storyboard':
        from production_storyboard_job import execute
        return execute(service,j,d,l,work,progress)
    if kind=='prepare_editing':
        from production_workflow import documents_ready
        stages=(('audio_preview',lambda: not l['selected_audio'].get('preview')),
                ('transcribe',lambda: not l.get('composition') and (not l.get('transcript') or not l.get('words'))),
                ('documents',lambda: not documents_ready(l) or
                    bool(l.get('documents_cache_signature') and l['documents_cache_signature']!=digest(document_fingerprints(l))) or
                    bool(l.get('script_diff_dirty') and l.get('source_words') and 'script' in l['assets'])),
                ('cuts',lambda: not l.get('composition') and not l.get('cut_reviewed') and l.get('cut_candidates') is None))
        for stage,needed in stages:
            if needed():
                progress(stage,{'audio_preview':'准备主收音试听','transcribe':'本地转写口播',
                                'documents':'读取文稿、PPT 与素材','cuts':'识别删剪建议'}[stage])
                kinds_for_editing[stage]()
                l=service.store.lesson(service.store.load(d['id']),j['lesson_id'])
        return
    if kind in ('design_preflight','design','semantic') and not review_only:
        from production_preflight import signature
        service.require_generation(d,l,preview=kind=='design_preflight',scoped=kind=='semantic' or bool(j['options'].get('scene_ids')))
        if not active(d) and j.get('preflight_signature') and j['preflight_signature']!=signature(d,l):raise ValueError('预检条件已变化，请重新排队')
    if kind=='common_rules':
        from production_common_rules import analyze
        report=analyze(service.store.directory,work,progress,folder)
        path_step('Codex Agent · 通用规则分析')
        j['result']={'sources':len(report['sources']),'active_rules':len(report['active_rules']),'pending_rules':len(report['pending_rules'])}
        return
    if kind=='ai_probe':
        from production_ai import probe as probe_online_ai
        j['result']=probe_online_ai(ai_runtime)
        return
    if kind=='voice_instruction':
        from production_voice import transcribe
        j['result']=transcribe(j['options'],work,progress)
        return
    if kind in rendered_tasks:
        if premiere:service.check_gate(d,l,'premiere_produce',j['options'])
        else:service.check_gate(d,l,kind)
        issues=material_issues(d,l)
        if issues:raise ValueError('；'.join(issues))
        if not active(d) and (not l.get('composition') or fingerprint(l['composition']['path'])!=l['composition']['fingerprint']):raise ValueError('粗剪文件变化或丢失，请重新核对合成')
    if kind=='inspect':
        inspected={}
        for role,a in {**d['shared'],**l['assets']}.items():
            if role in {'script','ppt','font'}|LIBRARY_ROLES:continue
            inspected[role]=probe(a['path']);progress('inspect','已检查 '+role)
        update(lambda p,x:x.update(inspected=inspected,material_issues=material_issues(p,x)),'inspect_media')
    elif kind=='regions':
        from production_render import _poster
        regions={}
        for role in ('side','full'):
            path=Path(d['shared'][role]['path'])
            asset_state=fingerprint(path)
            second=None
            if path.suffix.lower() not in {'.png','.jpg','.jpeg','.webp','.bmp'}:
                second=probe(path)['duration']/2
                path=_poster(path,second,work/(role+'.png'))
            region={**detect_region(path),'asset_fingerprint':asset_state,'sample_second':second}
            if role=='side' and 'x' in region:
                from production_visual_profile import profile
                board=profile(d).get('side_board')
                if board:
                    x,y,w,h=board
                    region={**region,'x':x+region['x']*w/1920,'y':y+region['y']*h/1080,
                            'w':region['w']*w/1920,'h':region['h']*h/1080,'transform_source':'project'}
                else:
                    region={'status':'unobserved','reason':'缺少侧板在项目画布的位置','asset_region':region}
            regions[role]={**region,'confirmed':False}
        update(lambda p,x:p['regions'].update(regions),'detect_candidate_text_regions')
    elif kind=='auditions':
        rows=[]
        inputs=[(role,a['path'],None) for role,a in l['assets'].items() if role in {'main_video','side_video','audio'}]
        for g in l.get('recordings',[]):
            if not g.get('id'):continue
            inputs.extend((role,g[key],g['id']) for role,key in [('main_video','main'),('side_video','side'),('audio','audio')] if g.get(key))
        for role,path,gid in inputs:
            info=probe(path)
            for stream in info['streams']:
                if stream['codec_type']!='audio':continue
                for channel in ['stereo']+(['left','right'] if (stream.get('channels') or 0)>1 else []):
                    out=work/f'{gid or "lesson"}_{role}_{stream["index"]}_{channel}.wav'
                    preview_range=audition(path,stream['index'],channel,out,info=info)
                    rows.append({'role':role,'source':path,'recording_id':gid,'stream_index':stream['index'],'channels':stream['channels'],'channel':channel,'path':str(out),'range':preview_range})
        update(lambda p,x:x.update(auditions=rows,auditions_checked=True),'extract_all_candidate_tracks')
    elif kind=='assemble':
        if l['scenes']:raise ValueError('已有设计稿，不能重新合并录制段覆盖编辑；请新建课节')
        from production_recordings import assemble
        result=assemble(l,work,progress);update(lambda p,x:x.update(**result),'assemble_independently_synced_recordings')
    elif kind=='sync':
        if not l.get('selected_audio'):raise ValueError('先试听并选择主收音')
        audio=l['selected_audio'];info=probe(audio['path']);tracks=[s['index'] for s in info['streams'] if s['codec_type']=='audio'];ordinal=tracks.index(audio['stream_index'])
        result=sync_offset(l['assets']['main_video']['path'],audio['path'],0,ordinal)
        def suggest(p,x):
            x['sync_candidate']=result
            if not x.get('sync_confirmed'):x['av_offset']=result['offset_seconds']
        update(suggest,'suggest_av_sync')
    elif kind=='audio_preview':
        prepare_audio_preview()
    elif kind=='documents':
        read_documents()
    elif kind=='cuts':
        identify_cuts()
    elif kind=='template_study':
        from production_template_learning import analyze_sample, register
        from production_template_library import evidence_folder, install, sample_index
        samples=register(service.store,d['id'],j['options']['samples'])
        indices=[]
        for number,sample in enumerate(samples,1):
            service.progress(j,'template_study',f'分析样品 {number}/{len(samples)} · {sample["label"]}')
            record=analyze_sample(sample,folder,evidence_folder(service.store,d['id'],sample['sample_id']),
                                  service.store.directory,lambda phase,message:service.progress(j,phase,message))
            indices.append(sample_index(record))
        service.progress(j,'template_study','生成两层模板库候选')
        install(service.store,d['id'],indices)
        j['result']={'samples':len(indices),'frames':sum(row['frame_count'] for row in indices)}
    elif kind=='sample_rules':
        from project_sample_rules import analyze,source_key,auto_confirm_report,agent_path_label,check_report_source
        if j.get('sample_rules_source')!=source_key(d):raise ValueError('样片已变化，请重新提交分析')
        allow_fallback=bool(j.get('allow_fallback') or (j.get('options') or {}).get('allow_fallback'))
        report=analyze(d,work,progress,ai_runtime,allow_fallback=allow_fallback)
        if report.get('agent_rules'):
            path_step(agent_path_label(report))
        elif '回退本机' in report['method']:
            path_step('在线 DeepSeek → 本机 Qwen3-VL')
        elif 'DeepSeek' in report['method']:
            path_step('在线 DeepSeek')
        else:
            path_step('本机 Qwen3-VL')
        if (j.get('options') or {}).get('typography_only') is True:
            from production_agent_design import adopt_typography
            if not __import__('production_agent_policy').active(d) or not report.get('agent_rules'):
                raise ValueError('补测字号需要 Codex 样片分析结果')
            def store_typography(project,lesson):
                check_report_source(project,report)
                adopt_typography(project,report)
                project['typography_sample_frames']=[{'second':f['second'],'mode':f['mode'],'frame':f['frame']}
                                                       for f in report['frames']]
            saved=update(store_typography,'measure_sample_typography')
            typography=saved['typography']
            j['result']={'typography_confirmed':bool(typography.get('confirmed')),
                         'measured_roles':sorted(typography.get('roles',{}))}
            if not typography.get('confirmed'):raise ValueError('样片仍缺少清晰的标题或正文依据，已保留本次测量')
            return
        def store_report(project,lesson):
            if active(project):
                from production_agent_flow import adopt_report
                adopt_report(project,report)
                return
            check_report_source(project,report)
            project['sample_design_rules']=report
            auto_confirm_report(project,report)
            from production_visual_profile import adopt_sample_geometry
            adopt_sample_geometry(project,report)
        update(store_report,'analyze_project_sample_rules')
    elif kind=='rough_audio':
        from production_render import build_rough_audio
        if not l.get('cut_reviewed'):raise ValueError('先确认删剪记录')
        preview=build_rough_audio(l,work,progress)
        update(lambda p,x:x.update(rough_audio=preview),'generate_rough_audio_preview')
    elif kind=='rough_video':
        from production_render import build_rough_video
        from production_workflow import rough_audio_current
        if not rough_audio_current(l):
            raise ValueError('请先生成当前删剪记录的粗剪试听')
        preview=build_rough_video(l,work,progress)
        def save_preview(project,lesson):
            if not rough_audio_current(lesson) or lesson['rough_audio']['signature']!=preview['signature']:
                raise ValueError('删剪记录已有变化，请重新生成粗剪视频')
            lesson['rough_video']=preview
        update(save_preview,'generate_rough_video_preview')
    elif kind=='defects':
        from production_defects import detect
        candidates=detect(l,progress);update(lambda p,x:x.update(defect_candidates=candidates),'detect_presenter_jump_candidates')
    elif kind=='transcribe':
        transcribe_audio()
    elif kind=='design_preflight':
        from production_preflight import prepare
        result=prepare(service,d,l,work,progress,job=j,path_step=path_step)
        update(lambda p,x:x.update(design_preflight=result),'generate_design_preflight')
    elif review_only:
        if not l['scenes']:raise ValueError('先准备已有设计稿，再审核与返工')
        if any(j['options'].get(key) for key in ('rebuild_layout','force_skill_layout','according_to_ppt','scene_ids')) or j['options'].get('rebuild_mode')=='skill':
            raise ValueError('审核与返工不能同时请求重新生成或根据 PPT 生成')
        from production_design_review import review_scenes
        path_step('审核与返工（已有画面）')
        scenes=review_scenes(service,j,d,l,l['scenes'],work,progress,path_step)
        changed_ids=[scene['id'] for scene,original in zip(scenes,l['scenes']) if scene!=original]
        def save_review(project,lesson):
            lesson['design_review_report']={'job_id':j['id'],'at':now(),'changed_scenes':changed_ids,
                                            **j.get('review_result',{})}
            if changed_ids:
                lesson['scenes']=scenes
                lesson['design_approval']=None
        update(save_review,'review_and_rework_existing_design')
        j['result']={'review_only':True,'changed_scenes':changed_ids,**j.get('review_result',{})}
        service.save_progress(j)
    elif kind=='design':
        from project_sample_rules import requires_regeneration
        if requires_regeneration(d,l) and j['options'].get('scene_ids'):
            raise ValueError('样片规则已确认或更新，请先按新规则重新生成整课')
        if l.get('workflow_design_dirty') and (j['options'].get('scene_ids') or not d['typography'].get('confirmed')):
            raise ValueError('上一步内容已更新，请确认字号后重新生成整课设计稿')
        if l.get('workflow_design_dirty'):
            from production_workflow import documents_ready
            if not documents_ready(l):raise ValueError('先重新读取文稿、PPT 或素材库')
        issues=material_issues(d,l)
        if issues:raise ValueError('；'.join(issues))
        timing={}
        if agent_design:
            from project_sample_rules import analyze,agent_path_label
            from production_agent_flow import adopt_report,reusable_report,require_sample_typography,rough_timing

            if j['options'].get('scene_ids') or any(s.get('locked') for s in l['scenes']):
                raise ValueError('请通过精修调整单张画面；整课重做前须解锁已有画面')
            main=l['assets']['main_video']
            if main.get('fingerprint') and fingerprint(main['path'])!=main['fingerprint']:
                raise ValueError('主机位文件已变化，请重新关联后确认粗剪')
            timing=rough_timing(l,probe(main['path'])['duration'])
            timing['design_rough_signature']=l['rough_audio']['signature']
            # A preceding lesson may have added the first valid sample report while this job was queued.
            # Bind concurrent-write guards to the current project snapshot before analyzing or generating.
            j.update(style_signature=style_signature(d),project_rules_signature=generation_signature(d))
            report=reusable_report(d)
            if report is None or not report.get('sample_evidence'):
                progress('sample_rules','Codex 分析本项目样片，生成后续课节共用的项目规则')
                report=analyze(d,work,progress,allow_fallback=False)
                path_step('样片分析 · '+agent_path_label(report))
                d=update(lambda p,x:adopt_report(p,report),'auto_analyze_project_sample')
            else:
                path_step('继承本项目样片规则 · '+agent_path_label(report))
                if not report.get('reviewed_at') or not d['typography'].get('confirmed'):
                    d=update(lambda p,x:adopt_report(p,report),'auto_adopt_project_sample')
            require_sample_typography(d)
            j.update(style_signature=style_signature(d),project_rules_signature=generation_signature(d))
            l={**service.store.lesson(d,l['id']),**timing,'composition':None}
        from production_render import build_design
        scenes=build_design(service,d,l,work,progress,j['options'],ai_runtime=ai_runtime)
        path_step(('实验技能重排' if j['options'].get('rebuild_mode')=='skill' or j['options'].get('force_skill_layout') else '按本项目样片')+
                  ' · '+('根据 PPT 生成' if j['options'].get('according_to_ppt') else '不根据 PPT 生成'))
        proposals=[s.get('content_proposal') for s in scenes]
        if any(p and 'deepseek' in str(p.get('source_model','')).lower() for p in proposals):path_step('在线 DeepSeek 内容规划')
        elif __import__('production_agent_policy').active(d):
            models=sorted({p.get('source_model','Codex') for p in proposals if p})
            path_step('Codex Agent 内容与版式规划 · '+'、'.join(models))
        else:path_step('本机内容规划')
        from production_design_review import review_scenes
        if agent_design:
            from production_agent_review import review_and_replan
            scenes=review_and_replan(service,d,l,scenes,work,progress,j,path_step,j['options'])
        else:
            scenes=review_scenes(service,j,d,l,scenes,work,progress,path_step)
        summary={'job_id':j['id'],'at':now(),'rule_ids':sorted({r['id'] for s in scenes for r in s['plan'].get('rule_trace',[])}),'scene_count':len(scenes),'refreshed_scenes':[s['id'] for s in scenes if s['plan'].get('rule_application',{}).get('at',0)>=j.get('started',j['created'])],'locked_skipped':[s['id'] for s in scenes if s.get('locked')],'agent_review':j.get('review_result',{}),'marker_count':sum(bool(n.get('marker')) for s in scenes for n in (s['plan'].get('layout') or {}).get('nodes',[])),'design_skills':{'planned':sum(bool(s['plan'].get('design_skills',{}).get('planning_task')) for s in scenes),'visually_reviewed':sum(bool(s['plan'].get('design_skills',{}).get('review_task')) for s in scenes),'preserved_manual':sum(s['plan'].get('design_skills',{}).get('status')=='preserved_manual' for s in scenes)}}
        from project_sample_rules import signature
        from production_visual_profile import signature as visual_signature
        update(lambda p,x:x.update(scenes=scenes,design_approval=None,stage='design_review',design_generation=summary,workflow_design_dirty=None,workflow_refresh_content=False,sample_rules_signature=signature(p),visual_profile_signature=visual_signature(p),**timing),'generate_design')
    elif premiere:
        from production_premiere_offline import produce_offline, retry_artifact, retry_offline_movie
        result=None

        def register(artifact):
            nonlocal result
            artifact.update(job_id=j['id'],fps_confirmation=j['fps_confirmation'])
            def append(project,lesson):
                if any(a.get('job_id')==j['id'] for a in lesson['artifacts']):
                    raise ValueError('本任务已有工程登记')
                lesson['artifacts'].append(artifact)
                lesson['stage']='premiere'
            update(append,'produce_premiere_project')
            result=artifact

        def save_movie(project,lesson):
            # Merge only movie fields. A concurrent host receipt belongs to the original project.
            current=next((a for a in lesson['artifacts'] if a.get('id')==result['id']),None)
            if (not current or current['pr_project']!=result['pr_project']
                    or current['design_signature']!=result['design_signature']):
                raise ValueError('本版工程登记已变化，未覆盖交付记录')
            for key in ('movie','movie_failure_report','delivery_status','delivery_stages'):
                if key in result:current[key]=result[key]
                else:current.pop(key,None)
            if current.get('movie') and current['host_review']['status'] in {'passed','failed'}:
                current['delivery_status']='host_'+current['host_review']['status']

        try:
            if kind=='premiere_movie_retry':
                path_step('仅重试渲染本版成片')
                result=retry_artifact(service.store,d,l,j['options'])
                if (result['pr_project']['version']!=j['target_version'] or result['fps']!=j['target_fps']
                        or result['output_signature']!=j['output_signature']):
                    raise ValueError('本版工程设置已变化，请重新核对')
                retry_offline_movie(service,d,l,result,progress)
            else:
                path_step('本机后台 · 可编辑 Premiere 工程')
                produce_offline(service,d,l,work,progress,fps=j['target_fps'],fps_confirmed=j['fps_confirmed'],
                                target_version=j['target_version'],on_pr_ready=register)
        except Exception:
            if result and result.get('delivery_status')=='movie_failed':
                update(save_movie,'premiere_movie_failed')
            raise
        update(save_movie,'premiere_movie_verified')
        if kind=='premiere_produce':
            from production_premiere import supersede_jobs
            supersede_jobs(service.jobdir,d['id'],l['id'],j['id'])
    elif kind=='export_nle':
        from production_nle import export_nle
        result=export_nle(service,d,l,work,progress,fps=(j.get('options') or {}).get('fps'))
        path_step('Premiere 时间线 · 原生设计分层与未抠像正机位' if result.get('layered_timeline') else 'Premiere 时间线 · 分轨交付' if active(d) else 'Premiere 与剪映时间线')
        update(lambda p,x:x['artifacts'].append(result),'export_nle_timeline')
    elif kind in {'compose','sample','full','export','export_pr'}:
        from production_render import compose,render_course,export_project
        if kind=='compose':
            from production_agent_policy import active
            from production_agent_keying import ready as agent_keying_ready
            if active(d) and not agent_keying_ready(d,l):raise ValueError('先由 Codex 校准人物抠像与构图')
            from production_workflow import rough_audio_current
            if l.get('rough_audio_required') and not rough_audio_current(l):raise ValueError('先生成当前删剪记录的粗剪试听')
            result=compose(service,d,l,work,progress);update(lambda p,x:x.update(**result),'compose_original_media')
        elif kind in {'sample','full'}:
            result=render_course(service,d,l,work,kind,progress)
            update(lambda p,x:x['artifacts'].append(result),'render_'+kind)
        elif kind=='export':
            result=export_project(service,d,l,work,progress);update(lambda p,x:x['artifacts'].append(result),'export_editable_project')
        else:
            from production_pr import export_pr
            service.check_gate(d,l,'export');result=export_pr(service,d,l,work,progress);update(lambda p,x:x['artifacts'].append(result),'export_PR_native_text')
    elif kind=='agent_keying':
        from production_agent_keying import basis,calibrate
        from production_agent_policy import active
        from production_workflow import reset_sample
        if not active(d) or not l.get('cut_reviewed'):raise ValueError('先在新版流程确认删剪')
        if any(scene.get('locked') for scene in l['scenes']):raise ValueError('重新抠像影响已锁定画面，请先解锁')
        path_step('本机 Codex Agent · 人物抠像、构图与试样复核')
        settings,report=calibrate(d,l,work/'keying',progress,j['options'].get('keying_seed'))
        def save_keying(project,lesson):
            if not active(project) or basis(project,lesson)!=report['basis']:
                raise ValueError('人物原片或底板已变化，请重新分析')
            if any(scene.get('locked') for scene in lesson['scenes']):raise ValueError('画面已锁定，请先解锁')
            lesson.update(keying=settings,agent_keying=report,composition=None,design_approval=None,
                          input_version=lesson['input_version']+1)
            lesson.pop('key_preview',None)
            lesson.pop('design_preflight',None)
            reset_sample(lesson)
        update(save_keying,'agent_keying_reviewed')
        j['result']={'model':report['model'],'reviewed_samples':len(report['checks']),'approved':True}
    elif kind=='key_preview':
        from production_render import _poster
        from production_background_variants import keying_filters,keying_settings
        cfg=keying_settings(d,l);main=l['assets']['main_video']['path']
        bg=_poster(d['shared']['person_background']['path'],0,work/'background.png');fg=work/'foreground.png'
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-ss',min(30,max(0,probe(main)['duration']-1)),'-i',main,'-frames:v','1','-vf',','.join(keying_filters(cfg)),fg])
        from PIL import Image
        with Image.open(fg) as image:w,h=image.size
        update(lambda p,x:x.update(key_preview={'background':{'path':str(bg)},'foreground':{'path':str(fg)},'x':cfg.get('x',0),'y':cfg.get('y',0),'w':w,'h':h}),'prepare_visual_presenter_position')
    elif kind=='semantic':
        from production_render import semantic_design
        scenes=semantic_design(service,d,l,work,progress,ai_runtime=ai_runtime);update(lambda p,x:x.update(scenes=scenes,design_approval=None),'analyze_actual_teaching_tasks')
    elif kind in {'ai_content','ai_instruction','local_instruction'}:
        from production_ai_proposals import generate
        result=generate(service,j,d,l,work,progress,ai_runtime)
        if kind=='local_instruction' and result.get('rows'):
            source=(result['rows'][0].get('ai') or {}).get('source_model','')
            path_step('本地 Agent 精修' if source=='本机 Agent' else '本地精修回退')
        def record(p,x):
            x['ai_previews']=(x.get('ai_previews',[])+[{'job_id':j['id'],'kind':kind,'created':now(),'count':len(result['rows'])}])[-20:]
        update(record,'record_local_instruction_preview' if kind=='local_instruction' else 'record_online_ai_preview')
        j['result']={'kind':kind,'count':len(result['rows']),'preview_only':True}
    elif kind=='bundle':
        from production_packages import make_bundle
        result=make_bundle(service,d,work,progress);update(lambda p,x:p['artifacts'].append(result),'share_rules_and_assets')
    elif kind=='chart':
        from production_packages import make_chart
        result=make_chart(j['options'],work,d);update(lambda p,x:x['artifacts'].append(result),'redraw_chart_from_values')
    elif kind=='reference':
        folder=within(j['options']['folder']);result=service.workbench.import_folder(folder);ids=[s['id'] for s in service.workbench.sources() if Path(s['path']).is_relative_to(folder)]
        if not ids:raise ValueError('文件夹中没有可学习的参考视频')
        service.workbench.queue_analysis(ids);j['reference_source_ids']=ids
        while True:
            rows=[s for s in service.workbench.sources() if s['id'] in ids]
            if any(s['status']=='failed' for s in rows):raise ValueError('部分参考视频分析失败，已完成结果保留')
            completed=sum(s['status']=='sampled' for s in rows);progress('reference',f'全片视觉采样 {completed}/{len(ids)}；条件规则在参考库核对')
            if completed==len(ids):break
            time.sleep(.7)
        update(lambda p,x:p.update(reference_learning={'source_ids':ids,'visual_sampling_complete':True,'conditional_rule_review_required':True,'rules_auto_confirmed':False}),'reference_visual_sampling_complete')
    elif kind=='image_search':
        from production_online import image_search
        results=image_search(j['options']['query']);update(lambda p,x:x.update(image_search_results=results),'search_public_images_with_sources')
    elif kind=='image_download':
        from production_online import download_image
        if j['options'].get('usage_confirmed') is not True:raise ValueError('请先核对图片来源与使用条件')
        image=work/'downloaded.png';download_image(j['options']['url'],image)
        result={'id':uid(),'kind':'downloaded_image','path':str(image),'source':j['options'].get('source'),'license':j['options'].get('license'),'created':now()}
        update(lambda p,x:x['artifacts'].append(result),'download_selected_image')
    elif kind=='online':
        from production_online import paid_call
        result=paid_call(service,j,d,l,work,progress);update(lambda p,x:x['artifacts'].append(result),'record_online_result')
    else:raise ValueError('任务未定义')

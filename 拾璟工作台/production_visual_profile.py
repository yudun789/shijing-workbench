"""Sample-derived presentation geometry shared by previews and rendered pages."""
import math
import re

from decision_engine import digest


def profile(project):
    value=project.get('visual_profile') or {}
    sample=project.get('shared',{}).get('sample') or {}
    if value and (not sample or value.get('sample_source')!=(sample.get('fingerprint') or {'path':sample.get('path')})):
        return {}
    return value


def signature(project):
    value=profile(project)
    return digest(value) if value else None


def required(project):
    return project.get('format')=='shijing-project-v1'


def as_int(value,label):
    if type(value) is bool:
        raise ValueError(f'{label}请填写有效数字')
    if type(value) is int:
        return value
    if type(value) is float:
        number=value
    elif isinstance(value,str) and value.strip():
        try:
            number=float(value.strip())
        except ValueError as exc:
            raise ValueError(f'{label}请填写有效数字') from exc
    else:
        raise ValueError(f'{label}请填写有效数字')
    if not math.isfinite(number):
        raise ValueError(f'{label}请填写有效数字')
    return int(round(number))


def extracted_box_color(values):
    if isinstance(values,dict) and isinstance(values.get('color'),str) and re.fullmatch(r'#[0-9a-fA-F]{6}',values['color']):
        return values['color']
    return None


def _box_parts(values):
    if values is None:
        return None
    if isinstance(values,str):
        text=values.strip()
        if not text or re.fullmatch(r'x[,，\s]+y[,，\s]+宽[,，\s]+高', text):
            return None
        return [part for part in re.split(r'[,，\s]+', text) if part]
    if isinstance(values,dict):
        if all(key in values for key in ('x','y','w','h')):
            return [values['x'],values['y'],values['w'],values['h']]
        if 'box' in values:
            return _box_parts(values.get('box'))
    if isinstance(values,(list,tuple)):
        return list(values)
    return values


def box_values(values,label,optional=False,min_size=4,canvas=(1920,1080)):
    parts=_box_parts(values)
    if optional and not parts:
        return None
    if not isinstance(parts,list) or len(parts)!=4:
        raise ValueError(f'无法识别{label}，请填写四个数字（x,y,宽,高）')
    try:
        x,y,w,h=(as_int(part,label) for part in parts)
    except ValueError as exc:
        raise ValueError(f'无法识别{label}，请填写四个数字（x,y,宽,高）') from exc
    canvas_w,canvas_h=canvas
    min_size=max(1,int(min_size))
    x=min(max(0,x),max(0,canvas_w-min_size))
    y=min(max(0,y),max(0,canvas_h-min_size))
    w=min(max(min_size,w),canvas_w-x)
    h=min(max(min_size,h),canvas_h-y)
    return dict(x=x,y=y,w=w,h=h)


def title_spec(raw,area_label='标题区域'):
    if not isinstance(raw,dict):raise ValueError(f'请核对{area_label}样式')
    box=box_values(raw.get('box'),area_label)
    color=raw.get('color')
    background=raw.get('background') or ''
    if not isinstance(color,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',color) or (background and (not isinstance(background,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',background))):
        raise ValueError(f'{area_label}颜色请填写六位色值')
    align=raw.get('align') or None;weight=raw.get('weight');radius=as_int(raw['radius'],f'{area_label}圆角') if raw.get('radius') is not None else None
    weight=as_int(weight,f'{area_label}粗细') if weight is not None and type(weight) is not int else weight
    if align not in (None,'left','center','right') or (weight is not None and not 1<=weight<=1000) or (radius is not None and radius<0):
        raise ValueError(f'请核对{area_label}对齐、粗细和圆角')
    result={**box,'color':color,'background':background,'align':align,'weight':weight,'radius':radius}
    if isinstance(raw.get('field_sources'),dict):
        result['field_sources']=dict(raw['field_sources'])
    if raw.get('marker'):
        marker=raw['marker']
        if not isinstance(marker,dict) or not isinstance(marker.get('color'),str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',marker['color']):
            raise ValueError(f'{area_label}装饰条颜色请填写六位色值')
        result['marker']={**box_values(marker.get('box'),f'{area_label}装饰条'),'color':marker['color']}
    return result


def confirm_profile(project,raw,report_token):
    from project_sample_rules import current,source_key
    report=current(project)
    if not report or digest([report['source'],report['generated_at']])!=report_token:
        raise ValueError('请先查看当前项目样片的截图')
    if not isinstance(raw,dict):raise ValueError('请确认本项目的标题和正文区域')
    existing=profile(project) or {}
    titles={}
    for mode,label in (('full','全屏标题区域'),('side','侧板标题区域')):
        if raw.get(mode):
            entry=raw[mode]
            titles[mode]=title_spec(entry,label)
            origin='sample_estimate' if raw.get('auto_confirmed') else 'user_setting'
            old_sources=entry.get('field_sources',{}) if raw.get('auto_confirmed') else {}
            titles[mode]['field_sources']={k:old_sources.get(k,origin if entry.get(k) is not None else 'unobserved')
                                          for k in ('box','color','background','align','weight','radius','marker')}
        elif (existing.get('titles') or {}).get(mode):
            titles[mode]=existing['titles'][mode]
    if not titles:raise ValueError('请确认本项目的标题和正文区域')
    side=box_values(raw.get('side_board'),'侧板底板显示区域',optional=True)
    if side is None and existing.get('side_board'):
        side=box_values(existing.get('side_board'),'侧板底板显示区域',optional=True)
    regions=dict(existing.get('body_regions') or {})
    for mode,title in titles.items():
        label='全屏' if mode=='full' else '侧板'
        require_confirmed_region(project,mode,label)
        color=raw.get(mode+'_body_color') or (regions.get(mode) or {}).get('color')
        if color and (not isinstance(color,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',color)):raise ValueError('正文颜色请填写六位色值')
        regions[mode]={'color':color,'source':('sample_estimate' if raw.get('auto_confirmed') else 'user_setting') if color else 'unobserved'}
    value={'sample_source':source_key(project),'title_theme':'project_sample','strict_geometry':True,'titles':titles,
           'body_regions':regions,'ppt_body':{'native_without_title':True,'source_box':[0,0,1920,1080]}}
    automatic=raw.get('auto_confirmed') is True
    value['review_state']='sample_estimate' if automatic else 'user_confirmed'
    if automatic:
        value['auto_confirmed']=True
    if side:value['side_board']=list(side.values())
    if profile(project)!=value and any(s.get('locked') for l in project['lessons'] for s in l['scenes']):
        raise ValueError('更新样片版式会影响已锁定画面，请先解锁')
    project['visual_profile']=value


def adopt_sample_geometry(project,report):
    """Fill missing body regions from measured boxes without changing confirmed geometry."""
    from project_sample_rules import source_key
    if report.get('source')!=source_key(project):return
    frames=report.get('frames') or []
    # V2 candidates combine observations from the same layout type. Old reports still open.
    groups=(report.get('sample_evidence') or {}).get('groups',{})
    if groups:
        from copy import deepcopy
        candidates=[]
        for mode,group in groups.items():
            metrics=group['metrics']
            rows=[f for f in frames if f.get('mode')==mode and f.get('title')]
            candidate={'mode':mode}
            if rows and 'title_box' in metrics:
                center=metrics['title_box']['median']
                def distance(row):
                    box=row['title']['box']
                    return sum(abs(a-b) for a,b in zip(box,center))
                candidate['title']=deepcopy(min(rows,key=distance)['title'])
                candidate['title']['box']=[round(v) for v in center]
            for src,dst in (('side_board','side_board'),('body_box','body')):
                if src in metrics:
                    candidate[dst]=[round(v) for v in metrics[src]['median']]
            if 'body_color' in metrics:
                candidate['body_color']=metrics['body_color']['mode']
            candidates.append(candidate)
        frames=candidates
    regions=project.setdefault('regions',{})
    for mode in ('side','full'):
        if (regions.get(mode) or {}).get('confirmed'):continue
        new_box=None
        for frame in frames:
            if frame.get('mode')!=mode or not frame.get('body'):continue
            try:new_box=box_values(frame['body'],mode+'正文安全框',min_size=30)
            except ValueError:continue
            if new_box:break
        if new_box:
            regions[mode]={**new_box,'confirmed':True,'source':'sample_analysis','sample_ref':report.get('source'),'mode':mode}
    titles={};colors={}
    for mode in ('side','full'):
        for frame in frames:
            if frame.get('mode')!=mode or not frame.get('title'):continue
            try:titles[mode]=title_spec(frame['title'],mode+'标题区域')
            except ValueError:continue
            colors[mode]=frame.get('body_color') or extracted_box_color(frame.get('body'))
            break
    if not titles:return
    raw={mode:{'box':[titles[mode][k] for k in ('x','y','w','h')],
               **{k:v for k,v in titles[mode].items() if k not in ('x','y','w','h')}} for mode in titles}
    for mode in titles:
        marker=raw[mode].get('marker')
        if marker:raw[mode]['marker']={'box':[marker[k] for k in ('x','y','w','h')],'color':marker['color']}
        raw[mode+'_body_color']=colors[mode]
    board=next((f.get('side_board') for f in frames if f.get('mode')=='side' and f.get('side_board')),None)
    if board:raw['side_board']=board
    raw['auto_confirmed']=True
    try:
        confirm_profile(project,raw,digest([report['source'],report['generated_at']]))
    except ValueError:
        return


def region_box(value):
    if isinstance(value,dict) and all(key in value for key in ('x','y','w','h')):
        return value['x'],value['y'],value['w'],value['y']+value['h']
    return None


def require_confirmed_region(project,mode,label):
    box=(project.get('regions') or {}).get(mode) or {}
    if not box.get('confirmed') or region_box(box) is None:
        raise ValueError(f'请先在「底板文字安全框」中保存{label}区域')
    return box


def body_safe_area(project,mode,settings=None):
    configured=(project.get('regions') or {}).get(mode) or {}
    box=region_box(configured)
    if box is not None:
        return box
    settings=settings if settings is not None else profile(project)
    legacy=(settings.get('body_regions') or {}).get(mode) or {}
    box=region_box(legacy)
    if box is not None:
        return box
    # Canvas bounds are a technical coordinate space for the preview.
    return 0,0,1920,1080


def record_fallback(plan, field, value, reason):
    record={'source':'fallback','field':field,'value':value,'reason':reason,'usage':'layout_preview'}
    rows=plan.setdefault('fallbacks',[])
    if record not in rows:
        rows.append(record)
    return value


def title_geometry(plan):
    plan={**plan,'fallbacks':[]}
    spec=plan.get('sample_title') or {}
    layout=plan.get('layout') or {}
    body=plan.get('title_reference_body') or layout.get('box') or {}
    size=plan.get('title_font_size') or record_fallback(plan,'title.size',layout.get('font_size') or 32,'缺少项目标题字号，按预览字级排版')
    if spec:
        box={k:spec[k] for k in ('x','y','w','h')}
    else:
        height=math.ceil(size*1.2)
        box=record_fallback(plan,'title.box',{'x':body.get('x',0),'y':max(0,body.get('y',0)-height-24),'w':body.get('w',1920),'h':height},'缺少标题框，在正文框上方预留一行标题')
    def value(field,default):
        v=spec.get(field)
        return v if v is not None else record_fallback(plan,'title.'+field,default,'样片未提供该标题字段')
    weight=value('weight',400)
    leading=value('leading',1.2)
    color=value('color','#000000')
    align=value('align','left')
    css=f'color:{color};font-weight:{weight};text-align:{align};line-height:{leading};margin:0'
    if spec.get('background'):
        css+=f";background:{spec['background']};border-radius:{value('radius',0)}px"
    return {**spec,**box,'size':size,'weight':weight,'leading':leading,'padding':0,'css':css,'fallbacks':plan['fallbacks']}


def title_bottom(plan):
    from decision_engine import wrap_text
    from semantic_layout_feedback import font_at
    box=title_geometry(plan)
    width=box['w']
    lines=wrap_text(plan['scene']['title'],width,font_at(box['size'],box['weight'],'title'))
    text_bottom=box['y']+len(lines)*box['size']*box['leading']+box['padding']
    marker=box.get('marker')
    return max(text_bottom,marker['y']+marker['h']) if marker else text_bottom


def usable_body_box(project,plan):
    """Use the confirmed frame and the title's real wrapped rendering height."""
    region=(project.get('regions') or {}).get(plan['mode']) or {}
    if not region.get('confirmed') or region_box(region) is None:
        return dict((plan.get('layout') or {}).get('box') or {})
    title_plan=dict(plan)
    size=(project.get('typography',{}).get('roles') or {}).get(plan['mode']+'.title')
    if size is not None:title_plan['title_font_size']=size
    top=max(region['y'],title_bottom(title_plan)+24)
    planned=(plan.get('layout') or {}).get('box') or {}
    if not title_plan.get('sample_title') and region['y']<=planned.get('y',0)<region['y']+region['h']:
        top=max(top,planned['y'])
    return {'x':region['x'],'y':top,'w':region['w'],
            'h':max(0,region['y']+region['h']-top)}


def side_box(plan):
    return plan.get('sample_side_board') or (0,0,1920,1080)


def current(project,lesson):
    value=signature(project)
    return value is None or lesson.get('visual_profile_signature')==value


def apply_title(project,plan):
    settings=profile(project);mode=plan['mode']
    if not settings or mode not in ('full','side'):return
    plan['title_theme']=settings['title_theme']
    ref_box=(project.get('regions') or {}).get(mode) or {}
    plan['title_reference_body']={k:ref_box[k] for k in ('x','y','w','h')} if region_box(ref_box) else {'x':0,'y':0,'w':1920,'h':1080}
    if settings.get('titles') and mode in settings['titles']:
        plan['sample_title']=settings['titles'][mode]
    plan['sample_side_board']=settings.get('side_board')
    plan['fallbacks']=[row for row in plan.get('fallbacks',[]) if not row['field'].startswith('title.') and row['field']!='side_board']
    plan['fallbacks'].extend(title_geometry(plan)['fallbacks'])
    if mode=='side' and not plan.get('sample_side_board'):
        record_fallback(plan,'side_board',list(side_box(plan)),'未登记侧板变换，按素材原画布对齐')


def keying_current(project,lesson):
    from production_background_variants import keying_identity,keying_settings
    if project.get('workflow_version')==2:
        from production_agent_keying import ready
        return ready(project,lesson) and (lesson.get('composition') or {}).get('keying_identity')==keying_identity(project,lesson)
    if not profile(project) or keying_settings(project,lesson).get('method')!='chromakey':return True
    return (lesson.get('composition') or {}).get('keying_identity')==keying_identity(project,lesson)


IMAGE_OUTSIDE='配图超出正文安全框'
IMAGE_TITLE_OVERLAP='配图与标题区域重叠，请调整内容位置'


def native_ppt_body(plan):
    kind=(plan.get('layout') or {}).get('kind')
    return ((plan.get('ppt_layout') or {}).get('source')=='provided_ppt'
            and kind in ('native_ppt_layout','ppt_editable_objects'))

def decorative_underlay(plan):
    """PPT 去字底图是色块/形状装饰，不是需要避让的照片配图。"""
    ppt=plan.get('ppt_layout') or {}
    kind=(plan.get('layout') or {}).get('kind')
    return ppt.get('underlay_kind')=='detexted' or kind=='ppt_editable_objects'


def has_picture(plan):
    """True only for real illustrations that body text should avoid."""
    if plan.get('formula') or decorative_underlay(plan):
        return False
    return bool((plan.get('layout') or {}).get('image'))


IMAGE_GEOMETRY_MARKERS=(
    IMAGE_OUTSIDE,
    IMAGE_TITLE_OVERLAP,
    '正文与配图重叠',
    '正文遮挡底板装饰',
    '分点标识遮挡图片或底板装饰',
)

# Recomputed by validate_layout / geometry_issues; never keep stale copies in plan.blockers.
NODE_OVERLAP_MARKERS=(
    '分点文字相互重叠',
    '正文超出安全框',
    '分点标识超出安全框',
    '正文与标题区域重叠，请调整内容位置',
)


def image_geometry_blocker(issue):
    """Match persisted notes, identify suffixes, and 未通过版面检查： prefixes."""
    if not isinstance(issue,str):
        return False
    prefix='未通过版面检查：'
    core=issue[len(prefix):] if issue.startswith(prefix) else issue
    for marker in IMAGE_GEOMETRY_MARKERS + NODE_OVERLAP_MARKERS:
        if core==marker or core.startswith(marker+'（') or core.startswith(marker+'('):
            return True
    if '超出安全框' in core and ('配图' in core or 'PPT 正文' in core):
        return True
    if core.startswith('配图与标题区域重叠'):
        return True
    return False


def layout_for_validation(plan,project=None):
    layout=plan.get('layout')
    if not layout:return layout
    if project and plan['mode'] in ('side','full'):
        box=usable_body_box(project,plan)
        if box:layout={**layout,'box':box,'copy_box':dict(box)}
    # 文字可压在图形框/色块上；可读性由对比规则另判。勿把去字底图当配图避让。
    if decorative_underlay(plan):
        return {**layout,'image':None,'reserved_regions':[]}
    if not has_picture(plan):return layout
    path=plan.get('figure_path') or plan['scene'].get('figure')
    if not path:return layout
    from production_media import visible_image_bounds
    return {**layout,'image':visible_image_bounds(path,layout['image'])}


def recorded_blockers(plan):
    """Drop stale image-geometry notes; geometry_issues re-adds if still valid.

    Drops recomputable layout notes (image/underlay + node-overlap). Exact-string
    filtering missed prefixed/identify forms; geometry_issues re-adds if still true.
    """
    blockers=plan.get('blockers') or []
    return [issue for issue in blockers if not image_geometry_blocker(issue)]


def scrub_image_geometry_blockers(plan):
    cleaned=recorded_blockers(plan)
    if cleaned!=list(plan.get('blockers') or []):
        plan['blockers']=cleaned
    return cleaned


def geometry_issues(plan,explain_image=False,project=None):
    if not plan.get('layout'):return []
    from semantic_layout_feedback import validate_layout
    layout=layout_for_validation(plan,project)
    issues=validate_layout(layout,identify=True)
    if plan['mode'] not in ('side','full'):return issues
    title_plan=dict(plan)
    if project:
        size=project.get('typography',{}).get('roles',{}).get(plan['mode']+'.title')
        if size is not None:title_plan['title_font_size']=size
    box=title_geometry(title_plan);bottom=title_bottom(title_plan)
    if bottom>box['y']+box['h']:issues.append('标题超出固定显示区域，请精简标题；未改变标题样式')
    if any(node['y']<bottom-.1 and node['y']+node['h']>box['y'] for node in layout['nodes']):
        issues.append('正文与标题区域重叠，请调整内容位置')
    image=layout.get('image')
    if plan.get('title_theme') and image and not decorative_underlay(plan) and image['y']<bottom-.1 and image['y']+image['h']>box['y']:
        issues.append(IMAGE_TITLE_OVERLAP)
    if explain_image and has_picture(plan) and not decorative_underlay(plan) and IMAGE_OUTSIDE in issues:
        safe=layout['box']
        edges=[('左侧',safe['x']-image['x']),('上方',safe['y']-image['y']),
               ('右侧',image['x']+image['w']-safe['x']-safe['w']),('下方',image['y']+image['h']-safe['y']-safe['h'])]
        offsets='、'.join(f'{edge} {amount:.1f} 像素' for edge,amount in edges if amount>.1)
        label='PPT 正文内容' if native_ppt_body(plan) else '配图内容'
        if offsets:issues[issues.index(IMAGE_OUTSIDE)]=f'{label}超出安全框（{offsets}）'
    return list(dict.fromkeys(issues))


def use_project_layout(project,lesson,plan,native_pages,allow_ppt=True):
    from pathlib import Path
    from decision_engine import point_text,wrap_text
    from production_ppt_layout import page_title
    from semantic_layout_feedback import ParagraphFont
    settings=profile(project);theme=settings.get('title_theme');mode=plan['mode']
    if not theme or mode not in ('side','full'):return
    apply_title(project,plan)
    layout=plan['layout'];scene=plan['scene'];size=layout['font_size']
    candidates=(scene.get('ppt_pages') or []) if allow_ppt else []
    page=next((p for p in candidates if p in native_pages),None) if mode=='full' else None
    if page is not None:
        scene['title']=page_title(lesson,page) or scene['title']
        layer=str(native_pages[page])
        plan['ppt_layout']={'page':page,'source':'provided_ppt','editable_title':True,'body_layer':layer,'object_split':False}
        plan['rule_trace'].append({'id':'project-ppt-layout','title':'保留 PPT 原页排版','reason':f'采用课件第 {page} 页正文与图形','scope':'project'})
    else:
        # A supplied library illustration is distinct from PPT decorations.
        figure=next((m for m in lesson.get('media_library',[]) if m['path']==scene.get('figure') and m.get('origin') in {'provided_library','provided_ppt'}),None)
        if not figure:scene['figure']=None
    previous=set(layout.get('issues',[]))
    plan['blockers']=[b for b in plan['blockers'] if b not in previous and '正文需要分页' not in b and '侧板可读性与实际测量冲突' not in b]
    x,y,w,bottom=body_safe_area(project,mode,settings)
    if region_box((project.get('regions') or {}).get(mode) or {}) is None and region_box((settings.get('body_regions') or {}).get(mode) or {}) is None:
        record_fallback(plan,'body.safe_area',[x,y,w,bottom],'项目未提供安全区，使用预览画布边界')
    y=max(y,title_bottom(plan)+24)
    if w<100 or bottom-y<90:raise ValueError('项目标题下方空间不足，请核对文字安全框')
    box={'x':x,'y':y,'w':w,'h':bottom-y}
    illustration=bool(page is None and scene.get('figure'))
    image=dict(box) if page else {'x':x+w*.64,'y':y,'w':w*.36,'h':bottom-y} if illustration else None
    layout.update(box=box,copy_box=dict(box),nodes=[],pages=[[]],image=image,
                  decorations=[],reserved_regions=[],issues=[],split_review_required=False)
    layout['kind']='native_ppt_layout' if page else 'sample_text_stack'
    if page:
        # Prefer editable text/object nodes; whole-page PNG is only a fallback.
        from production_ppt_layout import try_editable_ppt_nodes
        body_color=settings.get('body_regions',{}).get(mode,{}).get('color') or record_fallback(plan,'body.color','#000000','缺少项目正文颜色')
        work_dir=None
        try:
            # native_pages values are Path-like under a cache/work folder
            layer_path=Path(native_pages[page])
            work_dir=layer_path.parent
        except Exception:
            work_dir=Path('.')
        nodes, decorations, meta = try_editable_ppt_nodes(
            project, lesson, page, work_dir, box, size, body_color,
            title_text=scene.get('title'), leading=layout.get('line_height', 1.3))
        if meta.get('status')=='objects' and nodes:
            # Visual replica: de-texted body PNG (fills/pictures) + editable text nodes.
            # Never stack editable text on a text-bearing whole-page PNG; no white contrast bars.
            for node in nodes:
                node.pop('contrast_backdrop', None)
            underlay = meta.get('detext_underlay')
            underlay_ok = bool(underlay) and Path(underlay).is_file()
            placed = meta.get('placed_box') or dict(box)
            layout.update(kind='ppt_editable_objects', nodes=nodes,
                          pages=[[n['id'] for n in nodes]],
                          image=dict(placed) if underlay_ok else None,
                          decorations=[] if underlay_ok else list(decorations or []),
                          reserved_regions=[],
                          issues=[], split_review_required=False)
            # PPT bullets come from shape export only; never apply P12 "every point" markers.
            plan['paragraph_markers_enabled']=False
            if underlay_ok:
                scene['figure']=str(underlay)
                plan['figure_path']=str(underlay)
                plan.pop('figure_missing', None)
                plan['ppt_layout'].update(object_split=True, split_meta=meta,
                                          show_underlay=True, underlay_kind='detexted',
                                          body_layer=str(underlay), placed_box=placed)
                reason='de-texted PPT underlay + editable text nodes (aligned placed box)'
            else:
                scene['figure']=None
                plan.pop('figure_path', None)
                plan.pop('figure_identity', None)
                plan.pop('figure_missing', None)
                plan['ppt_layout'].update(object_split=True, split_meta=meta,
                                          show_underlay=False, underlay_kind=None,
                                          placed_box=placed)
                reason='editable text/shapes (underlay unavailable; decorations only)'
            plan['rule_trace'].append({'id':'project-ppt-objects','title':'PPT object split',
                                       'reason':reason, 'scope':'project'})
            return

        plan['ppt_layout']['split_fallback']=meta.get('reason') or 'object split unavailable'
        scene['figure']=str(native_pages[page])
        return
    cursor=y+12;leading=layout['line_height'];width=(w*.64 if illustration else w)-48
    body_color=settings.get('body_regions',{}).get(mode,{}).get('color') or record_fallback(plan,'body.color','#000000','缺少项目正文颜色')
    for i,point in enumerate(scene['points']):
        text=point_text(point)
        node={'id':i,'text':text,'x':x+24,'y':cursor,'w':width,'page':0,'font_size':size,
              'text_role':'body','text_align':'center' if mode=='side' else 'left',
              'color':body_color}
        lines=wrap_text(text,width,ParagraphFont(node,size));node.update(lines=lines,h=len(lines)*size*leading)
        layout['nodes'].append(node);layout['pages'][0].append(i);cursor+=node['h']+18

"""Shared design, editable pages, deterministic still states and FFmpeg delivery."""
import copy,json,math,re,shutil,subprocess,time
from html import escape
from pathlib import Path
from PIL import Image
from core import ROOT,MEDIA_BIN,within
from decision_engine import PlanningEngine,point_text,digest,wrap_text
from decision_service import write_json
from rule_execution import safe_layout,anchor_points
from production_media import run,probe,kept_spans,fingerprint,document,sha
from production_store import uid,now,current_design_signature,scene_signature
from production_timing import rebase_scenes,output_source_spans
from production_rules import project_engine,project_profile
from queue_context import counted_message
from openfilm_adapter import page_document,cues,clipped_srt,copy_once
from production_pipeline import typography_plan,material_issues

NODE=Path('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe')
def _poster(video,t,out):
    if not out.exists():
        from production_backgrounds import STILLS
        at=max(0,t)
        if Path(video).suffix.lower() in STILLS:at=0
        else:
            duration=probe(video)['duration']
            if duration>0 and at>=duration:at=max(0,duration/2)
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-ss',at,'-i',video,'-frames:v','1',out],60)
    return out
def _resource(d,path):
    path=within(path);key=digest(str(path))[:16];d.setdefault('resources',{})[key]=str(path);return f'/api/production-media/{d["id"]}/{key}'

def reference_scene_key(scene):
    return digest({'id':scene['id'],'title':scene['title'],'points':scene['points'],'figure':scene.get('figure'),'start_frame':round(scene['start']*30),'end_frame':round(scene['end']*30),'source_spans':[{k:round(float(v),6) for k,v in span.items() if k in {'source_start','source_end'}} for span in scene.get('source_kept_spans',[])]})

def has_manual_geometry(old):
    if old.get('manual_edits',{}).get('layout'):return True
    if old.get('manual_feedback',{}).get('applied'):return True
    if old.get('project_rule_managed'):return False
    # Older versions did not label edit types. A mode switch or an identical
    # snapshot is not evidence of a hand-positioned layout.
    legacy=[s for s in [*old.get('history',[]),old] if not s.get('plan',{}).get('rule_application')]
    if len(legacy)<2:return False
    a,b=legacy[-2]['plan'],legacy[-1]['plan']
    if a.get('mode')!=b.get('mode'):return False
    def geometry(p):return [{k:n.get(k) for k in ('id','x','y','w')} for n in (p.get('layout') or {}).get('nodes',[])]
    return geometry(a)!=geometry(b)

def automatic_opening(engine,d,plan,states):
    if plan.get('namebar',{}).get('required') and plan['mode']=='full' and not plan.get('features',{}).get('presenter_defect_verified') and not (plan.get('override') or {}).get('scope'):
        prior=[b for b in plan.get('blockers',[]) if any(k in b for k in ['引用','语义','候选','P11'])]
        plan=engine.evaluate(plan['scene'],project_profile(d),plan['features'],[{'scope':'project','scope_key':d['name'],'mode':'presenter','reason':'G10 首次正式出镜优先讲师与人名条'}],rule_states=states)
        plan['blockers']+=prior
        plan['notes'].append('本首段先展示讲师与人名条；知识要点保留在设计数据，后续段可全屏说明')
    return plan

def _assets(service,d,l,plan,work):
    from production_background_variants import asset,same_person_background,frame_preview
    plan['project_media']=True
    urls={}
    for role in ('full','side'):
        selected=asset(d,plan,role);path=Path(selected['path'])
        if path.suffix.lower() not in {'.png','.jpg','.jpeg','.webp'}:path=_poster(path,5,work/(role+'-'+selected['id']+'-plate.png'))
        urls[role]=_resource(d,path)
    from production_agent_policy import active
    composition=l.get('composition')
    if active(d) and plan['mode'] in {'side','presenter'}:
        plan['premiere_finishing']=True
        if d['shared'].get('person_background'):
            selected=asset(d,plan,'person_background')
            from production_backgrounds import STILLS
            path=Path(selected['path'])
            if path.suffix.lower() not in STILLS:
                path=_poster(path,5,work/('person-background-'+selected['id']+'.png'))
            urls['person_background']=_resource(d,path)
    elif composition and (plan['mode'] in {'side','presenter'} or plan.get('presenter_inset')):
        if plan['mode'] in {'side','presenter'} and d['shared'].get('person_background') and not same_person_background(d,l,plan):poster=frame_preview(d,l,plan,work/(plan['scene']['id']+'-portrait.png'))
        else:poster=_poster(composition['path'],plan['scene']['start']+min(1,(plan['scene']['end']-plan['scene']['start'])/2),work/(plan['scene']['id']+'-portrait.jpg'))
        urls['portrait']=_resource(d,poster)
    # ppt_editable_objects may use a de-texted body PNG underlay via scene.figure (never text-bearing).
    if plan['scene'].get('figure'):
        sid=plan['scene']['id']
        ref=str(plan['scene']['figure']);figure=None
        if any(c in ref for c in '=≠≤≥∑∫√') and len(ref)<=200 and not Path(ref).is_file():
            from semantic_layout_feedback import font_at
            size=d['typography'].get('roles',{}).get(plan['mode']+'.body' if plan['mode'] in {'side','full'} else 'full.body',40);width=(plan.get('layout') or {}).get('image',{});width=(width or {}).get('w',800)
            plan['formula']={'text':ref,'font_size':size,'lines':wrap_text(ref,width,font_at(size,550)),'source':'provided_formula_text'};plan.pop('figure_path',None)
        else:
            try:
                if sid in service.decisions.by_id and ref==service.decisions.by_id[sid].get('figure'):figure=service.decisions.asset('figure',sid)
                else:figure=Path(ref)
            except ValueError:figure=None
            if not figure or not figure.is_file():figure=Path(plan['figure_path']) if plan.get('figure_path') else None
            if figure and figure.is_file():urls['figure']=_resource(d,figure);plan['figure_path']=str(figure);plan['figure_identity']=fingerprint(figure);plan.pop('figure_missing',None)
            else:
                plan['figure_missing']=True
                if '本段配图缺失，请从素材库或PPT补充，或按已知内容重绘' not in plan['blockers']:plan['blockers'].append('本段配图缺失，请从素材库或PPT补充，或按已知内容重绘')
    plan['asset_urls']=urls
    _namebar(d,plan,work)
def build_design(service,d,l,work,progress,options=None,ai_runtime=None,preview_only=False):
    from production_agent_policy import active
    if active(d):
        from production_agent_design import build
        return build(service,d,l,work,progress,options or {},preview_only)
    if not l.get('composition'):raise ValueError('先完成可撤销剪辑和人物合成')
    options=options or {};regenerate=set(options.get('scene_ids',[]));existing={s['id']:s for s in l['scenes']}
    according_to_ppt=options.get('according_to_ppt') is True
    force_skill=((options.get('force_skill_layout') is True) or options.get('rebuild_mode')=='skill') and not preview_only
    if force_skill:
        options=dict(options);options['force_skill_layout']=True;options['rebuild_mode']='skill'
        options['rebuild_layout']=True
    rebuild=(options.get('rebuild_layout') is True or force_skill) and not preview_only
    if any(s.get('locked') for sid,s in existing.items() if sid in regenerate):raise ValueError('所选分镜已锁定，请先解锁')
    engine,rule_states=project_engine(d)
    if rule_states is None:rule_states={k:v for k,v in service.decisions.rule_states().items() if v.get('scope','general')=='general'}
    legacy=any(e.get('event')=='import_existing_verified_assets_and_rough_cut' for e in d.get('events',[]))
    course=l.get('course') if legacy else None
    sources=[copy.deepcopy(s) for s in service.decisions.scenes if s.get('course')==course] if course else []
    previews={r['scene_id']:r for r in service.semantics.results().get('rows',[])} if course else {}
    if existing:sources=[copy.deepcopy(s['plan']['scene']) for s in l['scenes']]
    proposals={}
    if l.get('workflow_refresh_content') and existing and not regenerate and not preview_only:
        from production_content import outline
        from production_ai import enabled
        words=l.get('words',[])
        indices=[i for i,sc in enumerate(sources) if not (existing[sc['id']].get('locked') or has_manual_geometry(existing[sc['id']])) and any(sc['start']<=w['start']<sc['end'] for w in words)]
        segments=[(sources[i]['start'],sources[i]['end']) for i in indices]
        if segments:
            rows=outline(words,l.get('documents',{}).get('ppt',{}).get('pages',[]),l['duration'],work,progress,online=ai_runtime if enabled(d,'content') else None,segments=segments,sample_rules=(d.get('sample_design_rules') or {}).get('agent_rules'))
            for i,row in zip(indices,rows):
                old=sources[i];sources[i]={**old,**row['scene']};proposals[old['id']]=row
    if not sources:
        from production_content import outline
        from production_ai import enabled
        rows=outline(l.get('words',[]),l.get('documents',{}).get('ppt',{}).get('pages',[]),l['duration'],work,progress,online=ai_runtime if enabled(d,'content') and not preview_only else None,preview=preview_only,sample_rules=(d.get('sample_design_rules') or {}).get('agent_rules'))
        for i,row in enumerate(rows):
            scene=row['scene'];scene['id']=l['id']+'-'+str(i+1);sources.append(scene);proposals[scene['id']]=row
    from production_visual_profile import profile as visual_profile,use_project_layout,geometry_issues,apply_title
    from production_ppt_layout import native_pages
    visual=visual_profile(d)
    cache=service.store.folder(d['id'])/'design-media'/'ppt-layout' if hasattr(service.store,'folder') else None
    scenes=[];profile=project_profile(d)
    from production_ppt_images import lesson_content_images,select_content_image
    content_images=lesson_content_images(l,work)
    targets=sum(not existing.get(scene['id'],{}).get('locked') and (not regenerate or scene['id'] in regenerate) for scene in sources)
    completed=0;seen_modes=set()
    for index,scene in enumerate(sources):
        scene['start']=round(scene['start']*30)/30;scene['end']=round(scene['end']*30)/30
        if not scene.get('source_kept_spans'):scene['source_kept_spans']=output_source_spans(scene['start'],scene['end'],l.get('kept_spans',[{'source_start':0,'source_end':l['duration'],'output_start':0,'output_end':l['duration']}]))
        if scene.get('ppt_pages'):
            scene['figure']=select_content_image(scene,l,content_images,work)
        layout_lesson={**l,'media_library':list(l.get('media_library') or [])}
        if scene.get('figure') and scene.get('ppt_pages'):
            layout_lesson['media_library'].append({'path':scene['figure'],'origin':'provided_ppt','label':'关联课件内容图'})
        if not scene.get('figure') and l.get('media_library'):
            candidates=[row for row in l['media_library'] if row.get('origin')!='provided_ppt']
            text=scene['title']+''.join(point_text(p) for p in scene['points']);best=max(candidates,key=lambda m:sum(c in m['label'] for c in set(text)),default=None)
            if best and sum(c in best['label'] for c in set(text))>=3:scene['figure']=best['path']
        old=existing.get(scene['id'])
        previous=previews.get(scene['id'])
        if scene['id'] in proposals:previous=None
        if previous and previous.get('proposal') and reference_scene_key(previous['proposal']['scene'])!=reference_scene_key(scene):previous=None
        if old and not preview_only and ((regenerate and scene['id'] not in regenerate) or old.get('locked')):
            kept=copy.deepcopy(old)
            scenes.append(kept);continue
        progress('design',counted_message('生成设计稿',completed,targets,'画面')+' · 画面 '+scene['id']+'｜'+scene['title'])
        # The button means re-evaluate the current rules, not return the old plan.
        # Source text and explicit user choices remain higher priority than rules.
        user_mode=(old or {}).get('plan',{}).get('override') or {}
        preserve_manual=bool(old and not regenerate and not rebuild and old.get('plan',{}).get('layout') and has_manual_geometry(old))
        if preserve_manual:
            prior=old['plan'];facts=copy.deepcopy(prior['features'])
            overrides=[{**user_mode,'scope_key':d['name']}] if user_mode.get('scope')=='manual' else None
            ppt_edit=prior.get('ppt_layout') or {}
            if any(ppt_edit.get(k) for k in ('reflow_text','text_contrast','text_position_overrides')):
                overrides=[{'scope':'manual','scope_key':d['name'],'mode':prior['mode']}]
            plan=engine.evaluate(scene,profile,facts,overrides,trial=True,rule_states=rule_states)
            if plan['mode']==prior['mode']:
                plan['layout']=copy.deepcopy(prior['layout'])
                if any(ppt_edit.get(k) for k in ('reflow_text','text_contrast','text_position_overrides')):
                    plan['ppt_layout']=copy.deepcopy(ppt_edit)
                plan['notes'].append('重算通用规则，保留当前人工文字和对象位置；补齐段前标记后仍检查安全框')
                for key in ('formula','figure_path','figure_identity','figure_typography'):
                    if key in prior:plan[key]=copy.deepcopy(prior[key])
            plan['blockers']+=[b for b in prior.get('blockers',[]) if any(k in b for k in ('引用','语义判断待核','此前模型'))]
        elif previous and previous.get('proposal') and not rebuild:plan=copy.deepcopy(previous['proposal'])
        else:
            semantic=((old or {}).get('semantic') or {}).get('result') or {}
            facts=proposals.get(scene['id'],{}).get('facts') if scene['id'] in proposals else semantic.get('facts') if semantic.get('ready_for_candidate_trial') else None
            overrides=[{**user_mode,'scope_key':d['name']}] if user_mode.get('scope')=='manual' else None
            plan=engine.evaluate(scene,profile,facts,overrides,trial=True,rule_states=rule_states)
            if plan['layout']:
                plan['layout']=safe_layout(plan)
                if plan['mode']=='side' and (plan['layout']['issues'] or plan['layout']['split_review_required']) and not overrides:plan=engine.evaluate(scene,profile,{**(facts or {}),'side_legible':False},trial=True,rule_states=rule_states);plan['layout']=safe_layout(plan)
        if plan['layout'] and len(plan['layout']['pages'])>1:plan['blockers'].append('正文需要分页或提炼，请调整后审核')
        if previous and not previous.get('proposal'):plan['blockers'].append('此前模型引用不符，需人工核对本段教学任务')
        if old and old.get('semantic') and not (old['semantic'].get('result') or {}).get('ready_for_candidate_trial') and not old.get('content_checked_by_user'):plan['blockers'].append('语义判断待核，保留原始模型记录供核对')
        plan['blockers']+=proposals.get(scene['id'],{}).get('blockers',[])
        from production_defects import for_scene
        defects=for_scene(l,scene)
        if defects:
            facts={**plan['features'],'presenter_defect_verified':True,'relevant_full_content':bool(scene['points'] or scene.get('figure')),'fullscreen_available':True}
            plan=engine.evaluate(scene,profile,facts,trial=True,rule_states=rule_states);plan['layout']=safe_layout(plan) if plan['layout'] else None;plan['defect_candidate_ids']=[r['id'] for r in defects];plan['autonomous_defect_detection_used']=True
            plan['blockers']+=proposals.get(scene['id'],{}).get('blockers',[])
            if previous and not previous.get('proposal'):plan['blockers'].append('此前模型引用不符，需人工核对本段教学任务')
            plan['blockers']+=['人物异常候选 '+r['id']+' 待核对' for r in defects if not r['reviewed']]
        if not scene.get('source_kept_spans'):
            scene['source_kept_spans']=output_source_spans(scene['start'],scene['end'],l.get('kept_spans',[{'source_start':0,'source_end':l['duration'],'output_start':0,'output_end':l['duration']}]))
            plan['scene']['source_kept_spans']=scene['source_kept_spans']
        plan=automatic_opening(engine,d,plan,rule_states)
        if preview_only and plan['mode'] in seen_modes:continue
        region=d['regions'].get(plan['mode'])
        if region and region.get('confirmed') and plan.get('layout') and not (visual and not preserve_manual):
            oldbox=plan['layout']['box'];sx=region['w']/oldbox['w'];sy=region['h']/oldbox['h']
            for n in plan['layout']['nodes']:
                n.update(x=region['x']+(n['x']-oldbox['x'])*sx,y=region['y']+(n['y']-oldbox['y'])*sy,w=n['w']*sx)
                for part in n.get('parts') or []:part['x']*=sx;part['w']*=sx
            image=plan['layout'].get('image')
            if image:image.update(x=region['x']+(image['x']-oldbox['x'])*sx,y=region['y']+(image['y']-oldbox['y'])*sy,w=image['w']*sx,h=image['h']*sy)
            plan['layout']['box']={k:region[k] for k in ('x','y','w','h')}
        plan=typography_plan(plan,d['typography'])
        if visual and not preserve_manual:
            pages=[page for page in scene.get('ppt_pages',[]) if according_to_ppt and type(page) is int and page>0]
            # Matched PPT pages inherit sample/PPT layout: on sample path, side preference yields to full.
            if (pages and visual.get('ppt_body') and not force_skill and plan['mode']=='side'
                    and (rebuild or options.get('rebuild_mode')=='sample')):
                prior_blockers=list(plan.get('blockers',[]))
                trial=engine.evaluate(plan['scene'],profile,plan['features'],
                    [{'scope':'project','scope_key':d['name'],'mode':'full','reason':'matched PPT page uses project sample layout'}],
                    trial=True,rule_states=rule_states)
                if trial.get('layout'):
                    trial['layout']=safe_layout(trial)
                    trial['blockers']=list(dict.fromkeys(trial.get('blockers',[])+prior_blockers))
                    trial['rule_trace']=list(plan.get('rule_trace',[]))+[{
                        'id':'sample-ppt-matched-full','title':'matched PPT page full sample layout',
                        'reason':'scene matched a PPT page; keep native sample page instead of side stack','scope':'project'}]
                    plan=trial
                    plan=typography_plan(plan,d['typography'])
            # Sample rebuild still uses PPT pages (object split). Only skill force skips native stick.
            native=native_pages(d,l,work,pages[:1],cache) if according_to_ppt and pages and plan['mode']=='full' and visual.get('ppt_body') and not force_skill else {}
            use_project_layout(d,layout_lesson,plan,native,allow_ppt=according_to_ppt)
        elif visual:apply_title(d,plan)
        from project_layout_rules import generation_rules
        rule_scene={'id':scene['id'],'plan':plan}
        generation_rules(d,l,rule_scene,manual=preserve_manual);plan=rule_scene['plan']
        plan['rule_application']={'catalog_hash':engine.policy_hash,'rule_ids':[r['id'] for r in plan['rule_trace']],'at':now(),'refreshed':True,'manual_layout_preserved':preserve_manual}
        layout=plan.get('layout') or {}
        if plan.get('ppt_layout') and layout.get('kind')=='ppt_editable_objects' and layout.get('nodes'):
            from rule_execution import anchor_layout_nodes
            timing=anchor_layout_nodes(scene,l['words'],layout['nodes']);plan['reveal_timing']=timing
            old_timing=(old or {}).get('plan',{}).get('reveal_timing',{})
            if old and (old.get('plan') or {}).get('layout',{}).get('kind')=='ppt_editable_objects':
                for item in old_timing.get('items',[]):
                    if item.get('status')=='user_set':
                        target=next((v for v in timing['items'] if v['point_id']==item['point_id']),None)
                        if target is not None:target.update(copy.deepcopy(item))
                timing['unmatched_count']=sum(i.get('reveal_at') is None for i in timing['items']);timing['matched_count']=len(timing['items'])-timing['unmatched_count']
            plan['sample_learning']={**(plan.get('sample_learning') or {}), 'reveal':'layout_nodes', 'source':'project_sample'}
            if timing.get('whole_page_fallback'):
                note='本页 PPT 文字未能对齐口播，三分钟样片将整页同显；可在精修设置出现时机'
                if note not in plan.get('blockers',[]):plan.setdefault('blockers',[]).append(note)
            elif timing.get('estimated_count'):
                note='部分 PPT 文字块按阅读顺序估计出现时机，请在精修核对'
                if note not in plan.get('blockers',[]):plan.setdefault('blockers',[]).append(note)
        elif plan.get('ppt_layout'):
            # Whole-page PNG still appears together; no invented node reveals.
            plan['reveal_timing']={'items':[],'unmatched_count':0,'matched_count':0,'fps':30}
        elif plan.get('layout') and plan['mode']!='presenter':
            timing=anchor_points(scene,l['words']);plan['reveal_timing']=timing
            old_timing=(old or {}).get('plan',{}).get('reveal_timing',{})
            if old and old['plan']['scene']['points']==scene['points']:
                for item in old_timing.get('items',[]):
                    if item.get('status')=='user_set':
                        target=next((v for v in timing['items'] if v['point_id']==item['point_id']),None)
                        if target is not None:target.update(copy.deepcopy(item))
                timing['unmatched_count']=sum(i.get('reveal_at') is None for i in timing['items']);timing['matched_count']=len(timing['items'])-timing['unmatched_count']
            if timing['unmatched_count']:plan['blockers'].append('部分要点未找到口播锚点，请核对出现时机')
        elif plan['mode']=='presenter':plan['reveal_timing']={'items':[],'unmatched_count':0,'matched_count':0,'fps':30}
        from production_background_variants import choose
        choose(d,plan,(old or {}).get('plan'))
        _assets(service,d,l,plan,work)
        history=copy.deepcopy(old.get('history',[])) if old else []
        if old:history.append({k:v for k,v in copy.deepcopy(old).items() if k!='history'})
        saved={k:copy.deepcopy(old[k]) for k in ('semantic','content_checked_by_user','content_proposal','manual_feedback','manual_edits','project_rule_managed') if old and k in old}
        if rebuild:
            saved.pop('manual_edits',None);saved.pop('manual_feedback',None)
        scenes.append({**saved,'id':scene['id'],'plan':plan,'locked':False,'approval':None,'history':history,**({'content_proposal':proposals[scene['id']]['content_proposal']} if scene['id'] in proposals else {}),**({'manual_feedback':copy.deepcopy(previous['manual_feedback'])} if previous and previous.get('manual_feedback',{}).get('applied') else {})})
        completed+=1
        if preview_only:
            seen_modes.add(plan['mode'])
            if {'presenter','side','full'}<=seen_modes:break
    if preview_only:return scenes
    if completed:progress('design',counted_message('基础设计稿已生成',completed,completed,'画面'))
    if getattr(service,'design_skill_runtime',False):
        from production_design_skills import enhance
        scenes=enhance(service,d,l,scenes,work,progress,options,ai_runtime=ai_runtime)
    if visual.get('strict_geometry'):
        # Soft-fail: keep generated scenes so sample/PPT rebuild is not discarded when
        # one page overflows. Review UI already surfaces geometry via review_blockers.
        for s in scenes:
            if (regenerate and s['id'] not in regenerate):continue
            plan=s['plan']
            if plan['mode'] in ('side','full') and plan.get('title_theme')!=visual['title_theme']:
                msg=f'画面 {s["id"]} 仍使用旧标题样式，请先解锁并更新'
                plan.setdefault('blockers',[])
                if msg not in plan['blockers']:plan['blockers'].append(msg)
            from production_visual_profile import scrub_image_geometry_blockers
            scrub_image_geometry_blockers(plan)
            issues=geometry_issues(plan,project=d)
            if issues:
                plan.setdefault('blockers',[])
                for issue in issues:
                    note=f'未通过版面检查：{issue}'
                    if note not in plan['blockers']:plan['blockers'].append(note)
    
    def resources(current):current.setdefault('resources',{}).update(d.get('resources',{}))
    service.store.mutate(d['id'],'register_design_media',resources)
    return scenes

def _namebar(d,plan,work=None):
    if not plan.get('namebar',{}).get('required'):return
    urls=plan.setdefault('asset_urls',{});urls.pop('namebar',None);plan.pop('namebar_path',None)
    size_warning='P11：请补充人名条姓名和资料层级字号'
    plan['blockers']=[b for b in plan['blockers'] if b!=size_warning]
    bar=d['shared'].get('namebar');teacher=d.get('instructor',{})
    if bar and bar.get('contains_name_verified'):
        from production_backgrounds import motion
        from production_namebars import full_canvas,prepare_preview
        path=Path(bar['path']);result={'required':True,'status':'ready','action':'reuse_provided_asset'}
        if motion(path):
            from production_visual_profile import profile
            poster_at=profile(d).get('namebar_preview_second')
            info=prepare_preview(path,work,poster_at) if work and poster_at is not None else (
                bar.get('motion') or prepare_preview(path,work))
            path=Path(info['poster']['path'])
            result.update(full_canvas=info['full_canvas'],video={k:info[k] for k in ('duration','codec','stream_index','fingerprint')})
            result['video']['path']=bar['path']
        else:
            with Image.open(path) as im:result['full_canvas']=full_canvas(*im.size)
        geometry=bar.get('asset_box')
        if geometry:
            result['asset_box']=geometry
        elif not result['full_canvas']:
            with Image.open(path) as image:
                w,h=image.size
            scale=min(1,1920/w,1080/h)
            w,h=round(w*scale),round(h*scale)
            from production_visual_profile import record_fallback
            result['asset_box']=record_fallback(plan,'namebar.asset_box',{'x':0,'y':1080-h,'w':w,'h':h},'未指定位置，按资产实际尺寸底部对齐预览')
        urls['namebar']=_resource(d,path);plan['namebar_path']=str(path);plan['namebar']=result
    elif teacher.get('verified') and teacher.get('name'):
        plan['namebar']={'required':True,'status':'ready','action':'render_text',**teacher}
        from production_visual_profile import record_fallback,profile
        styles=profile(d).get('namebar_text_styles')
        if styles:
            plan['namebar']['text_styles']=styles
        else:
            record_fallback(plan,'namebar.text_layout','bottom_aligned','未登记姓名条文字框，按角色字号排列')
        roles=d['typography'].get('roles',{})
        if not {'namebar.name','namebar.detail'}.issubset(roles):plan['blockers'].append(size_warning)
        else:plan['namebar'].update(name_font_size=roles['namebar.name'],detail_font_size=roles['namebar.detail'])
    else:plan['namebar']={'required':True,'status':'needs_information','action':'none'}
    if plan['namebar']['status']=='ready':plan['blockers']=[b for b in plan['blockers'] if b!='提供的人名条尚无可复用姓名，需用户提供讲师姓名；样片和PPT姓名仅作线索']
    if plan['mode']=='full' and not plan.get('presenter_inset'):
        message='开场当前为全屏，需安排首次讲师出镜与人名条或明确开场例外'
        if message not in plan['blockers']:plan['blockers'].append(message)
def semantic_design(service,d,l,work,progress,ai_runtime=None):
    if not l['scenes']:raise ValueError('先生成基础设计稿')
    from semantic_contract import model_input,cache_key,PROMPT_VERSION
    cases=[]
    for s in l['scenes']:
        if s.get('locked'):continue
        scene=s['plan']['scene'];transcript=''.join(w.get('display',w['text']) for w in l['words'] if scene['start']<=w['start']<scene['end']);image=s['plan'].get('figure_path')
        payload=model_input(scene,transcript,image);cases.append({'scene_id':scene['id'],'payload':payload,'image':image,'cache_key':cache_key(payload,sha(image) if image else None,service.semantics.meta['sha'])})
    task=work/'semantic-task.json'
    old=json.loads(task.read_text(encoding='utf-8')) if task.exists() else {}
    saved=[r for r in old.get('results',[]) if any(c['cache_key']==r.get('cache_key') for c in cases)];saved_ids={r['scene_id'] for r in saved}
    job={'id':task.stem,'status':'waiting','inputs':[c for c in cases if c['scene_id'] not in saved_ids],'cached_results':saved,'all_inputs':cases,'results':saved,'total':len(cases),'completed':len(saved),'model':'Qwen/Qwen3-VL-4B-Instruct','revision':service.semantics.meta['sha'],'prompt_version':PROMPT_VERSION};write_json(task,job)
    from production_models import run_worker
    if job['inputs']:job=run_worker('semantic_worker.py',task,work/'semantic.log',progress,'semantic')
    lookup={r['scene_id']:r for r in job['results']};result=copy.deepcopy(l['scenes']);engine,rule_states=project_engine(d)
    if rule_states is None:rule_states={k:v for k,v in service.decisions.rule_states().items() if v.get('scope','general')=='general'}
    for index,s in enumerate(result):
        if s.get('locked'):continue
        row=lookup.get(s['id']);s['semantic']=row
        if s['plan'].get('title_theme'):continue
        if s.get('history') or s.get('manual_feedback',{}).get('applied') or s.get('content_checked_by_user'):continue # Explicit user choices outrank a new model proposal.
        if not row or not (row.get('result') or {}).get('ready_for_candidate_trial'):s['plan']['blockers'].append('语义判断待核，保留原设计');s['approval']=None;continue
        profile=project_profile(d)
        plan=engine.evaluate(s['plan']['scene'],profile,row['result']['facts'],trial=True,rule_states=rule_states)
        if plan['layout']:plan['layout']=safe_layout(plan)
        plan=automatic_opening(engine,d,plan,rule_states);_namebar(d,plan,work)
        if plan['mode']=='presenter':plan['reveal_timing']={'items':[],'unmatched_count':0,'matched_count':0,'fps':30}
        else:plan['reveal_timing']=anchor_points(plan['scene'],l['words'])
        plan=typography_plan(plan,d['typography'])
        from project_layout_rules import generation_rules
        rule_scene={'id':s['id'],'plan':plan};generation_rules(d,l,rule_scene);plan=rule_scene['plan']
        from production_background_variants import choose
        choose(d,plan,s['plan'])
        _assets(service,d,l,plan,work);s.update(plan=plan,approval=None)
    if getattr(service,'design_skill_runtime',False):
        from production_design_skills import enhance
        result=enhance(service,d,l,result,work,progress,ai_runtime=ai_runtime)
    service.store.mutate(d['id'],'register_semantic_media',lambda p:p.setdefault('resources',{}).update(d.get('resources',{})))
    return result
def rounded_kept_spans(duration,cuts):
    spans=[(round(a*30)/30,min(math.floor(duration*30)/30,round(b*30)/30)) for a,b in kept_spans(duration,cuts)]
    return [(a,b) for a,b in spans if b>a]

def build_rough_audio(lesson,work,progress):
    from production_workflow import rough_audio_signature
    audio=lesson['selected_audio'];main=lesson['assets']['main_video']['path']
    main_info=probe(main);duration=main_info['duration']
    spans=rounded_kept_spans(duration,lesson['cuts'])
    if not spans:raise ValueError('删剪后没有可试听的内容')
    audio_info=main_info if audio['path']==main else probe(audio['path'])
    stream=next((s for s in audio_info['streams'] if s['codec_type']=='audio' and s['index']==audio['stream_index']),None)
    if not stream:raise ValueError('已选主收音的音轨已不存在')
    try:audio_duration=float(stream.get('duration') or audio_info['duration'])
    except (ValueError,TypeError):audio_duration=audio_info['duration']
    parts=[]
    for i,(start,end) in enumerate(spans):
        progress('rough_audio',counted_message('拼接保留音频',i,len(spans),'段'))
        part=work/f'rough-audio-{i:04d}.wav';parts.append(part)
        if part.exists():continue
        length=end-start;offset=start+lesson.get('av_offset',0)
        filters=[]
        if offset+length<=0 or (audio_duration>0 and offset>=audio_duration):
            inputs=['-f','lavfi','-i','anullsrc=r=48000:cl=stereo'];mapping='0:a:0'
        else:
            inputs=['-ss',max(0,offset),'-i',audio['path']];mapping=f'0:{audio["stream_index"]}'
            if audio['channel'] in ('left','right'):
                channel=0 if audio['channel']=='left' else 1
                filters.append(f'pan=stereo|c0=c{channel}|c1=c{channel}')
            if offset<0:filters.append(f'adelay={round(-offset*1000)}:all=1')
        filters.append('apad')
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y',*inputs,'-map',mapping,'-vn',
             '-af',','.join(filters),'-t',length,'-c:a','pcm_s16le','-ar',48000,'-ac',2,part],180)
    listing=work/'rough-audio-concat.txt'
    listing.write_text('\n'.join("file '"+part.resolve().as_posix().replace("'","'\\''")+"'" for part in parts),encoding='utf-8')
    output=work/'rough-listening.mp3'
    run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','concat','-safe','0','-i',listing,
         '-c:a','libmp3lame','-b:a','128k',output],180)
    return {'path':str(output),'duration':sum(b-a for a,b in spans),'signature':rough_audio_signature(lesson)}

def build_rough_video(lesson,work,progress):
    main=lesson['assets']['main_video']['path']
    audio=lesson['rough_audio']
    spans=rounded_kept_spans(probe(main)['duration'],lesson['cuts'])
    parts=[]
    ffmpeg=MEDIA_BIN/'ffmpeg.exe'
    for index,(start,end) in enumerate(spans):
        progress('rough_video',counted_message('生成粗剪画面',index,len(spans),'段'))
        part=work/f'rough-video-{index:04d}.mp4'
        parts.append(part)
        if part.is_file():
            continue
        run([ffmpeg,'-v','error','-y','-ss',f'{start:.6f}','-i',main,
             '-an','-map','0:v:0','-vf','scale=trunc(min(960\\,iw)/2)*2:-2,setsar=1,fps=30,tpad=stop_mode=clone:stop_duration=0.2',
             '-frames:v',round((end-start)*30),'-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',part],
            timeout=max(180,round((end-start)*4)))
    listing=work/'rough-video-concat.txt'
    listing.write_text('\n'.join("file '"+p.resolve().as_posix().replace("'","'\\''")+"'" for p in parts),encoding='utf-8')
    output=work/f'rough-preview-{uid()}.mp4'
    run([ffmpeg,'-v','error','-y','-f','concat','-safe','0','-i',listing,'-i',audio['path'],
         '-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-movflags','+faststart','-t',
         f'{audio["duration"]:.6f}',output],timeout=max(180,round(audio['duration'])))
    if abs(probe(output)['duration']-audio['duration'])>.08:
        raise ValueError('粗剪视频时长与已确认的试听音轨不一致')
    return {**audio,'path':str(output)}

def compose(service,d,l,work,progress):
    issues=material_issues(d,l)
    if issues:raise ValueError('；'.join(issues))
    if not l.get('selected_audio') or not l.get('sync_confirmed') or not l.get('cut_reviewed'):raise ValueError('先选择音轨、确认同步并审核删剪记录')
    main=l['assets']['main_video']['path'];audio=l['selected_audio'];info=probe(main);duration=info['duration'];spans=rounded_kept_spans(duration,l['cuts']);parts=[]
    background=d['shared']['person_background']['path']
    # Real FFmpeg keying. Settings are editable project data, and never overwrite the source.
    from production_background_variants import keying_graph,keying_identity
    graph=keying_graph(d,l)
    for i,(a,b) in enumerate(spans):
        progress('compose',counted_message('合成保留片段',i,len(spans),'段'));out=work/f'kept-{i:04d}.mkv'
        if not out.exists():
            from production_backgrounds import STILLS
            loop=['-loop','1'] if Path(background).suffix.lower() in STILLS else ['-stream_loop','-1']
            af=[]
            if audio['channel']!='stereo':
                ch='0' if audio['channel']=='left' else '1';af.append(f'pan=stereo|c0=c{ch}|c1=c{ch}')
            if a+l['av_offset']<0:af.append('adelay='+str(round(-(a+l['av_offset'])*1000))+':all=1')
            af.append('apad');audio_args=['-af',','.join(af)]
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y',*loop,'-i',background,'-ss',a,'-t',b-a,'-i',main,'-ss',max(0,a+l['av_offset']),'-t',b-a,'-i',audio['path'],'-filter_complex',graph,'-map','[v]','-map',f'2:{audio["stream_index"]}',*audio_args,'-r','30','-c:v','h264_nvenc','-preset','p4','-cq','20','-pix_fmt','yuv420p','-c:a','pcm_s16le','-ar','48000','-ac','2','-t',b-a,out])
        parts.append(out)
    combined=work/'rough.mp4';concat(parts,combined,work)
    words=[];cursor=0;mapping=[]
    for span_index,(a,b) in enumerate(spans):
        for w in l.get('source_words',l['words']):
            if a<=w['start']<b:words.append({**w,'source_start':w['start'],'source_end':w['end'],'start':cursor+w['start']-a,'end':cursor+min(w['end'],b)-a,'kept_span':span_index})
        mapping.append({'source_start':a,'source_end':b,'output_start':cursor,'output_end':cursor+b-a});cursor+=b-a
    templates=copy.deepcopy(l.get('scene_templates',{}));templates.update({s['id']:s for s in l['scenes']})
    rebased,report=rebase_scenes(list(templates.values()),mapping,words,cursor) if templates else ([],{})
    identity=keying_identity(d,l)
    preview_lesson={**l,'composition':{'path':str(combined),'background_identity':d['shared']['person_background'].get('fingerprint'),'keying_identity':identity},'kept_spans':mapping,'duration':cursor}
    for s in rebased:
        s['plan']=typography_plan(s['plan'],d['typography']);_assets(service,d,preview_lesson,s['plan'],work)
    service.store.mutate(d['id'],'register_rebased_media',lambda p:p.setdefault('resources',{}).update(d.get('resources',{})))
    return {'composition':{'path':str(combined),'fingerprint':fingerprint(combined),'input_cut_signature':digest(l['cuts']),'background_identity':d['shared']['person_background'].get('fingerprint'),'keying_identity':identity},'duration':cursor,'words':words,'source_duration':duration,'kept_spans':mapping,'scenes':rebased,'scene_templates':templates,'rebase_report':report,'source_srt':None,'design_approval':None}
def concat(parts,out,work):
    listing=work/(out.stem+'-concat.txt');listing.write_text('\n'.join("file '"+str(p.resolve()).replace('\\','/').replace("'","'\\''")+"'" for p in parts),encoding='utf-8')
    codecs=['-c:v','copy','-c:a','aac','-ar','48000','-movflags','+faststart'] if out.suffix.lower()=='.mp4' else ['-c','copy']
    run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','concat','-safe','0','-i',listing,*codecs,out])
def prepare_pages(service,d,l,work,end=None,progress=None,motion_asset=False,namebar_format='mov',premiere_finishing=False):
    from course_fonts import FAMILIES,assigned_fonts
    assets=work/'assets';pages=work/'scenes';assets.mkdir(exist_ok=True);pages.mkdir(exist_ok=True)
    assigned=assigned_fonts(d)
    from course_fonts import body_font
    body=body_font(d)
    copied={body:'Course.ttf'};copy_once(body,assets/'Course.ttf')
    fonts={'body':'../assets/Course.ttf'}
    for role in ('title','emphasis'):
        if not assigned[role]:continue
        path=Path(assigned[role]['path'])
        if path not in copied:
            copied[path]=FAMILIES[role]+path.suffix.lower()
            copy_once(path,assets/copied[path])
        fonts[role]='../assets/'+copied[path]
    for role in ('side','full'):
        src=Path(d['shared'][role]['path']);out=assets/(role+'.png')
        if src.suffix.lower() in {'.png','.jpg','.jpeg','.webp'}:Image.open(src).save(out)
        else:_poster(src,5,out)
    from production_backgrounds import motion,make_motion_asset
    from production_background_variants import asset,person_clip
    from production_namebars import prepare_overlay
    task={'scenes':[],'result':str(work/'capture-result.json')};plans=[]
    for s in l['scenes']:
        plan=s['plan'];sid=s['id']
        if end is not None and plan['scene']['start']>=end:continue
        media={}
        for role in ('side','full'):
            selected=asset(d,plan,role);source=Path(selected['path']);name=sid+'-'+role+'.png'
            if source.suffix.lower() in {'.png','.jpg','.jpeg','.webp','.bmp'}:Image.open(source).save(assets/name)
            else:_poster(source,5,assets/name)
            media[role]={'poster':name,'moving':role=='full' and motion(source),'asset_id':selected['id']}
            if role=='full' and motion_asset and motion(source):
                length=max((x['plan']['scene']['end']-x['plan']['scene']['start'] for x in l['scenes'] if x['plan']['mode']=='full' and asset(d,x['plan'],'full')['id']==selected['id']),default=1)
                video='full-motion-'+selected['id']+'.mp4';make_motion_asset(source,assets/video,length,encoder='libx264' if premiere_finishing else 'h264_nvenc');media[role]['video']=video
        plan['background_media']=media
        if motion_asset and not premiere_finishing and plan['mode'] in {'side','presenter'}:
            source,offset=person_clip(service,d,l,s,work/('person-'+sid),progress or (lambda *args:None))
            if str(source)!=str(l['composition']['path']):
                name=sid+'-person.mp4';copy_once(Path(source),assets/name);media['person']={'video':name,'start':offset}
        if plan['mode']=='presenter' and plan.get('namebar',{}).get('status')!='ready':continue
        duration=plan['scene']['end']-plan['scene']['start']
        bar=plan.get('namebar',{})
        if bar.get('video'):
            if progress:progress('prepare',f'准备视频人名条 {sid}')
            visible=duration if end is None else min(duration,end-plan['scene']['start'])
            media['namebar']=prepare_overlay(bar,assets,visible,namebar_format)
        if plan.get('figure_path'):copy_once(Path(plan['figure_path']),assets/(sid+'-figure.png'))
        if plan.get('namebar_path') and not bar.get('video'):copy_once(Path(plan['namebar_path']),assets/'namebar.png')
        if plan.get('layout') and len(plan['layout']['pages'])!=1:raise ValueError('存在未审核分页，不能静默渲染')
        page=page_document(plan,fonts);(pages/(sid+'.html')).write_text(page,encoding='utf-8')
        # Capture version shares body code but contains its background plate.
        if plan['mode']=='full' and not media['full']['moving']:bg='<img src="../assets/'+media['full']['poster']+'" style="position:absolute;inset:0;width:1920px;height:1080px;z-index:-1">'
        elif plan['mode']=='side':
            from production_visual_profile import side_box
            x,y,w,h=side_box(plan)
            bg=f'<img src="../assets/{media["side"]["poster"]}" style="position:absolute;left:{x}px;top:{y}px;width:{w}px;height:{h}px;z-index:-1">'
        else:bg=''
        capture=pages/(sid+'-capture.html');capture.write_text(page.replace('<body>','<body>'+bg),encoding='utf-8')
        timing=plan.get('reveal_timing');times={0.0}
        if timing:
            if timing['unmatched_count']:raise ValueError('正文存在未匹配口播入点，请先核对')
            times.update(i['reveal_at'] for i in timing['items'] if i['reveal_at'] is not None)
            times.update(i['reveal_at']+2 for i in timing['items'] if i['reveal_at'] is not None and i['reveal_at']+2<duration)
        states=[{'time':max(0,t),'path':str(work/(sid+f'-state-{i:03d}.png'))} for i,t in enumerate(sorted(t for t in times if t<duration))]
        task['scenes'].append({'page':str(capture),'states':states,'scene_id':sid});plans.append((s,states))
    capturetask=work/'capture-task.json';task['progress_path']=str(work/'capture-progress.json');write_json(capturetask,task);run([NODE,ROOT/'拾璟工作台/production_capture.mjs',capturetask],progress=progress,progress_file=work/'capture-progress.json')
    from production_usage_report import write_layout_evidence
    write_layout_evidence(work,[scene for scene,states in plans])
    return plans
def render_course(service,d,l,work,kind,progress):
    if not l.get('composition'):raise ValueError('人物合成尚未完成')
    end=min(180,l['duration']) if kind=='sample' else l['duration'];plans=prepare_pages(service,d,l,work,end,progress);states={s['id']:v for s,v in plans};parts=[];rough=l['composition']['path']
    total=sum(s['plan']['scene']['start']<min(end,s['plan']['scene']['end']) for s in l['scenes'])
    for s in l['scenes']:
        plan=s['plan'];scene=plan['scene'];start=scene['start'];stop=min(end,scene['end'])
        if start>=end:break
        if stop<=start:continue
        progress('render',counted_message('渲染成片画面',len(parts),total,'画面')+' · 画面 '+s['id']);out=work/(s['id']+'-render.mkv')
        if not out.exists():
            from production_backgrounds import motion,segment_command
            from production_background_variants import asset,person_clip
            chosen=asset(d,plan,'full')['path'];background=chosen if plan['mode']=='full' and motion(chosen) else None
            source,offset=(person_clip(service,d,l,s,work/('person-'+s['id']),progress) if plan['mode'] in {'side','presenter'} else (rough,start))
            bar=plan.get('background_media',{}).get('namebar')
            run(segment_command(source,offset,stop-start,states.get(s['id'],[]),out,background,
                                namebar=work/'assets'/bar['file'] if bar else None))
        parts.append(out)
    if not parts:raise ValueError('没有可渲染分镜')
    progress('finalize','画面渲染完成，正在合并视频与处理音频')
    content=work/'body.mkv';concat(parts,content,work);body_srt=subtitle_for(l,0,end)
    (work/'body.srt').write_text(body_srt,encoding='utf-8');clips=[];intro_duration=0
    for role in ('intro','outro'):
        if role=='outro' and kind=='sample':continue
        normalized=work/(role+'.mkv');src=d['shared'][role]['path'];info=probe(src);video_info=next(s for s in info['streams'] if s['codec_type']=='video');clip_duration=round(float(video_info.get('duration') or info['duration'])*30)/30
        if not any(s['codec_type']=='audio' for s in info['streams']):
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',src,'-f','lavfi','-i','anullsrc=r=48000:cl=stereo','-map','0:v:0','-map','1:a:0','-t',clip_duration,'-vf','scale=1920:1080,fps=30,setsar=1','-c:v','h264_nvenc','-c:a','pcm_s16le','-ar','48000','-ac','2',normalized])
        else:run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',src,'-vf','scale=1920:1080,fps=30,setsar=1','-t',clip_duration,'-c:v','h264_nvenc','-pix_fmt','yuv420p','-c:a','pcm_s16le','-ar','48000','-ac','2',normalized])
        if role=='intro':clips=[normalized,content];intro_duration=clip_duration
        else:clips.append(normalized)
    joined=work/'joined.mkv';concat(clips,joined,work)
    from production_subtitles import shift_srt,validate_srt
    final_srt=shift_srt(body_srt,int(round(intro_duration*1000)));checks=validate_srt(final_srt)
    if checks:raise ValueError('字幕检查未通过：'+'；'.join(checks[:5]))
    (work/'delivery.srt').write_text(final_srt,encoding='utf-8');target=work/'delivery.mp4';settings=d['output'];af=[]
    if settings.get('denoise'):af.append('afftdn=nf=-25')
    af.append('loudnorm=I='+str(float(settings.get('loudness',-16)))+':TP=-1.5:LRA=11')
    cmd=[MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',joined]
    music=d['shared'].get('music')
    if music:
        cmd+=['-stream_loop','-1','-i',music['path'],'-filter_complex',f'[1:a]volume={float(settings["music_gain"])}[music];[0:a][music]amix=inputs=2:duration=first,{",".join(af)}[a]','-map','0:v:0','-map','[a]']
    else:cmd+=['-af',','.join(af)]
    if settings.get('burn_subtitles'):
        # Use relative ASCII names to avoid Windows drive-colon parsing in libass.
        roles=d['typography']['roles'];fs=roles.get('subtitle')
        if not fs:raise ValueError('样片未定义字幕层级字号，请先补充字幕字号基准')
        from production_subtitles import as_ass
        fontsdir=work/'subtitle-font';fontsdir.mkdir(exist_ok=True)
        body_font=fontsdir/'Course.ttf';copy_once(work/'assets/Course.ttf',body_font)
        (work/'delivery.ass').write_text(as_ass(final_srt,fs,settings['subtitle_y'],font_file=body_font),encoding='utf-8')
        vf='ass=delivery.ass:fontsdir=subtitle-font,fps=30'
        cmd+=['-vf',vf,'-c:v','h264_nvenc','-pix_fmt','yuv420p']
    else:cmd+=['-vf','fps=30','-c:v','h264_nvenc','-pix_fmt','yuv420p']
    cmd+=['-c:a','aac','-b:a','192k','-ar','48000','-ac','2','-t',round(probe(joined)['duration']*30)/30,'-movflags','+faststart',target]
    run(cmd,cwd=work)
    return {'id':uid(),'kind':kind,'path':str(target),'srt':str(work/'delivery.srt'),'created':now(),'design_signature':current_design_signature(l),'input_version':l['input_version'],'output_signature':digest(d['output']),'style_version':d['style_version'],'body_duration':end,'intro_duration':intro_duration,'probe':probe(target),'formal_user_accepted':False}
def subtitle_for(l,start,end):
    if l.get('source_srt') and Path(l['source_srt']).exists():return clipped_srt(cues(Path(l['source_srt']).read_text(encoding='utf-8-sig')),start*1000,end*1000)
    from production_subtitles import from_words
    return from_words([w for w in l['words'] if start<=w['start']<end],start)
def export_project(service,d,l,work,progress):
    from production_packages import export_editable
    return export_editable(service,d,l,work,progress)

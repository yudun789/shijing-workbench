"""Local skill-guided planning, editable geometry, and rendered visual review."""
import copy,json,time
from pathlib import Path
from html import escape
from core import ROOT
from decision_engine import digest,render_plan_svg
from decision_service import write_json
from production_store import scene_signature
from design_skill_contract import policy,NAMES
from design_skill_layout import allowed,candidate,hard_issues,geometry_score
from queue_context import counted_message

def status():
    try:
        p=policy();return {'available':True,'enabled':True,'adapter_version':p['version'],'policy_hash':p['hash'],'skills':p['skills'],'mode':'local_model_with_rendered_review'}
    except (OSError,ValueError,KeyError) as exc:return {'available':False,'enabled':True,'error':str(exc)}

def inference(stage,cases,work,progress,p):
    file=work/('model-'+stage+'.json');old=json.loads(file.read_text(encoding='utf-8')) if file.is_file() else {}
    keys={c['cache_key'] for c in cases};saved=[r for r in old.get('results',[]) if r.get('cache_key') in keys and old.get('policy_hash')==p['hash']]
    job={'stage':stage,'policy_hash':p['hash'],'status':'waiting','inputs':cases,'results':saved,'completed':len(saved),'total':len(cases)};write_json(file,job)
    from production_models import run_worker
    if any(c['cache_key'] not in {r['cache_key'] for r in saved} for c in cases):job=run_worker('design_skill_worker.py',file,work/(stage+'.log'),progress,'design_skill_'+stage)
    return {r['scene_id']:r for r in job['results']}

def static_page(d,plan,path):
    svg=render_plan_svg(plan)
    for key,value in (plan.get('asset_urls') or {}).items():
        if key=='figure':local=plan.get('figure_path')
        elif value.startswith('/api/production-media/'):local=d.get('resources',{}).get(value.rsplit('/',1)[-1])
        else:local=None
        if local:
            file=Path(local).resolve()
            if not file.is_relative_to(ROOT.resolve()) or not file.is_file():raise ValueError('预览素材路径无效')
            svg=svg.replace(escape(value,quote=True),file.as_uri())
    from course_fonts import local_font_css
    path.write_text('<!doctype html><meta charset="utf-8"><style>'+local_font_css(d)+'html,body{margin:0;width:1920px;height:1080px;overflow:hidden}svg{display:block}</style>'+svg,encoding='utf-8')

def enhance(service,d,l,scenes,work,progress,options=None,ai_runtime=None):
    p=policy();options=options or {};work=work/'design-skills';work.mkdir(exist_ok=True);scope=set(options.get('scene_ids',[]));cases=[];eligible={}
    for s in scenes:
        if (scope and s['id'] not in scope) or s.get('locked'):continue
        plan=s['plan'];audit={'policy_hash':p['hash'],'skills':p['skills'],'adapter_version':p['version'],'human_approval':False}
                # Sample-first: rebuild_layout / rebuild_mode=sample never invent skill topologies.
        # Only force_skill_layout / rebuild_mode=skill enters the experimental skill path.
        force_skill=bool(options.get('force_skill_layout')) or options.get('rebuild_mode')=='skill'
        sample_rebuild=(options.get('rebuild_mode')=='sample') or (
            bool(options.get('rebuild_layout')) and not force_skill)
        if force_skill and plan.get('ppt_layout'):
            plan.pop('ppt_layout',None)
            layout=plan.get('layout') or {}
            if layout.get('kind') in ('native_ppt_layout','ppt_editable_objects'):
                layout['kind']='sample_text_stack'
        sample_kinds={'sample_text_stack','native_ppt_layout','ppt_editable_objects','ppt_editable_text'}
        if sample_rebuild or ((not force_skill) and (plan.get('ppt_layout') or (plan.get('layout') or {}).get('kind') in sample_kinds)):
            plan['design_skills']={**audit,'status':'not_applicable','reason':'sample/PPT layout path; skills skipped'};continue
        old=next((v for v in l.get('scenes',[]) if v['id']==s['id']),None)
        if old and old['plan'].get('figure_typography') and old['plan']['scene']['points']==plan['scene']['points'] and old['plan']['scene'].get('figure')==plan['scene'].get('figure'):
            for key in ('layout','figure_typography','figure_path','figure_identity'): 
                if key in old['plan']:plan[key]=copy.deepcopy(old['plan'][key])
            plan['design_skills']={**audit,'status':'preserved_fixed_chart','reason':'固定尺寸与字号的图表保留原布局'};continue
        from production_render import has_manual_geometry
        if plan.get('rule_application',{}).get('manual_layout_preserved') or (not scope and has_manual_geometry(s)):plan['design_skills']={**audit,'status':'preserved_manual','reason':'保留人工排版，未调用技能模型改动本段'};continue
        if plan['mode']=='presenter' or not plan.get('layout') or not plan['layout'].get('nodes'):plan['design_skills']={**audit,'status':'not_applicable','reason':'本段没有正文排版任务'};continue
        kinds=allowed(plan)
        if not kinds:plan['design_skills']={**audit,'status':'preserved_fixed_chart','reason':'固定尺寸图表保留，防止改变图表文字字号'};continue
        payload={'title':plan['scene']['title'],'mode':plan['mode'],'points':[n['text'] for n in plan['layout']['nodes']],'features':plan.get('features',{}),'allowed_layouts':kinds,'box':plan['layout']['box'],'font_roles':d['typography']['roles'],'picture_present':bool(plan['layout'].get('image'))}
        key=digest([scene_signature(s),p['hash'],payload]);cases.append({'scene_id':s['id'],'payload':payload,'cache_key':key});eligible[s['id']]={'scene':s,'audit':audit,'key':key}
    if not cases:return scenes
    progress('design_skill_plan',counted_message('Frontend Slides 本地或在线版式规划',0,len(cases),'画面'))
    from production_ai import enabled,skill_planning
    online_plan=enabled(d,'layout') and not options.get('local_only')
    if online_plan and ai_runtime is None:raise ValueError('在线排版策划缺少制作任务上下文，请重新排队')
    planned=skill_planning(ai_runtime,cases,work,progress,p) if online_plan else inference('plan',cases,work,progress,p)
    captures=[];reviews=[];choices={}
    for sid,entry in eligible.items():
        s=entry['scene'];row=planned[sid];prefix=digest(sid)[:12];audit=entry['audit'];plans=[];rejected=[];proposals=(row.get('result') or {}).get('candidates',[])
        if not proposals:
            s['plan']['blockers']=list(dict.fromkeys(s['plan']['blockers']+['技能版式规划未通过，请核对本段排版并确认']))
            s['plan']['design_skills']={**audit,'status':'planning_failed','reason':'本地版式规划输出未通过校验，原稿保留','planning_error':row.get('error'),'planning_task':str(work/'model-plan.json')};continue
        if not hard_issues(d,s,s):plans.append({'id':'base','name':'保留基础排版','scene':copy.deepcopy(s),'reason':'既有通用与项目规则结果'})
        for proposal in proposals:
            try:
                trial=candidate(d,l,s,proposal['layout']);issues=hard_issues(d,s,trial)
                if issues:rejected.append({'layout':proposal['layout'],'issues':issues});continue
                if any(scene_signature(trial)==scene_signature(c['scene']) for c in plans):continue
                plans.append({'id':proposal['layout'],'name':NAMES[proposal['layout']],'scene':trial,'reason':proposal['reason']})
            except (ValueError,KeyError,TypeError,StopIteration) as exc:rejected.append({'layout':proposal['layout'],'issues':[str(exc)]})
        if not plans:
            s['plan']['blockers']=list(dict.fromkeys(s['plan']['blockers']+['技能候选未通过安全检查，请核对本段排版并确认']))
            s['plan']['design_skills']={**audit,'status':'no_safe_candidate','reason':'候选均未通过安全框或层级检查，保留原稿待调整','rejected':rejected,'planning_task':str(work/'model-plan.json')};continue
        plans=plans[:3]
        for i,c in enumerate(plans):
            page=work/(prefix+'-'+str(i)+'.html');image=work/(prefix+'-'+str(i)+'.png');static_page(d,c['scene']['plan'],page)
            captures.append({'static':True,'scene_id':sid,'page':str(page),'states':[{'time':0,'path':str(image)}]});c['image']=str(image);c['geometry_score']=geometry_score(c['scene'])
        payload={'scene_title':s['plan']['scene']['title'],'points':[n['text'] for n in s['plan']['layout']['nodes']],'candidates':[{'id':c['id'],'layout':c['name'],'reason':c['reason']} for c in plans],'note':'图片顺序对应候选；标题与字号是项目已确认约束'}
        reviews.append({'scene_id':sid,'cache_key':digest([entry['key'],payload]),'payload':payload,'images':[c['image'] for c in plans]});choices[sid]={'choices':plans,'rejected':rejected}
    if captures:
        from production_render import NODE
        from production_media import run
        progress('design_skill_render','渲染技能候选，检查真实画面');capture=work/'capture.json';write_json(capture,{'result':str(work/'capture-result.json'),'scenes':captures,'progress_path':str(work/'capture-progress.json')});run([NODE,ROOT/'拾璟工作台/production_capture.mjs',capture],timeout=max(180,len(captures)*15),progress=progress,progress_file=work/'capture-progress.json',phase='design_skill_render')
    if reviews:progress('design_skill_review',counted_message('Impeccable 本地截图复核',0,len(reviews),'画面'))
    reviewed=inference('review',reviews,work,progress,p) if reviews else {}
    for sid,entry in choices.items():
        original=eligible[sid]['scene'];row=reviewed[sid];result=row.get('result');plans=entry['choices']
        candidates=[{'id':c['id'],'name':c['name'],'image':{'path':c['image']},'geometry_score':c['geometry_score']} for c in plans]
        audit={**eligible[sid]['audit'],'planning_model':'Qwen3-VL-4B-Instruct','visual_model':'Qwen3-VL-4B-Instruct','visual_review':result,'visual_error':row.get('error'),'planning_task':str(work/'model-plan.json'),'review_task':str(work/'model-review.json'),'rejected':entry['rejected'],'candidates':candidates}
        if online_plan:audit.update(planning_model=planned[sid]['source_model'],planning_source='online_text',planning_call_id=planned[sid]['call_id'])
        else:audit['planning_source']='local'
        review_ok=bool(result and result.get('acceptable'))
        chosen=next((c for c in plans if result and c['id']==result.get('choice')),None)
        if not review_ok:
            # Keep the original layout; do not silently adopt a weak geometry_score winner.
            base=next((c for c in plans if c['id']=='base'),None)
            audit.update(status='needs_visual_review',reason=(result.get('reason') if result else '本地视觉检查未通过，已保留原稿并附候选供人工选择'),chosen_layout=(base['id'] if base else None),chosen_label=(base['name'] if base else None),human_selection_required=True)
            selected=original['plan']
            selected['blockers']=list(dict.fromkeys(selected.get('blockers',[])+['技能视觉检查仍需人工核对本段排版并确认']))
            selected['design_skills']=audit
            continue
        if chosen is None:chosen=next((c for c in plans if c['id']=='base'),max(plans,key=lambda c:c['geometry_score']))
        selected=chosen['scene']['plan']
        audit.update(status='reviewed',reason=result['reason'],chosen_layout=chosen['id'],chosen_label=chosen['name'])
        selected['design_skills']=audit;original['plan']=selected
    write_json(work/'execution.json',{'policy_hash':p['hash'],'adapter_version':p['version'],'skills':p['skills'],'completed':time.time(),'scene_count':len(eligible),'reviewed_count':len(reviewed),'raw_media_uploaded':False,'paid_api_calls':0,'results':[{'id':s['id'],'status':s['plan'].get('design_skills',{}).get('status'),'layout':s['plan'].get('design_skills',{}).get('chosen_layout')} for s in scenes]})
    if online_plan:
        file=work/'execution.json';execution=json.loads(file.read_text(encoding='utf-8'));execution.update(paid_api_calls=len(planned),planning_source='online_text');write_json(file,execution)
    return scenes


def review_preserved(project,scene,work,progress,context=None):
    """Run visual review on a fixed candidate; the model cannot alter its layout."""
    from production_media import run
    from production_render import NODE

    policy_data=policy()
    work=work/'preserved-review';work.mkdir(exist_ok=True)
    page=work/'candidate.html';picture=work/'candidate.png'
    static_page(project,scene['plan'],page)
    capture=work/'capture.json'
    write_json(capture,{'result':str(work/'capture-result.json'),'scenes':[{'static':True,'scene_id':scene['id'],'page':str(page),'states':[{'time':0,'path':str(picture)}]}]})
    progress('design_skill_render','渲染保版式候选，供设计技能复核')
    run([NODE,ROOT/'拾璟工作台/production_capture.mjs',capture],timeout=90)
    plan=scene['plan']
    payload={'scene_title':plan['scene']['title'],'points':plan['scene']['points'],
             'project_constraints':{'title_style':plan.get('sample_title'),'font_roles':project['typography']['roles'],
                                    'body_safe_box':(plan.get('layout') or {}).get('box')},
             'edit_context':context or {},
             'candidates':[{'id':'preserved','layout':'按当前规则和用户意见生成','reason':'检查可读性、局部居中与越框'}]}
    case={'scene_id':scene['id'],'payload':payload,'images':[str(picture)],'cache_key':digest([scene_signature(scene),policy_data['hash'],payload])}
    row=inference('review',[case],work,progress,policy_data)[scene['id']]
    result=row.get('result')
    return {'skills':policy_data['skills'],'policy_hash':policy_data['hash'],'status':'reviewed' if result and result['acceptable'] else 'needs_visual_review',
            'visual_review':result,'review_task':str(work/'model-review.json'),'human_approval':False,
            'reason':result['reason'] if result else '视觉复核未返回可用结果，请对照预览核对'}

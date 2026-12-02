"""Project and lesson checks before a complete design run."""
from pathlib import Path

from decision_engine import digest
from production_visual_profile import geometry_issues,profile,required


def signature(project,lesson):
    from project_layout_rules import generation_signature
    from production_background_variants import keying_identity
    return digest([project['id'],lesson['id'],lesson['input_version'],project['style_version'],generation_signature(project),
                   project['typography'],project['regions'],project['shared'],project.get('background_variants'),
                   lesson.get('assets'),lesson.get('composition'),keying_identity(project,lesson)])


def report(project,lesson):
    value=lesson.get('design_preflight') or {}
    return value if value.get('signature')==signature(project,lesson) else None


def ready(project,lesson):
    if not required(project):return True
    value=report(project,lesson)
    return bool(value and value.get('approved') and not value.get('issues') and value.get('items') and value.get('portraits'))


def require_design(project,lesson,preview=False):
    from project_sample_rules import ready as rules_ready,source_key
    from production_workflow import require_main_audio
    require_main_audio(lesson)
    if required(project) and not source_key(project):raise ValueError('请先在素材页关联本项目样片')
    if not rules_ready(project):raise ValueError('先在「项目规则」查看并确认本项目的样片设计规则')
    if required(project) and not profile(project):raise ValueError('请先确认本项目样片的标题样式和正文安全框')
    if not preview and not ready(project,lesson):
        value=report(project,lesson)
        if value and value.get('issues'):
            raise ValueError('本课预检有问题，请到「项目规则」查看样张，修正后重新预检')
        if value:raise ValueError('本课预检样张已生成，请到「项目规则」确认')
        raise ValueError('请到「项目规则」生成并确认当前课节的预检样张')


def approve(project,lesson,token):
    require_design(project,lesson,preview=True)
    value=report(project,lesson)
    if not value or value['token']!=token:raise ValueError('预检样张已经过期，请重新生成并查看')
    if value['issues'] or not value['items'] or not value['portraits']:raise ValueError('请先解决预检问题，再确认')
    value['approved']=True


def prepare(service,project,lesson,work,progress,job=None,path_step=None):
    from production_design_skills import static_page
    from production_media import run
    from production_pipeline import material_issues
    from production_render import NODE,_poster,build_design
    from production_store import uid
    from decision_service import write_json

    require_design(project,lesson,preview=True)
    composition=lesson.get('composition') or {}
    if not project['typography'].get('confirmed') or not composition.get('path'):
        raise ValueError('请先确认字号并完成人物合成')
    if issues:=material_issues(project,lesson):raise ValueError('；'.join(issues))
    scenes=build_design(service,project,lesson,work,progress,preview_only=True)
    from production_agent_policy import active
    review_issues=[]
    if active(project) and scenes and job is not None:
        scenes,review_issues=review_preview(service,project,lesson,scenes,work,progress,job,path_step)
    items=[];issues=list(review_issues);portraits=[];captures=[]
    for index,scene in enumerate(scenes,1):
        plan=scene['plan'];picture=work/f'preflight-{index}.png';page=work/f'preflight-{index}.html'
        for issue in geometry_issues(plan,project=project):issues.append(f'{plan["scene"]["title"]}（{scene["id"]}） · {issue}')
        if plan['mode'] in {'presenter','side'} and not plan.get('asset_urls',{}).get('portrait'):
            issues.append(f'{plan["scene"]["title"]} · 缺少人物合成画面')
        static_page(project,plan,page)
        captures.append({'static':True,'page':str(page),'states':[{'time':0,'path':str(picture)}]})
        items.append({'title':plan['scene']['title'],'mode':plan['mode'],'image':{'path':str(picture)}})
    if not items:issues.append('未找到可预检的画面')
    if captures:
        task=work/'preflight-capture.json'
        write_json(task,{'scenes':captures,'result':str(work/'preflight-capture-result.json')})
        run([NODE,Path(__file__).with_name('production_capture.mjs'),task],90)
    for index,fraction in enumerate((.12,.5,.85),1):
        second=round(lesson['duration']*fraction,2)
        output=_poster(composition['path'],second,work/f'person-{index}.jpg')
        portraits.append({'second':second,'image':{'path':str(output)}})
    return {'token':uid(),'signature':signature(project,lesson),'items':items,'issues':issues,'portraits':portraits,'approved':False}


def review_preview(service,project,lesson,scenes,work,progress,job,path_step):
    from production_agent_review import review_and_replan

    return review_and_replan(service,project,lesson,scenes,work,progress,job,path_step,{},preview=True)

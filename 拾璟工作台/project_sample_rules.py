"""Evidence and reviewed, executable preferences from the project's sample."""
from pathlib import Path
import re
import subprocess

from sample_video_evidence import VISUAL_REQUEST, measured_fields, title_observations
from decision_engine import digest
from production_store import now

SAMPLE_PROMPT='''逐张观察中文课程样片截图，只描述可见内容。只返回 JSON，必填 mode（opening、presenter、side、full、other）、align（left、center、right、unknown）、observation（一句中文）。若 side 或 full 中有可见的独立标题，再输出 title，包含 box（以1920×1080画布的整数 x,y,w,h 表示标题可用区域，不含正文）、color（#RRGGBB）、align（left、center、right）、weight（可辨认的实际字重）、background（独立标题底色，纯文本留空）、radius（可辨认时记录像素）、marker（独立装饰条，含 box 和 color，没有则省略）。能确认时输出 body（标题区域下方可用的正文区域 x,y,w,h）和 body_color（#RRGGBB），side 可输出 side_board（侧板可见范围 x,y,w,h）。模糊或没有标题时省略对应字段。'''

ALIGN_ALIASES={
    'left':'left','center':'center','right':'right','unknown':'unknown',
    '左':'left','居左':'left','左对齐':'left','靠左':'left',
    '中':'center','居中':'center','中对齐':'center','居中对齐':'center',
    '右':'right','居右':'right','右对齐':'right','靠右':'right',
}
MODE_ALIASES={
    'opening':'opening','intro':'opening','presenter_intro':'presenter','lecturer':'presenter',
    'talking_head':'presenter','presenter':'presenter','出镜':'presenter','讲师':'presenter',
    'side':'side','side_board':'side','side_panel':'side','presenter_with_board':'side','侧板':'side',
    'full':'full','full_screen':'full','text_explanation':'full','method_explanation':'full',
    'diagram_explanation':'full','overview_with_diagram':'full','interactive_question':'full','全屏':'full',
    'other':'other','ending':'ending','outro':'ending','片尾':'ending',
}


SAMPLE_PROMPT += VISUAL_REQUEST


def _normalize_box_field(value):
    from production_visual_profile import box_values,extracted_box_color
    box=box_values(value,'样片建议区域')
    color=extracted_box_color(value)
    return [box['x'],box['y'],box['w'],box['h']],color


def _normalize_title_field(value):
    from production_visual_profile import title_spec
    spec=title_spec(value,'样片建议区域')
    result={'box':[spec['x'],spec['y'],spec['w'],spec['h']],
            **{key:spec[key] for key in ('color','background','align','weight','radius')}}
    result['field_sources']={key:('sample_estimate' if value.get(key) is not None else 'unobserved')
                             for key in ('box','color','background','align','weight','radius','marker')}
    marker=spec.get('marker')
    if marker:
        result['marker']={'box':[marker['x'],marker['y'],marker['w'],marker['h']],'color':marker['color']}
    return result


def check_frame(raw,case):
    from design_skill_contract import json_result
    value=raw if isinstance(raw,dict) else json_result(raw)
    value=dict(value)
    value['mode']=normalize_mode(value.get('mode'))
    value['align']=normalize_align(value.get('align'))
    if not {'mode','align','observation'}<=set(value) or value['mode'] not in ('opening','ending','presenter','side','full','other') or value['align'] not in ('left','center','right','unknown'):
        raise ValueError('样片画面类别无效')
    if not isinstance(value['observation'],str) or not 1<=len(value['observation'])<=150:
        raise ValueError('请用一句话描述可见画面')
    result={key:value[key] for key in ('mode','align','observation')}
    result.update(measured_fields(value))
    extra = title_observations(value.get('title'))
    if extra:
        result['title_visual_observations'] = extra
    if isinstance(value.get('visible_title'),str) and 0 < len(value['visible_title']) <= 180:
        result['visible_title'] = value['visible_title']
    geometry={}
    for key in ('title','body','side_board'):
        if key not in value:continue
        try:
            if key=='title':
                geometry[key]=_normalize_title_field(value[key])
            else:
                box,color=_normalize_box_field(value[key])
                geometry[key]=box
                if key=='body' and color and 'body_color' not in value:
                    value['body_color']=color
        except ValueError:
            continue
    if isinstance(value.get('body_color'),str) and re.fullmatch(r'#[0-9a-fA-F]{6}',value['body_color']):
        result['body_color']=value['body_color']
    observed_mode=result['mode']
    result['mode']=promote_content_mode(observed_mode,geometry,value.get('observation',''))
    if result['mode']!=observed_mode:
        result['classification']={'source':'inference','original':observed_mode,'method':'box_size_and_description'}
    result.update(geometry)
    return result


def normalize_align(value):
    if not isinstance(value,str):
        return 'unknown'
    text=value.strip()
    if text in ALIGN_ALIASES:
        return ALIGN_ALIASES[text]
    lowered=text.lower()
    if lowered in ALIGN_ALIASES:
        return ALIGN_ALIASES[lowered]
    for key,mapped in ALIGN_ALIASES.items():
        if key and key in text:
            return mapped
    return 'unknown'


def normalize_mode(value):
    if not isinstance(value,str):
        return 'other'
    text=value.strip()
    if text in MODE_ALIASES:
        return MODE_ALIASES[text]
    lowered=text.lower().replace('-','_').replace(' ','_')
    if lowered in MODE_ALIASES:
        return MODE_ALIASES[lowered]
    for key,mapped in MODE_ALIASES.items():
        if key and key in text:
            return mapped
    return 'other'


def box_area(box):
    if not box or len(box)<4:
        return 0
    return max(0,box[2])*max(0,box[3])


def promote_content_mode(mode,geometry,observation):
    if mode in ('side','full','presenter','ending'):
        return mode
    title=geometry.get('title') or {}
    body=geometry.get('body')
    title_box=title.get('box') if isinstance(title,dict) else None
    width=0
    if body:
        width=max(width,body[2])
    if title_box:
        width=max(width,title_box[2])
    large=box_area(body or title_box or [])>=800*200 or width>=800
    if not large:
        return mode
    text=observation or ''
    if geometry.get('side_board') or re.search('侧板|同屏',text):
        return 'side'
    return 'full'


def observe_frame(raw,case=None):
    if not isinstance(raw,dict):
        try:
            return check_frame(raw,case)
        except ValueError:
            return {'mode':'other','align':'unknown','observation':'此帧未能可靠分类，请查看截图。'}
    try:
        return check_frame(raw,case)
    except ValueError:
        observation=raw.get('observation') if isinstance(raw.get('observation'),str) and raw['observation'].strip() else '此帧未能可靠分类，请查看截图。'
        return {'mode':'other','align':'unknown','observation':observation[:150]}


def source_key(project):
    sample=project.get('shared',{}).get('sample') or {}
    return sample.get('fingerprint') or ({'path':sample['path']} if sample.get('path') else None)

def check_report_source(project,report):
    from sample_analysis_report import project_source
    evidence=report.get('sample_evidence')
    if source_key(project)!=report['source'] or (evidence and evidence['project_source']!=project_source(project)):
        raise ValueError('分析期间样片或样品工程已变化，请重新排队')


def current(project):
    source=source_key(project)
    report=project.get('sample_design_rules')
    if not source or not report or report.get('source') != source:
        return None
    evidence=report.get('sample_evidence')
    if evidence:
        from sample_analysis_report import project_source
        if evidence['project_source'] != project_source(project):
            return None
    return report

def accepted(project):
    report=current(project)
    return set(report.get('accepted',[])) if report and report.get('reviewed_at') and not report.get('auto_confirmed') else set()

def ready(project):
    report=current(project)
    return not source_key(project) or bool(report and (report.get('analysis_complete') or report.get('reviewed_at')))

def signature(project):
    report=current(project)
    if not report or not ready(project):
        return None
    fields=[report['source'],report.get('generated_at'),sorted(accepted(project))]
    if report.get('sample_evidence'):
        fields.extend((report['sample_evidence']['project_source'],report['sample_evidence']['groups']))
    return digest(fields)

def requires_regeneration(project,lesson):
    return bool(source_key(project) and (not ready(project) or lesson.get('sample_rules_signature')!=signature(project)))

def report_for(project,frames,method):
    sample=project['shared']['sample']
    return {'source':source_key(project),'sample_name':Path(sample['path']).name,'method':method,
            'frames':frames,'rules':[],'generated_at':now(),'accepted':[]}


def confirm(project,selection,expected_report):
    report=current(project)
    if not report or digest([report['source'],report['generated_at']])!=expected_report:
        raise ValueError('样片规则报告已更新，请重新查看后确认')
    if not isinstance(selection,list) or not all(isinstance(k,str) for k in selection) or set(selection)-{r['id'] for r in report['rules']}:
        raise ValueError('请选择当前报告中的规则')
    report.update(accepted=sorted(set(selection)),reviewed_at=now(),auto_confirmed=False)
    for lesson in project['lessons']:
        if lesson.get('sample_rules_signature')!=signature(project):lesson['design_approval']=None

def auto_confirm_report(project,report):
    # Compatibility entry point for old clients. Recording analysis never grants approval.
    report['analysis_complete'] = True
    return report

def layout_defaults(project):
    report = current(project) or {}
    selected = accepted(project)
    return [row for row in report.get('rules', [])
            if row.get('id') in selected and isinstance(row.get('spec'), dict)
            and row.get('source_ref') and row.get('kind') == 'project_layout']


SCENE_THRESHOLD=0.18
MIN_SHOT_SECONDS=0.20
SAMPLE_INTERVAL_SECONDS=12
FRAME_LIMIT=32


def scene_change_times(sample_path,duration):
    from core import MEDIA_BIN
    ffmpeg=Path(MEDIA_BIN)/'ffmpeg.exe'
    if not ffmpeg.is_file():
        ffmpeg=Path(MEDIA_BIN)/'ffmpeg'
    completed=subprocess.run(
        [str(ffmpeg),'-hide_banner','-nostats','-v','info','-i',str(sample_path),
         '-vf',rf'scale=320:-2,select=gt(scene\,{SCENE_THRESHOLD}),showinfo','-an','-f','null','-'],
        capture_output=True,timeout=max(90,duration),check=True)
    stderr=completed.stderr.decode('utf-8','replace')
    return sorted({float(t) for t in re.findall(r'pts_time:\s*(\d+(?:\.\d+)?)',stderr)
                   if 0<float(t)<duration})


def representative_times(cuts,duration,limit=FRAME_LIMIT):
    """Sample inside shots and spread additional observations through long static boards."""
    import math
    bounds=[0,*sorted(set(t for t in cuts if 0<t<duration)),duration]
    moments=[]
    for start,end in zip(bounds,bounds[1:]):
        if end-start<MIN_SHOT_SECONDS and len(bounds)>2:
            continue
        count=max(1,math.ceil((end-start)/SAMPLE_INTERVAL_SECONDS))
        for offset in range(count):
            second=start+(offset+.5)*(end-start)/count
            moments.append((round(second,3),[start,end]))
    if not moments:
        moments=[(duration/2,[0,duration])]
    if limit and len(moments)>limit:
        moments=[moments[round(i*(len(moments)-1)/(limit-1))] for i in range(limit)]
    return moments


def extract_sample_frames(sample_path,work,duration,progress):
    from production_render import _poster
    from queue_context import counted_message
    method='scene_changes'
    try:
        cuts=scene_change_times(sample_path,duration)
    except (OSError,subprocess.SubprocessError):
        cuts=[]
        method='fallback_temporal_sampling'
    moments=representative_times(cuts,duration)
    frames=[]
    for i,(second,interval) in enumerate(moments):
        progress('sample_rule_frames',counted_message('提取分段代表帧',i,len(moments),'张'))
        path=_poster(sample_path,second,work/f'sample-v2-{i:02d}-{second:.3f}.png')
        frames.append({'second':second,'frame':{'path':str(path)},'shot':interval,'sampling':method})
    frames[0]['sampling_summary']={'source':'algorithm_config','scene_threshold':SCENE_THRESHOLD,
        'minimum_shot_seconds':MIN_SHOT_SECONDS,'supplement_interval_seconds':SAMPLE_INTERVAL_SECONDS,
        'frame_limit':FRAME_LIMIT,'detected_cuts':len(cuts) if method=='scene_changes' else None,
        'candidate_frames':len(representative_times(cuts,duration,limit=None)), 'selected_frames':len(frames),
        'intervals_represented':len({tuple(f['shot']) for f in frames})}
    return frames


def agent_path_label(report):
    backend = report.get('agent_backend')
    label = {'codex': 'Codex CLI', 'antigravity': 'Antigravity CLI'}.get(backend, '本机 Agent')
    version=report.get('agent_cli_version') or ''
    if version:
        label+=' '+version.replace('codex-cli ','').strip()
    model=report.get('agent_model') or ''
    if model:
        label+=' · '+model
    return label


def analyze(project,work,progress,ai_runtime=None,allow_fallback=False):
    from production_media import fingerprint,probe
    sample=project['shared']['sample'];source=fingerprint(sample['path'])
    if sample.get('fingerprint') and source!=sample['fingerprint']:raise ValueError('样片文件已变化，请重新关联后分析')
    duration=probe(sample['path'])['duration']
    if duration<=0:raise ValueError('无法读取样片时长')
    frames=extract_sample_frames(sample['path'],work,duration,progress)
    report=analyze_frames(project,work,frames,source,sample,duration,progress,ai_runtime,allow_fallback)
    from sample_analysis_report import save_evidence
    if fingerprint(sample['path']) != source:
        raise ValueError('样片已变化，请重新关联后分析')
    report['sample_evidence']=save_evidence(project,report,duration,work/'样片解析')
    return report


def analyze_frames(project,work,frames,source,sample,duration,progress,ai_runtime,allow_fallback):
    from design_skill_contract import policy
    from production_design_skills import inference
    cases=[]
    for index,frame in enumerate(frames):
        payload={'title':f"样片第 {frame['second']:g} 秒",'time':frame['second']}
        cases.append({'scene_id':f'样片-{index+1}','cache_key':digest([source,payload,SAMPLE_PROMPT]),'payload':payload,'images':[frame['frame']['path']]})
    try:
        from local_agent import AgentRouteError, invoke
        from agent_routing import provenance
        project_folder=work.parent.parent if work.parent.name=='work' else work.parent
        agent=invoke(project_folder,work,'first_sample',{
            'sample_path':sample['path'],'duration':duration,'frames':[{'second':f['second'],'path':f['frame']['path']} for f in frames],
            'required_rules':['text_safe_box','title_style','font_hierarchy','decorative_text_overlap','speech_aligned_reveal']},progress)
        observations=agent.get('frame_observations') or []
        for index,frame in enumerate(frames):
            observed=observations[index] if index<len(observations) and isinstance(observations[index],dict) else {}
            checked=observe_frame(observed or {'mode':'other','align':'unknown','observation':'由本机 Agent 提取项目样片规则'})
            frame.update(checked)
        report=report_for(project,frames,'本机 Agent 直接分析项目样片')
        report['agent_rules']=agent['rules']
        report['agent_typography']=agent.get('typography') or {}
        report['agent_provenance']=provenance(agent)
        report['agent_backend']=agent.get('backend')
        report['agent_cli_version']=agent.get('cli_version') or ''
        report['agent_model']=agent.get('model') or ''
        report['agent_executable']=agent.get('executable') or ''
        return report
    except (OSError,ValueError,RuntimeError) as exc:
        from production_agent_policy import active,stopped
        if isinstance(exc, AgentRouteError):raise
        if active(project):raise stopped(exc) from exc
        if not allow_fallback:
            from local_agent import FallbackConfirmRequired,classify_failure,fallback_message
            raise FallbackConfirmRequired(fallback_message('sample_rules',classify_failure(exc)),classify_failure(exc)) from exc
        progress('agent_fallback','已确认使用看图回退：'+type(exc).__name__)
    results={};method='本机视觉模型分段抽帧，依据可见形式提议规则'
    from production_ai import can_use_sample_vision,sample_frames
    if ai_runtime and can_use_sample_vision(project):
        results=sample_frames(ai_runtime,cases,progress)
        missing=[case for case in cases if not (results.get(case['scene_id']) or {}).get('result')]
        if missing:
            local=inference('sample',missing,work,progress,policy())
            results.update(local)
            method='DeepSeek Flash 在线看图出 JSON，失败或未完成的帧回退本机 Qwen3-VL-4B'
        else:
            method='DeepSeek Flash 在线看图出 JSON，分段抽帧后依据可见形式提议规则'
    else:
        results=inference('sample',cases,work,progress,policy())
    for case,frame in zip(cases,frames):
        row=results.get(case['scene_id'],{}).get('result')
        frame.update(row or {'mode':'other','align':'unknown','observation':'此帧未能可靠分类，请查看截图。'})
        if results.get(case['scene_id'],{}).get('source_model'):
            frame['source_model']=results[case['scene_id']]['source_model']
    return report_for(project,frames,method)

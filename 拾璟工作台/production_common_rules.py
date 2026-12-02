"""Evidence-backed production methods shared across projects, never project styling."""
import json
from pathlib import Path
from core import ROOT
from decision_engine import digest
from decision_service import write_json
from production_media import fingerprint, probe
from rule_baseline import approved_baseline

VIDEO_ROOT = ROOT/'素材/通用规则学习视频'
INSTRUCTION = '''重新观察本次公共参考视频截图，提炼通用课程制作方法。不要沿用旧规则结论。
只返回 JSON：version:1,task:common_rules,rules:[{id,category,instruction,condition,exception,evidence:[{video,second}],confidence}]。
category 仅允许 information_density、mode_choice、figure_use、readability、speech_reveal、editing_rhythm。
附件按 frames 列表顺序排列。必须给出输入中真实视频名和截图秒数作为证据。固定坐标、品牌、项目配色、字体和字号不能变成通用规则。
截图只支持可见画面判断。无法从静帧证明的口播同步、剪辑原因、运动和声音，confidence 必须为 uncertain。
有条件的规则说明适用范围与例外。样本相互矛盾时保留例外，不以多数覆盖本项目样片。
本次输入可能只有一条视频，不能伪称已观察其他视频。'''


def sources():
    return sorted(p for p in VIDEO_ROOT.iterdir() if p.is_file() and p.suffix.lower() in {'.mp4','.mov','.mkv','.avi'}) if VIDEO_ROOT.is_dir() else []


def current_report(directory):
    """Last analysis attempt, including partial work. A report alone grants no approval."""
    path=Path(directory)/'common_rules_v2.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


def current_rules(directory):
    report=approved_baseline(directory) or {}
    return report.get('active_rules',[]) if report.get('status')=='ready' else []


def checked_rules(result,frames):
    allowed={(f['video'],round(f['second'],3)) for f in frames}
    rules=result.get('rules')
    if not isinstance(rules,list) or len(rules)>30:raise ValueError('公共规则返回格式无效')
    out=[]
    for rule in rules:
        if rule.get('category') not in {'information_density','mode_choice','figure_use','readability','speech_reveal','editing_rhythm'}:raise ValueError('公共规则包含项目风格或未知类别')
        if not isinstance(rule.get('instruction'),str) or not rule['instruction'].strip():raise ValueError('公共规则缺少要求')
        evidence=rule.get('evidence')
        if not evidence or any((e.get('video'),round(float(e.get('second',-1)),3)) not in allowed for e in evidence):raise ValueError('公共规则没有本次可核验的画面证据')
        item={k:rule.get(k,'') for k in ('category','instruction','condition','exception','evidence','confidence')}
        item['id']='G2-'+digest(item)[:10]
        item['scope']='general_method'
        if item['category'] in {'speech_reveal','editing_rhythm'}:item['confidence']='uncertain'
        out.append(item)
    return out


def analyze(directory,work,progress,project_folder=None):
    from local_agent import invoke
    from agent_routing import configured_route, provenance
    from production_render import _poster
    from production_agent_policy import stopped
    videos=sources()
    if not videos:raise ValueError('未找到通用规则学习视频')
    route = configured_route('common_rules', directory)
    route_args = {'selection': route, 'settings_directory': directory} if route else {'settings_directory': directory}
    previous = current_report(directory) or {}
    if previous.get('agent_configuration') != route:
        previous = {}
    resume=Path(previous['resume_work']).resolve() if previous.get('resume_work') else None
    if resume and resume.is_relative_to(ROOT.resolve()) and resume.is_dir() and previous.get('status')=='partial':work=resume
    work=Path(work);work.mkdir(parents=True,exist_ok=True)
    collected=[];details=[]
    for index,video in enumerate(videos):
        folder=work/f'video-{index+1}';folder.mkdir(exist_ok=True)
        source=fingerprint(video);duration=probe(video)['duration']
        prior=next((item for item in previous.get('sources',[]) if item.get('video')==video.name),None)
        if prior and prior.get('fingerprint')!=source:
            folder=work/(f'video-{index+1}-'+digest(source)[:12]);folder.mkdir(exist_ok=True)
        # Spread observations over the full file, with paired frames for visible changes.
        times=sorted({round(min(max(0,duration-.1),duration*f+offset),3) for f in (.02,.18,.35,.52,.7,.87) for offset in (0,2)})
        frames=[{'video':video.name,'second':second,'path':str(_poster(video,second,folder/f'frame-{i}.jpg'))} for i,second in enumerate(times)]
        key=digest([source,frames,route,INSTRUCTION,'common-rules-v2'])
        cache=folder/'validated.json';saved=json.loads(cache.read_text(encoding='utf-8')) if cache.is_file() else {}
        progress('common_rules',f'Agent 分析公共视频 {index+1}/{len(videos)} · {video.name}')
        if saved.get('key')==key:response=saved['response']
        else:
            try:response=invoke(project_folder or work,folder,'common_rules',{'video':video.name,'duration':duration,'frames':frames,'scope':'通用制作方法，不包含项目视觉样式'},progress,**route_args)
            except (OSError,ValueError,RuntimeError) as exc:raise stopped(exc) from exc
        rules=checked_rules(response,frames);write_json(cache,{'key':key,'response':response})
        collected.extend(rules);details.append({'video':video.name,'fingerprint':source,'duration':duration,'frames':frames,'model':response.get('model'),'agent_provenance':provenance(response)})
        write_json(Path(directory)/'common_rules_v2.json',{'version':2,'status':'partial','sources':details,
                   'active_rules':[],'pending_rules':collected,'resume_work':str(work),'agent_configuration':route,
                   'method':f'已完成 {len(details)}/{len(videos)} 条，全部完成并整合后才启用通用规则'})
        from production_revision_memory import sync
        from production_store import ProjectStore
        sync(ProjectStore(directory))
    # Consolidate the independently observed sources into a single rule set.
    synthesis=work/'synthesis';synthesis.mkdir(exist_ok=True)
    key=digest([collected,route,INSTRUCTION,'common-rules-synthesis-v2'])
    cache=synthesis/'validated.json';saved=json.loads(cache.read_text(encoding='utf-8')) if cache.is_file() else {}
    if saved.get('key')==key:integrated=saved['response']
    else:
        progress('common_rules','Agent 整合公共视频规则、适用条件与例外')
        try:
            integrated=invoke(project_folder or work,synthesis,'common_rules',{
                'phase':'integrate','observations':collected,
                'frames':[frame for source in details for frame in source['frames'][:2]],
                'instruction':'整合逐视频已核验 observations，合并重复原则，保留证据及例外。只可使用 observations 中已经有的证据，不能引入项目配色、坐标或字号；无法从静帧证明的时序规则仍待确认。'},progress,**route_args)
        except (OSError,ValueError,RuntimeError) as exc:raise stopped(exc) from exc
    collected=checked_rules(integrated,[f for source in details for f in source['frames']])
    write_json(cache,{'key':key,'response':integrated})
    # Keep stable identities and preserve duplicate evidence if the synthesis repeats an item.
    merged={}
    for rule in collected:
        key=digest([rule['category'],rule['instruction'],rule['condition'],rule['exception']])
        if key in merged:merged[key]['evidence']+=rule['evidence']
        else:merged[key]=rule
    rules=list(merged.values())
    synthesis_provenance = provenance(integrated)
    for rule in rules:
        video_names = {ref['video'] for ref in rule['evidence']}
        rule['agent_provenance'] = {'synthesis': synthesis_provenance,
                                    'sources': {src['video']: src['agent_provenance'] for src in details if src['video'] in video_names}}
    report={'version':2,'status':'ready','created':__import__('time').time(),'sources':details,
            'active_rules':[r for r in rules if r['confidence'] in {'high','medium'}],
            'pending_rules':[r for r in rules if r['confidence'] not in {'high','medium'}],
            'method':'Agent 逐视频抽帧分析，口播与剪辑节奏仍待音画连续验收',
            'agent_configuration':route,'agent_synthesis':synthesis_provenance,
            'priority':'人工要求 > 本项目样片与确认规则 > 通用制作方法'}
    write_json(Path(directory)/'common_rules_v2.json',report)
    from production_revision_memory import sync
    from production_store import ProjectStore
    sync(ProjectStore(directory))
    return report

"""Calibrate and review real keying samples before updating a lesson."""
import math
import re
from pathlib import Path

from core import MEDIA_BIN
from decision_engine import digest
from production_background_variants import keying_graph, keying_settings
from production_backgrounds import STILLS
from production_media import fingerprint, probe, run


INSTRUCTION = """你负责同一课节的人物抠像与构图。对照原片、实际合成试样和本项目样片构图。只输出 JSON。
计划阶段：{version:1,task:"presenter_keying",settings:{method:"colorkey"或"chromakey",color:"0xRRGGBB",similarity:数字,blend:数字,despill:数字,crop:[x,y,w,h],scale:数字,x:整数,y:整数},summary:"说明"}。
crop 用原片像素，先裁切再缩放；x、y 是裁后画面在 1920×1080 底板的定位，不是人物中心。保留头发、眼镜、肩膀、手和身体，清除绿幕、布边、地面和溢色。人物位置遵循本项目样片。如果起始试样已干净且人物完整，保持参数；过度扩大容差可能抠掉头发和深色衣物。
审核阶段：{version:1,task:"presenter_keying",approved:布尔值,checks:[{id:"shot-1",passed:布尔值,message:"具体问题或核对结果"}],settings:{...可选修正},summary:"说明"}。
当 require_seam_check=true 时，每项 checks 还必须提供 seam_clear（布尔值）。用 for_shot 对应的空底板逐帧对照，优先使用 time_matched=true 的同时间背景。在 crop_edge_checks 的横向像素位置和原裁切线附近检查标题板下方的浅色竖直接缝。以合成中新增且实际可见的直线为依据，保留视频底板原有纹理和明暗。发现可见接缝须填 false 并判未通过，说明其位置和与同时间底板的可见差别。
逐一核对所有 kind=composite 的实际合成试样，checks 必须覆盖它们的 id。若试样标记 framed_presenter=true，出镜框的轮廓和填色属于设计，检查讲师的脸是否在框内水平居中，头顶留白、头肩边缘和框内残绿是否合适。其余画面将边缘和脚边与 kind=clean_background 空底板对照，区分真实底板图案和残留黑线。只有绿幕及布边清除、人物边缘完整且位置合适时才通过。若未通过，提供完整修正 settings。只检验人物抠像和位置，绝不改变项目素材或样片规则。"""


def basis(project, lesson):
    main=(lesson.get('assets') or {}).get('main_video') or {}
    bg=(project.get('shared') or {}).get('person_background') or {}
    return digest([main.get('fingerprint') or main.get('path'),
                   bg.get('fingerprint') or bg.get('path')])


def ready(project, lesson):
    report=lesson.get('agent_keying') or {}
    return bool(report.get('approved') and report.get('basis')==basis(project,lesson)
                and report.get('signature')==digest(keying_settings(project,lesson)))


def checked_settings(raw, width, height):
    if not isinstance(raw,dict):raise ValueError('Codex 未返回抠像参数')
    color=raw.get('color')
    if not isinstance(color,str) or not re.fullmatch(r'0x[0-9A-Fa-f]{6}',color):
        raise ValueError('Codex 取色格式无效')
    method=raw.get('method','colorkey')
    if method not in ('colorkey','chromakey'):raise ValueError('抠像方式无效')
    crop=raw.get('crop')
    if (not isinstance(crop,list) or len(crop)!=4 or any(type(v) is not int for v in crop)
        or min(crop[:2])<0 or crop[2]<width*.15 or crop[3]<height*.35
        or crop[0]+crop[2]>width or crop[1]+crop[3]>height):
        raise ValueError('Codex 给出的裁切超出原片或范围过小')
    settings={'method':method,'color':color,'crop':crop[:]}
    for key,default,lo,hi in (('similarity',.07,.01,.35),('blend',.02,0,.2),('despill',0,0,1),
                              ('scale',1,.2,2),('x',0,-1920,1920),('y',0,-1080,1080)):
        value=raw.get(key,default)
        if type(value) not in (int,float) or not math.isfinite(value) or not lo<=value<=hi:
            raise ValueError('Codex 给出的抠像参数越界：'+key)
        settings[key]=round(value) if key in ('x','y') else value
    if min(1920,settings['x']+crop[2]*settings['scale'])-max(0,settings['x'])<80 or min(
            1080,settings['y']+crop[3]*settings['scale'])-max(0,settings['y'])<200:
        raise ValueError('人物合成范围没有足够部分留在画布内')
    return settings


def grid_times(duration, cuts):
    from production_render import rounded_kept_spans
    spans=rounded_kept_spans(duration,cuts)
    total=sum(b-a for a,b in spans)
    if total<=0:raise ValueError('没有可用于校验抠像的保留片段')
    times=[]
    for part in (.12,.5,.85):
        remaining=total*part
        for a,b in spans:
            if remaining<b-a:
                times.append(round(a+remaining,3))
                break
            remaining-=b-a
    return times


def render_trial(project,lesson,settings,second,path):
    background=project['shared']['person_background']['path']
    loop=['-loop','1'] if Path(background).suffix.lower() in STILLS else ['-stream_loop','-1']
    graph=keying_graph(project,{**lesson,'keying':settings})+';[v]scale=960:540[trial]'
    run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y',*loop,'-i',background,
         '-ss',second,'-i',lesson['assets']['main_video']['path'],'-filter_complex',graph,
         '-map','[trial]','-frames:v','1',path],60)


def review_checks(result, sample_ids):
    checks=result.get('checks')
    rows={}
    for row in checks if isinstance(checks,list) else []:
        if isinstance(row,dict) and row.get('id') in sample_ids and type(row.get('passed')) is bool:
            rows[row['id']]={'id':row['id'],'passed':row['passed'],'message':str(row.get('message') or '')[:240]}
    if rows.keys()!=set(sample_ids):raise ValueError('Codex 未逐张核对所有人物试样')
    return result.get('approved') is True and all(r['passed'] for r in rows.values()),list(rows.values())


def calibrate(project,lesson,work,progress,seed=None):
    from production_render import _poster
    from production_agent_policy import stopped
    from local_agent import invoke

    main=lesson['assets']['main_video']['path']
    source=probe(main)
    video=next((s for s in source['streams'] if s['codec_type']=='video'),None)
    if not video:raise ValueError('正机位素材没有画面')
    width,height=video['width'],video['height']
    start_key=keying_settings(project,lesson)
    if isinstance(seed,dict) and seed.get('source')==fingerprint(main):
        start_key=checked_settings(seed.get('settings'),width,height)
    work.mkdir(parents=True,exist_ok=True)
    def ask(step,payload):
        try:return invoke(work.parents[2],work/step,'presenter_keying',payload,progress)
        except (OSError,ValueError,RuntimeError) as exc:raise stopped(exc) from exc

    seconds=grid_times(source['duration'],lesson.get('cuts',[]))
    shots=[]
    for index,second in enumerate(seconds,1):
        progress('keying_frames',f'抽取人物原片与试样 {index}/3')
        raw=_poster(main,second,work/f'source-{index}.jpg')
        shots.append({'id':f'shot-{index}','second':second,'kind':'source','path':str(raw)})
    background=_poster(project['shared']['person_background']['path'],0,work/'clean-background.jpg')
    refs=[{'kind':'clean_background','path':str(background)}]
    from project_sample_rules import current
    references=(current(project) or {}).get('frames') or []
    for frame in (f for f in references if f.get('mode') in {'presenter','side'}):
        image=(frame.get('frame') or {}).get('path')
        if image and Path(image).is_file():
            refs.append({'kind':'project_reference','path':image,'second':frame['second']})
        if len(refs)>=3:
            break

    def trials(settings,step):
        result=[]
        for index,shot in enumerate(shots,1):
            progress('keying_trial',f'渲染人物试样 {index}/3 · {step}')
            path=work/f'{step}-{index}.jpg'
            render_trial(project,lesson,settings,shot['second'],path)
            result.append({'id':shot['id'],'second':shot['second'],'kind':'composite','path':str(path)})
        return result

    baseline=trials(start_key,'baseline') if start_key.get('color') else []
    plan=ask('plan',{'phase':'plan','source_size':[width,height],'current_settings':start_key,
                     'frames':shots+baseline+refs})
    settings=checked_settings(plan.get('settings'),width,height)
    for attempt in (1,2):
        pictures=trials(settings,f'review-{attempt}')
        verdict=ask(f'verdict-{attempt}',{'phase':'review','source_size':[width,height],
                     'settings':settings,'frames':pictures+shots+refs})
        approved,checks=review_checks(verdict,[shot['id'] for shot in shots])
        if approved:
            return settings,{'approved':True,'basis':basis(project,lesson),'signature':digest(settings),
                             'model':verdict.get('model') or 'Codex',
                             'summary':str(verdict.get('summary') or '')[:300],'checks':checks,
                             'previews':[{'second':p['second'],'image':{'path':p['path']}} for p in pictures]}
        if attempt==1 and verdict.get('settings'):
            settings=checked_settings(verdict['settings'],width,height)
        else:
            problems='；'.join(row['message'] for row in checks if not row['passed'] and row['message'])
            raise ValueError('人物试样未通过，参数未保存'+('：'+problems if problems else ''))

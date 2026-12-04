
"""Run a local, Premiere-owned production and verify the saved project and rendered video."""
import shutil
import tempfile
import time
import re
import sys
from pathlib import Path

from atomic_json import read
from core import MEDIA_BIN
from decision_engine import digest
from decision_service import write_json
from production_media import fingerprint, probe, run
from production_store import current_design_signature, now, uid


def next_premiere_version(lesson,saved_attempts=()):
    """Use the next version after delivered projects and any recoverable saved attempts."""
    projects=[item for item in lesson.get('artifacts',[]) if item.get('kind') in {'premiere_video','premiere_project'}
              and (item.get('pr_project') or {}).get('path')]
    paths=[item['pr_project']['path'] for item in projects]+list(saved_attempts)
    numbered=[int(match.group(1)) for item in paths
              if (match:=re.search(r'-V([1-9]\d*)\.prproj$',
                                   Path(item).name,re.IGNORECASE))]
    return max([len(projects),*numbered])+1


def build_timeline(service, project, lesson, work, progress, version, *, offline_native=False, fps=None):
    from production_premiere_layers import resolve_project_fps
    target_fps=resolve_project_fps(project,explicit_fps=fps)
    from production_nle import export_nle
    from production_workflow import current_artifact
    from production_background_variants import options
    from production_layered_design import without_transitions
    from production_premiere_timeline import STRATEGY

    existing=current_artifact(project,lesson,'nle_project')
    has_legacy=any(without_transitions(s['plan']['layers'])!=s['plan']['layers'] for s in lesson['scenes'] if 'layers' in s['plan'])
    if not offline_native and existing and existing.get('layered_timeline') and not options(project,'transition') and not has_legacy and not lesson.get('animation_plan'):
        folder=service.store.owned_path(project['id'],existing['project_dir'])
        task_file=folder/'nle-task.json'
        if (folder/'Premiere.xml').is_file() and task_file.is_file():
            candidate=read(task_file)['timeline']
            layers=any('layer_id' in clip for track in candidate['video'] for clip in track['clips'])
            framing=digest(lesson.get('_premiere_keying') or lesson.get('keying') or project.get('keying'))
            if (candidate.get('strategy')==STRATEGY and candidate.get('sequenceVersion')==version
                    and candidate.get('framingSignature')==framing and layers and
                    (candidate.get('rate') or {}).get('fps')==target_fps and
                    all(service.store.owned_path(project['id'],asset['path']).is_file() for asset in candidate['files'])):
                return folder,candidate
    folder=work/'timeline'
    folder.mkdir(exist_ok=True)
    export_nle(service,project,lesson,folder,progress,archive_media=False,production_transitions=True,
               sequence_version=version,offline_native=offline_native,fps=target_fps)
    return folder,read(folder/'nle-task.json')['timeline']


def keying_cache_identity(project,lesson):
    from production_agent_keying import basis
    from production_background_variants import keying_settings
    from project_sample_rules import source_key

    return digest([basis(project,lesson),source_key(project),lesson.get('cuts'),keying_settings(project,lesson)])


def calibrated_keying(project,lesson,video,work,progress):
    from production_agent_keying import calibrate, checked_settings, ready
    from production_background_variants import keying_settings

    width,height=video['width'],video['height']
    if ready(project,lesson):
        return checked_settings(keying_settings(project,lesson),width,height)
    cache=work/'premiere-keying.json'
    identity=keying_cache_identity(project,lesson)
    if cache.is_file():
        record=read(cache)
        if record.get('identity')==identity:
            return checked_settings(record['settings'],width,height)
    settings,_=calibrate(project,lesson,work/'keying',progress)
    settings=checked_settings(settings,width,height)
    write_json(cache,{'identity':identity,'settings':settings})
    return settings


def await_movie(path, duration, progress, timeout=2100):
    started=time.monotonic()
    deadline=started+timeout
    last_size=-1
    while time.monotonic()<deadline:
        size=path.stat().st_size if path.is_file() else 0
        if size>0 and size==last_size:
            try:
                info=probe(path)
            except (OSError,ValueError):
                pass
            else:
                streams=info['streams']
                if (any(s['codec_type']=='audio' for s in streams) and
                    any(s['codec_type']=='video' and (s['width'],s['height'])==(1920,1080) for s in streams) and
                    abs(info['duration']-duration)<.2):
                    return info
        if size==0 and time.monotonic()-started>120:
            raise ValueError('Premiere 未开始写入成片，已保留已审核的工程')
        last_size=size
        progress('premiere_produce',f'等待 Premiere 输出完整成片 · 已写入 {size//(1024*1024)} MB')
        time.sleep(5)
    raise ValueError('Premiere 成片尚未通过文件检查，工程与现有导出已保留')


class NativeReviewError(ValueError):
    pass


def supersede_jobs(jobdir,project_id,lesson_id,success):
    for file in Path(jobdir).glob('*.json'):
        row=read(file)
        if (row.get('id')!=success and row.get('project_id')==project_id and row.get('lesson_id')==lesson_id
                and row.get('kind') in {'premiere_produce','design'}
                and row.get('status') in {'blocked','failed','paused','interrupted','budget_paused'}):
            row['superseded_by']=success
            write_json(file,row)


def seam_score(composite, background, x):
    # Compare the signed step across each side of the projected crop. Subtract
    # matching clean-background edges and reject short or isolated line segments.
    import numpy as np
    from PIL import Image
    with Image.open(composite) as frame, Image.open(background) as plate:
        data=np.asarray(frame.convert('RGB'),dtype=np.float32)
        clean=np.asarray(plate.convert('RGB').resize(frame.size),dtype=np.float32)
    h,w=data.shape[:2]
    at=round(x*w/1920)
    if not 12<=at<=w-12:
        return 0.
    delta=(data-clean)[round(h*.80):round(h*.97)].mean(axis=2)
    scores=[]
    for col in range(at-6,at+7):
        step=np.median(delta[:,col:col+4],axis=1)-np.median(delta[:,col-4:col],axis=1)
        scores.append(abs(float(np.median(step))))
    return round(max(scores),2)


def background_at(timeline,frame):
    if not timeline:
        return None
    outer=next((clip for track in timeline['video'] for clip in track['clips']
                if clip.get('board_role')=='background' and clip['start']<=frame<clip['end']),None)
    if not outer or outer.get('opacity',1)!=1:
        return None
    seek=frame-outer['start']+outer['in']
    clip=outer
    if outer.get('sequenceId'):
        motion=outer.get('motion',{})
        center=motion.get('center',{})
        if motion.get('scale',100)!=100 or center.get('h',0) or center.get('v',0):
            return None
        nest=next((row for row in timeline.get('nestedSequences',[]) if row['id']==outer['sequenceId']),None)
        if not nest:
            return None
        clip=next((item for track in nest['video'] for item in track['clips']
                   if item['start']<=seek<item['end']),None)
        if not clip:
            return None
        seek=seek-clip['start']+clip['in']
    asset=next((row for row in timeline['files'] if row['id']==clip.get('fileId')),None)
    return (asset['path'],seek/(timeline.get('rate') or {}).get('fps',30)) if asset else None


def review_native_frames(service, project, lesson, work, shots, progress, timeline=None):
    from local_agent import invoke
    from production_agent_keying import review_checks
    from production_agent_policy import stopped
    from production_render import _poster

    fps=(timeline.get('rate') or {}).get('fps',30) if timeline else 30
    if not shots:
        return {'checks':[],'model':None}
    progress('premiere_produce',f'本机 Codex 正在核对 Premiere 渲染的 {len(shots)} 处人物试样')
    pictures=[]
    sources=[]
    for index,shot in enumerate(shots,1):
        still=Path(shot['path']).with_suffix('.png')
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-ss',shot.get('sample_offset',.15),'-i',shot['path'],
             '-frames:v','1',still],45)
        picture={'id':f'shot-{index}','second':shot['frame']/fps,'kind':'composite','path':str(still)}
        if shot.get('framed_presenter'):
            picture['framed_presenter']=True
        pictures.append(picture)
        if isinstance(shot.get('source_frame'),(int,float)) and shot['source_frame']>=0:
            original=_poster(lesson['assets']['main_video']['path'],shot['source_frame']/fps,
                             work/f'原片-{index}.jpg')
            sources.append({'id':f'source-{index}','second':shot['source_frame']/fps,
                            'kind':'source','path':str(original)})
    bg=project['shared']['person_background']['path']
    seams=[]
    backgrounds=[]
    from PIL import Image
    for index,(picture,shot) in enumerate(zip(pictures,shots),1):
        background=background_at(timeline,shot['frame'])
        if background:
            path,second=background
            clean=_poster(service.store.owned_path(project['id'],path),second,work/f'{Path(shots[0]["path"]).stem}-空底板-{index}.png')
        else:
            clean=_poster(bg,0,work/'空底板.png')
        backgrounds.append({'kind':'clean_background','for_shot':picture['id'],'second':picture['second'],
                            'path':str(clean),'time_matched':bool(background)})
        with Image.open(picture['path']) as image:
            if image.size!=(1920,1080):
                raise NativeReviewError('Premiere 抽检必须为 1920×1080')
        for edge in shot.get('crop_edges',[]):
            score=seam_score(picture['path'],clean,edge)
            seams.append({'id':picture['id'],'x':round(edge,1),'score':score})
    if any(row['score']>=5 for row in seams):
        raise NativeReviewError('Premiere 人物裁切边界出现竖直接缝')
    frames=pictures+sources+backgrounds
    try:
        response=invoke(service.store.folder(project['id']),work/(Path(shots[0]['path']).stem+'-agent'),
                        'presenter_keying',
                         {'phase':'review','render_engine':'Premiere Pro','frames':frames,
                         'require_seam_check':True,'crop_edge_checks':seams},progress)
    except (OSError,RuntimeError,ValueError) as error:
        raise stopped(error) from error
    approved,checks=review_checks(response,[row['id'] for row in pictures])
    if not approved:
        reasons='；'.join(row['message'] for row in checks if not row['passed'])
        raise NativeReviewError('Premiere 人物抽检待处理，已保存 PR 工程'+('：'+reasons if reasons else ''))
    raw=response.get('checks') or []
    if not all(row.get('seam_clear') is True for row in raw if isinstance(row,dict) and row.get('id') in {p['id'] for p in pictures}):
        raise NativeReviewError('本机 Agent 尚未逐张确认人物裁切接缝')
    return {'checks':checks,'model':response.get('model') or 'Codex','previews':pictures,'seam_checks':seams}


def browser_movie(native, target, duration):
    run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',native,'-map','0:v:0','-map','0:a:0',
         '-c:v','copy','-c:a','aac','-b:a','256k','-map_metadata','-1','-movflags','+faststart',target],360)
    info=probe(target)
    streams=info['streams']
    if (abs(info['duration']-duration)>.2 or not any(s['codec_name']=='h264' for s in streams)
            or not any(s['codec_name']=='aac' for s in streams)):
        raise ValueError('成片播放格式检查失败，已保留 Premiere 原生渲染')
    return info


def produce(service, project, lesson, work, progress):
    from production_animation_cases import preflight,resolve_plan,verify_application
    from production_render import NODE
    from production_premiere_timeline import STRATEGY

    script=Path(__file__).with_name('tools')/'premiere-mcp'/'produce-lesson.mjs'
    if service is None:
        if lesson.get('animation_plan'):
            raise ValueError('无法核对当前项目的动画案例库')
        animation_plan,animation_cases=None,{}
    else:
        animation_plan,animation_cases=resolve_plan(service.store,project,lesson)
    if animation_plan and not lesson.get('layered_design'):
        raise ValueError('当前动画案例应用需要已确认的分层设计稿')
    animation_digest=digest(animation_plan) if animation_plan else None
    def matching_attempt(folder):
        if not lesson.get('layered_design'):
            return True
        task_file=folder/'premiere-task.json'
        if not task_file.is_file():
            return False
        cached=read(task_file)
        return cached.get('timeline',{}).get('strategy')==STRATEGY and cached.get('animation_signature')==animation_digest

    checkpoint=next((path for path in sorted(work.glob('premiere-*/premiere-ready.json'),reverse=True)
                     if matching_attempt(path.parent)),None)
    if not checkpoint and (not script.is_file() or not (script.parent/'setup/payload/app/server/dist/index.js').is_file()):
        raise ValueError('本机 Premiere MCP 尚未安装')
    prepared=next((folder for folder in sorted(work.glob('premiere-*'),reverse=True)
                   if (folder/'premiere-result.json').is_file()
                   and (folder/'premiere-task.json').is_file()
                   and Path(read(folder/'premiere-task.json').get('project') or folder/'课节.prproj').is_file()
                   and matching_attempt(folder)),None)
    attempt=checkpoint.parent if checkpoint else prepared or Path(tempfile.mkdtemp(prefix='premiere-',dir=work))
    task_path=attempt/'premiere-task.json'
    status_path=attempt/'premiere-progress.json'
    result_path=attempt/'premiere-result.json'
    native_movie=attempt/'Premiere原生渲染.mp4'
    movie=attempt/'成片.mp4'
    if checkpoint or prepared:
        task=read(task_path)
    else:
        jobs=[row['id'] for row in service.jobs() if row['kind']=='premiere_produce'
              and row['project_id']==project['id'] and row.get('lesson_id')==lesson['id']]
        saved=(path for job_id in jobs for path in (work.parent/job_id).glob('premiere-*/课节-V*.prproj'))
        reserved=[row['pr_project']['path'] for row in lesson.get('premiere_revisions',[])]
        version=next_premiere_version(lesson,[*saved,*reserved])
        task={
            'project':str(attempt/f'课节-V{version}.prproj'),
            'movie':str(native_movie),'progress':str(status_path),'result':str(result_path),
            'matte':{'shadow':50,'tolerance':50,'pedestal':45},
        }
        if animation_digest:
            task['animation_signature']=animation_digest
    pr_project=Path(task.get('project') or attempt/'课节.prproj')
    task['python']=sys.executable

    def command(mode,timeout):
        write_json(task_path,{**task,'mode':mode})
        def update(phase,message):
            current=read(status_path)
            completed,total=current.get('completed'),current.get('total')
            count=f' · {completed}/{total} 段' if total else ''
            progress(phase,(current.get('message') or message)+count)
        try:
            run([NODE,script,task_path],timeout=timeout,progress=update,progress_file=status_path,phase='premiere_produce')
        except ValueError as error:
            raise ValueError(str(error).replace('本地媒体处理失败：','').strip()) from error

    def deliver(record):
        duration=task['timeline']['durationFrames']/(task['timeline'].get('rate') or {}).get('fps',30)
        if not pr_project.is_file() or record['design_signature']!=current_design_signature(lesson):
            raise ValueError('Premiere 工程或设计签名已变化，请重新制作')
        if animation_plan:
            graphics=record.get('native_graphics') or {}
            if len(graphics.get('animation_entries',()))!=len(animation_plan['entries']):
                raise ValueError('全部图层的动画写入证据缺失')
            verify_application(pr_project,graphics['animation_entries'])
        if not native_movie.is_file() or not native_movie.stat().st_size:
            command('finish',140)
        await_movie(native_movie,duration,progress)
        progress('premiere_produce','准备可在工作台播放的 MP4')
        info=browser_movie(native_movie,movie,duration)
        subtitles=attempt/'字幕.srt'
        shutil.copy2(record['subtitle_path'],subtitles)
        return {'id':uid(),'kind':'premiere_video','path':str(movie),'pr_project':{'path':str(pr_project)},
                'subtitle_file':{'path':str(subtitles)},'native_render':{'path':str(native_movie)},
                'created':now(),'duration':info['duration'],'matte':task['matte'],
                'design_signature':record['design_signature'],'input_version':lesson['input_version'],
                'style_version':project['style_version'],'output_signature':digest(project['output']),
                'presenter_clips':record['presenter_clips'],'agent_review':record['review'],
                'native_graphics':record.get('native_graphics')}

    if checkpoint:
        progress('premiere_produce','继续交付已通过抽检的 Premiere 序列')
        return deliver(read(checkpoint))

    if animation_plan:
        from sample_pr_evidence import environment_inventory
        progress('premiere_produce','核对批准动画与当前 Premiere 宿主依赖')
        command('check',180)
        host=preflight(animation_plan,animation_cases,environment_inventory())
        write_json(attempt/'动画宿主预检.json',host)
        if host['blocked']:
            effects='、'.join(sorted({row['match_name']+'（'+row['status']+'）' for row in host['blocked']}))
            raise ValueError('动画案例所需效果在当前 Premiere 宿主无法确认可用：'+effects)

    progress('premiere_produce','检查 Premiere MCP 连接')
    if not animation_plan:
        command('check',180)
    source=lesson['assets']['main_video']
    if source.get('fingerprint') and fingerprint(source['path'])!=source['fingerprint']:
        raise ValueError('正机位素材已变化，请重新关联并确认粗剪')
    if prepared:
        timeline=task['timeline']
        folder=Path(task['xml']).parent
        progress('premiere_produce','从已保存的 Premiere 序列继续')
    else:
        layered=bool(lesson.get('layered_design'))
        if any(layer['kind']=='person' and (layered or not layer.get('frame'))
               for scene in lesson['scenes'] for layer in scene['plan']['layers']):
            video=next(s for s in probe(source['path'])['streams'] if s['codec_type']=='video')
            task['keying']=calibrated_keying(project,lesson,video,work,progress)
            task['source']={key:video[key] for key in ('width','height')}
        timeline_lesson={**lesson,'_premiere_keying':task['keying']} if layered and 'keying' in task else lesson
        # Premiere may still hold media referenced by a previous saved project.
        folder,timeline=build_timeline(service,project,timeline_lesson,attempt,progress,version)
        if timeline.get('strategy')!=STRATEGY:
            soundtrack=next(asset['path'] for asset in timeline['files'] if asset['name']=='program-audio.wav')
            duration=timeline['durationFrames']/(timeline.get('rate') or {}).get('fps',30)
            if abs(probe(soundtrack)['duration']-duration)>.034:
                raise ValueError('课程音轨与已确认的时间线长度不符')
            audio=attempt/'整课声音.wav'
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',soundtrack,'-t',f'{duration:.6f}',
                 '-map','0:a:0','-c:a','pcm_s16le',audio],90)
            task['audio']=str(audio)
        task.update(xml=str(folder/'Premiere.xml'),timeline=timeline,
                    deferred_review=bool(lesson.get('layered_design')),crop_guard={'padding':90,'feather':28})
        command('prepare',650)
    native=read(result_path)
    if not pr_project.is_file():
        raise ValueError('Premiere 未保存课节工程')
    graphics=None
    if task['deferred_review']:
        from production_premiere_layers import finish_graphics
        progress('premiere_produce','写入 Premiere 原生文字和形状、图文出场时间与图片标签')
        if project['shared'].get('sample_project'):
            progress('premiere_produce','读取本项目样片工程的原生入场与退场转场')
        graphics_path=attempt/'premiere-graphics.json'
        if graphics_path.is_file():
            graphics=read(graphics_path)
        else:
            options={'animation':(animation_plan,animation_cases)} if animation_plan else {}
            graphics=finish_graphics(pr_project,project,lesson,timeline,**options)
            write_json(graphics_path,graphics)
        command('review',180)
        native=read(result_path)
    try:
        review=review_native_frames(service,project,lesson,attempt,native['shots'],progress,timeline)
    except NativeReviewError:
        progress('premiere_produce','正在清除半透明绿幕残影并重新抽检')
        # Increasing shadow opacity can bring back dark folds from the greenscreen.
        # Keep the sampled key color and reduce low-opacity matte noise on retry.
        task['crop_guard']={'padding':64,'feather':28}
        task['matte']={'shadow':32,'tolerance':64,'pedestal':66}
        command('repair',650)
        native=read(result_path)
        review=review_native_frames(service,project,lesson,attempt,native['shots'],progress,timeline)
    record={'design_signature':current_design_signature(lesson),'presenter_clips':native['presenterClips'],
            'review':review,'subtitle_path':str(folder/'字幕.srt'),'native_graphics':graphics}
    write_json(attempt/'premiere-ready.json',record)
    return deliver(record)


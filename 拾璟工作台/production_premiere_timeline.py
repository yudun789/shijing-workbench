"""Build editable Premiere source sequences and sequence markers."""

from pathlib import Path
import subprocess

import numpy as np

from core import MEDIA_BIN
from decision_engine import digest
from production_approved_timeline import build_audio_plan
from production_media import probe, run


STRATEGY = 'editable-nests-v2'
LECTURER = '讲师 · 整课粗剪'
BOARD_NAMES = {'background':'人物背景','full':'全屏板','side':'侧板'}


def frame(seconds, fps=30):
    return round(seconds*fps)


def timecode(value, fps=30):
    seconds,rest=divmod(value,fps)
    minutes,seconds=divmod(seconds,60)
    hours,minutes=divmod(minutes,60)
    return f'{hours:02d}:{minutes:02d}:{seconds:02d}:{rest:02d}'


def lecturer_sequence(project, lesson, work, progress, media, clip, register, *, fps=30, body_offset_frames=0,
                      total_frames=None, music_path=None, music_frames=None):
    frame=lambda seconds:round(seconds*fps)
    from production_nle import unkeyed_source

    source=lesson['assets']['main_video']['path']
    selected=lesson['selected_audio']
    audio_info=probe(selected['path'])
    stream=next((row for row in audio_info['streams'] if row['codec_type']=='audio' and
                 row['index']==selected['stream_index']),None)
    if not stream:
        raise ValueError('已选主收音音轨已不存在')
    # Keep the entire recording in the working file; the original is imported separately.
    # An output-rate intermediate keeps source trims aligned for variable-rate recordings.
    raw=unkeyed_source(lesson,work,progress,fps=fps)
    video=next(row for row in probe(raw)['streams'] if row['codec_type']=='video')
    sound=work/'讲师完整收音.wav'
    filters=[]
    if selected['channel'] in ('left','right'):
        channel=int(selected['channel']=='right')
        filters.append(f'pan=stereo|c0=c{channel}|c1=c{channel}')
    output=project['output']
    if output.get('denoise'):
        filters.append('afftdn=nf=-25')
    if 'loudness' in output:
        filters.append(f'loudnorm=I={float(output["loudness"])}:TP=-1.5:LRA=11')
    audio_filter=['-af',','.join(filters)] if filters else []
    progress('export_nle','准备完整正机位与选定收音，在讲师序列内按接点剪切')
    pending=sound.with_suffix('.pending.wav')
    run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',selected['path'],'-map',f'0:{stream["index"]}',
         '-vn',*audio_filter,'-c:a','pcm_s24le','-ar',48000,'-ac',2,pending])
    pending.replace(sound)
    plan=build_audio_plan(project,lesson,fps=fps,body_offset_frames=body_offset_frames,
                          total_frames=total_frames if total_frames is not None else frame(lesson['duration']),
                          voice_path=sound,voice_duration_seconds=probe(sound)['duration'],
                          music_path=music_path,music_duration_seconds=music_frames/fps if music_frames else None)
    raw_key=media(raw)
    audio_key=media(sound)
    cuts=[]
    videos=[]
    audio=[]
    markers=[]
    previous=None
    for index, span in enumerate(lesson['kept_spans'],1):
        part=plan['spans'][index-1]
        start,end,source_at=part['out_start'],part['out_end'],frame(span['source_start'])
        label=f'{index:03d} · 讲师'
        video_clip=clip(raw_key,label,start/fps,(end-start)/fps,source_at/fps)
        group=f'lecturer-{index}'
        video_clip['linkGroup']=group
        videos.append(video_clip)
        if part['available_frames']:
            at=start+part['leading_silence_frames']
            audio.append({**clip(audio_key,label+'收音',at/fps,part['available_frames']/fps,
                                 part['source_in_frame']/fps),'linkGroup':group})
        marker={'at':start,'name':'讲师开头' if index==1 else f'粗剪接点 {index-1:02d}',
                'comment':f'接入原片 {timecode(source_at,fps)}'}
        if previous is not None:
            marker['comment']=f'原片 {timecode(previous["source"]+previous["end"]-previous["start"],fps)} → {timecode(source_at,fps)}'
        markers.append(marker)
        previous={'start':start,'end':end,'source':source_at}
        cuts.append(previous)
    item=register('lecturer-rough',LECTURER,cuts[-1]['end'],
                  [{'name':'完整正机位 · 粗剪','enabled':True,'clips':videos}],
                  [{'name':'完整收音 · 粗剪','enabled':True,'clips':audio}],markers,
                  width=video['width'],height=video['height'])
    return item,cuts,list(dict.fromkeys([source,selected['path']])),plan


def sequence_markers(lesson, offset, cuts, fps=30):
    frame=lambda seconds:round(seconds*fps)
    from production_layered_design import layered_visual_mode

    names={'presenter':'讲师出镜','full':'全屏','side':'讲师＋侧板','full_presenter':'全屏＋讲师出镜框'}
    markers={}
    last=None
    scenes=sorted(lesson['scenes'],key=lambda scene:scene['plan']['scene']['start'])
    for index,scene in enumerate(scenes,1):
        plan=scene['plan']; section=plan['scene']
        at=frame(offset+section['start'])
        mode=layered_visual_mode(plan['layers'])
        marker={'at':at,'name':f'{index:02d} · {section["title"]}', 'comment':''}
        if mode!=last:
            marker['comment']='出镜切换：'+names.get(mode,'画面')
        markers[at]=marker
        last=mode
    for index,span in enumerate(cuts[1:],1):
        at=frame(offset)+span['start']
        comment=f'粗剪接点 {index:02d} · 原片 {timecode(span["source"],fps)}'
        if at in markers:
            markers[at]['comment']='。'.join(filter(None,(markers[at]['comment'],comment)))
        else:
            markers[at]={'at':at,'name':f'粗剪接点 {index:02d}','comment':comment}
    return [markers[at] for at in sorted(markers)]


def board_role(layer):
    from production_layered_design import source_role

    value=source_role(layer.get('source'))
    if layer['kind']=='image' and not layer.get('decoration') and value in BOARD_NAMES and not layer.get('reveal_at'):
        return value
    return None


def visible_board_range(coverage, duration, fps=30):
    """Use the longest stable portion of a transparent board, excluding its fades."""
    peak=float(np.percentile(coverage,90)) if len(coverage) else 0
    if peak<=0:
        raise ValueError('视频底板在有效片段内没有可见画面')
    visible=np.r_[False,coverage>=peak*.90,False]
    edges=np.flatnonzero(visible[1:]!=visible[:-1])
    start,stop=max(zip(edges[::2],edges[1::2],strict=True),key=lambda pair:pair[1]-pair[0])
    first=round(int(start)*fps/10)
    end=min(duration,round(int(stop)*fps/10))
    if end<=first:
        raise ValueError('视频底板的可见片段过短')
    return first,end


def board_loop_span(path, duration, alpha, fps=30):
    if not alpha:
        return 0,duration
    try:
        check=subprocess.run([str(MEDIA_BIN/'ffmpeg.exe'),'-v','error','-i',str(path),'-vf',
                              'fps=10,alphaextract,scale=16:9:flags=area','-an','-pix_fmt','gray',
                              '-f','rawvideo','pipe:1'],capture_output=True,timeout=90,check=True,
                             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        coverage=np.frombuffer(check.stdout,dtype=np.uint8).reshape(-1,16*9).mean(axis=1)
        return visible_board_range(coverage,duration,fps=fps)
    except (OSError,ValueError,subprocess.SubprocessError) as error:
        raise ValueError(f'无法确认视频底板「{Path(path).name}」的稳定显示区间') from error


def board_tracks(service, project, scenes, assets, work, offset, media, clip, register, *, animated=(), fps=30):
    frame=lambda seconds:round(seconds*fps)
    from production_nle import motion_packaging

    groups={role:[] for role in BOARD_NAMES}
    durations={}
    for scene in scenes:
        interval=scene['plan']['scene']
        for layer in scene['plan']['layers']:
            role=board_role(layer)
            if not role:
                continue
            transform=tuple(layer[key] for key in ('x','y','w','h'))+(layer.get('opacity',1),)
            moving=layer.get('moving_asset')
            identity=(role,(moving or layer)['path'])
            start,end=(frame(interval[key]) for key in ('start','end'))
            rows=groups[role]
            key=(identity,transform)
            marker=(scene['id'],layer['id']) if (scene['id'],layer['id']) in animated else None
            if rows and rows[-1]['key']==key and rows[-1]['end']==start and not (marker or rows[-1]['animation']):
                rows[-1]['end']=end
                rows[-1]['scene_id']=None
            else:
                rows.append({'scene_id':scene['id'],'key':key,'start':start,'end':end,'layer':layer,
                             'asset':assets.get((scene['id'],layer['id'])),'animation':marker})
            if moving:
                durations[identity]=max(durations.get(identity,0),rows[-1]['end']-rows[-1]['start'])

    files={}
    nests={}
    used_names=set()
    tracks=[]
    for role,rows in groups.items():
        clips=[]
        for row in rows:
            (identity,transform)=row['key']
            layer=row['layer']
            moving=layer.get('moving_asset')
            name=Path(identity[1]).stem
            duration=row['end']-row['start']
            if moving:
                if identity not in nests:
                    source=service.store.owned_path(project['id'],moving['path']) if service else Path(moving['path'])
                    info=probe(source)
                    video=next(v for v in info['streams'] if v['codec_type']=='video')
                    try:
                        natural=float(video['duration'])
                    except (TypeError,ValueError,KeyError):
                        natural=info['duration']
                    # One standard-sized cycle, then editable repetitions within the named nest.
                    template={**layer,'x':0,'y':0,'w':1920,'h':1080,'opacity':1,
                              'moving_asset':{**moving,'once':True}}
                    path,seconds,alpha=motion_packaging(service,project,template,work,natural,fps=fps)
                    first,end=board_loop_span(path,frame(seconds),alpha,fps=fps)
                    cycle=end-first
                    source_key=media(path,alpha=alpha)
                    length=max(cycle,durations[identity])
                    repeated=[clip(source_key,name,begin/fps,min(cycle,length-begin)/fps,first/fps)
                              for begin in range(0,length,cycle)]
                    base_name=f'{BOARD_NAMES[role]} · {name}'
                    nest_name=base_name
                    index=1
                    while nest_name in used_names:
                        index+=1
                        nest_name=f'{base_name}（{index}）'
                    used_names.add(nest_name)
                    nest=register('board-'+digest(identity)[:16],nest_name,length,
                                  [{'name':name,'enabled':True,'clips':repeated}],[],[],alpha=alpha)
                    nests[identity]=(nest,video['width'],video['height'],first,end)
                asset,sw,sh,first,end=nests[identity]
                x,y,w,h,opacity=transform
                scale=min(w/sw,h/sh)/min(1920/sw,1080/sh)*100
                motion={'scale':scale,'center':{'h':(x+w/2)/1920-.5,'v':(y+h/2)/1080-.5}}
                extra={'sequenceId':asset,'motion':motion,'opacity':opacity,
                       'loop_span':{'first':first,'end':end,'cycle':end-first,
                                    'origin_frame':frame(offset)+row['start']}}
            else:
                path=row['asset']
                if path not in files:
                    files[path]=media(path,still=True,alpha=True)
                asset=files[path]; extra={}
            if row['scene_id'] is not None:
                extra.update(scene_id=row['scene_id'],layer_id=layer['id'])
            if row['animation']:
                scene_id,layer_id=row['animation']
                extra.update(scene_id=scene_id,layer_id=layer_id,animation_scene_start=frame(offset)+row['start'])
            clips.append({**clip(asset,f'{BOARD_NAMES[role]} · {name}',offset+row['start']/fps,duration/fps),
                          **extra,'board_role':role,'motion_asset':bool(moving)})
        if clips:
            tracks.append({'name':BOARD_NAMES[role],'enabled':True,'clips':clips})
    return tracks

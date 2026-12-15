"""Portable media-backed PR XML / Jianying draft; titles remain raster graphics here."""
import copy,os,shutil,subprocess,zipfile
from pathlib import Path
from core import ROOT,TOOLS_ROOT,MEDIA_BIN,within
from decision_service import write_json
from decision_engine import digest
from production_media import fingerprint,probe,run
from production_store import uid,now,current_design_signature

def presenter_spans(lesson,interval,*,fps=30):
    for span in lesson['kept_spans']:
        start=max(interval['start'],span['output_start'])
        end=min(interval['end'],span['output_end'])
        if round(end*fps)<=round(start*fps):
            continue
        source=span['source_start']+start-span['output_start']
        yield start,end,source


def presenter_segments(lesson,*,fps=30):
    for scene in lesson['scenes']:
        plan=scene['plan']
        if plan['mode'] in {'side','presenter'} or plan.get('presenter_inset'):
            for start,end,source in presenter_spans(lesson,plan['scene'],fps=fps):
                yield scene,start,end,source


def unkeyed_source(lesson,work,progress,*,fps=30):
    progress('export_nle','准备未抠像的正机位视频')
    raw=work/'正机位-未抠像.mp4'
    # Preserve source time and the green screen, using the sequence frame rate.
    run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',lesson['assets']['main_video']['path'],
         '-map','0:v:0','-an','-vf',f'fps={fps}','-c:v','libx264','-preset','ultrafast',
         '-crf','17','-pix_fmt','yuv420p',raw])
    return raw


def layered_art(service,project,scenes,work,progress):
    from course_fonts import local_font_css
    from production_layered_design import render_svg
    from production_layered_design import without_transitions
    from production_render import NODE

    folder=work/'图层'
    folder.mkdir(exist_ok=True)
    skin=('<!doctype html><meta charset="utf-8"><style>'+local_font_css(project)
          +'html,body{margin:0;width:1920px;height:1080px}svg{display:block}</style>')
    captures={}
    assets={}
    fingerprints={}
    for scene in scenes:
        for layer in without_transitions(scene['plan']['layers']):
            if layer['kind']=='person' or layer.get('moving_asset'):
                continue
            if layer['kind']=='image':
                value=layer['path']
                if value not in fingerprints:
                    path=service.store.owned_path(project['id'],value) if service else within(value)
                    fingerprints[value]=fingerprint(path)
                if fingerprints[value]!=layer['fingerprint']:
                    raise ValueError(f'画面 {scene["id"]} 素材已变化，请在精修核对后重新导出')
            key=digest({k:v for k,v in layer.items() if k not in {'id','url','decoration'}})[:20]
            target=folder/(key+'.png')
            assets[(scene['id'],layer['id'])]=target
            if key in captures:
                continue
            page=work/(key+'.html')
            page.write_text(skin+render_svg({'layers':[layer]},lambda item:Path(item['path']).as_uri()),encoding='utf-8')
            captures[key]={'static':True,'scene_id':scene['id'],'page':str(page),'states':[{'time':0,'path':str(target)}]}
    if captures:
        progress('export_nle',f'渲染 {len(captures)} 个透明分层素材')
        task=work/'layered-nle-capture.json'
        status=work/'layered-nle-progress.json'
        write_json(task,{'scenes':list(captures.values()),'progress_path':str(status),
                         'result':str(work/'layered-nle-result.json')})
        run([NODE,Path(__file__).with_name('production_capture.mjs'),task],timeout=600,
            progress=progress,progress_file=status,phase='export_nle')
        for capture in captures.values():
            Path(capture['page']).unlink()
    return assets


def learn_stinger_pacing(sample_project_path, *, transition_assets=None):
    """Read native clip links, keeping observations isolated by video track."""
    import gzip, hashlib
    from statistics import median
    from xml.etree import ElementTree as ET
    from production_premiere_layers import SECOND, index, ref

    from pathlib import PureWindowsPath
    import zlib

    try:
        raw=Path(sample_project_path).read_bytes()
        root=ET.fromstring(gzip.decompress(raw))
    except (OSError,EOFError,zlib.error,ET.ParseError) as exc:
        raise ValueError('无法读取样片 Premiere 工程，请核对 .prproj 文件') from exc
    objects=index(root)
    def resolve(link):
        if link is None:return None
        return objects.get(ref(link),link)

    def names(asset):
        if isinstance(asset,dict):return [asset.get(k) for k in ('path','display_name','name')]
        return [asset]
    candidates={PureWindowsPath(name).name.casefold() for asset in transition_assets or []
                for name in names(asset) if name}
    def timebase(node,default):
        value=node.findtext('.//Timebase') or node.findtext('.//FrameRate')
        if not value or not value.isdigit() or not int(value):return default
        return SECOND/int(value) if int(value)<1000 else int(value)

    tracks={}
    default_step=timebase(root,SECOND//30)
    for sequence in root.iter('Sequence'):
        for group in sequence.findall('TrackGroups/TrackGroup/Second'):
            group=resolve(group)
            if group.tag!='VideoTrackGroup':continue
            step=timebase(group,timebase(sequence,SECOND//30))
            for track in group.findall('.//Track'):
                tracks[resolve(track)]=step
    for track in root.iter():
        if track.tag in ('VideoClipTrack','VideoTrack') and len(track):
            tracks.setdefault(track,timebase(track,default_step))

    def read_clip(node):
        item=node.find('ClipTrackItem')
        if item is None:item=node
        if item.findtext('IsMuted')=='true' or item.findtext('TrackItem/Enabled')=='false':return
        sub=resolve(item.find('SubClip'))
        clip=resolve((sub if sub is not None else item).find('Clip'))
        if clip is None:clip=node.find('.//Clip')
        if clip is None:return
        if clip.find('Clip') is not None:clip=clip.find('Clip')
        source=resolve(clip.find('Source'))
        media=resolve(source.find('.//Media')) if source is not None else None
        path=(media.findtext('FilePath') if media is not None else None) or node.findtext('.//FilePath')
        if not path or (candidates and PureWindowsPath(path).name.casefold() not in candidates):return
        try:
            a,b=int(item.findtext('TrackItem/Start','0')),int(item.findtext('TrackItem/End'))
            i,o=int(clip.findtext('InPoint','0')),int(clip.findtext('OutPoint'))
        except (ValueError,TypeError):return
        if b>a and o>i:return (a,b,i,o,path,node.get('ObjectID') or node.get('ObjectUID'))

    observations=[]
    def observe(parts):
        if not parts:return
        path=parts[0][4]
        tl=sum(b-a for a,b,*_ in parts)/SECOND
        src=sum(o-i for _,_,i,o,*_ in parts)/SECOND
        if src<=tl*1.01:return
        if not candidates and (tl>6 or (src<=tl*1.05 and not any(
                word in path.casefold() for word in ('转场','遮罩','过渡','stinger','transition')))):return
        pre=(parts[0][1]-parts[0][0])/SECOND/tl if len(parts)==2 else .5
        observations.append(dict(media_name=PureWindowsPath(path).name,clip_ids=[p[-1] for p in parts],
                                 tl_sec=tl,src_sec=src,speed_ratio=src/tl,pre_cut_ratio=pre))

    if not tracks:tracks[root]=default_step
    for track,step in tracks.items():
        nodes=dict.fromkeys(resolve(link) for link in track.iter() if link.tag in ('TrackItem','VideoClipTrackItem'))
        rows=[read_clip(n) for n in nodes if n.tag=='VideoClipTrackItem']
        parts=[]
        for row in sorted(filter(None,rows),key=lambda r:r[0]):
            if parts:
                prev=parts[-1]
                if (prev[4].casefold()!=row[4].casefold() or abs(row[0]-prev[1])>step
                        or abs(row[2]-prev[3])>2*step):
                    observe(parts)
                    parts=[]
            parts.append(row)
        observe(parts)
    if not observations:return None
    def middle(key):return round(median(row[key] for row in observations),3)
    return dict(source='sample_project',sample_path=str(sample_project_path),
                sample_sha256=hashlib.sha256(raw).hexdigest(),media_name=observations[0]['media_name'],
                observation_count=len(observations),source_duration_sec=middle('src_sec'),
                target_duration_sec=middle('tl_sec'),speed_ratio=middle('speed_ratio'),
                pre_cut_ratio=middle('pre_cut_ratio'),observations=observations,confirmed=False)


def pacing_matches_sample(project):
    from production_media import sha
    pacing=project.get('stinger_pacing') or {}
    path=((project.get('shared') or {}).get('sample_project') or {}).get('path')
    if not pacing.get('sample_sha256'):return False
    if not path:return not pacing.get('sample_path')
    try:
        return (pacing.get('sample_path',str(path))==str(path)
                and pacing.get('sample_sha256')==sha(path))
    except OSError:
        return False


def motion_packaging(service,project,layer,work,seconds,*,fps=30,speed_ratio=1.0,target_duration=None):
    from production_namebars import input_args

    motion=layer['moving_asset']
    source=service.store.owned_path(project['id'],motion['path']) if service else within(motion['path'])
    if fingerprint(source)!=motion['fingerprint']:
        raise ValueError('动态包装素材已变化，请重新核对设计稿')
    info=probe(source)
    stream=next((row for row in info['streams'] if row['codec_type']=='video'),None)
    if stream is None:
        raise ValueError('动态包装缺少可用的视频轨')
    duration=float(info['duration'] if stream.get('duration') in (None,'N/A') else stream['duration'])
    frames=min(round(seconds*fps),max(1,int(duration*fps))) if motion['once'] else round(seconds*fps)
    retime=speed_ratio>1.01 or target_duration is not None
    if retime:
        frames=max(1,min(round(seconds*fps),round((target_duration or duration/speed_ratio)*fps)))
    effective_speed=duration/(frames/fps) if retime else 1.0
    if frames<=0:
        raise ValueError('动态包装时长过短')
    x,y,w,h=(layer[k] for k in ('x','y','w','h'))
    source_alpha=stream.get('pix_fmt') or ''
    opaque=not retime and layer.get('opacity',1)==1 and (x,y,w,h)==(0,0,1920,1080) and not source_alpha.startswith(('yuva','gbrap','argb','rgba','bgra'))
    key=digest([motion['fingerprint'],frames,x,y,w,h,layer.get('opacity',1),round(effective_speed,4),fps])[:16]
    output=work/('包装-'+key+('.mp4' if opaque else '.mov'))
    if not output.is_file():
        codec=['-c:v','libx264','-preset','fast','-crf','20','-pix_fmt','yuv420p'] if opaque else [
            '-c:v','prores_ks','-profile:v','4','-pix_fmt','yuva444p10le']
        pts=f'setpts=PTS/{effective_speed:.6f},' if retime else ''
        # The fps filter can round the final timestamp down. Pad only to the frame limit.
        pad='tpad=stop_mode=clone:stop=-1,' if retime else ''
        graph=(f'[1:v]{pts}fps={fps},{pad}format=rgba,scale={round(w)}:{round(h)}:force_original_aspect_ratio=decrease,'
               f'colorchannelmixer=aa={layer.get("opacity",1)}[layer];[0:v][layer]overlay='
               f'x={x}+({w}-overlay_w)/2:y={y}+({h}-overlay_h)/2:shortest=1:format=auto[out]')
        canvas=f'color=black@0.0:size=1920x1080:rate={fps},format=rgba'
        loop=[] if motion['once'] else ['-stream_loop','-1']
        pending=output.with_name(output.stem+'.pending'+output.suffix)
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi','-i',canvas,*loop,
             *input_args(source,stream['codec_name']),'-filter_complex_threads','1','-filter_complex',graph,
             '-map','[out]','-an','-frames:v',frames,*codec,pending],180)
        pending.replace(output)
    return output,frames/fps,not opaque


def layered_video_tracks(service,project,lesson,work,progress,offset,media,clip,*,nested=None,offline_native=False,fps=30):
    from production_animation_cases import animated_targets
    from production_background_variants import keying_settings
    from production_layered_design import source_role,without_transitions
    from production_presenter_frame import render_video
    from production_premiere_timeline import board_role,board_tracks
    from production_premiere_layers import cue_layers,native_shape

    scenes=sorted(lesson['scenes'],key=lambda s:s['plan']['scene']['start'])
    if any(s['plan']['mode']!='layered' for s in scenes):
        raise ValueError('课节有未接入分层稿的画面，请重新核对整课设计稿')
    scene_layers=[without_transitions(s['plan']['layers']) for s in scenes]
    positions=[next((i for i,layer in enumerate(layers) if layer['kind']=='person'),None)
               for layers in scene_layers]
    presenter_level=max((i for i in positions if i is not None),default=None)
    raw_video=None
    has_framed=any(layer['kind']=='person' and layer.get('frame') for layers in scene_layers for layer in layers)
    if nested:
        raw_video=nested['source']
    elif any(layer['kind']=='person' and not layer.get('frame') for layers in scene_layers for layer in layers):
        raw=unkeyed_source(lesson,work,progress,fps=fps)
        raw_video=next(s for s in probe(raw)['streams'] if s['codec_type']=='video')
        raw_key=media(raw)
    assets=layered_art(service,project,scenes,work,progress)
    stills={}
    moving={}
    framed_media={}
    frame_sources=set()
    frame_mattes=[]
    frame_backings=[]
    frame_assets={}
    lanes={}
    names={'text':'文字','rect':'装饰','image':'配图'}
    cues=cue_layers(lesson,fps=fps) if nested else {}
    selected=animated_targets(lesson)
    for scene,position,layers in zip(scenes,positions,scene_layers,strict=True):
        interval=scene['plan']['scene']
        start,end=interval['start'],interval['end']
        group_at={}
        absorbed=set()
        if nested:
            from itertools import groupby

            def graphic_cue(layer):
                if layer.get('namebar_role')=='text':return layer['id']
                if (scene['id'],layer['id']) in selected:
                    return layer['id']
                return cues[scene['id']].get(layer['id'],(0,''))[0] if layer['kind']=='text' or native_shape(layer) else None

            for cue,items in groupby(layers,key=graphic_cue):
                together=list(items)
                if cue is not None and len(together)>1:
                    group_at[together[0]['id']]=together
                    absorbed.update(layer['id'] for layer in together[1:])
        for index,layer in enumerate(layers):
            if nested and board_role(layer):
                continue
            if layer['id'] in absorbed:
                continue
            # Keep the presenter's lane aligned across scenes and preserve each scene's stacking order.
            level=index if presenter_level is None else (index+int(index>=presenter_level) if position is None
                                                         else index+presenter_level-position)
            track=lanes.setdefault(level,[])
            if layer['kind']=='person':
                if nested:
                    from production_presenter_frame import native_frame_assets

                    x,y,w,h=(layer[k] for k in ('x','y','w','h'))
                    fit=min(1920/raw_video['width'],1080/raw_video['height'])
                    motion={'scale':min(w/raw_video['width'],h/raw_video['height'])*100,
                            'center':{'h':(x+w/2)/1920-.5,'v':(y+h/2)/1080-.5}}
                    key=nested['lecturer']
                    row={**clip(key,scene['id']+' 讲师粗剪',offset+start,end-start,start),
                         'sequenceId':key,'presenter':True,'motion':motion,'enabled':layer['opacity']>0}
                    if offline_native and row['enabled'] and not layer.get('frame'):
                        from production_premiere_offline import serialized_key_color

                        settings=layer.get('keying') or lesson.get('_premiere_keying') or keying_settings(project,lesson)
                        serialized_key_color(settings.get('color') if isinstance(settings,dict) else None)
                        row.update(offline_key_color=settings['color'],
                                   presenter_keying={'color':settings['color']},opacity=layer['opacity'],
                                   presenter_segments=[{'scene':scene['id'],'layer':layer['id'],
                                                        'start':row['start'],'end':row['end'],
                                                        'in':row['in'],'out':row['out'],
                                                        'opacity':layer['opacity'],'color':settings['color']}])
                    if layer.get('frame') and row['enabled']:
                        shot=layer['frame']; cx,cy,cw,ch=shot['crop']; border=shot['stroke_width']
                        ratio=max((w-2*border)/cw,(h-2*border)/ch)
                        settings=layer.get('frame_keying') or lesson.get('_premiere_keying') or keying_settings(project,lesson)
                        sw,sh=raw_video['width'],raw_video['height']
                        sx,sy=(settings.get('crop') or [0,0])[:2]
                        source_scale=settings.get('scale',1) if settings.get('crop') else fit
                        center_x=settings.get('x',0)+(sw/2-sx)*source_scale
                        center_y=settings.get('y',0)+(sh/2-sy)*source_scale
                        framing={'scale':source_scale*ratio*100,
                                 'center':{'h':(x+w/2+(center_x-cx-cw/2)*ratio)/1920-.5,
                                           'v':(y+h/2+(center_y-cy-ch/2)*ratio)/1080-.5}}
                        source_style=[framing,settings.get('color')] if offline_native else framing
                        frame_key='lecturer-frame-'+digest(source_style)[:16]
                        if frame_key not in frame_sources:
                            name=f'讲师出镜框取景 · {scene["id"]}'
                            reframed={**clip(key,'讲师粗剪 · 出镜框取景',0,lesson['duration']),
                                      'sequenceId':key,'motion':framing,'frame_source_motion':framing}
                            if offline_native:
                                reframed['offline_key_color']=settings.get('color')
                            nested['register'](frame_key,name,round(lesson['duration']*fps),
                                               [{'name':'讲师近景取景','enabled':True,'clips':[reframed]}],[],[])
                            frame_sources.add(frame_key)
                        row.update(fileId=frame_key,sequenceId=frame_key,presenter_frame=True,frame_keying=settings)
                        row.pop('motion')
                        if offline_native:
                            from production_premiere_masks import frame_geometry

                            row.update(frame_binding=[scene['id'],layer['id']],native_mask=frame_geometry(layer)['mask'],
                                       opacity=layer['opacity'])
                            frame_backings.append({**clip(key,scene['id']+' 出镜框',offset+start,end-start,start),
                                                   'sequenceId':key,'native_frame_backing':True,
                                                   'frame_binding':row['frame_binding']})
                        else:
                            backing,matte=native_frame_assets(layer,work)
                            for kind,path,items in [('出镜框',backing,frame_backings),('出镜框遮罩',matte,frame_mattes)]:
                                if path not in frame_assets:
                                    frame_assets[path]=media(path,still=True,alpha=True)
                                items.append({**clip(frame_assets[path],scene['id']+' '+kind,offset+start,end-start),
                                              'frame_art':True})
                    if (scene['id'],layer['id']) in selected:
                        row.update(layer_id=layer['id'],scene_id=scene['id'],animation_scene_start=round((offset+start)*fps))
                    track.append(row)
                    continue
                if layer.get('frame'):
                    progress('export_nle','生成讲师近景出镜框')
                    settings=layer.get('frame_keying') or keying_settings(project,lesson)
                    for at,stop,source in presenter_spans(lesson,interval,fps=fps):
                        frames=round(stop*fps)-round(at*fps)
                        frame_path=render_video(lesson['assets']['main_video']['path'],round(source*fps)/fps,
                                                frames,layer,settings,work,fps=fps)
                        if frame_path not in framed_media:
                            framed_media[frame_path]=media(frame_path,alpha=True)
                        track.append({**clip(framed_media[frame_path],scene['id']+' 讲师出镜框',offset+at,stop-at),
                                      'motion_asset':True,'presenter_frame':True,'source_frame':round(source*fps)})
                    continue
                x,y,w,h=(layer[k] for k in ('x','y','w','h'))
                motion={'scale':min(w/raw_video['width'],h/raw_video['height'])*100,
                        'center':{'h':(x+w/2)/1920-.5,'v':(y+h/2)/1080-.5}}
                for at,stop,source in presenter_spans(lesson,interval,fps=fps):
                    track.append({**clip(raw_key,scene['id']+' 正机位 · 未抠像',offset+at,stop-at,source),
                                  'motion':motion})
            else:
                role=source_role(layer.get('source'))
                is_namebar=role in {'namebar','teacher_namebar'} or layer.get('namebar_role')=='text'
                visual_overlay=is_namebar
                bar=next((item for item in layers if source_role(item.get('source')) in {'namebar','teacher_namebar'}),None)
                reveal=(bar or layer).get('reveal_at',0) if is_namebar else 0
                learned=((project.get('shared') or {}).get('sample_project') or {}).get('namebar_reference') or {}
                duration=(bar or layer).get('visible_for',learned.get('duration_seconds') or 5)
                visible=min(end-start-reveal,duration if is_namebar else layer.get('visible_for',end-start))
                if round(visible*fps)<=0:
                    continue
                if layer.get('moving_asset'):
                    video,visible,alpha=motion_packaging(service,project,layer,work,visible,fps=fps)
                    if video not in moving:
                        moving[video]=media(video,alpha=alpha)
                    asset_key=moving[video]
                else:
                    png=assets[scene['id'],layer['id']]
                    if png not in stills:
                        stills[png]=media(png,still=True,alpha=True)
                    asset_key=stills[png]
                if is_namebar and scene is scenes[-1] and scene is not scenes[0] and 'reveal_at' not in (bar or layer):
                    reveal=max(0,end-start-visible)
                label=layer.get('text','').partition('\n')[0][:24] or layer.get('source') or names[layer['kind']]
                row={**clip(asset_key,f'{scene["id"]} {names[layer["kind"]]} · {label}',offset+start+reveal,visible),
                     'visual_overlay':visual_overlay,'motion_asset':bool(layer.get('moving_asset')),
                      'layer_id':layer['id'],'scene_id':scene['id'],
                      'namebar_role':layer.get('namebar_role') or ('bar' if role in {'namebar','teacher_namebar'} else None)}
                row['clip_id']=row.get('id') or uid()
                if (scene['id'],layer['id']) in selected:
                    row['animation_scene_start']=round((offset+start)*fps)
                if group:=group_at.get(layer['id']):
                    row.update(layer_ids=[item['id'] for item in group],graphic_files={
                        str(item['id']):str(assets[scene['id'],item['id']]) for item in group if item['kind']=='text'})
                track.append(row)
    presenter_name='讲师 · 超级键' if nested else '讲师' if has_framed else '正机位 · 未抠像'
    tracks=[{'name':presenter_name if level==presenter_level else f'设计图层 {level+1}',
             'enabled':True,'clips':track} for level,track in sorted(lanes.items()) if track]
    if nested:
        # Keep a reference to the complete edited video in the main sequence, including hidden ranges.
        lecturer=next((track for track in tracks if track['name']==presenter_name),None)
        if lecturer is None:
            lecturer={'name':presenter_name,'enabled':True,'clips':[]}
            tracks.insert(0,lecturer)
        key=nested['lecturer']
        cursor=0
        filled=[]
        for row in [*lecturer['clips'],{'start':round((offset+lesson['duration'])*fps)}]:
            at=row['start']-round(offset*fps)
            if at>cursor:
                filled.append({**clip(key,'讲师粗剪 · 不出镜',offset+cursor/fps,(at-cursor)/fps,cursor/fps),
                               'sequenceId':key,'enabled':False})
            if 'end' in row:
                previous=filled[-1] if filled else None
                if (previous and previous.get('presenter') and row.get('presenter') and
                        previous.get('enabled') and row.get('enabled') and
                        not (previous.get('presenter_frame') or row.get('presenter_frame')) and
                        not (previous.get('layer_id') or row.get('layer_id')) and
                        previous['end']==row['start'] and previous['out']==row['in'] and previous['motion']==row['motion'] and
                        previous.get('offline_key_color')==row.get('offline_key_color') and
                        previous.get('opacity',1)==row.get('opacity',1)):
                    previous.update(end=row['end'],out=row['out'])
                    if row.get('presenter_segments'):
                        previous['presenter_segments'].extend(row['presenter_segments'])
                else:
                    filled.append(row)
                cursor=row['end']-round(offset*fps)
        lecturer['clips']=filled
        if frame_backings:
            index=tracks.index(lecturer)
            tracks[index:index]=[{'name':'讲师出镜框','enabled':True,'clips':frame_backings}]
        if frame_mattes:
            tracks[index+2:index+2]=[{'name':'讲师出镜框遮罩','enabled':True,'clips':frame_mattes}]
        tracks=board_tracks(service,project,scenes,assets,work,offset,media,clip,nested['register'],animated=selected,fps=fps)+tracks
    return tracks


def production_transition_track(service,project,lesson,work,offset,media,clip,*,fps=30):
    """Put optional packaging stingers on an independent PR track at layout changes."""
    from production_background_variants import options
    from production_backgrounds import motion
    from production_layered_design import layered_visual_mode,without_transitions

    candidates=options(project,'transition')
    if not candidates:
        return None
    tags={'full':('全屏',),'side':('侧板',),'presenter':('讲师','人物')}

    def mode(scene):
        plan=scene['plan']
        layers=without_transitions(plan.get('layers',[]))
        actual=layered_visual_mode(layers) or plan.get('visual_mode')
        # Both modes use the same full-screen packaging across this cut.
        return 'full' if actual=='full_presenter' else actual if actual in tags else None

    def matches(candidate,names):
        return any(name in candidate['display_name'] for name in names)

    scenes=sorted(lesson['scenes'],key=lambda s:s['plan']['scene']['start'])
    pacing=project.get('stinger_pacing') or {}
    use_pacing=(pacing.get('confirmed') is True and pacing.get('target_duration_sec',0)>0
                and pacing.get('speed_ratio',1)>1.01 and pacing_matches_sample(project))
    pinned={row['scene_id']:row for row in lesson.get('premiere_transitions',[])}
    registered={}
    clips=[]
    for before,after in zip(scenes,scenes[1:]):
        left,right=before['plan']['scene'],after['plan']['scene']
        seam=right['start']
        manual=pinned.get(after['id'])
        if manual and manual['scene_start']!=seam:
            manual=None
        previous,current=mode(before),mode(after)
        if not manual and (not previous or not current or previous==current):
            continue
        if manual:
            chosen=next((row for row in candidates if row['id']==manual['asset_id']),None)
        else:
            chosen=next((row for row in candidates if matches(row,tags[current])),None)
        if not manual and chosen is None:
            chosen=next((row for row in candidates if not any(matches(row,names) for names in tags.values())),None)
        if chosen is None:
            continue
        if manual:
            at=seam+manual['relative_at']
            available=min(8,manual['visible_for'],right['end']-at)
        else:
            available=min(3,seam-left['start'],right['end']-seam)
        if available<1/3:
            continue
        source=service.store.owned_path(project['id'],chosen['path']) if service else within(chosen['path'])
        stamp=fingerprint(source)
        if chosen.get('fingerprint') and stamp!=chosen['fingerprint']:
            raise ValueError('转场素材已变化，请重新导入后出片')
        moving=motion(source)
        if moving:
            transform={'x':0,'y':0,'w':1920,'h':1080,'moving_asset':{'path':str(source),'fingerprint':stamp,'once':True}}
            timing=dict(speed_ratio=pacing['speed_ratio'],target_duration=pacing['target_duration_sec']) if use_pacing else {}
            path,visible,alpha=motion_packaging(service,project,transform,work,available,fps=fps,**timing)
        else:
            path,visible,alpha=source,min(.6,available),True
            # Package a 1920×1080 image so every transition imports with the same canvas geometry.
            from PIL import Image,ImageOps
            path=work/('转场-'+digest(stamp)[:16]+'.png')
            if not path.is_file():
                with Image.open(source) as image:
                    foreground=ImageOps.contain(image.convert('RGBA'),(1920,1080))
                canvas=Image.new('RGBA',(1920,1080))
                canvas.alpha_composite(foreground,((1920-foreground.width)//2,(1080-foreground.height)//2))
                canvas.save(path)
        if path not in registered:
            registered[path]=media(path,still=not moving,alpha=alpha)
        if moving and use_pacing:
            at=seam-visible*pacing.get('pre_cut_ratio',.5)
        elif not manual:
            at=seam-visible/2
        row=clip(registered[path],'转场素材 · '+chosen['display_name'],offset+at,visible)
        if moving and use_pacing:
            row['stinger_pacing']={**timing,'sample_sha256':pacing.get('sample_sha256'),
                                   'pre_cut_ratio':pacing.get('pre_cut_ratio',.5),'frames':round(visible*fps)}
        clips.append({**row,'production_transition':True,'motion_asset':moving})
    return {'name':'出片转场素材','enabled':True,'clips':clips} if clips else None


def export_nle(service,d,l,work,progress,archive_media=True,production_transitions=False,sequence_version=None,*,offline_native=False,fps=None):
    from production_premiere_layers import resolve_project_fps
    fps=resolve_project_fps(d,explicit_fps=fps)
    from production_render import prepare_pages,NODE,subtitle_for
    from production_subtitles import shift_srt
    from production_agent_policy import active
    from production_premiere_timeline import STRATEGY,lecturer_sequence,sequence_markers
    premiere=active(d)
    l=copy.deepcopy(l)
    layered=premiere and bool(l.get('layered_design'))
    plans=[] if layered else prepare_pages(service,d,l,work,progress=progress,motion_asset=True,premiere_finishing=premiere)
    files=[];video=[];plates=[];overlays=[];namebars=[];audio=[]
    people=[];backgrounds=[]
    rate={'timebase':fps,'ntsc':False,'fps':fps};frame=lambda sec:round(sec*fps)
    sequences=[]

    def sequence_name(name):
        return f'{name}-V{sequence_version}' if sequence_version is not None else name

    def register(key,name,length,video,audio,markers,*,width=1920,height=1080,alpha=False):
        sequences.append({'id':key,'name':sequence_name(name),'durationFrames':length,'video':video,'audio':audio,
                          'rate':rate,'width':width,'height':height,'alpha':alpha,'markers':markers})
        return key

    def media(path,still=False,alpha=False):
        key='f'+str(len(files))
        if still:
            from PIL import Image
            with Image.open(path) as image:
                v={'width':image.width,'height':image.height}
            a=None
            length=108000
        else:
            info=probe(path)
            v=next((s for s in info['streams'] if s['codec_type']=='video'),None)
            a=next((s for s in info['streams'] if s['codec_type']=='audio'),None)
            length=frame(float((v or {}).get('duration') or info['duration']))
        item={'id':key,'name':Path(path).name,'path':str(path),'job':{'kind':'link','from':str(path)},'durationFrames':length}
        if v:item['video']={'w':v['width'],'h':v['height'],'alpha':alpha,'still':still,'fps':fps}
        if a:item['audio']={'channels':a.get('channels') or 2,'sampleRate':int(a.get('sample_rate') or 48000)}
        files.append(item);return key
    def clip(key,name,at,length,start=0):
        first,last,source=frame(at),frame(at+length),frame(start)
        return {'id':'c'+uid(),'fileId':key,'name':name,'start':first,'end':last,
                'in':source,'out':source+last-first,'enabled':True}
    offset=0;total=0
    if layered and offline_native:
        from production_offline_movie import RenderCache
        end_cache=RenderCache(service,d,work,fps,'libx264')
    for role in ('intro','outro'):
        progress('export_nle','准备 '+role);source=d['shared'][role]['path'];out=work/(role+'.mp4');info=probe(source)
        cmd=[MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',source]
        if not any(s['codec_type']=='audio' for s in info['streams']):cmd+=['-f','lavfi','-i','anullsrc=r=48000:cl=stereo','-map','0:v:0','-map','1:a:0','-t',info['duration']]
        cmd+=['-vf',f'scale=1920:1080,fps={fps},setsar=1','-c:v','libx264' if premiere else 'h264_nvenc',
              '-pix_fmt','yuv420p','-c:a','aac','-ar','48000','-ac','2']
        if layered and offline_native:
            cached=end_cache.get('pr-'+role,end_cache.fingerprint(source),lambda path:run([*cmd,path]))
            # Project media must survive eviction of the disposable render cache.
            shutil.copy2(cached,out)
        else:
            run([*cmd,out])
        key=media(out);duration=files[-1]['durationFrames']/fps;at=0 if role=='intro' else offset+frame(l['duration'])/fps;c=clip(key,role,at,duration);c['linkGroup']=key;video.append(c);audio.append({**clip(key,role+'原声',at,duration),'linkGroup':key,'gain':1})
        if role=='intro':offset=duration
        else:total=at+duration
    from production_audio import master_timeline
    if layered:
        soundtrack=music_frames=None
        if d['shared'].get('music'):
            source=Path(d['shared']['music']['path'])
            soundtrack=work/('背景音乐'+source.suffix)
            shutil.copy2(source,soundtrack)
            music_key=media(soundtrack)
            music_frames=files[-1]['durationFrames']
        lecturer,cuts,originals,audio_plan=lecturer_sequence(
            d,l,work,progress,media,clip,register,fps=fps,body_offset_frames=frame(offset),
            total_frames=frame(total),music_path=soundtrack,music_frames=music_frames)
        nested=sequences[0]
        audio.append({**clip(lecturer,'讲师 · 整课粗剪',offset,audio_plan['body_frames']/fps), 'sequenceId':lecturer})
        music=[]
        setting=audio_plan['music']
        if setting:
            stop,length=setting['end_frame'],setting['duration_frames']
            for at in range(setting['start_frame'],stop,length):
                music.append({**clip(music_key,'背景音乐',at/fps,min(length,stop-at)/fps),
                              'gain':setting['gain']})
    elif premiere:
        from production_background_variants import asset
        from production_backgrounds import STILLS, make_motion_asset

        segments=[] if layered else list(presenter_segments(l,fps=fps))
        if segments:
            raw_key=media(unkeyed_source(l,work,progress,fps=fps))
            background_files={}
            body_length=l['duration']
            for scene,start,end,source in segments:
                selected=asset(d,scene['plan'],'person_background')
                if selected['id'] not in background_files:
                    path=Path(selected['path'])
                    still=path.suffix.lower() in STILLS
                    target=work/('人物背景-'+selected['id']+(path.suffix if still else '.mp4'))
                    if still:
                        shutil.copy2(path,target)
                    else:
                        make_motion_asset(path,target,body_length,encoder='libx264',fps=fps)
                    background_files[selected['id']]=(media(target,still=still),still)
                bg_key,still=background_files[selected['id']]
                backgrounds.append(clip(bg_key,scene['id']+' 人物背景',offset+start,end-start,0 if still else start))
                people.append(clip(raw_key,scene['id']+' 正机位 · 抠像与构图',offset+start,end-start,source))
        soundtrack,_=master_timeline(d,l,work,progress,rough_audio=l['rough_audio']['path'],
                                     durations=[offset,l['duration'],total-offset-l['duration']],fps=fps)
    else:
        rough=work/'course.mp4'
        shutil.copy2(l['composition']['path'],rough)
        key=media(rough)
        video.append(clip(key,l['name']+'人物',offset,l['duration']))
        soundtrack,_=master_timeline(d,l,work,progress,fps=fps)
    if not layered:
        key=media(soundtrack);audio=[{**clip(key,'课程完整声音',0,total),'gain':1}]
    for s,states in plans:
        start=s['plan']['scene']['start'];duration=s['plan']['scene']['end']-start
        chosen=s['plan'].get('background_media',{})
        if s['plan']['mode']=='full' and chosen.get('full',{}).get('moving'):
            plate=media(work/'assets'/chosen['full']['video']);plates.append(clip(plate,s['id']+'动态底板',offset+start,duration))
        if chosen.get('person'):
            person=media(work/'assets'/chosen['person']['video']);plates.append(clip(person,s['id']+'人物背景切换',offset+start,duration,start=chosen['person']['start']))
        if chosen.get('namebar'):
            bar=chosen['namebar'];key=media(work/'assets'/bar['file'],alpha=True)
            namebars.append(clip(key,s['id']+'视频人名条',offset+start,min(bar['duration'],files[-1]['durationFrames']/fps)))
        for i,state in enumerate(states):
            end=states[i+1]['time'] if i+1<len(states) else duration
            if end<=state['time']:continue
            key=media(state['path'],True,True);overlays.append(clip(key,s['id']+'图文',offset+start+state['time'],end-state['time']))
    timeline={'name':sequence_name(d['name']+' · '+l['name']),'rate':rate,'width':1920,'height':1080,'durationFrames':frame(total),'files':files,'video':[{'name':'人物与包装','enabled':True,'clips':sorted(video,key=lambda c:c['start'])},{'name':'图文画面','enabled':True,'clips':overlays}],'audio':[{'name':'原声','role':'voice','enabled':True,'clips':sorted(audio,key=lambda c:c['start'])}]}
    if sequence_version is not None:
        timeline['sequenceVersion']=sequence_version
    if layered:
        timeline.update(strategy=STRATEGY,audio_plan=audio_plan,nestedSequences=sequences,sourceMedia=originals,sourceSpans=cuts,
                        framingSignature=digest(l.get('_premiere_keying') or l.get('keying') or d.get('keying')),
                        bodyOffset=frame(offset),markers=sequence_markers(l,offset,cuts,fps=fps))
        if music:
            timeline['audio'].append({'name':'背景音乐','role':'music','enabled':True,'clips':music})
        timeline['video']=[{'name':'片头与片尾','enabled':True,'clips':timeline['video'][0]['clips']},
                           *layered_video_tracks(service,d,l,work,progress,offset,media,clip,
                               nested={'lecturer':lecturer,'register':register,'source':nested},offline_native=offline_native,fps=fps)]
        matte_index=next((index for index,track in enumerate(timeline['video'],1)
                          if track['name']=='讲师出镜框遮罩'),None)
        if matte_index is not None:
            timeline['presenterMatteTrack']=matte_index
    elif premiere:
        timeline['video'][0]['name']='片头与片尾'
        timeline['video'][1:1]=[
            {'name':'人物背景','enabled':True,'clips':backgrounds},
            {'name':'正机位 · 未抠像','enabled':True,'clips':people},
        ]
    if plates:timeline['video'].insert(len(timeline['video'])-1,{'name':'全屏动态底板','enabled':True,'clips':plates})
    if namebars:timeline['video'].append({'name':'视频人名条','enabled':True,'clips':namebars})
    if layered and production_transitions:
        track=production_transition_track(service,d,l,work,offset,media,clip,fps=fps)
        if track:
            timeline['video'].append(track)
    task=work/'nle-task.json';write_json(task,{'folder':str(work),'result':str(work/'nle-result.json'),'timeline':timeline,'premiere_only':premiere})
    command=[NODE,ROOT/'拾璟工作台/production_nle.mjs',task]
    if TOOLS_ROOT.is_dir() and not os.environ.get('SHIJING_TOOLS_DIR'):
        env=os.environ.copy();env['SHIJING_TOOLS_DIR']=str(TOOLS_ROOT)
        result=subprocess.run([str(arg) for arg in command],capture_output=True,env=env,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:
            raise ValueError('本地媒体处理失败：'+result.stderr.decode('utf-8','replace')[-1800:])
    else:
        run(command)
    (work/'字幕.srt').write_text(shift_srt(subtitle_for(l,0,l['duration']),round(offset*1000)),encoding='utf-8')
    if premiere:
        instructions=('解压到本机并在 Premiere Pro 2026 导入 Premiere.xml，保存为 .prproj。'
                      '若媒体离线，从解压目录重新链接。正机位轨保留绿幕，在 Premiere 中添加 Ultra Key，'
                      '再调整运动属性中的位置、缩放和裁切。全屏图文、人物背景、片头片尾独立成轨。'
                      '人名条使用核实资料。字幕可导入字幕.srt。图文是透明 PNG；需要改字时在工作台精修后重新导出。')
        if layered:
            instructions=('解压并在 Premiere Pro 导入 Premiere.xml，另存为 .prproj。若媒体离线，请选中解压目录中的对应文件。'
                          '「讲师 · 整课粗剪」引用完整正机位和收音，剪切均可在 Premiere 编辑，粗剪标记记录原片接点。'
                          '主合成按分镜调用讲师序列，需在出镜片段上应用 Ultra Key。连续同款底板共用一个片段，视频板使用命名嵌套序列。'
                          'XML 导入时图文是占位素材，工作台制作成片时转成原生文字与图形，合并同一时间的可组合元素。'
                          '对白和背景音乐可独立编辑。字幕可导入字幕.srt。')
        (work/'工程说明.txt').write_text(instructions,encoding='utf-8')
    else:
        (work/'工程说明.txt').write_text('Premiere：导入 Premiere.xml。剪映：本包包含独立草稿目录，按本机剪映版本要求复制/导入；当前Windows版本的实际导入兼容性尚待验证。音视频、图文片段和时间线可调整；本包中的正文为图像，原生文字编辑优先级已后移，请在拾璟或本地可编辑工程中改字后重新导出。字幕使用独立SRT，默认未嵌入。声音已按项目设置处理降噪、统一音量和可选背景音乐。工程保留本机绝对路径，移动后需重新关联媒体。',encoding='utf-8')
    archive=work/('Premiere制作时间线.zip' if premiere else 'PR与剪映时间线.zip')
    included=[*{Path(f['path']) for f in files},work/'Premiere.xml',work/'字幕.srt',work/'工程说明.txt',*list((work/'剪映草稿').glob('*.json'))]
    if archive_media:
        progress('export_nle','打包 Premiere 时间线和媒体')
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_STORED) as z:
            for p in included:z.write(p,p.relative_to(work).as_posix())
    else:
        archive=work/'Premiere.xml'
    return {'id':uid(),'kind':'nle_project','path':str(archive),'created':now(),'design_signature':current_design_signature(l),'native_PR_text_editable':False,'actual_editor_import_verified':False,'formats':['Premiere XML'] if premiere else ['Premiere XML','剪映草稿'],'project_dir':str(work),
            'premiere_finishing':premiere,'layered_timeline':layered,'input_version':l['input_version'],'style_version':d['style_version'],
            'output_signature':digest(d['output'])}

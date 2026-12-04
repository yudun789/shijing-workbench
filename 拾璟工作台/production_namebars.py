"""Prepare a silent motion namebar with the same placement as a still namebar."""
import math
from pathlib import Path
from core import MEDIA_BIN,within
from decision_engine import digest
from namebar_markup import asset_box
from production_media import fingerprint,probe,run

def effective_instructor(project,lesson):
    own=(lesson or {}).get('instructor') or {}
    return own if own.get('name') or own.get('verified') else (project.get('instructor') or {})

def resolve_namebar_spec(project,lesson):
    shared=project.get('shared') or {}
    own=(lesson or {}).get('assets') or {}
    teacher=effective_instructor(project,lesson)
    reference=(shared.get('sample_project') or {}).get('namebar_reference')
    if own.get('teacher_namebar'):
        mode,scope,source,asset,needs='teacher_asset','lesson','teacher_namebar',own['teacher_namebar'],False
    elif shared.get('namebar'):
        asset=shared['namebar'];scope,source='shared','namebar'
        mode='legacy_shared_verified' if asset.get('contains_name_verified') and asset.get('namebar_mode')!='blank_shared' else 'blank_shared_with_text'
        needs=mode=='blank_shared_with_text'
    else:
        mode,scope,source,asset,needs='none',None,None,None,False
    ready=bool(teacher.get('verified') and teacher.get('name'))
    return {'mode':mode,'status':'none' if mode=='none' else 'needs_lecturer_info' if needs and not ready else 'ready',
            'scope':scope,'source':source,'asset':asset,'requires_text_layer':needs,
            'lecturer':{k:teacher.get(k,'') for k in ('name','unit','title')} if ready else None,
            'reference':reference}

def full_canvas(width,height):
    return width>=960 and abs(width/height-16/9)<.03

def input_args(path,codec):
    # FFmpeg's native VP8/VP9 decoders drop the WebM alpha plane.
    decoder={'vp8':'libvpx','vp9':'libvpx-vp9'}.get(codec)
    return (['-c:v',decoder] if decoder else [])+['-i',path]

def prepare_preview(path,work,poster_at=None):
    path=within(path);info=probe(path)
    stream=next((s for s in info['streams'] if s['codec_type']=='video' and s['width'] and s['height']),None)
    if not stream:raise ValueError('人名条视频没有可用的画面')
    duration=float(stream['duration'] if stream['duration'] not in (None,'N/A') else info['duration'])
    if not math.isfinite(duration) or duration<=0:raise ValueError('无法读取人名条视频时长')
    work.mkdir(parents=True,exist_ok=True)
    second=min(1,duration/2) if poster_at is None else min(max(0,poster_at),duration-.04)
    identity=info['fingerprint'] if poster_at is None else [info['fingerprint'],second]
    poster=work/('namebar-'+digest(identity)[:16]+'.png')
    codec=stream['codec_name']
    if not poster.is_file():
        prefix=[MEDIA_BIN/'ffmpeg.exe','-v','error','-y']
        extract=[*input_args(path,codec),'-map',f'0:{stream["index"]}','-frames:v',1,poster]
        try:run([*prefix,'-ss',second,*extract],60)
        except ValueError:run([*prefix,*extract],60)
    return {'duration':duration,'codec':codec,'stream_index':stream['index'],
            'full_canvas':full_canvas(stream['width'],stream['height']),
            'poster':{'path':str(poster)},'fingerprint':info['fingerprint']}

def prepare_overlay(bar,assets,duration,container,*,fps=30):
    video=bar['video'];source=within(video['path'])
    if fingerprint(source)!=video['fingerprint']:raise ValueError('人名条视频已变化，请重新导入和核对')
    frames=max(1,min(round(duration*fps),round(video['duration']*fps)))
    key=digest([video['fingerprint'],frames,bar['full_canvas'],bar.get('asset_box'),fps])[:16]
    target=assets/('namebar-'+key+'.'+container)
    if not target.exists():
        x,y,w,h=asset_box(bar['full_canvas'],bar.get('asset_box'))
        vf=(f'format=rgba,scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,'
            f'pad=1920:1080:{x}+floor(({w}-iw)/2):{y}+floor(({h}-ih)/2):color=black@0,setsar=1,fps={fps}')
        codec=['-c:v','prores_ks','-profile:v','4','-pix_fmt','yuva444p10le'] if container=='mov' else [
            '-c:v','libvpx-vp9','-pix_fmt','yuva420p','-auto-alt-ref','0','-lossless','1','-b:v','0','-deadline','realtime','-cpu-used','5']
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y',*input_args(source,video['codec']),'-map',f'0:{video["stream_index"]}',
             '-an','-vf',vf,'-frames:v',frames,*codec,target])
    return {'file':target.name,'duration':min(frames/fps,probe(target)['duration'])}

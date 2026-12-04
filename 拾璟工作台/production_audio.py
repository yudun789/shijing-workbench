"""A single mastered soundtrack, shared by exported editing timelines."""
from pathlib import Path
from core import MEDIA_BIN
from production_media import probe,run

def master_timeline(d,l,work,progress,rough_audio=None,durations=None,*,fps=30):
    from production_premiere_layers import validate_fps
    fps=validate_fps(fps)
    progress('master_audio','准备工程声音：降噪、统一音量与可选背景音乐')
    paths=[d['shared']['intro']['path'],rough_audio or l['composition']['path'],d['shared']['outro']['path']]
    def video_length(path):
        info=probe(path);video=next(s for s in info['streams'] if s['codec_type']=='video');return round(float(video.get('duration') or info['duration'])*fps)/fps
    if durations is None:
        durations=[video_length(paths[0]),round(l['duration']*fps)/fps,video_length(paths[2])]
    args=[MEDIA_BIN/'ffmpeg.exe','-v','error','-y'];filters=[]
    for i,(path,duration) in enumerate(zip(paths,durations)):
        info=probe(path)
        if any(s['codec_type']=='audio' for s in info['streams']):args+=['-i',path]
        else:args+=['-f','lavfi','-i','anullsrc=r=48000:cl=stereo']
        filters.append(f'[{i}:a:0]aformat=sample_rates=48000:channel_layouts=stereo,apad,atrim=duration={duration},asetpts=PTS-STARTPTS[a{i}]')
    filters.append('[a0][a1][a2]concat=n=3:v=0:a=1[program]');af=[]
    if d['output'].get('denoise'):af.append('afftdn=nf=-25')
    af.append('loudnorm=I='+str(float(d['output'].get('loudness',-16)))+':TP=-1.5:LRA=11')
    if d['shared'].get('music'):
        args+=['-stream_loop','-1','-i',d['shared']['music']['path']];filters.append('[3:a]volume='+str(float(d['output']['music_gain']))+'[music]');filters.append('[program][music]amix=inputs=2:duration=first,'+','.join(af)+'[final]')
    else:filters.append('[program]'+','.join(af)+'[final]')
    # Loudness normalization and resampling must not extend the confirmed timeline.
    frames=sum(round(duration*fps) for duration in durations)
    if frames<=0:
        raise ValueError('课程音轨没有有效时长')
    filters.append(f'[final]aresample=48000,apad,atrim=end_sample={frames*(48000//fps)}[timed]')
    out=work/'program-audio.wav'
    run(args+['-filter_complex',';'.join(filters),'-map','[timed]','-ar','48000','-ac','2','-c:a','pcm_s16le',out])
    return out,durations

"""Motion backgrounds stay video; design review uses a representative still."""
from pathlib import Path
from core import MEDIA_BIN
from production_media import run

STILLS={'.png','.jpg','.jpeg','.webp','.bmp'}
VIDEOS={'.mp4','.mov','.mkv','.avi','.webm','.m4v'}

def motion(path):return Path(path).suffix.lower() in VIDEOS

def make_motion_asset(source,target,duration,encoder='h264_nvenc',*,fps=30):
    target=Path(target)
    if not target.exists():
        codec=['-c:v',encoder]+(['-preset','p4','-cq','20'] if encoder=='h264_nvenc' else ['-preset','fast','-crf','20'])
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-stream_loop','-1','-i',source,'-an','-t',duration,'-vf',f'scale=1920:1080,fps={fps},setsar=1',*codec,'-pix_fmt','yuv420p','-movflags','+faststart',target])
    return target

def segment_command(rough,start,duration,states,out,background=None,encoder='h264_nvenc',namebar=None,*,fps=30):
    cmd=[MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-ss',start,'-t',duration,'-i',rough];graph=[];base='0:v';index=1
    if background:
        cmd+=['-stream_loop','-1','-i',background];graph.append(f'[1:v]scale=1920:1080,fps={fps},setsar=1,setpts=PTS-STARTPTS[plate]');base='plate';index=2
    for k,state in enumerate(states):
        cmd+=['-loop','1','-framerate',str(fps),'-i',state['path']];a=state['time'];b=states[k+1]['time'] if k+1<len(states) else duration
        graph.append(f'[{base}][{index+k}:v]overlay=enable=\'gte(t,{a:.6f})*lt(t,{b:.6f})\':shortest=1[v{k}]');base='v'+str(k)
    if namebar:
        cmd+=['-i',namebar]
        graph.append(f'[{base}][{index+len(states)}:v]overlay=eof_action=pass:repeatlast=0[with_namebar]')
        base='with_namebar'
    if graph:cmd+=['-filter_complex',';'.join(graph),'-map','['+base+']']
    else:cmd+=['-map','0:v:0']
    codec=['-c:v',encoder]+(['-preset','p4','-cq','20'] if encoder=='h264_nvenc' else ['-preset','fast','-crf','20'])
    return cmd+['-map','0:a:0','-t',duration,'-r',str(fps),*codec,'-pix_fmt','yuv420p','-c:a','pcm_s16le','-ar','48000','-ac','2',out]

def background_track(mode,at,duration,moving):
    if mode!='full':return ''
    if moving:return f'<video src="assets/full-motion.mp4#t=0,{duration}" at="{at}" muted></video>'
    return f'<img src="assets/full.png#t=0,{duration}" at="{at}">'

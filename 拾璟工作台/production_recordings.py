"""Join sequential recording groups after independent audio selection and sync review."""
import copy
from pathlib import Path
from core import MEDIA_BIN
from production_media import run,probe,fingerprint
from production_workflow import audio_confirmed,record_audio_confirmation

def assemble(l,work,progress):
    groups=[g for g in l.get('recordings',[]) if g.get('id')]
    if not groups:raise ValueError('请先添加录制段')
    if any(not g.get('main') or not audio_confirmed(g) for g in groups):raise ValueError('每个录制段都需选择主收音并确认同步')
    first=probe(groups[0]['main']);video=next(s for s in first['streams'] if s['codec_type']=='video');width=video['width']//2*2;height=video['height']//2*2
    if width>4096 or height>4096:raise ValueError('录制段源尺寸超过首版标准化支持范围，请先生成代理素材')
    parts=[];mapping=[];cursor=0
    for i,g in enumerate(groups):
        progress('assemble',f'合并录制段 {i+1}/{len(groups)}');info=probe(g['main']);duration=round(info['duration']*30)/30;a=g['selected_audio'];offset=float(g.get('av_offset',0));out=work/f'group-{i:03d}.mkv'
        if not out.exists():
            af=['aresample=48000']
            if a.get('channel','stereo')!='stereo':af+=['pan=stereo|c0=c'+('0' if a['channel']=='left' else '1')+'|c1=c'+('0' if a['channel']=='left' else '1')]
            if offset<0:af+=['adelay='+str(round(-offset*1000))+':all=1']
            af+=['apad']
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',g['main'],'-ss',max(0,offset),'-i',a['path'],'-map','0:v:0','-map',f'1:{a["stream_index"]}','-vf',f'scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30','-af',','.join(af),'-t',duration,'-c:v','h264_nvenc','-cq','18','-c:a','pcm_s16le','-ar','48000','-ac','2',out])
        parts.append(out);mapping.append({'recording_id':g['id'],'source_main':g['main'],'source_audio':a,'audio_offset':offset,'assembled_start':cursor,'assembled_end':cursor+duration});cursor+=duration
    from production_render import concat
    out=work/'recordings.mp4';concat(parts,out,work)
    result={'assets':{**copy.deepcopy(l['assets']),'main_video':{'path':str(out),'fingerprint':fingerprint(out),'generated_from_recording_groups':True}},'recording_map':mapping,'selected_audio':{'path':str(out),'stream_index':1,'channel':'stereo'},'av_offset':0,'source_words':[],'words':[],'transcript':None,'source_srt':None,'composition':None,'cuts':[],'cut_reviewed':False,'scenes':[],'design_approval':None,'sample_approval':None,'source_duration':cursor,'duration':cursor,'input_version':l['input_version']+1}
    record_audio_confirmation(result)
    return result

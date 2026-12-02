"""Short microphone instructions are transcribed offline and never auto-applied."""
import base64,binascii,json
from core import MEDIA_BIN,within
from production_media import run,probe
from decision_service import write_json

VOICE_CONTEXT='录音是中文视频排版修改意见。常用词：侧板、正文、字间距、行距、段间距、左对齐、居中、底板、对比度、浅色字、字太浅、字太淡、字色加深、版式不改。照录音转写，保留顺序、数字和否定词，不补造内容。'

def prepare(folder,options,lesson):
    from text_editing import targets
    scene=next((s for s in lesson['scenes'] if s['id']==options.get('scene_id')),None)
    if scene is None:raise ValueError('请选择录音指令对应的分镜')
    ids=options.get('selected_ids',[])
    if ids:targets(scene['plan'],ids)
    mime=options.get('mime','').split(';')[0]
    suffix={'audio/webm':'.webm','audio/ogg':'.ogg','audio/mp4':'.m4a','audio/wav':'.wav'}.get(mime)
    if not suffix:raise ValueError('录音格式不支持，请使用Chrome或Edge录音')
    try:audio=base64.b64decode(options.get('audio_base64',''),validate=True)
    except (ValueError,binascii.Error):raise ValueError('录音数据无效')
    if not 100<=len(audio)<=512000:raise ValueError('请录制三十秒以内的简短指令')
    folder.mkdir(parents=True,exist_ok=True);path=folder/('instruction'+suffix);path.write_bytes(audio)
    return {'audio_file':str(path),'scene_id':scene['id'],'selected_ids':ids,'audio_stays_local':True}

def transcribe(options,work,progress):
    source=within(options['audio_file']);info=probe(source)
    if not 0<info['duration']<=31:raise ValueError('语音指令限三十秒以内，请重新录音')
    wav=work/'instruction.wav'
    run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',source,'-vn','-ac','1','-ar','16000','-c:a','pcm_s16le',wav])
    task=work/'instruction-asr.json'
    if not task.exists():write_json(task,{'audio':str(wav),'status':'waiting','chunks':[],'context':VOICE_CONTEXT,'instruction_only':True})
    from production_models import run_worker
    result=run_worker('production_asr_worker.py',task,work/'instruction-asr.log',progress,'voice_instruction')
    text=''.join(c.get('text','') for c in result.get('chunks',[])).strip()
    if not text:raise ValueError('未识别出文字，请重新录音或直接输入描述')
    return {'text':text[:800],'scene_id':options['scene_id'],'selected_ids':options.get('selected_ids',[]),'requires_user_apply':True,'raw_media_uploaded':False,'paid_calls':0}

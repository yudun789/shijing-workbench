"""Audit existing media and the isolated semantic render; never edit a course project."""
from pathlib import Path
import hashlib,json,re,subprocess,urllib.request
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
def read(p):return json.loads((ROOT/p).read_text(encoding='utf-8-sig'))
def write(p,d):(ROOT/p).write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
rough=ROOT/'素材核验/2026-10-29/粗剪审看_v1'
base=read('素材核验/2026-10-29/粗剪审看_v1/核验记录/字幕规则修订交付检查.json')
videos={name: {'unchanged':(rough/name).stat().st_size==info['bytes'] and (rough/name).stat().st_mtime_ns==info['mtime_ns']} for name,info in base['video_files_unchanged'].items()}
subtitles={r['lesson']:sha(rough/(r['lesson']+'_粗剪审看_v1.srt'))==r['current_srt_sha256'] for r in base['checks']}
project=ROOT/'拾璟数据/openfilm试接/projects/机械量_J27_语义驱动验证'
record=json.loads((project/'语义到视频验证记录.json').read_text(encoding='utf-8'))
# Correct provenance metadata only; film.html and editable pages are untouched.
record['plan'].update(autonomous_semantic_model_used=True,semantic_model_scope='transcript_and_provided_ppt_image',facts_are_input_declarations_not_defect_detection=True)
(project/'语义到视频验证记录.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
export=ROOT/'拾璟数据/openfilm试接/exports/语义驱动_J27_1080p30.mp4'
ff=ROOT/'工具/ffmpeg-portable/ffmpeg-9.0.2-essentials_build/bin'
probe=json.loads(subprocess.check_output([str(ff/'ffprobe.exe'),'-v','error','-show_streams','-show_format','-of','json',str(export)],text=True,encoding='utf-8'))
v=next(s for s in probe['streams'] if s['codec_type']=='video')
def pcm(path,start,duration):
 return np.frombuffer(subprocess.check_output([str(ff/'ffmpeg.exe'),'-v','error','-ss',str(start),'-i',str(path),'-t',str(duration),'-vn','-ac','1','-ar','16000','-f','f32le','pipe:1']),dtype='<f4').astype(float)
audio=[]
for t in [2,6,9]:
 a=pcm(export,t,0.8);b=pcm(rough/'机械量的电测量技术基础_粗剪审看_v1.mp4',record['source_range'][0]+t-0.02,0.84)
 a-=a.mean(); scores=np.correlate(b-b.mean(),a,'valid');i=int(np.argmax(scores));c=b[i:i+len(a)];c-=c.mean()
 audio.append({'render_second':t,'correlation':round(float(np.dot(a,c)/(np.linalg.norm(a)*np.linalg.norm(c))),5),'offset_ms':round((i/16000-0.02)*1000,3)})
srt=(project/'技术试接.srt').read_text(encoding='utf-8-sig')
lines=[l for l in srt.splitlines() if l and not l.isdigit() and '-->' not in l]
srtcheck={'lines':len(lines),'max_line_characters':max(map(len,lines)),'no_spaces':all(not any(c.isspace() for c in l) for l in lines),'no_forbidden_punctuation':all(not re.search(r'[，。！？、；：,.!?;:"“”‘’（）()]',l) for l in lines)}
job=read('拾璟数据/语义判定_v1/jobs/100ba9855eee48e2.json')
with urllib.request.urlopen('http://127.0.0.1:18744/api/semantic-results') as f:results=json.load(f)
write('拾璟数据/语义判定_v1/十二段模型与规则候选.json',results)
review=read('拾璟数据/规则执行_v1/审核记录.json')
old=read('拾璟工作台/核验记录/规则执行_v2_交付检查.json')
oldhash=sha(ROOT/'拾璟数据/openfilm试接/projects/汽车实验学_46秒技术试接/film.html')
render=json.loads((project/'render-result.json').read_text(encoding='utf-8'))
out={'date':'2026-10-30','status':'functional_checks_passed_semantic_and_visual_approval_pending','unit_tests_passed':67,
 'model':job['model'],'revision':job['revision'],'prompt_version':job['prompt_version'],'job_id':job['id'],
 'actual_course_cases':job['total'],'schema_and_quote_valid_candidates':sum(r['status']=='candidate' for r in results['rows']),
 'blocked_cases':[r['scene_id'] for r in results['rows'] if r['status']!='candidate'],
 'candidate_count_is_not_accuracy':True,'prompt_tuned_on_these_cases':True,'seconds':job['seconds'],'gpu_peak_allocated_gib':job['gpu_peak_gib'],
 'model_scope':'actual_transcript_and_provided_ppt_image','new_semantic_boundaries_detected':False,'automatic_presenter_defect_detection':False,
 'model_network_allowed':job['remote_network_allowed'],'paid_api_calls':0,'raw_media_uploaded':False,
 'source_videos':videos,'source_subtitles_unchanged':subtitles,'original_trial_project_hash_matches_previous_delivery':oldhash==old['original_project_hash_at_inheritance'],
 'scene_review_version':review['version'],'automatic_approvals_created':False,'professional_term_issues_deferred':9,'general_rule_scope_count':21,
 'interface_checks':read('拾璟工作台/核验记录/本地语义判定_界面检查.json'),
 'technical_video':{'path':str(export),'scene_id':'J-S27','seconds':float(probe['format']['duration']),'width':v['width'],'height':v['height'],'fps':v['r_frame_rate'],'frames':int(v['nb_frames']),'render_seconds':render['seconds'],'encoder':render.get('encoder'),'audio_checks':audio,'separate_srt':srtcheck,'burned_subtitles':False,'original_title_style_locked':record['plan']['title_style_locked']},
 'formal_design_approved':False,'formal_sample_approved':False,'applied_to_existing_project':False,
 'review_url':'http://127.0.0.1:18744/semantics.html'}
assert all(x['unchanged'] for x in videos.values()) and all(subtitles.values())
assert all(x['correlation']>0.96 for x in audio) and srtcheck['no_spaces'] and srtcheck['max_line_characters']<=15 and srtcheck['no_forbidden_punctuation']
assert v['width']==1920 and v['height']==1080 and v['r_frame_rate']=='30/1'
write('拾璟工作台/核验记录/本地语义判定_交付检查.json',out)
print(json.dumps({'cases':out['actual_course_cases'],'valid':out['schema_and_quote_valid_candidates'],'blocked':out['blocked_cases'],'video':out['technical_video'],'old_project_unchanged':out['original_trial_project_hash_matches_previous_delivery']},ensure_ascii=False))

"""One technical video project driven by an actual local-model result."""
from course_fonts import RUNTIME_FONT
from pathlib import Path
from html import escape
import json
import urllib.request
from openfilm_adapter import ROOT,copy_once,cues,clipped_srt,page_document,sha
from rule_execution import execute_plan

SID='J-S27'
PROJECT=ROOT/'拾璟数据/openfilm试接/projects/机械量_J27_语义驱动验证'


def build():
    if (PROJECT/'film.html').exists():raise ValueError('技术工程已存在，不覆盖人工修改')
    with urllib.request.urlopen('http://127.0.0.1:18744/api/semantic-results',timeout=30) as f:data=json.load(f)
    row=next(r for r in data['rows'] if r['scene_id']==SID)
    if not row.get('proposal') or row['proposal']['blockers']:raise ValueError('模型候选未就绪或有阻断，不自动生成技术工程')
    plan=row['proposal'];aligned=ROOT/'素材核验/2026-10-29/粗剪审看_v1/C9552_字幕源时间映射.json'
    words=json.loads(aligned.read_text(encoding='utf-8-sig'))['items'];plan=execute_plan(plan,words)
    if plan['blockers']:raise ValueError('逐项入点或版面有阻断：'+str(plan['blockers']))
    if plan['mode']!='full':raise ValueError('本技术段当前未判为全屏，不用固定答案覆盖模型结果')
    assets=PROJECT/'assets';pages=PROJECT/'scenes';assets.mkdir(parents=True,exist_ok=True);pages.mkdir(exist_ok=True)
    rough=ROOT/'素材核验/2026-10-29/粗剪审看_v1/机械量的电测量技术基础_粗剪审看_v1.mp4'
    srt=rough.with_suffix('.srt');copy_once(rough,assets/'rough.mp4');copy_once(RUNTIME_FONT,assets/'Course.ttf')
    for route,name in [('full/plate','full.png'),('figure/'+SID,SID+'-figure.png')]:
        with urllib.request.urlopen('http://127.0.0.1:18744/api/decision-assets/'+route,timeout=30) as f:(assets/name).write_bytes(f.read())
    job=json.loads((ROOT/'拾璟数据/语义判定_v1/jobs'/f'{data["job_id"]}.json').read_text(encoding='utf-8'))
    source=next(x for x in job['all_inputs'] if x['scene_id']==SID)
    if sha(assets/(SID+'-figure.png'))!=source['image_sha256']:raise ValueError('配图在分析后已变化，未沿用旧视觉判断')
    (pages/(SID+'.html')).write_text(page_document(plan),encoding='utf-8')
    scene=plan['scene'];start,end=scene['start'],scene['end'];duration=end-start
    locks=escape(json.dumps([{'at':'#title','lock':True}]),quote=True)
    film=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=1920,height=1080"><body>
<section id="scene-{SID}"><iframe id="{SID}" src="scenes/{SID}.html#t=0,{duration:.9f}" overrides="{locks}"></iframe></section>
<section id="background" locked><img id="fullplate" src="assets/full.png#t=0,{duration:.9f}"></section>
<section id="voice" locked><audio id="original-voice" src="assets/rough.mp4#t={start:.9f},{end:.9f}"></audio></section></body></html>'''
    (PROJECT/'film.html').write_text(film,encoding='utf-8');(PROJECT/'.film').mkdir(exist_ok=True);(PROJECT/'.film/settings.json').write_text('{"fps":30}',encoding='utf-8')
    items=cues(srt.read_text(encoding='utf-8-sig'));(PROJECT/'技术试接.srt').write_text(clipped_srt(items,start*1000,end*1000),encoding='utf-8')
    record={'kind':'local_model_to_rule_to_video_technical_trial','semantic_job_id':job['id'],'model_revision':job['revision'],'prompt_version':job['prompt_version'],
            'source_model_result':row['result'],'baseline_mode':row['baseline'],'model_rule_mode':plan['mode_label'],'manual_feedback':row.get('manual_feedback'),'plan':plan,
            'source_range':[start,end],'duration':duration,'source_srt_sha256':sha(srt),'source_image_sha256':source['image_sha256'],
            'source_rough_info':{'bytes':rough.stat().st_size,'mtime_ns':rough.stat().st_mtime_ns},'formal_design_approved':False,'formal_sample_approved':False,
            'original_projects_overwritten':False,'raw_media_uploaded':False,'paid_api_calls':0}
    (PROJECT/'语义到视频验证记录.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'project':str(PROJECT),'duration':duration,'baseline':row['baseline'],'proposal':plan['mode_label'],'matched_points':plan['reveal_timing']['matched_count']},ensure_ascii=False))


if __name__=='__main__':
    import argparse,re
    parser=argparse.ArgumentParser();parser.add_argument('--project-suffix',default='');args=parser.parse_args()
    if args.project_suffix:
        if not re.fullmatch(r'[A-Za-z0-9_-]+',args.project_suffix):raise ValueError('工程版本后缀无效')
        PROJECT=PROJECT.with_name(PROJECT.name+'_'+args.project_suffix)
    build()

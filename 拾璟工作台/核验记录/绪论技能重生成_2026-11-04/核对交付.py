import json,hashlib,sys
from pathlib import Path
from collections import Counter
root=Path(__file__).resolve().parents[3];sys.path.insert(0,str(root/'拾璟工作台'))
from production_pipeline import validate_scene
out=Path(__file__).resolve().parent
before=json.loads((out/'生成前项目快照.json').read_text(encoding='utf-8'))
after=json.loads((root/'拾璟数据/制作项目_v1/cbf44d5b36d3453c/project.json').read_text(encoding='utf-8'))
job=json.loads((root/'拾璟数据/制作项目_v1/jobs/fc2446b53a404d4a.json').read_text(encoding='utf-8'));assert job['status']=='done',job.get('error')
lid='272a6af54b444e7c';old=next(l for l in before['lessons'] if l['id']==lid);new=next(l for l in after['lessons'] if l['id']==lid)
assert all(l==next(x for x in after['lessons'] if x['id']==l['id']) for l in before['lessons'] if l['id']!=lid),'另一课变化'
for key in ('words','source_words','cuts','source_srt','selected_audio','composition'):
    assert old.get(key)==new.get(key),key+'发生变化'
assert len(old['scenes'])==len(new['scenes'])==37
for a,b in zip(old['scenes'],new['scenes']):
    assert a['id']==b['id']
    for key in ('title','points','start','end'):assert a['plan']['scene'][key]==b['plan']['scene'][key],(a['id'],key)
    assert b['approval'] is None
for row in json.loads((out/'字幕基线.json').read_text(encoding='utf-8')).values():assert hashlib.sha256(Path(row['path']).read_bytes()).hexdigest()==row['sha256']
rows=[{'id':s['id'],'title':s['plan']['scene']['title'],'status':s['plan'].get('design_skills',{}).get('status'),'layout':s['plan'].get('design_skills',{}).get('chosen_label'),'issues':validate_scene(after,s)} for s in new['scenes']]
result={'status':'passed','job_id':job['id'],'before_revision':before['revision'],'revision':after['revision'],'scene_count':37,'skill_status_counts':dict(Counter(r['status'] for r in rows)),'other_lesson_unchanged':True,'words_cuts_srt_unchanged':True,'all_designs_pending_review':True,'rows':rows}
(out/'交付检查.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({k:v for k,v in result.items() if k!='rows'},ensure_ascii=False))

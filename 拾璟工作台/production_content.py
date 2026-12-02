"""Speech units and real local proposals; invalid outputs retain explicit review blockers."""
import json
from decision_engine import digest
from decision_service import write_json
from production_models import run_worker
from queue_context import counted_message

def outline(words,ppt,duration,work,progress,online=None,segments=None,preview=False,sample_rules=None):
    groups=[];g=[]
    for w in words:
        if g and ((w['start']-g[-1]['end']>1.2 and g[-1]['end']-g[0]['start']>=8) or w['start']-g[0]['start']>40):groups.append(g);g=[]
        g.append(w)
    if g:groups.append(g)
    if segments is not None:
        groups=[[w for w in words if start<=w['start']<end] for start,end in segments]
        if any(not g for g in groups):raise ValueError('部分画面没有对应口播，请核对粗剪和分段')
    if not groups:raise ValueError('缺少带时间的实际口播，请先完成转写')
    cases=[]
    for i,g in enumerate(groups):
        spoken=''.join(w.get('display',w['text']) for w in g);page=max(ppt,key=lambda p:sum(c in p['text'] for c in set(spoken)),default=None)
        payload={'id':str(i),'spoken':spoken,'ppt':page['text'] if page else ''};payload['input_hash']=digest([payload,'content-v1',sample_rules]);cases.append(payload)
    if preview:
        import re
        rows=[]
        for index,(group,case) in enumerate(zip(groups,cases)):
            page=max(ppt,key=lambda p:sum(c in p['text'] for c in set(case['spoken'])),default=None)
            phrases=[s.strip() for s in re.split(r'[。！？；，]',case['spoken']) if s.strip()]
            rows.append({'scene':{'title':case['spoken'][:15],'points':[s[:28] for s in phrases[:3]] or [case['spoken'][:28]],
                'start':group[0]['start'] if index else 0,'end':groups[index+1][0]['start'] if index+1<len(groups) else duration,
                'figure':None,'ppt_pages':[page['page']] if page else []},
                'facts':{'needs_detail':bool(page and page.get('images'))},'content_proposal':None})
        return rows
    task=work/('content-online.json' if online else 'content.json');d=json.loads(task.read_text(encoding='utf-8')) if task.exists() else {'results':[]}
    keys={case['input_hash'] for case in cases}
    d['results']=[row for row in d['results'] if row['input_hash'] in keys]
    d.update(inputs=cases,status='waiting',total=len(cases),completed=len(d['results']));write_json(task,d)
    progress('online_content' if online else 'content',counted_message('提炼口播要点',len(d['results']),len(cases),'段'))
    if online:
        from production_ai import content_proposal,content_case
        for case in cases:
            if any(r['input_hash']==case['input_hash'] for r in d['results']):continue
            ai_case=content_case(case['spoken'],case['ppt'])
            if sample_rules:ai_case['project_sample_rules']=sample_rules
            row=content_proposal(online,case['id'],ai_case)
            d['results'].append({**row,'id':case['id'],'input_hash':case['input_hash']});write_json(task,d)
            progress('online_content',counted_message('提炼口播要点',len(d['results']),len(cases),'段'))
        d.update(status='done',source_raw_media_uploaded=False);write_json(task,d)
    elif any(not any(r['input_hash']==c['input_hash'] for r in d['results']) for c in cases):d=run_worker('production_content_worker.py',task,work/'content.log',progress,'content')
    lookup={r['input_hash']:r for r in d['results']};out=[]
    for i,(g,c) in enumerate(zip(groups,cases)):
        row=lookup[c['input_hash']];proposal=row['result'];page=max(ppt,key=lambda p:sum(ch in p['text'] for ch in set(c['spoken'])),default=None)
        sc={'title':proposal['title'] if proposal else c['spoken'][:15],'points':[p['text'] for p in proposal['points']] if proposal else [c['spoken'][:100]],'start':g[0]['start'] if i else 0,'end':groups[i+1][0]['start'] if i+1<len(groups) else duration,'figure':page['images'][0] if page and page['images'] else None,'ppt_pages':[page['page']] if page else []}
        if segments is not None:sc['start'],sc['end']=segments[i]
        out.append({'scene':sc,'content_proposal':row,'facts':{k:proposal['task']==v for k,v in [('needs_comparison','comparison'),('needs_relationship','relationship'),('needs_process','process'),('needs_detail','detail')]} if proposal else {},'blockers':[] if proposal else ['本地要点提炼未通过引用检查，请核对本段文字']})
    return out

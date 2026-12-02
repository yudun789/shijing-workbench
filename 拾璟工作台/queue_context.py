"""Small public labels for task ownership and scene-level progress."""
import math,re

def project_context(d,lid):
    l=next((l for l in d['lessons'] if l['id']==lid),None)
    return {'project_name':d['name'],'lesson_name':l['name'] if l else '项目公共任务','scene_titles':{s['id']:s['plan']['scene']['title'] for s in l['scenes']} if l else {}}

def scene_progress(message,titles):
    match=re.search(r'(?:画面|设计稿)\s+([^\s｜·]+)',message)
    sid=match[1] if match else None
    name=titles.get(sid)
    if sid and not name and '｜' in message:name=message.split('｜',1)[1].strip()[:200]
    return {'scene_id':sid,'scene_title':name} if name else {'scene_id':None,'scene_title':None}

def counted_message(label,completed,total,unit='项'):
    return f'{label} · 已完成 {completed:g}/{total:g} {unit}'

def task_progress(message):
    match=re.search(r' · 已完成 (\d+(?:\.\d+)?)/(\d+(?:\.\d+)?) (画面|段|秒|项|张|批)',message)
    if not match:return None
    completed,total=map(float,match.group(1,2))
    if not 0<=completed<=total or total<=0:return None
    return {'completed':completed,'total':total,'unit':match[3]}

def worker_message(state,label):
    if state.get('status')=='waiting_resource':return '等待其他本地模型释放资源'
    total=state.get('total_seconds',state.get('total'))
    completed=state.get('completed_seconds',0) if 'total_seconds' in state else state.get('completed',0)
    unit='秒' if 'total_seconds' in state else '画面' if label.startswith(('Frontend Slides','Impeccable')) else '段' if label=='提炼口播要点' else '项'
    text=counted_message(label,completed,total,unit) if isinstance(total,(int,float)) and math.isfinite(total) and total>0 else label
    if state.get('current_scene') and state.get('status')=='running':
        text+=' · 画面 '+str(state['current_scene'])
        if state.get('current_scene_title'):text+='｜'+str(state['current_scene_title'])
    return text

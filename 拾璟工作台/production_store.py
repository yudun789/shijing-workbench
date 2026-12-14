"""Local projects, immutable revisions, audit events and recoverable single-worker jobs."""
import copy,json,math,threading,time,uuid
from contextlib import contextmanager
from pathlib import Path
from core import ROOT,within
from decision_engine import digest
from decision_service import write_json
from atomic_json import read as read_json

def uid():return uuid.uuid4().hex[:16]
def now():return time.time()
class BudgetPause(ValueError):pass

PROJECT_MANAGEMENT_ACTIONS={'rename_project','archive_project','delete_project','restore_project'}

def project_status(project):
    if project.get('deleted_at'):return 'deleted'
    if project.get('archived_at'):return 'archived'
    return 'active'

def require_active_project(project):
    status=project_status(project)
    if status=='deleted':raise ValueError('项目已删除，请在「管理项目」恢复')
    if status=='archived':raise ValueError('项目已归档，请在「管理项目」恢复制作后再修改')

class ProjectStore:
    def __init__(self,directory=None):
        self.directory=Path(directory or ROOT/'拾璟数据/制作项目_v1');self.directory.mkdir(parents=True,exist_ok=True)
        self.lock=threading.RLock()
        self._memory_sync = {}
        self._last_save_meta = {}
        self._recent_ops = {}
        self._request = threading.local()
        self.online_ai_file=self.directory/'online_ai.json'
    def online_ai_config(self,migrate=False):
        with self.lock:
            if self.online_ai_file.is_file():return read_json(self.online_ai_file)
            config={'revision':0,'providers':{},'production_ai':{}}
            if not migrate:return config
            latest={}
            for path in self.directory.glob('*/project.json'):
                project=read_json(path)
                if project.get('purpose'):continue
                for kind,provider in project.get('providers',{}).items():
                    if kind not in {'text','image'} or not provider.get('secret'):continue
                    order=(provider.get('configured') or 0,project.get('updated') or 0,project['id'])
                    if kind not in latest or order>latest[kind]:
                        latest[kind]=order
                        config['providers'][kind]=provider
                        if kind=='text':config['production_ai']=project.get('production_ai',{})
            if latest:
                config['revision']=1
            write_json(self.online_ai_file,config)
            return config
    def with_online_ai(self,project,config=None):
        if config is None:
            if not self.online_ai_file.is_file():return project
            config=self.online_ai_config()
        return {**project,'providers':config['providers'],'production_ai':config['production_ai']}
    def update_online_ai(self,expected,update):
        with self.lock:
            config=self.online_ai_config(migrate=True)
            if type(expected) is not int or config['revision']!=expected:
                raise ValueError('工作台共用 AI 设置已更新，请刷新后再保存')
            update(config)
            config['revision']+=1
            write_json(self.online_ai_file,config)
            return config['revision']
    def folder(self,pid):
        if not isinstance(pid,str) or not pid or any(c not in '0123456789abcdef' for c in pid):raise ValueError('项目编号无效')
        return within(self.directory/pid,self.directory)
    def owned_path(self,pid,path):
        candidate=within(path)
        data=self.directory.resolve()
        if candidate.is_relative_to(data) and not candidate.is_relative_to(self.folder(pid)):
            parts=candidate.relative_to(data).parts
            if not parts or parts[0] in {'jobs','asset-imports','online_ai.json'} or all(c in '0123456789abcdef' for c in parts[0].lower()):
                raise ValueError('请从本项目导入素材，不能引用其他项目的数据目录')
        return candidate
    def load(self,pid):
        path=self.folder(pid)/'project.json'
        if not path.exists():raise ValueError('项目不存在')
        return read_json(path)
    def list(self,include_inactive=False):
        from production_workflow import lesson_stage
        out=[]
        for p in self.directory.glob('*/project.json'):
            d=read_json(p)
            status=project_status(d)
            if status!='active' and not include_inactive:continue
            lessons=[{'id':l['id'],'name':l['name'],'stage':lesson_stage(d,l)} for l in d['lessons']] if status=='active' else []
            out.append({**{k:d[k] for k in ('id','name','revision','updated')},'purpose':d.get('purpose'),
                        'status':status,'lesson_count':len(d['lessons']),'lessons':lessons})
        return sorted(out,key=lambda d:d['updated'],reverse=True)
    def create(self,name):
        name=str(name).strip()
        if not name or len(name)>100:raise ValueError('请输入一百字以内的项目名')
        pid=uid();d={'format':'shijing-project-v1','id':pid,'name':name,'revision':0,'created':now(),'updated':now(),
            'shared':{},'lessons':[],'typography':{'status':'needs_reference_measurement','roles':{},'confirmed':False},
            'style_version':1,'regions':{},'budget':None,'calls':[],'artifacts':[],'events':[],
            'output':{'width':1920,'height':1080,'fps':30,'fps_confirmed':False,'burn_subtitles':False,'subtitle_y':1030,'denoise':True,'loudness':-16,'music_gain':0.12},
            'providers':{},'rule_bundle':None}
        return self.save(d,'create_project')
    def memory_sync_status(self, pid):
        with self.lock:
            return self._memory_sync.get(pid, {}).copy()

    def _sync_memory(self, pid=None, revision=None):
        # One Markdown file covers all projects, so a single write retries the pending set.
        revisions = {key: row['revision'] for key, row in self._memory_sync.items()
                     if row['status'] == 'pending'}
        if revision is not None:
            revisions[pid] = revision
        elif not revisions or pid is not None and pid not in revisions:
            return
        from production_revision_memory import sync
        error = None
        try:
            sync(self)
        except OSError as exc:
            error = str(exc)
        for pid, revision in revisions.items():
            status = {'status': 'synced' if error is None else 'pending',
                      'revision': revision, 'error': error, 'at': now()}
            self._memory_sync[pid] = status
            self._last_save_meta[pid]['memory_sync'] = status.copy()

    def retry_pending_memory_sync(self, pid=None):
        with self.lock:
            self._sync_memory(pid)
            if pid is not None:
                return self.memory_sync_status(pid)

    @contextmanager
    def client_operation(self, pid, client_op_id):
        previous = getattr(self._request, 'operation', None)
        self._request.operation = (pid, client_op_id)
        try:
            yield
        finally:
            self._request.operation = previous

    def _operation_key(self, pid, client_op_id):
        request = getattr(self._request, 'operation', None)
        if client_op_id is None and request and request[0] == pid:
            client_op_id = request[1]
        if isinstance(client_op_id, str) and client_op_id.strip():
            return pid, client_op_id

    def repeated_save(self, pid, client_op_id=None):
        with self.lock:
            if self._operation_key(pid, client_op_id) in self._recent_ops:
                self._last_save_meta[pid] = {'deduplicated': True, 'memory_sync': self.memory_sync_status(pid)}
                return self.load(pid)

    def save(self,data,event,expected=None,design=None,*,client_op_id=None):
        with self.lock:
            pid = data['id']
            repeated = self.repeated_save(pid, client_op_id)
            if repeated is not None:
                return repeated
            d=copy.deepcopy(data);folder=self.folder(pid);file=folder/'project.json'
            old=read_json(file) if file.exists() else None
            if expected is not None and old and old['revision']!=expected:raise ValueError('项目已有新修改，请刷新后再操作')
            if old and event not in PROJECT_MANAGEMENT_ACTIONS:
                require_active_project(old)
                d.pop('archived_at',None)
                d.pop('deleted_at',None)
            folder.mkdir(exist_ok=True);(folder/'versions').mkdir(exist_ok=True)
            d['revision']=(old['revision'] if old else 0)+1;d['updated']=now()
            from production_design_history import capture
            changes=design if design is not None else capture(old,d,event)
            entry={'id':uid(),'at':now(),'event':event,'revision':d['revision']}
            if changes:entry['design']=changes
            d['events'].append(entry)
            write_json(folder/'versions'/f'{d["revision"]:06d}.json',d);write_json(file,d)
            key = self._operation_key(pid, client_op_id)
            if key:
                self._recent_ops[key] = {'revision': d['revision'], 'event': event, 'at': now()}
                project_keys = [k for k in self._recent_ops if k[0] == pid]
                for oldest in project_keys[:-128]:
                    del self._recent_ops[oldest]
                # A single action can have further internal commits.
                self._request.operation = None
            self._last_save_meta[pid] = {'deduplicated': False}
            self._sync_memory(pid, d['revision'])
            return d

    def mutate(self,pid,event,fn,expected=None,*,client_op_id=None):
        with self.lock:
            repeated = self.repeated_save(pid, client_op_id)
            if repeated is not None:
                return repeated
            d=self.load(pid)
            if event not in PROJECT_MANAGEMENT_ACTIONS:require_active_project(d)
            fn(d)
            return self.save(d,event,expected,client_op_id=client_op_id)

    def manage_project(self,pid,action,expected,name=None):
        if type(expected) is not int:raise ValueError('请刷新项目后再管理')

        def change(project):
            if project['revision']!=expected:raise ValueError('项目已有新修改，请刷新后再操作')
            status=project_status(project)
            if action=='restore_project':
                if status=='active':raise ValueError('项目已在制作列表')
                project.pop('deleted_at' if status=='deleted' else 'archived_at')
            elif action=='delete_project':
                if status=='deleted':raise ValueError('项目已删除')
                project['deleted_at']=now()
            elif action=='archive_project':
                require_active_project(project)
                project['archived_at']=now()
            elif action=='rename_project':
                if status=='deleted':raise ValueError('请先恢复已删除的项目')
                clean=name.strip() if isinstance(name,str) else ''
                if not clean or len(clean)>100:raise ValueError('请输入一百字以内的项目名称')
                project['name']=clean
            else:raise ValueError('项目管理操作无效')

        return self.mutate(pid,action,change,expected)
    def lesson(self,d,lid):
        lesson=next((x for x in d['lessons'] if x['id']==lid),None)
        if not lesson:raise ValueError('课节不存在')
        return lesson
    def add_lesson(self,pid,name):
        def add(d):
            if not str(name).strip():raise ValueError('请填写课节名')
            d['lessons'].append({'id':uid(),'name':str(name).strip(),'assets':{},'recordings':[],
                'selected_audio':None,'av_offset':0,'sync_confirmed':False,'transcript':None,'words':[],
                'cuts':[],'cut_reviewed':False,'scenes':[],'sample_approval':None,'design_approval':None,
                'issues':[],'budget':None,'artifacts':[],'stage':'materials','workflow_started':False,'input_version':1})
        return self.mutate(pid,'add_lesson',add)

    def manage_lesson(self,pid,lid,action,expected,name=None):
        if type(expected) is not int:
            raise ValueError('请刷新项目后再管理课节')

        def change(project):
            if action=='restore_lesson':
                archived=project.get('deleted_lessons',[])
                entry=next((row for row in archived if row['lesson']['id']==lid),None)
                if entry is None:
                    raise ValueError('这节课不在已删除列表中')
                project['lessons'].insert(entry['index'],entry['lesson'])
                archived.remove(entry)
                return
            lesson=self.lesson(project,lid)
            if action=='rename_lesson':
                name_clean=name.strip() if isinstance(name,str) else ''
                if not name_clean or len(name_clean)>100:
                    raise ValueError('请输入一百字以内的课节名称')
                lesson['name']=name_clean
            elif action=='delete_lesson':
                index=project['lessons'].index(lesson)
                project.setdefault('deleted_lessons',[]).append({'lesson':lesson,'index':index,'deleted_at':now()})
                project['lessons'].pop(index)
            else:
                raise ValueError('课节管理操作无效')

        return self.mutate(pid,action,change,expected)

def scene_signature(scene):
    p=scene['plan'];s=p['scene'];timing=p.get('reveal_timing',{})
    if p.get('mode')=='layered':
        signature={'id':scene['id'],'scene':s,'layers':p['layers']}
        if 'storyboard_p1' in p:
            signature['storyboard_p1']=p['storyboard_p1']
        return digest(signature)
    return digest({'id':scene['id'],'title':s['title'],'points':s['points'],'source_spans':[{k:round(float(v),6) for k,v in span.items() if k in {'source_start','source_end'}} for span in s.get('source_kept_spans',[])],
                   'duration':round(float(s['end']-s['start']),6),'mode':p['mode'],'layout':p.get('layout'),'title_font_size':p.get('title_font_size'),'typography':p.get('typography'),
                   'namebar':p.get('namebar'),'presenter_inset':p.get('presenter_inset'),'figure_identity':p.get('figure_identity',s.get('figure')),'figure_typography':p.get('figure_typography'),'formula':p.get('formula'),**({'background_choices':p['background_choices']} if p.get('background_choices') else {}),
                   'reveal':[{'id':i['point_id'],'at':round(float(i['reveal_at']),6) if i['reveal_at'] is not None else None,'text':i.get('text')} for i in timing.get('items',[])],
                   'blockers':p.get('blockers',[]),**({'font_signature':p['font_signature']} if p.get('font_signature') else {}),
                   **{k:p[k] for k in ('title_theme','ppt_layout','sample_title','sample_side_board') if k in p}})
def current_design_signature(lesson):return digest([{'signature':scene_signature(s),'start':s['plan']['scene']['start'],'end':s['plan']['scene']['end']} for s in lesson['scenes']])
def validate_budget(value):
    if value in (None,''):return None
    v=float(value)
    if not math.isfinite(v) or v<0:raise ValueError('额度须为非负金额')
    return v
def reserve_call(project,lesson_id,estimate,purpose):
    estimate=validate_budget(estimate)
    if estimate is None:raise ValueError('调用前需要预计最高费用')
    lesson=next((l for l in project['lessons'] if l['id']==lesson_id),None)
    for budget,calls in [(project['budget'],project['calls']),(lesson.get('budget') if lesson else None,[c for c in project['calls'] if c['lesson_id']==lesson_id])]:
        if budget is None:raise BudgetPause('付费调用前请设置项目和课节额度')
        used=sum(c.get('actual') if c.get('actual') is not None else c['reserved'] for c in calls if c['status']!='cancelled_before_send')
        if used+estimate>budget+1e-9:raise BudgetPause('超出额度，已暂停新增付费调用，已有结果保留')
    call={'id':uid(),'lesson_id':lesson_id,'purpose':purpose,'reserved':estimate,'actual':None,'status':'reserved','created':now()}
    project['calls'].append(call);return call

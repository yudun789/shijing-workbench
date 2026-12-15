"""Unified local course production API. Approvals always bind to current content."""
import copy,json,math,re,threading,time,uuid
from io import BytesIO
from contextlib import suppress
from pathlib import Path
from core import ROOT,within
from decision_engine import digest,render_plan_svg
from decision_service import write_json
from production_delivery_index import (DeliveryStore, KINDS, load_index, sync_project_deliveries,
    merged_lesson_deliveries, indexed_media_paths, delivery_keys)
from production_store import (uid,now,scene_signature,current_design_signature,validate_budget,BudgetPause,
    PROJECT_MANAGEMENT_ACTIONS,project_status,require_active_project)
from production_media import fingerprint
from production_quota import check_codex_quota, quota_thresholds, QuotaGuardPaused
from production_workflow import (lesson_readiness_preflight, data_disk_free_gb,
    audio_confirmed,current_artifact,main_audio_ready,material_checklist,
    materials_ready,record_audio_confirmation,require_main_audio,reset_sample,reset_transcript,
    rough_audio_current,rough_audio_signature,state as workflow_state)
from atomic_json import read as read_json
from PIL import Image

_encoder_lock = threading.Lock()
_encoder_status = None


def cached_encoder_status():
    global _encoder_status

    def probe():
        global _encoder_status
        try:
            from production_offline_movie import probe_nvenc_support
            result = probe_nvenc_support()
        except (OSError, ValueError, ImportError):
            result = {'status': 'unavailable'}
        with _encoder_lock:
            _encoder_status = result

    with _encoder_lock:
        if _encoder_status is None:
            _encoder_status = {'status': 'probing'}
            threading.Thread(target=probe, name='encoder-preflight', daemon=True).start()
        return _encoder_status.copy()


class JobStopped(ValueError):
    """A paused, cancelled or replaced execution no longer owns the job."""


ROUGH_KINDS={'rough_audio','rough_video'}


def same_rough_input(job,lesson):
    return (job.get('input_version')==lesson['input_version'] and
            job.get('rough_signature')==rough_audio_signature(lesson))


CUT_LISTS=('cuts','cut_candidates','manual_cut_suggestions')


def cut_snapshot(lesson):
    return {key:lesson[key] for key in CUT_LISTS if key in lesson}


def update_cut_version(lesson):
    if any(s.get('locked') for s in lesson['scenes']):
        raise ValueError('删剪变更影响锁定画面，请先解锁')
    lesson.update(input_version=lesson['input_version']+1,rough_audio_required=True,
                  composition=None,source_srt=None,design_approval=None)
    reset_sample(lesson)


def apply_cut_batch(lesson,groups,duration,reason,*,selection=None):
    from production_render import rounded_kept_spans
    before=copy.deepcopy(cut_snapshot(lesson))
    initial=rounded_kept_spans(duration,lesson['cuts'])
    batch_id=uid()
    counts=dict(added_count=0,enabled_count=0,duplicate_skipped_count=0,merged_count=0)
    if selection is not None:
        suggestions={c['id']:c for key in CUT_LISTS[1:] for c in lesson.get(key) or [] if not c.get('reviewed')}
        if not isinstance(selection,list) or any(not isinstance(i,str) or i not in suggestions for i in selection):
            raise ValueError('删剪建议已更新，请刷新后核对')
        groups.extend([(suggestions[i]['start'],suggestions[i]['end'])] for i in dict.fromkeys(selection))
    pending=[c for key in CUT_LISTS[1:] for c in lesson.get(key) or [] if not c.get('reviewed')]
    for group in groups:
        outcomes=set()
        for a,b in group:
            cuts=lesson['cuts']
            # An output selection can map to several disjoint source intervals.
            if not any(start<b and end>a for start,end in rounded_kept_spans(duration,cuts)):
                continue
            def matches(c):
                return abs(c['start']-a)<.001 and abs(c['end']-b)<.001
            disabled=next((c for c in cuts if not c.get('enabled') and matches(c)),None)
            suggestions=[c for c in pending if not c.get('reviewed') and matches(c)]
            for row in suggestions:row.update(reviewed=True,batch_id=batch_id)
            merged=[]
            # Expand to the entire connected component, including older overlapping cuts.
            while True:
                overlaps=[c for c in cuts if c.get('enabled') and c['start']<b and c['end']>a]
                if not overlaps:break
                for row in overlaps:
                    cuts.remove(row)
                    a=min(a,row['start'])
                    b=max(b,row['end'])
                merged.extend(overlaps)
            if disabled:
                row=disabled
            else:
                row={**(suggestions[0] if suggestions else {'reason':reason,'source':'manual'}),'id':uid()}
                cuts.append(row)
            row.update(start=a,end=b,enabled=True,reviewed=True,status='user_selected',batch_id=batch_id)
            outcomes.add('enabled' if disabled or suggestions else 'merged' if merged else 'added')
        outcome=next((key for key in ('enabled','merged','added') if key in outcomes),'duplicate_skipped')
        counts[outcome+'_count']+=1
    kept=rounded_kept_spans(duration,lesson['cuts'])
    if not kept:raise ValueError('删剪后没有可试听的内容')
    if selection is not None:
        for c in pending:
            if c.get('source')!='manual' or c['id'] in selection:c['reviewed']=True
    changed=before!=cut_snapshot(lesson)
    if changed:
        update_cut_version(lesson)
        lesson['cut_batch_undo']={'batch_id':batch_id,'before':before,'cut_reviewed':lesson.get('cut_reviewed',False),
                                  'after_digest':digest(cut_snapshot(lesson)),'input_version':lesson['input_version']}
        lesson['cut_reviewed']=True
    def seconds(spans):
        return sum(end-start for start,end in spans)
    def affected(scene):
        timing=scene['plan']['scene']
        spans=timing.get('source_kept_spans') or [{'source_start':timing['start'],'source_end':timing['end']}]
        return any(max(s['source_start'],start,a)<min(s['source_end'],end,b)
                   for s in spans for start,end in initial for group in groups for a,b in group)
    lesson['last_cut_receipt']=dict(batch_id=batch_id,input_version=lesson['input_version'],selected_count=len(groups),
        **counts,net_deleted_seconds=round(seconds(initial)-seconds(kept),6),expected_body_duration=round(seconds(kept),6),
        join_count=len(kept)-1,affected_scene_ids=[s['id'] for s in lesson['scenes'] if affected(s)],
        preview_signature=rough_audio_signature(lesson),can_undo=changed)


def undo_cut_batch(lesson,batch_id):
    undo=lesson.get('cut_batch_undo')
    if (not undo or undo['batch_id']!=batch_id or undo['input_version']!=lesson['input_version']
            or undo['after_digest']!=digest(cut_snapshot(lesson))):
        raise ValueError('该批删剪已撤销或清单已变化，请刷新后核对')
    update_cut_version(lesson)
    for key in CUT_LISTS:lesson.pop(key,None)
    lesson.update(undo['before'],cut_reviewed=undo['cut_reviewed'])
    lesson.pop('cut_batch_undo')
    lesson.pop('last_cut_receipt',None)


class ProductionService:
    def __init__(self,workbench,decisions,semantics,directory=None):
        self.workbench=workbench;self.decisions=decisions;self.semantics=semantics
        if directory is None and hasattr(workbench,'data'):
            directory=workbench.data/'制作项目_v1'
        self.store=DeliveryStore(directory)
        self.design_skill_runtime=True
        self.jobdir=self.store.directory/'jobs';self.jobdir.mkdir(exist_ok=True);self.worker=None;self.running_job=None;self.lock=threading.RLock()
        self.cut_preview_lock=threading.Lock()
        self.store.online_ai_config(migrate=True)
        for path in self.jobdir.glob('*.json'):
            j=read_json(path)
            if j['status']=='running':
                self._transition(j,'interrupted',message='上次进程中断，可从已完成步骤恢复')
            elif j['status']=='cancelling':
                self._transition(j,'cancelled',message='已取消',finished=now())
        self._start()

    def _transition(self,j,status,**changes):
        j.update(status=status,state_version=j.get('state_version',0)+1,**changes)
        write_json(self.jobdir/(j['id']+'.json'),j)

    def require_live(self,j):
        # Caller holds the service lock through the write (including project commits).
        live=read_json(self.jobdir/(j['id']+'.json'))
        if (live.get('run_id')!=j.get('run_id') or live.get('state_version')!=j.get('state_version')
                or live['status'] not in {'queued','running'} or live['status']!=j['status']):
            raise JobStopped('任务已暂停、取消或被替代，已完成步骤保留')
        return live

    def save_progress(self,j):
        with self.lock:
            self.require_live(j)
            write_json(self.jobdir/(j['id']+'.json'),j)

    def jobs(self):
        rows=sorted((read_json(p) for p in self.jobdir.glob('*.json')),key=lambda j:j['created'],reverse=True)
        from queue_context import project_context
        cache=getattr(self,'_queue_label_cache',{});self._queue_label_cache=cache
        for j in rows:
            try:
                pid=j['project_id'];file=self.store.folder(pid)/'project.json';stamp=file.stat().st_mtime_ns
                if cache.get(pid,{}).get('stamp')!=stamp:
                    d=self.store.load(pid);cache[pid]={'stamp':stamp,'contexts':{l['id']:project_context(d,l['id']) for l in d['lessons']},'common':project_context(d,None)}
                context=cache[pid]['contexts'].get(j.get('lesson_id'))
                c=context or cache[pid]['common']
                j['project_name']=j.get('project_name') or c['project_name']
                j['lesson_name']=context['lesson_name'] if context else (j.get('lesson_name') or c['lesson_name'])
                if j.get('scene_id'):j['scene_title']=j.get('scene_title') or c['scene_titles'].get(j['scene_id'])
            except (OSError,ValueError,KeyError):
                j.setdefault('project_name','项目 '+str(j.get('project_id','')));j.setdefault('lesson_name','课节资料不可用')
        return rows
    def state(self,pid=None):
        self.store.retry_pending_memory_sync(pid)
        d=self.store.load(pid) if pid else None
        if d and project_status(d)=='deleted':d=None
        if d and d.get('stinger_pacing'):
            from production_nle import pacing_matches_sample
            if not pacing_matches_sample(d):
                d['stinger_pacing'].update(confirmed=False,stale=True)
        quota = check_codex_quota(project=d, settings_dir=self.store.directory)
        config=self.store.online_ai_config()
        try:
            from agent_routing import settings as agent_settings
            routes=agent_settings(self.store.directory)
        except (OSError,ValueError,KeyError,TypeError):
            routes=None
        if d:
            from project_sample_rules import current,ready
            from course_fonts import using_project_font
            from production_pipeline import validate_scene
            from production_visual_profile import keying_current,profile,required
            from production_preflight import ready as preflight_ready,report as preflight_report
            from production_review import reuse_key,reuse_priority
            report=current(d)
            sample_review={'required':bool(d['shared'].get('sample')),'ready':ready(d),
                           'token':digest([report['source'],report['generated_at']]) if report else None,
                           'visual_required':required(d),'visual_ready':bool(profile(d))}
            d=copy.deepcopy(self.store.with_online_ai(d,config))
            d['status']=project_status(d)
            d['deleted_lessons']=[{'id':row['lesson']['id'],'name':row['lesson']['name'],'deleted_at':row['deleted_at']}
                                  for row in reversed(d.get('deleted_lessons',[]))]
            if not report:d.pop('sample_design_rules',None)
            for key,p in d.get('providers',{}).items():p.pop('secret',None)
            from production_agent_keying import ready as agent_keying_ready
            from production_layered_design import session_state,replacements
            from production_workflow import lesson_stage
            for l in d['lessons']:
                if d.get('workflow_version')==2:
                    l['layered_session']=session_state(self.store,d,l)
                    if l.get('layered_design'):
                        l['layered_image_choices']=replacements(l)
                l['main_audio_ready']=main_audio_ready(l)
                if __import__('production_agent_policy').active(d):
                    l.pop('design_preflight',None)
                else:
                    l['agent_keying_ready']=agent_keying_ready(d,l)
                    if not preflight_report(d,l):l.pop('design_preflight',None)
                    l['preflight_ready']=preflight_ready(d,l)
                    l['preflight_available']=bool(l['main_audio_ready'] and l.get('composition') and keying_current(d,l) and d['typography'].get('confirmed') and sample_review['ready'] and sample_review['visual_ready'])
                from production_storyboard_job import visual_bindings, binding_issue
                stale = {}
                for binding in visual_bindings(self.store,d,l):
                    if binding['status']=='stale':
                        stale.setdefault(binding['scene_id'],[]).append(binding_issue(binding))
                l['review_signature']=current_design_signature(l)
                for field,scoped in [('design_generation_issue',False),('design_rebuild_issue',True)]:
                    try:self.require_generation(d,l,scoped=scoped)
                    except ValueError as exc:l[field]=str(exc)
                    else:l[field]=None
                l['rough_signature']=rough_audio_signature(l)
                if not rough_audio_current(l):l.pop('rough_audio',None)
                video=l.get('rough_video') or {}
                if not l.get('rough_audio') or video.get('signature')!=l['rough_audio']['signature'] or not Path(video.get('path','')).is_file():
                    l.pop('rough_video',None)
                with using_project_font(d):
                    for s in l['scenes']:
                        s['preview_svg']=render_plan_svg({**s['plan'],'project_media':True})
                        s['review_signature']=scene_signature(s)
                        s['review_blockers']=validate_scene(d,s,explain_image=True)+stale.get(s['id'],[])
                        s['review_current']=s.get('approval')==s['review_signature'] and not s['review_blockers']
                        s['reuse_key']=reuse_key(s)
                        if s['reuse_key']:s['reuse_priority']=reuse_priority(s)
                l['workflow']=workflow_state(d,l,blocked_scene_ids={s['id'] for s in l['scenes'] if s['review_blockers']})
                l['stage']=lesson_stage(d,l,self.store)
            d['cost_summary']=self.costs(d)
            from production_background_variants import catalog
            d['background_options']=catalog(d)
            from production_asset_management import catalog as asset_catalog
            d['asset_management']={'shared':asset_catalog(d),'lessons':{l['id']:asset_catalog(d,l['id']) for l in d['lessons']}}
            from course_fonts import local_font_library_candidates,sample_font_status
            from production_namebars import resolve_namebar_spec
            d['sample_font_status']=sample_font_status(d)
            d['local_font_library']=local_font_library_candidates()
            for l in d['lessons']:l['namebar_spec']=resolve_namebar_spec(d,l)
            def add_urls(obj):
                if isinstance(obj,dict):
                    for key,value in list(obj.items()):
                        if key in {'path','srt','source_srt','approved_path','current_path','accepted_path'} and isinstance(value,str):obj[key+'_url']='/api/production-media/'+pid+'/'+digest(value)[:16]
                        else:add_urls(value)
                elif isinstance(obj,list):
                    for v in obj:add_urls(v)
            measurement=self.store.folder(pid)/'typography_measurement.json'
            measured=None
            if measurement.is_file():
                candidate=read_json(measurement)
                if candidate.get('source')==(d['shared'].get('sample') or {}).get('fingerprint'):
                    measured=candidate
            # Compare audio identities and file fingerprints before add_urls mutates them.
            encoder = cached_encoder_status()
            free = data_disk_free_gb(self.store)
            for lesson in d['lessons']:
                lesson['readiness_preflight'] = lesson_readiness_preflight(
                    d, lesson, self.store, quota_snapshot=quota, encoder_status=encoder, disk_free_gb=free)
            index = load_index(self.store, pid)
            for lesson in d['lessons']:
                history = merged_lesson_deliveries(self.store, d, lesson, index=index)
                lesson['artifacts'] = [a for a in lesson['artifacts'] if a['kind'] not in KINDS] + history
                if history and not lesson['workflow']['steps']['output']['open']:
                    lesson['workflow']['steps']['output'].update(open=True, status='历史交付可下载',
                        action=dict(kind='goto',value='output',label='查看历史交付'))
            active = {l['id'] for l in d['lessons']}
            d['retained_deliveries'] = [r for r in index['entries'] if r['lesson_id'] not in active]
            add_urls(d)
            if measured:d['typography_measurement']=measured
            d['sample_rules_review']=sample_review
            from production_template_library import overview as template_overview
            d['template_library']=template_overview(self.store,pid,d)
        from production_design_skills import status as skill_status
        from production_ai_providers import presets
        from production_ai import signature as ai_signature
        active_ids={lesson['id'] for lesson in d['lessons']} if d else set()
        jobs=[j for j in self.jobs() if j['project_id']==pid and (not j.get('lesson_id') or j['lesson_id'] in active_ids)] if d else []
        if d:
            from production_premiere_offline import next_offline_version
            for lesson in d['lessons']:
                if lesson.get('layered_design'):
                    lesson['next_premiere_version']=next_offline_version(d,lesson,self.store.folder(pid)/'work',jobs)
                    for artifact in lesson.get('artifacts',[]):
                        if artifact['kind']=='premiere_project':
                            artifact['movie_available']=Path((artifact.get('movie') or {}).get('path') or '').is_file()
        board = self._board(d, jobs) if d else []
        if d:
            d['multilesson_board'] = board
        from production_activity import collect
        return {'projects':self.store.list(include_inactive=True),'project':d,'jobs':jobs,'multilesson_board':board,
                'memory_sync':self.store.memory_sync_status(pid),
                'session_tasks':collect(d) if d else [],'local_only_media':True,'version':'2.2-agent-layers',
                'workflow_policy':__import__('production_agent_policy').public_policy(),
                'common_rules':__import__('production_common_rules').approved_baseline(self.store.directory),
                'design_skills':skill_status(),'ai_provider_presets':presets(),
                'production_ai_signature':ai_signature(d) if d else None,'online_ai_revision':config['revision'],
                'agent_settings':routes,'codex_quota':quota,'quota_guard':quota.get('thresholds')}
    @staticmethod
    def _board(project, jobs):
        labels = dict(materials='素材准备', cuts='剪辑与文稿', design='待审核', design_review='待审核',
                      confirm_design='待整课确认', premiere='Premiere 制作', completed='成片已发布')
        rows = []
        for lesson in project['lessons']:
            lid, stage = lesson['id'], lesson['stage']
            check = lesson['readiness_preflight']
            pending = [item for g in check['groups'] for item in g['items'] if item['status'] != 'ready']
            active = next((j for j in jobs if j.get('lesson_id')==lid and
                           j['status'] in {'queued','running','cancelling','waiting_resource'}), None)
            steps = lesson['workflow']['steps']
            target = next((key for key in ('output','design','cuts') if steps[key].get('open')), 'materials')
            action = steps[target].get('action') or {}
            rows.append(dict(lesson_id=lid, name=lesson['name'], stage=stage, stage_label=labels.get(stage, stage),
                             preflight_status=check['overall_status'], preflight_counts=check['counts'],
                             pending_items=pending, next_action=dict(tab=target, **action),
                             delivery_count=sum(a['kind'] in KINDS for a in lesson['artifacts']),
                             active_job={k:active.get(k) for k in ('id','kind','status','message')} if active else None))
        return rows

    def _isolated_batch(self, pid, request):
        project = self.store.load(pid)
        kind, options = request.get('kind'), request.get('options') or {}
        if kind not in {'design','sample','full','export','documents','inspect','premiere_produce'}:
            raise ValueError('不支持本类批量任务')
        lessons = {l['id']:l for l in project['lessons']}
        ids = request.get('lesson_ids', list(lessons))
        if not isinstance(ids,list) or not ids or not all(isinstance(i,str) for i in ids):
            raise ValueError('请选择要处理的课节')
        queued, skipped = [], []
        for lid in dict.fromkeys(ids):
            lesson = lessons.get(lid)
            try:
                if not lesson:
                    raise ValueError('课节不存在')
                if self.has_active_job(pid,lid):
                    raise ValueError('本课已有活动任务')
                task_kind, task_options = kind, dict(options)
                if kind == 'design' and __import__('production_agent_policy').active(project):
                    from production_layered_design import basis
                    from production_storyboard_job import check_request
                    task_kind = 'storyboard'
                    task_options.update(basis=basis(project,lesson))
                    check_request(project,lesson,task_options,store=self.store)
                elif kind == 'design':
                    from production_preflight import require_design
                    require_design(project, lesson)
                elif kind in {'sample','full','export','premiere_produce'}:
                    self.check_gate(project, lesson, kind, options)
                else:
                    assets = lesson.get('assets', {})
                    roles = ('script','ppt') if kind=='documents' else ('main_video','side_video','audio')
                    files = [assets[k]['path'] for k in roles if assets.get(k)]
                    if not files or not all(Path(file).is_file() for file in files):
                        raise ValueError('缺少已登记文稿或 PPT' if kind=='documents' else '缺少可检查的本课音视频素材')
                queued.append(self.queue(pid,lid,task_kind,task_options))
            except Exception as exc:
                reason = str(exc) or type(exc).__name__
                status = 'needs_confirm' if any(k in reason for k in ('确认','审核','批准','通过')) else 'blocked'
                skipped.append(dict(lesson_id=lid, lesson_name=(lesson or {}).get('name',lid), reason=reason, status=status))
        return dict(kind=kind, queued=queued, skipped=skipped)

    def _restore(self, pid, revision, preview, expected):
        current = self.store.load(pid)
        if expected is not None and current['revision'] != expected:
            raise ValueError('项目已有新修改，请重新预览')
        file = self.store.folder(pid)/'versions'/f'{revision:06d}.json'
        if not file.is_file():
            raise ValueError('项目版本不存在')
        old = read_json(file)
        if old['id'] != pid or old['revision'] != revision:
            raise ValueError('版本不属于本项目')
        before = {l['id']:l for l in current['lessons']}
        after = {l['id']:l for l in old['lessons']}
        locked = [dict(lesson_id=l['id'], name=l['name'], scene_id=s['id'])
                  for l in before.values() for s in l['scenes'] if s.get('locked')]
        if preview:
            affected = []
            for lid in dict.fromkeys([*before,*after]):
                a, b = before.get(lid, {}), after.get(lid, {})
                if a != b or current['style_version'] != old['style_version']:
                    affected.append(dict(lesson_id=lid, name=a.get('name') or b['name'], target_name=b.get('name'),
                                         change='removed' if not b else 'restored' if not a else 'modified',
                                         current_revision=current['revision'], target_revision=revision,
                                         current_input_version=a.get('input_version'), target_input_version=b.get('input_version')))
            target = delivery_keys(old)
            preserved = [{k:r[k] for k in ('lesson_id','artifact_id','lesson_name_at_delivery','kind','version','download_basename')}
                         for r in load_index(self.store,pid)['entries'] if (r['lesson_id'],r['artifact_id']) not in target]
            return dict(current_revision=current['revision'], target_revision=revision, locked_scenes=locked,
                        affected_lessons=affected, preserved_deliveries=preserved)
        if locked:
            raise ValueError('恢复版本影响已锁定画面，请先解锁')
        sync_project_deliveries(self.store, current)
        for key in ('calls','providers','events','budget','production_ai'):
            old[key] = current.get(key,{})
        return self.store.save(old,'restore_version_'+str(revision),current['revision'])

    def media(self,pid,key):
        d=self.store.load(pid);paths=dict(d.get('resources',{}))
        def collect(obj):
            if isinstance(obj,dict):
                for k,v in obj.items():
                    if k in {'path','srt','source_srt','figure_path','approved_path','accepted_path'} and isinstance(v,str):paths[digest(v)[:16]]=v
                    else:collect(v)
            elif isinstance(obj,list):
                for v in obj:collect(v)
        collect(d)
        if key not in paths:
            paths.update({digest(v)[:16]:v for v in indexed_media_paths(self.store,pid)})
        if key not in paths:
            from production_layered_design import packaging_images
            for lesson in d['lessons']:
                source=next((p for p in packaging_images(self.store,d,lesson).values()
                             if digest(str(p))[:16]==key),None)
                if source:
                    paths[key]=str(source)
                    break
        if key not in paths:raise ValueError('素材未登记到项目')
        path=self.store.owned_path(pid,paths[key])
        if path.suffix.lower() not in {'.png','.jpg','.jpeg','.webp','.bmp','.mp4','.mov','.mkv','.avi','.webm','.m4v','.mxf','.wav','.mp3','.m4a','.aac','.flac','.ogg','.wma','.srt','.vtt','.ttf','.otf','.zip','.svg','.xml','.mogrt','.aep','.prproj','.txt','.json'}:raise ValueError('该文件不通过媒体入口提供')
        return path

    def rough_waveform(self,pid,lid,signature):
        from production_media import rough_waveform
        lesson=self.store.lesson(self.store.load(pid),lid)
        preview=lesson.get('rough_audio') or {}
        if not rough_audio_current(lesson) or signature!=preview.get('signature'):
            raise ValueError('粗剪试听已更新，请刷新')
        path=self.store.owned_path(pid,preview['path'])
        info=path.stat()
        return rough_waveform(path,info.st_mtime_ns,info.st_size)

    def cut_preview(self,pid,lid,cut_id,input_version):
        from production_media import cut_audio_preview
        lesson=self.store.lesson(self.store.load(pid),lid)
        if str(lesson['input_version'])!=input_version:raise ValueError('课节收音或删剪已更新，请刷新后试听')
        cut=next((row for row in (lesson.get('cut_candidates') or [])+lesson.get('manual_cut_suggestions',[])+lesson['cuts'] if row['id']==cut_id),None)
        if not cut:raise ValueError('该删剪位置已不存在，请刷新后试听')
        audio=lesson.get('selected_audio')
        if not audio:raise ValueError('请先选择主收音')
        source=fingerprint(audio['path'])
        start=max(0,cut['start']-3)
        end=cut['end']+3
        offset=lesson.get('av_offset',0)
        key=digest([source,audio['stream_index'],audio['channel'],start,end,offset])
        folder=self.store.folder(pid)
        out=within(folder/'cut-previews'/(key+'.wav'),folder)
        with self.cut_preview_lock:
            if not out.is_file():
                out.parent.mkdir(exist_ok=True)
                cut_audio_preview(audio,start,end,offset,out)
        return out

    def region_preview(self,pid,role):
        from production_backgrounds import STILLS
        from production_render import _poster
        if role not in ('side','full'):raise ValueError('底板类型无效')
        asset=self.store.load(pid)['shared'].get(role)
        if not asset:raise ValueError('请先关联对应底板')
        source=self.store.owned_path(pid,asset['path'])
        if source.suffix.lower() in STILLS:return source
        folder=self.store.folder(pid)/'region-previews'
        folder.mkdir(exist_ok=True)
        return _poster(source,3,folder/(digest(fingerprint(source))+'.png'))

    def costs(self,d):
        out={}
        for lid in [None]+[l['id'] for l in d['lessons']]:
            rows=[c for c in d['calls'] if lid is None or c['lesson_id']==lid]
            out[lid or 'project']={'actual':sum(c.get('actual') or 0 for c in rows),'reserved_or_unsettled':sum(c['reserved'] for c in rows if c['status'] in {'reserved','sent','unknown'}),'calls':len(rows)}
        return out
    def require_generation(self,d,lesson,preview=False,scoped=False):
        from production_preflight import require_design
        from production_visual_profile import current as visual_current,keying_current
        from project_sample_rules import requires_regeneration
        if __import__('production_agent_policy').active(d):
            from production_agent_flow import design_matches_rough,require_inputs
            require_inputs(d,lesson)
            if scoped and (not lesson['scenes'] or not design_matches_rough(lesson) or requires_regeneration(d,lesson) or lesson.get('workflow_design_dirty')):
                raise ValueError('本课输入或样片已更新，请先生成整课设计稿')
            return
        require_design(d,lesson,preview=preview)
        if not lesson.get('composition') or not d['typography'].get('confirmed'):
            raise ValueError('请先确认字号并完成人物合成')
        if not keying_current(d,lesson):raise ValueError('请先查看修正样张，再按新参数重新抠像合成')
        if scoped and (not visual_current(d,lesson) or requires_regeneration(d,lesson) or lesson.get('workflow_design_dirty')):
            raise ValueError('本课输入或项目规则已更新，请先重新生成整课设计稿')

    def queue(self,pid,lid,kind,options=None):
        with self.lock:
            if kind in {'sample_rules','common_rules','template_study'}:lid=None
            from production_agent_policy import active,require_task
            d=self.store.load(pid)
            require_active_project(d)
            require_task(d,kind,options)
            if kind=='template_study' and (not isinstance((options or {}).get('samples'),list)
                    or not 1<=len(options['samples'])<=10):
                raise ValueError('请提供 1–10 对样片和工程')
            if kind=='template_study':
                for row in options['samples']:
                    if not isinstance(row,dict):raise ValueError('样品条目须提供课节、视频和工程')
                    video=self.store.owned_path(pid,row.get('video') or '')
                    project_file=self.store.owned_path(pid,row.get('project_file') or '')
                    if video.suffix.lower() not in {'.mp4','.mov','.mxf','.mkv'} or project_file.suffix.lower()!='.prproj':
                        raise ValueError('请填写课节名并选择成片视频及 .prproj 工程')
            if not active(d):d=self.store.with_online_ai(d)
            lesson=self.store.lesson(d,lid) if lid else None
            allowed={'agent_keying','prepare_editing','common_rules','inspect','auditions','sync','transcribe','cuts','rough_audio','rough_video','compose','documents','design_preflight','design','semantic','sample_rules','sample','full','export','export_nle','premiere_produce','premiere_movie_retry','bundle','chart','reference','regions','image_search','image_download','online','key_preview','export_pr','assemble','audio_preview','defects','voice_instruction','local_instruction','ai_content','ai_instruction','ai_probe'}
            if kind not in allowed and kind not in {'template_study','storyboard'}:raise ValueError('任务类型无效')
            if kind=='storyboard':
                if not lesson:raise ValueError('请选择课节')
                from production_storyboard_job import check_request
                check_request(d,lesson,options or {},store=self.store)
            if kind=='premiere_produce' and lesson and any(row.get('status')=='prepared' for row in lesson.get('premiere_revisions',[])):
                raise ValueError('请先交付或结束本课已有的 Premiere 修改')
            if kind in {'agent_keying','prepare_editing','transcribe','cuts','rough_audio','compose'}:require_main_audio(lesson)
            if kind=='agent_keying':
                if not active(d):raise ValueError('人物抠像 Agent 需要新版流程')
                if not lesson.get('cut_reviewed') or not (lesson.get('assets') or {}).get('main_video') or not d['shared'].get('person_background'):
                    raise ValueError('请先确认删剪，并关联正机位与人物背景板')
                if any(s.get('locked') for s in lesson['scenes']):raise ValueError('重新抠像影响已锁定画面，请先解锁')
            if kind=='compose' and active(d):
                from production_agent_keying import ready as agent_keying_ready
                if not agent_keying_ready(d,lesson):raise ValueError('先由 Codex 校准人物抠像与构图')
            from project_sample_rules import requires_regeneration,source_key
            if kind=='sample_rules' and (options or {}).get('typography_only') is True and not active(d):
                raise ValueError('自动补测字号需要新版 Codex 流程')
            if kind=='sample_rules' and not source_key(d):raise ValueError('先关联本项目样片，再分析设计规则')
            if kind in ('design_preflight','design','semantic'):
                if not lesson:raise ValueError('请选择课节')
                review_only=kind=='design' and (options or {}).get('review_only') is True
                if active(d) and kind=='design' and not review_only:
                    raise ValueError('请从粗剪试听准备本课 Codex 会话，再回传整课分层设计稿')
                if review_only and lesson.get('layered_design'):
                    raise ValueError('自由图层稿请在本课 Codex 会话修订，或在精修中修改')
                if review_only:
                    if any((options or {}).get(key) for key in ('rebuild_layout','force_skill_layout','according_to_ppt','scene_ids')) or (options or {}).get('rebuild_mode')=='skill':
                        raise ValueError('审核与返工不能同时请求重新生成或根据 PPT 生成')
                    if not lesson['scenes']:raise ValueError('先准备已有设计稿，再审核与返工')
                else:
                    self.require_generation(d,lesson,preview=kind=='design_preflight',scoped=kind=='semantic' or bool((options or {}).get('scene_ids')))
                if kind=='design' and (options or {}).get('rebuild_layout'):
                    if options.get('expected_design_signature')!=current_design_signature(lesson):
                        raise ValueError('设计稿已更新，请刷新后再重新生成')
                    targets=set(options.get('scene_ids',[]))
                    if targets and not targets.issubset({s['id'] for s in lesson['scenes']}):raise ValueError('请选择本课的画面')
                    if not any(not s.get('locked') and (not targets or s['id'] in targets) for s in lesson['scenes']):
                        raise ValueError('没有可重做的画面，请先解锁')
            if kind=='rough_audio' and (not lesson.get('cut_reviewed') or not lesson['assets'].get('main_video')):
                raise ValueError('先确认删剪记录，再生成粗剪试听')
            if kind=='rough_video' and (not lesson or not rough_audio_current(lesson)):
                raise ValueError('请先确认删剪并生成当前的粗剪试听')
            if kind=='compose' and lesson and lesson.get('rough_audio_required') and not rough_audio_current(lesson):
                raise ValueError('先生成当前删剪记录的粗剪试听，再继续抠像合成')
            from production_ai import enabled,signature as ai_signature,validate_provider
            if kind=='ai_probe':
                if not lesson:raise ValueError('请选择承担连接验证费用的课节')
                validate_provider(d)
            if kind in {'ai_content','ai_instruction'}:
                stage='content' if kind=='ai_content' else 'instruction'
                if not lesson or not enabled(d,stage):raise ValueError('先选择课节，并在“队列与费用”启用对应的在线AI环节')
                validate_provider(d)
            if kind in {'ai_instruction','local_instruction'}:
                if not lesson:raise ValueError('请选择课节')
                options=options or {};target=next((s for s in lesson['scenes'] if s['id']==options.get('scene_id')),None)
                if not target or target.get('locked'):raise ValueError('请选择未锁定的画面')
                text=str(options.get('instruction','')).strip()
                if len(text)>2000 or (not text and not (kind=='local_instruction' and options.get('redesign') is True)):
                    raise ValueError('请填写两千字以内的修改描述')
                if 'expected_signature' in options and options['expected_signature']!=scene_signature(target):raise ValueError('画面已更新，请刷新后再预览')
            if kind=='premiere_movie_retry':
                from production_premiere_offline import retry_artifact
                if not lesson:raise ValueError('请选择课节')
                artifact=retry_artifact(self.store,d,lesson,options or {})
                options={**options,'fps':artifact['fps'],'fps_confirmed':True,
                         'target_version':artifact['pr_project']['version']}
                self.check_gate(d,lesson,'premiere_produce',options)
            if kind=='premiere_produce' and (options or {}).get('fps') is None:
                raise ValueError('生成 Premiere 工程前请明确确认本次目标帧率（25 或 30 fps）')
            if kind in {'sample','full','export','export_pr','export_nle','premiere_produce'}:self.check_gate(d,lesson,'export' if kind=='export_pr' else kind,options)
            if kind=='export_pr':raise ValueError('本机Adobe原生文字模板导出尚未跑通，已后移；请使用本地可编辑工程或PR/剪映时间线包')
            editing={'prepare_editing','audio_preview','transcribe','documents','cuts'}
            same=lambda existing: existing==kind or (existing in editing and kind in editing and 'prepare_editing' in (existing,kind))
            job_id=uid()
            stale=[]
            for existing in self.jobs():
                if (existing['project_id']!=pid or existing.get('lesson_id')!=lid or
                        existing['status'] not in {'queued','running'}):
                    continue
                if kind in ROUGH_KINDS and existing['kind'] in ROUGH_KINDS and not same_rough_input(existing,lesson):
                    if existing['status']=='queued':stale.append(existing)
                elif same(existing['kind']):
                    raise ValueError('同类任务已在排队或运行')
            from project_layout_rules import generation_signature
            from production_agent_flow import style_signature
            if kind=='voice_instruction':
                if not lesson:raise ValueError('请选择课节')
                from production_voice import prepare
                options=prepare(self.store.folder(pid)/'voice-input'/job_id,options or {},lesson)
            if kind=='premiere_produce':
                from production_premiere_offline import next_offline_version
                from production_premiere_layers import resolve_project_fps
                target_fps=resolve_project_fps(d,explicit_fps=options['fps'],require_confirmed=True,
                                               explicit_confirmed=options.get('fps_confirmed'))
                delivered = merged_lesson_deliveries(self.store, d, lesson)
                version=next_offline_version(d,dict(lesson,artifacts=delivered),self.store.folder(pid)/'work',self.jobs())
                if options.get('target_version',version)!=version:
                    raise ValueError('工程版本已变化，请重新确认本次交付')
                options={'fps':target_fps,'fps_confirmed':True,'target_version':version}
                if d['output'].get('fps')!=target_fps or d['output'].get('fps_confirmed') is not True:
                    d['output'].update(fps=target_fps,fps_confirmed=True)
                    d=self.store.save(d,'confirm_premiere_fps',expected=d['revision'])
            j={'id':job_id,'project_id':pid,'lesson_id':lid,'kind':kind,'options':options or {},'input_version':lesson['input_version'] if lesson else None,
               'design_signature':current_design_signature(lesson) if lesson else None,'style_signature':style_signature(d),
               'output_signature':digest(d['output']),'project_rules_signature':generation_signature(d),
               'run_id':uid(),'state_version':1,'status':'queued','phase':'waiting','message':'等待执行','created':now(),'checkpoints':{},'error':None}
            if kind in {'premiere_produce','premiere_movie_retry'}:
                j.update(target_fps=options['fps'],fps_confirmed=True,target_version=options['target_version'])
                if kind=='premiere_produce':
                    j['fps_confirmation']={'fps':target_fps,'confirmed_at':now(),'lesson_id':lid,'target_version':version}
                else:
                    j['output_signature']=artifact['output_signature']
                    j['fps_confirmation']=artifact.get('fps_confirmation')
            from queue_context import project_context
            j.update(project_context(d,lid))
            if kind=='design' and (options or {}).get('review_only') is True:
                j['execution_path']=['审核与返工（已有画面）']
                j['message']='等待审核与返工'
            if kind in {'design','semantic','ai_content','ai_instruction','ai_probe','sample_rules'} and not active(d):j['production_ai_signature']=ai_signature(d)
            if kind=='sample_rules' or (active(d) and kind=='design' and not j['options'].get('review_only')):
                j['sample_rules_source']=source_key(d)
            if not active(d) and kind in ('design_preflight','design','semantic') and not (kind=='design' and (options or {}).get('review_only') is True):
                from production_preflight import signature
                j['preflight_signature']=signature(d,lesson)
            if kind=='online':
                from production_online import provider_signature
                j['online_provider_signature']=provider_signature(d,j['options'].get('provider_kind'))
            if kind in {'design','semantic'} and getattr(self,'design_skill_runtime',False) and not active(d):
                from design_skill_contract import policy
                j['design_skill_policy_hash']=policy()['hash']
            if kind in ROUGH_KINDS:j['rough_signature']=rough_audio_signature(lesson)
            write_json(self.jobdir/(j['id']+'.json'),j)
            for old in stale:
                self._transition(old,'superseded',superseded_by=job_id,message='已由新版粗剪替代',finished=now())
            self._start()
            return j
    def _start(self):
        with self.lock:
            if self.worker and self.worker.is_alive():return
            self.worker=threading.Thread(target=self._loop,daemon=True);self.worker.start()
    def _loop(self):
        from production_pipeline import execute_job
        while True:
            with self.lock:
                jobs=sorted((j for j in self.jobs() if j['status']=='queued'),key=lambda j:j['created'])
                if not jobs:
                    self.worker=None
                    return
                j=jobs[0]
                self.require_live(j)
                self._transition(j,'running',run_id=uid(),started=now(),stage_progress=None)
                self.running_job=j
            try:
                execute_job(self,j)
                with self.lock:
                    self.require_live(j)
                    message='生成完成，画面审核未通过' if j.get('review_result',{}).get('approved') is False else '完成'
                    self._transition(j,'done',message=message,finished=now(),scene_id=None,scene_title=None)
            except JobStopped:
                pass
            except Exception as e:
                from local_agent import FallbackConfirmRequired
                with self.lock,suppress(JobStopped):
                    self.require_live(j)
                    if isinstance(e,FallbackConfirmRequired):
                        j.update(status='needs_fallback_confirm',error=str(e),message=str(e),fallback_reason=e.reason,
                                 fallback_prompt=str(e),allow_fallback=False,fallback_declined=False,finished=now())
                    else:
                        j.update(status='budget_paused' if isinstance(e,BudgetPause) else 'blocked' if isinstance(e,ValueError) else 'failed',error=str(e),message=str(e),finished=now())
                    if j.get('kind') == 'storyboard' and isinstance(e, QuotaGuardPaused):
                        guidance = dict(code=e.category, summary=str(e), action_label='查看配图额度', action_target='queue')
                        j.update(status='budget_paused', quota_snapshot=e.quota, raw_error=str(e),
                                 failure_guidance=guidance, error=str(e), message=str(e))
                    elif j.get('kind')=='storyboard':
                        from production_storyboard_job import storyboard_failure_guidance
                        has_design=False
                        with suppress(ValueError,OSError,KeyError):
                            has_design=bool(self.store.lesson(self.store.load(j['project_id']),
                                j['lesson_id']).get('layered_design'))
                        guidance=storyboard_failure_guidance(e,has_design)
                        j.update(raw_error=str(e),failure_guidance=guidance,error=guidance['summary'],
                                 message=guidance['summary'],fallback_prompt=guidance['summary'])
                    self._transition(j,j['status'])
                    if j.get('kind') in {'design','design_preflight','semantic','local_instruction','storyboard'} and j.get('lesson_id'):
                        from production_design_history import record_failure
                        with suppress(ValueError,OSError,KeyError):
                            record_failure(self.store,j['project_id'],j['lesson_id'],'design_task_failed',e)
            finally:
                with self.lock:
                    self.running_job=None
                    live=read_json(self.jobdir/(j['id']+'.json'))
                    if live.get('run_id')==j['run_id'] and live['status']=='cancelling':
                        self._transition(live,'cancelled',message='已取消',finished=now())
                    if j['kind'] in ROUGH_KINDS:
                        with suppress(ValueError,KeyError,OSError):
                            self._complete_rough_queue(j['project_id'],j['lesson_id'])

    def _complete_rough_queue(self,pid,lid,*,requested=False):
        lesson=self.store.lesson(self.store.load(pid),lid)
        if not lesson.get('cut_reviewed'):return
        jobs=[j for j in self.jobs() if j['project_id']==pid and j.get('lesson_id')==lid and j['kind'] in ROUGH_KINDS]
        kind='rough_audio'
        if rough_audio_current(lesson):
            video=lesson.get('rough_video') or {}
            if video.get('signature')==rough_audio_signature(lesson) and Path(video.get('path','')).is_file():return
            if not video and not any(j['kind']=='rough_video' for j in jobs):return
            kind='rough_video'
        # Never turn cancellation, pause or a failed render into an automatic retry loop.
        current=[j for j in jobs if j['kind']==kind and same_rough_input(j,lesson)]
        if any(j['status'] in {'queued','running'} for j in current):return
        if current and not requested:
            if current[0]['status']!='done' or current[0].get('options',{}).get('auto_fill'):return
            self.queue(pid,lid,kind,{'auto_fill':True})
            return
        self.queue(pid,lid,kind)

    def progress(self,j,phase,message):
        with getattr(self,'lock',self.store.lock):
            self.require_live(j)
            self._write_progress(j,phase,message)

    def _write_progress(self,j,phase,message):
        from queue_context import project_context,scene_progress,task_progress
        if 'scene_titles' not in j:j.update(project_context(self.store.load(j['project_id']),j.get('lesson_id')))
        current=scene_progress(message,j['scene_titles'])
        if current['scene_id']:
            j['scene_titles'][current['scene_id']]=current['scene_title'];j['last_scene_id']=current['scene_id'];j['last_scene_title']=current['scene_title']
        measured=task_progress(message)
        if measured or phase!=j.get('phase'):j['stage_progress']=measured
        j.update(phase=phase,message=message,**current);write_json(self.jobdir/(j['id']+'.json'),j)
    def check_gate(self,d,l,kind,options=None):
        if kind=='premiere_produce':
            from production_premiere_layers import resolve_project_fps
            resolve_project_fps(d,explicit_fps=(options or {}).get('fps'),require_confirmed=True,
                                explicit_confirmed=(options or {}).get('fps_confirmed'))
            from course_fonts import require_sample_fonts_resolved
            require_sample_fonts_resolved(d)
        if not l:raise ValueError('请选择课节')
        from production_storyboard_job import require_current
        require_current(self.store,d,l)
        require_main_audio(l)
        agent=__import__('production_agent_policy').active(d)
        if kind=='premiere_produce' and not (agent and l.get('layered_design')):
            raise ValueError('请先使用本机 Codex 完成分层设计稿并确认整课')
        if agent:
            from production_agent_flow import design_matches_rough,require_inputs,require_sample_typography,reusable_report
            require_inputs(d,l)
            if l.get('layered_design'):
                from project_sample_rules import source_key
                if l['layered_design']['sample']!=source_key(d):
                    raise ValueError('项目样片已更新，请在 Codex 会话重新生成')
                if kind not in {'design','export_nle','premiere_produce'}:
                    raise ValueError('分层设计稿请在 Premiere 制作中导出时间线')
            else:
                if not reusable_report(d):raise ValueError('请先用 Codex 生成当前样片的设计稿')
                require_sample_typography(d)
            if not design_matches_rough(l):raise ValueError('粗剪已更新，请按当前试听重新生成设计稿')
        else:
            if not l.get('composition'):raise ValueError('输入改变后需要重新剪辑合成，再审核设计稿')
            from production_visual_profile import current as visual_current,keying_current
            if not keying_current(d,l) or not visual_current(d,l):raise ValueError('请先按项目版式更新人物合成和设计稿')
        from project_sample_rules import requires_regeneration
        if not l.get('layered_design') and requires_regeneration(d,l):raise ValueError('本项目样片规则已变化，请重新生成设计稿')
        if l.get('workflow_design_dirty'):raise ValueError('上一步内容已更新，请重新生成设计稿')
        if not l.get('layered_design') and d['typography'].get('confirmed') is not True:raise ValueError('先建立并确认项目样片各层级字号基准')
        if not l['scenes']:raise ValueError('请先生成并审核整课设计稿')
        cursor=0
        for s in sorted(l['scenes'],key=lambda s:s['plan']['scene']['start']):
            sc=s['plan']['scene']
            if abs(sc['start']-cursor)>.034 or sc['end']<=sc['start']:raise ValueError('设计稿时间存在空档或重叠，请核对分段')
            cursor=sc['end']
        if abs(cursor-l.get('duration',cursor))>.034:raise ValueError('设计稿没有覆盖完整课节，请核对末段')
        from production_pipeline import validate_scene
        for s in l['scenes']:
            issues=validate_scene(d,s,explain_image=True)
            if issues:
                sc=s['plan']['scene']
                raise ValueError(f'请修正 {sc["start"]:.1f}–{sc["end"]:.1f} 秒的「{sc["title"]}」（{s["id"]}）：'+'；'.join(issues))
        if any(s.get('approval')!=scene_signature(s) for s in l['scenes']):raise ValueError('请先审核通过当前整条设计稿')
        if kind in {'sample','full','export','export_nle','premiere_produce'} and (l.get('design_approval') or {}).get('signature')!=current_design_signature(l):raise ValueError('请点击整条设计稿通过，确认当前版本')
        if not agent:
            from production_preflight import require_design
            require_design(d,l)
        if kind=='premiere_produce' and (options or {}).get('fps') is None:
            raise ValueError('生成 Premiere 工程前请明确确认本次目标帧率（25 或 30 fps）')
        if kind=='full' and not l.get('sample_approval'):raise ValueError('请先审核通过三分钟样片')
        if kind=='full' and l['sample_approval'].get('style_version')!=d['style_version']:raise ValueError('整套风格已变更，请重新审核样片')
    def manage_job(self,pid,action,p):
        d=self.store.load(pid)
        require_active_project(d)
        if action=='confirm_agent_fallback':
            file=self.jobdir/(str(p.get('job_id') or '')+'.json')
            if not p.get('job_id'):raise ValueError('请选择要确认的任务')
            j=json.loads(within(file,self.jobdir).read_text(encoding='utf-8'))
            if j['project_id']!=pid:raise ValueError('任务不属于当前项目')
            if j.get('lesson_id'):self.store.lesson(d,j['lesson_id'])
            if j['status'] not in {'needs_fallback_confirm','failed','blocked'} or not j.get('fallback_reason'):
                raise ValueError('当前任务不需要确认是否使用看图回退')
            if j['status']=='running':raise ValueError('任务仍在运行')
            decision=p.get('decision')
            if decision not in {'allow','decline'}:raise ValueError('请选择使用回退或暂不')
            if decision=='allow':
                options=dict(j.get('options') or {})
                from production_agent_policy import active
                if active(d):raise ValueError('新版流程不允许模型回退，请重试 Codex Agent')
                options['allow_fallback']=True
                j.update(status='queued',allow_fallback=True,fallback_declined=False,options=options,
                         error=None,message='已确认使用看图回退，重新执行',stage_progress=None,finished=None)
                self._transition(j,'queued',run_id=uid());self._start();return j
            j.update(status='failed',allow_fallback=False,fallback_declined=True,message='暂不使用看图回退',error=j.get('fallback_prompt') or j.get('error'))
            self._transition(j,'failed');return j
        if action=='job':
            file=self.jobdir/(str(p['job_id'])+'.json');j=json.loads(within(file,self.jobdir).read_text(encoding='utf-8'))
            if j['project_id']!=pid:raise ValueError('任务不属于当前项目')
            if j.get('lesson_id'):self.store.lesson(d,j['lesson_id'])
            op=p['operation']
            if op not in {'pause','resume','cancel'}:raise ValueError('队列操作无效')
            if j.get('superseded_by'):raise ValueError('这条任务已被新版替代')
            if any(key in p and p[key]!=j.get(key) for key in ('run_id','state_version')):
                raise JobStopped('任务已更新，请刷新队列')
            if j['status'] in {'done','cancelling','superseded','cancelled'}:
                raise JobStopped('当前任务状态不支持此操作')
            if op=='pause':
                if j['status'] not in {'queued','running'}:raise JobStopped('任务未在排队或运行')
                j.update(status='paused',message='已暂停')
            elif op=='cancel':
                if j['status']=='running':j.update(status='cancelling',message='正在取消')
                else:j.update(status='cancelled',message='已取消',finished=now())
            else:
                if j['status'] in {'running','queued'}:raise ValueError('任务仍在运行或排队')
                if j.get('kind') in ROUGH_KINDS:
                    lesson=self.store.lesson(d,j['lesson_id'])
                    if not same_rough_input(j,lesson):raise ValueError('粗剪任务已过期，请重新排队')
                    if any(other['project_id']==pid and other.get('lesson_id')==j['lesson_id'] and
                           other['kind']==j['kind'] and other['status'] in {'queued','running'} and
                           same_rough_input(other,lesson) for other in self.jobs()):
                        raise ValueError('同类任务已在排队或运行')
                if j.get('kind')=='premiere_produce' and j.get('lesson_id'):
                    from production_premiere_feedback import current
                    lesson=self.store.lesson(d,j['lesson_id'])
                    if any(a.get('job_id')==j['id'] and a['kind']=='premiere_project' for a in lesson['artifacts']):
                        raise ValueError('工程已登记，请在 Premiere 制作页仅重试渲染本版成片')
                    if current(lesson):
                        raise ValueError('请先交付或结束本课已有的 Premiere 修改')
                if j.get('status')=='needs_fallback_confirm' or (j.get('fallback_reason') and not j.get('allow_fallback')):
                    raise ValueError('请先确认是否使用看图回退')
                if j.get('quota_snapshot'):
                    for field in ('quota_snapshot', 'failure_guidance', 'raw_error'):
                        j.pop(field, None)
                j.update(status='queued',run_id=uid(),error=None,message='从可恢复步骤继续',stage_progress=None,finished=None)
            self._transition(j,j['status'])
            if op=='cancel' and j.get('kind')=='storyboard' and j.get('lesson_id'):
                def clear_rework(current):
                    lesson=self.store.lesson(current,j['lesson_id'])
                    if (lesson.get('storyboard_rework') or {}).get('job_id')==j['id']:
                        lesson.pop('storyboard_rework',None)
                self.store.mutate(pid,'cancel_storyboard_rework',clear_rework)
            self._start();return j

    def has_active_job(self,pid,lid=None):
        def targets(row):
            return row.get('project_id')==pid and (lid is None or row.get('lesson_id')==lid)
        return targets(self.running_job or {}) or any(targets(job) and job['status'] in
            {'queued','running','cancelling','waiting_resource'} for job in self.jobs())

    def upload_layer_image(self, pid, lid, scene_id, layer_id, name, data,
                           expected_revision=None, expected_signature=None):
        from course_fonts import using_project_font
        from production_layered_design import STILLS, apply_edit, is_packaging_source, sync_storyboard_manual_edit

        with self.lock, self.store.lock:
            project=self.store.load(pid)
            require_active_project(project)
            if not isinstance(data,bytes) or not 1<=len(data)<=20*1024*1024:
                raise ValueError('配图大小须为 1 至 20 MB')
            if not isinstance(name,str) or not name or name in {'.','..'} or '/' in name or '\\' in name:
                raise ValueError('配图文件名无效')
            suffix=Path(name).suffix.lower()
            if suffix not in STILLS:
                raise ValueError('只支持静态图片格式')
            try:
                with Image.open(BytesIO(data)) as image:
                    if image.width*image.height>1920*1080*8:
                        raise ValueError('配图像素过大')
                    image.verify()
            except (OSError,Image.DecompressionBombError) as exc:
                raise ValueError('配图文件无效') from exc
            self.store.lesson(project,lid)
            if not isinstance(lid,str) or Path(lid).name!=lid or '/' in lid or '\\' in lid:
                raise ValueError('课节编号无效')
            folder=self.store.folder(pid)/'manual-layer-images'/lid
            folder.mkdir(parents=True,exist_ok=True)
            path=folder/f'{uid()}{suffix}'
            path.write_bytes(data)
            try:
                def change(d):
                    l=self.store.lesson(d,lid)
                    s=next((row for row in l['scenes'] if row['id']==scene_id),None)
                    if not s or s['plan'].get('mode')!='layered':
                        raise ValueError('请选择可编辑分镜')
                    if l.get('storyboard_rework'):
                        raise ValueError('当前有退改重算任务，请先取消退改或等待新版回传后再手动调整')
                    if s.get('locked') or expected_signature!=scene_signature(s):
                        raise ValueError('画面已锁定或发生更新，请刷新后重试')
                    layer=next((row for row in s['plan']['layers'] if row['id']==layer_id),None)
                    if not layer or layer.get('kind')!='image' or is_packaging_source(layer.get('source')):
                        raise ValueError('只能替换内容配图')
                    l.setdefault('manual_layer_images',[]).append({'path':str(path),'label':name})
                    apply_edit(self.store,d,l,s,{'layer_id':layer_id,'patch':{'image_path':str(path)},
                                                   'expected_signature':expected_signature})
                    sync_storyboard_manual_edit(self.store,d,l,s,'手动替换配图')
                with using_project_font(project):
                    return self.store.mutate(pid,'upload_layer_image',change,expected_revision)
            except Exception:
                path.unlink(missing_ok=True)
                raise

    def action(self,p):
        from course_fonts import using_project_font
        pid=p.get('project_id')
        action=p.get('action')
        op_id = p.get('client_op_id')
        scoped_pid = pid if action not in {'create','import_existing','provider','production_ai_settings'} else None
        result = self.store.repeated_save(scoped_pid, op_id) if scoped_pid and op_id else None
        if result is not None and action in PROJECT_MANAGEMENT_ACTIONS:
            result = {'id':pid,'revision':result['revision'],'status':project_status(result)}
        elif result is not None and action in {'rename_lesson','delete_lesson','restore_lesson'}:
            result = {'lesson_id':p.get('lesson_id'),'revision':result['revision']}
        if result is None:
            project=self.store.load(scoped_pid) if scoped_pid else {}
            if project and action not in PROJECT_MANAGEMENT_ACTIONS and not str(action).startswith('knowledge_'):
                require_active_project(project)
            with using_project_font(project), self.store.client_operation(scoped_pid, op_id):
                result=self._action(p)
        if action=='edit_layer' and p.get('interactive') is True:
            lesson=self.store.lesson(result,p['lesson_id'])
            scene=next(s for s in lesson['scenes'] if s['id']==p['scene_id'])
            result={'revision':result['revision'], 'scene_id':scene['id'], 'scene_signature':scene_signature(scene),
                    'layers':scene['plan']['layers'], 'history_count':len(scene.get('history',[])),
                    'edit_log':scene.get('edit_log',[]), 'approval':scene.get('approval')}
        if isinstance(result,dict):
            status = self.store.memory_sync_status(result.get('id') if action == 'create' else scoped_pid)
            if status.get('status') == 'pending':
                result = {**result, 'memory_sync':status}
                result.setdefault('notice','项目已保存，复盘文件待同步')
        if isinstance(result,dict) and 'providers' in result:
            result={**result,'providers':{kind:{k:v for k,v in provider.items() if k!='secret'} for kind,provider in result['providers'].items()}}
        return result
    def _action(self,p):
        action=p.get('action');pid=p.get('project_id');lid=p.get('lesson_id')
        if action == 'save_quota_guard':
            fields = p.get('quota_guard', p)
            if not isinstance(fields, dict) or not {'min_5h_percent', 'min_weekly_percent'} <= fields.keys():
                raise ValueError('请填写两个额度保护阈值')
            guard = quota_thresholds({'quota_guard': fields})
            return self.store.mutate(pid, action, lambda d: d.update(quota_guard=guard), p.get('expected_revision'))
        if action in {'animation_cases_build','animation_cases_review','animation_cases_status',
                      'animation_plan_preview','animation_plan_approve'}:
            from production_animation_cases import build,catalogue,prepare_plan,public_status,review
            if action=='animation_cases_build':return build(self.store,pid,p.get('samples'))
            if action=='animation_cases_review':return review(self.store,pid,p)
            if action=='animation_cases_status':return public_status(self.store,pid)
            with self.store.lock:
                project=self.store.load(pid)
                lesson=self.store.lesson(project,lid)
                from production_premiere_layers import resolve_project_fps
                plan=prepare_plan(lesson,p.get('intents'),catalogue(self.store,pid)['cases'],
                                  fps=resolve_project_fps(project))
                if action=='animation_plan_preview':return plan
                if (p.get('expected_plan')!=digest(plan) or type(p.get('expected_revision')) is not int
                        or plan['signature']!=(lesson.get('design_approval') or {}).get('signature')):
                    raise ValueError('先确认本版设计并核对最新动画预览')
                if plan['issues']:
                    raise ValueError('动画预览含待确认事项，不能批准')
                return self.store.mutate(pid,action,lambda current:
                    self.store.lesson(current,lid).update(animation_plan=plan),p['expected_revision'])
        if action == 'template_skeleton_policy':
            from production_template_library import set_skeleton_policy
            return set_skeleton_policy(self.store, pid, skeleton_id=p.get('skeleton_id'),
                                       status=p.get('status'), version=p.get('version'), allow_novel=p.get('allow_novel'))
        if action == 'promote_manual_rule':
            from production_template_library import promote_manual_rule
            return promote_manual_rule(self.store, pid, **{k:p[k] for k in (
                'lesson_id','scene_id','scope','category','summary','note','preview','confirmed','expected_revision') if k in p})
        if action in {'template_review','template_use','template_prepare_closure','template_approve_skin'}:
            from production_template_library import approve_skin, prepare_closure, review, use
            if action=='template_review':return review(self.store,pid,p)
            if action=='template_use':return use(self.store,pid,p.get('skeleton_id'),p.get('version'))
            if action=='template_approve_skin':
                return approve_skin(self.store,pid,p.get('token'),p.get('image_style'),
                                    image_style_spec=p.get('image_style_spec'),
                                    image_style_description=p.get('image_style_description'))
            return prepare_closure(self.store,pid)
        if isinstance(action,str) and action.startswith('knowledge_'):
            import production_knowledge as knowledge
            import production_space_sync as handoff
            with self.store.lock:
                d=self.store.load(pid)
                if project_status(d)=='deleted':
                    raise ValueError('请先恢复项目')
                if action=='knowledge_status':return knowledge.status(self.store,d)
                if action=='knowledge_preview':return handoff.preview(self.store,d,p.get('sections'))
                if action=='knowledge_save':return handoff.save_snapshot(self.store,d,p.get('sections'),p.get('expected_digest'))
                if action=='knowledge_download':return handoff.load_snapshot(self.store,d,p.get('digest'))
                if action=='knowledge_import_candidate':return handoff.save_candidate(self.store,d,p)
                if action=='knowledge_candidate':return handoff.load_candidate(self.store,d,p.get('candidate_id'))
                if action=='knowledge_review_candidate':
                    return handoff.review_candidate(self.store,d,p.get('candidate_id'),p.get('decision'))
                if action=='knowledge_archive_summary':return knowledge.archive(self.store,d)
                raise ValueError('项目资料操作无效')
        if action=='design_history':
            from production_design_history import markdown
            with self.store.lock:
                return {'markdown':markdown(self.store)}
        if action=='record_premiere_host_review':
            from production_premiere_offline import record_host_review
            with self.lock,self.store.lock:
                project=self.store.load(pid)
                return record_host_review(self.store,project,self.store.lesson(project,lid),p)
        if action in {'prepare_premiere_feedback','finish_premiere_feedback'}:
            from production_premiere_feedback import prepare,publish,current
            with self.lock,self.store.lock:
                d=self.store.load(pid)
                l=self.store.lesson(d,lid)
                require_active_project(d)
                if action=='prepare_premiere_feedback':
                    if self.has_active_job(pid,lid):
                        raise ValueError('本课还有制作任务，请在任务完成后提交修改意见')
                    return prepare(self.store,d,l,p)
                row=current(l)
                if not row or row['id']!=p.get('session_id'):
                    delivered=next((item for item in l.get('premiere_revisions',[]) if item['id']==p.get('session_id') and item.get('status')=='published'),None)
                    if p.get('operation')=='publish' and delivered:
                        return {'artifact_id':delivered['artifact_id'],'version':delivered['version']}
                    raise ValueError('待交付的 Premiere 修改已变化，请刷新后再操作')
                operation=p.get('operation')
                if operation=='publish':
                    return publish(self.store,d,l,row)
                if operation=='start':
                    from production_activity import record
                    record(row['folder'],'authoring')
                    if row.pop('error',None) is not None:
                        self.store.save(d,'resume_premiere_feedback',expected=d['revision'])
                    return {'stage':'authoring'}
                elif operation=='blocked':
                    row['error']=str(p.get('detail') or '请查看 Codex 会话的检查结果')[:1500]
                elif operation=='cancel':
                    if d['revision']!=p.get('expected_revision'):
                        raise ValueError('课节已更新，请刷新后再结束修改')
                    row.update(status='cancelled',ended=now())
                else:
                    raise ValueError('修改操作无效')
                self.store.save(d,'premiere_feedback_'+operation,expected=d['revision'])
                return row
        if action in {'record_layered_design_failure','layered_design_status'}:
            from production_layered_design import session_state
            from production_design_history import record_failure
            from production_activity import record
            with self.store.lock:
                d=self.store.load(pid)
                session=session_state(self.store,d,self.store.lesson(d,lid))
                if not session or session['id']!=p.get('session_id'):
                    raise ValueError('设计会话已变化，请从工作台打开当前会话')
                stage=p.get('stage') if action=='layered_design_status' else 'blocked'
                if stage not in {'rendering','review','blocked'}:
                    raise ValueError('设计会话阶段无效')
                detail=str(p.get('detail') or '').strip()
                result=record(session['folder'],stage,detail)
                if stage=='blocked' and detail:
                    record_failure(self.store,pid,lid,'render_design_check_failed',detail)
                return result
        if action=='ai_preview':
            from production_ai_proposals import public_preview
            return public_preview(self,pid,lid,p.get('job_id'))
        if action in {'provider','production_ai_settings'}:
            from production_online import configure
            from production_ai import configure_stages
            update=configure if action=='provider' else configure_stages
            revision=self.store.update_online_ai(p.get('expected_online_ai_revision'),lambda config:update(config,p))
            return {'online_ai_revision':revision}
        if action=='ai_apply_preview':
            if type(p.get('expected_revision')) is not int:raise ValueError('请刷新项目后保存或采用预览')
            def ai_change(d):
                from production_ai_proposals import apply_preview
                apply_preview(self,d,self.store.lesson(d,lid),p)
            return self.store.mutate(pid,action,ai_change,p['expected_revision'])
        if action in {'project_rule_parse','project_rule_preview'}:
            from project_layout_rules import interpret,preview
            d=self.store.load(pid)
            if action=='project_rule_parse' and __import__('production_agent_policy').active(d):
                from production_agent_design import interpret_rule
                return interpret_rule(self,d,p)
            return interpret(d,p) if action=='project_rule_parse' else preview(d,p)
        if action in ('sample_rules_confirm','visual_profile_confirm','design_preflight_approve','project_design_feedback','project_feedback_draft'):
            if type(p.get('expected_revision')) is not int:raise ValueError('请刷新项目后保存')
            def change(d):
                if action=='sample_rules_confirm':
                    from project_sample_rules import confirm
                    confirm(d,p.get('selected_rules'),p.get('report_token'))
                elif action=='visual_profile_confirm':
                    from production_visual_profile import confirm_profile
                    confirm_profile(d,p.get('visual_profile'),p.get('report_token'))
                elif action=='design_preflight_approve':
                    from production_preflight import approve
                    approve(d,self.store.lesson(d,lid),p.get('preflight_token'))
                elif action=='project_design_feedback':
                    from project_layout_rules import save_feedback
                    save_feedback(d,lid,p.get('description'))
                else:
                    from project_layout_rules import draft_feedback_entry
                    draft_feedback_entry(d,p.get('note_id'),p.get('entry_index'))
            return self.store.mutate(pid,action,change,p['expected_revision'])
        if action in {'project_rule_save','project_rule_apply','project_rule_pause'}:
            from project_layout_rules import save,apply_preview,find
            if type(p.get('expected_revision')) is not int:raise ValueError('请刷新项目后再保存或应用规则')
            def rule_change(d):
                if action=='project_rule_save':save(d,p)
                elif action=='project_rule_apply':apply_preview(d,p)
                else:
                    row=find(d,p.get('rule_id'));row['enabled']=False;row['updated']=now()
            return self.store.mutate(pid,action,rule_change,p['expected_revision'])
        if action=='create':
            d=self.store.create(p['name'])
            return self.store.mutate(d['id'],'enable_agent_workflow',lambda x:x.update(workflow_version=2))
        if action in PROJECT_MANAGEMENT_ACTIONS:
            with self.lock:
                if action in {'archive_project','delete_project'} and self.has_active_job(pid):
                    raise ValueError('这个项目还有制作任务，请在制作队列处理后再操作')
                d=self.store.manage_project(pid,action,p.get('expected_revision'),p.get('name'))
                if action=='archive_project':
                    from production_knowledge import archive
                    try:
                        archive(self.store,d)
                    except OSError:
                        return {'id':d['id'],'revision':d['revision'],'status':'archived','summary_pending':True}
                return {'id':d['id'],'revision':d['revision'],'status':project_status(d)}
        if action in {'preview_restore_version', 'restore_version'}:
            if not str(p.get('revision','')).isdecimal():
                raise ValueError('请输入有效项目版本号')
            with self.store.lock:
                return self._restore(pid, int(p['revision']), action=='preview_restore_version', p.get('expected_revision'))
        if action=='import_existing':
            raise ValueError('历史素材接入入口已退役，请在当前项目登记本次提供的素材')
        if action=='add_lesson':return self.store.add_lesson(pid,p['name'])
        if action in {'rename_lesson','delete_lesson','restore_lesson'}:
            with self.lock:
                if action=='delete_lesson' and self.has_active_job(pid,lid):
                    raise ValueError('这节课还有活动任务，请先在制作队列取消任务并等待退出')
                result=self.store.manage_lesson(pid,lid,action,p.get('expected_revision'),p.get('name'))
                return {'lesson_id':lid,'revision':result['revision']}
        if action=='batch' and p.get('isolate_lessons') is True:
            return self._isolated_batch(pid, p)
        if action=='batch':
            d=self.store.load(pid);kind=p.get('kind')
            if kind not in {'design','sample','full','export','documents','inspect'}:raise ValueError('不支持本类批量任务')
            if not d['lessons']:raise ValueError('先添加课节')
            if kind in {'sample','full','export'}:
                for lesson in d['lessons']:
                    try:self.check_gate(d,lesson,kind)
                    except ValueError as e:raise ValueError(lesson['name']+'：'+str(e))
            if kind=='design':
                from production_preflight import require_design
                for lesson in d['lessons']:
                    try:require_design(d,lesson)
                    except ValueError as e:raise ValueError(lesson['name']+'：'+str(e))
            return [self.queue(pid,lesson['id'],kind,p.get('options')) for lesson in d['lessons']]
        if action=='import_bundle':
            from production_packages import import_bundle
            destination=self.store.folder(pid)/('imported-style-'+uid());manifest=import_bundle(p['path'],destination)
            def apply(d):
                if any(s.get('locked') for l in d['lessons'] for s in l['scenes']):raise ValueError('导入风格影响已锁定画面，请先解锁')
                d['rule_bundle']={'manifest':manifest,'path':str(destination)};d['regions']=manifest['regions'];d['typography']=manifest['typography'];d['style_version']+=1
                from project_layout_rules import import_portable
                d['project_layout_rules']=import_portable(manifest.get('project_layout_rules',[]))
                for role,a in manifest['assets'].items():
                    file=destination/a['file'];d['shared'][role]={'path':str(file),'fingerprint':fingerprint(file)}
                    if a.get('license_file'):d['shared'][role]['license']=str(within(destination/a['license_file'],destination))
                if 'font_roles' in d or manifest.get('font_roles'):
                    d['font_roles']={}
                    for role,a in manifest.get('font_roles',{}).items():
                        file=within(destination/a['file'],destination)
                        d['font_roles'][role]={'path':str(file),'fingerprint':fingerprint(file)}
                        if a.get('license_file'):d['font_roles'][role]['license']=str(within(destination/a['license_file'],destination))
                d['background_variants']={}
                for role,rows in manifest.get('background_variants',{}).items():
                    d['background_variants'][role]=[{'id':a['id'],'path':str(within(destination/a['file'],destination)),'fingerprint':fingerprint(within(destination/a['file'],destination)),'display_name':a['display_name']} for a in rows]
                    if rows:d['shared'][role]=copy.deepcopy(d['background_variants'][role][0])
                from course_fonts import using_project_font
                from production_pipeline import typography_plan
                with using_project_font(d):
                    for lesson in d['lessons']:
                        reset_sample(lesson);lesson['design_approval']=None
                        for s in lesson['scenes']:
                            s['approval']=None
                            if 'font_roles' in d:s['plan']=typography_plan(s['plan'],d['typography'])
            return self.store.mutate(pid,'import_independent_style_copy',apply)
        if action=='task':return self.queue(pid,lid,p['kind'],p.get('options'))
        if action=='confirm_rough_and_design':
            from production_agent_policy import active

            with self.lock,self.store.lock:
                d=self.store.load(pid)
                if not active(d):raise ValueError('当前项目未启用 Codex 制作流程')
                l=self.store.lesson(d,lid)
                if p.get('expected_rough_signature')!=(l.get('rough_audio') or {}).get('signature'):
                    raise ValueError('粗剪试听已更新，请试听当前版本')
                if p.get('expected_design_signature')!=current_design_signature(l):
                    raise ValueError('设计稿已变化，请刷新后确认')
                steps=workflow_state(d,l)['steps']
                if not steps['cuts']['open']:
                    raise ValueError('请先完成素材准备')
                if steps['design']['open'] and not p.get('prepare_replacement'):
                    raise ValueError('已有当前设计稿，请进入设计稿查看')
                from production_layered_design import prepare,basis
                if p.get('background_storyboard') is True:
                    return self.queue(pid,lid,'storyboard',{'basis':basis(d,l),
                                      'according_to_ppt':p.get('according_to_ppt') is True})
                return prepare(self.store,d,l,according_to_ppt=p.get('according_to_ppt') is True)
        if action=='rework_storyboard':
            from production_layered_design import basis
            from production_storyboard_p1 import checked_text
            with self.lock,self.store.lock:
                d=self.store.load(pid)
                l=self.store.lesson(d,lid)
                if not l.get('layered_design') or not l['scenes']:
                    raise ValueError('请先生成可审核的设计稿')
                if (p.get('expected_revision')!=d['revision']
                        or p.get('expected_design_signature')!=current_design_signature(l)):
                    raise ValueError('当前设计稿已更新，请刷新后再提交修改')
                feedback=checked_text(p.get('description'),'本次修改意见')
                if len(feedback)>1000:raise ValueError('修改意见最多一千字')
                options={'basis':basis(d,l),'according_to_ppt':l['layered_design']['according_to_ppt'],
                         'feedback':feedback,'scene_id':p.get('scene_id')}
                job=self.queue(pid,lid,'storyboard',options)
                l.update(storyboard_rework={'job_id':job['id'],'scene_id':options['scene_id'],'description':feedback})
                self.store.save(d,'rework_storyboard',expected=d['revision'])
                return job
        if action=='cancel_storyboard_rework':
            with self.lock,self.store.lock:
                d=self.store.load(pid)
                if p.get('expected_revision') is not None and p['expected_revision']!=d['revision']:
                    raise ValueError('课节已更新，请刷新后再取消退改')
                l=self.store.lesson(d,lid)
                rework=l.pop('storyboard_rework',None)
                if rework:
                    job_id=rework.get('job_id')
                    if isinstance(job_id,str) and re.fullmatch(r'[0-9a-f]+',job_id):
                        file=self.jobdir/(job_id+'.json')
                        if file.is_file():
                            job=read_json(file)
                            if (job.get('project_id')==pid and job.get('lesson_id')==lid
                                    and job.get('kind')=='storyboard' and job.get('status') not in {'done','cancelled'}):
                                if job['status']=='running':self._transition(job,'cancelling',message='正在取消')
                                elif job['status']!='cancelling':self._transition(job,'cancelled',finished=now(),message='已取消')
                    return self.store.save(d,'cancel_storyboard_rework',expected=d['revision'])
                return d
        if action=='prepare_codex_workspace':
            from production_layered_design import prepare_codex_workspace
            with self.lock,self.store.lock:
                d=self.store.load(pid)
                return prepare_codex_workspace(self.store,d,self.store.lesson(d,lid),p.get('expected_session_id'))
        if action=='register_codex_thread':
            from production_activity import record
            from production_layered_design import register_thread,session_state
            with self.lock,self.store.lock:
                d=self.store.load(pid)
                lesson=self.store.lesson(d,lid)
                result=register_thread(self.store,d,lesson,p.get('session_id'),p.get('thread_id'),p.get('cwd'))
                session=session_state(self.store,d,lesson)
                record(session['folder'],'authoring')
                return result
        if action=='prepare_layered_feedback':
            from production_agent_policy import active
            from production_layered_design import prepare
            from project_layout_rules import save_feedback
            with self.lock,self.store.lock:
                d=self.store.load(pid)
                l=self.store.lesson(d,lid)
                if not active(d) or not l.get('layered_design') or not l['scenes']:
                    raise ValueError('请先生成本课的 Codex 分层设计稿')
                if d['revision']!=p.get('expected_revision') or current_design_signature(l)!=p.get('expected_design_signature'):
                    raise ValueError('当前设计稿已更新，请刷新后再提交整课修改意见')
                save_feedback(d,lid,p.get('description'))
                session=prepare(self.store,d,l,according_to_ppt=l['layered_design']['according_to_ppt'],session_id=uid(),
                                feedback=d['project_design_feedback'][-1]['text'])
                self.store.save(d,action,expected=d['revision'])
                return session
        if action=='publish_layered_design':
            from production_agent_policy import active
            from production_layered_design import publish
            with self.lock,self.store.lock:
                d=self.store.load(pid)
                if not active(d):raise ValueError('当前项目未启用 Codex 制作流程')
                lesson=self.store.lesson(d,lid)
                try:
                    return publish(self.store,d,lesson,p.get('session_id'))
                except ValueError as error:
                    from production_activity import record
                    from production_design_history import record_failure
                    from production_layered_design import session_state
                    session=session_state(self.store,d,lesson)
                    if session and session['id']==p.get('session_id'):
                        with suppress(OSError):
                            record(session['folder'],'blocked',error)
                    record_failure(self.store,pid,lid,'publish_design_check_failed',error)
                    raise
        if action=='workflow_task':
            step_key=p.get('step')
            if step_key not in ('cuts','design','output'):raise ValueError('当前步骤没有可排队的任务')
            with self.lock,self.store.lock:
                d=self.store.load(pid);l=self.store.lesson(d,lid)
                step=workflow_state(d,l)['steps'][step_key]
                next_step=step.get('action') or {}
                if not step.get('open') or next_step.get('kind')!='task' or next_step.get('value')!=p.get('kind'):
                    raise ValueError('当前制作步骤已更新，请刷新后按下一步操作')
                if p['kind']=='premiere_produce':
                    options=p.get('options') or {key:p[key] for key in ('fps','fps_confirmed','target_version') if key in p}
                    if not options:
                        # A legacy workflow request can ask for confirmation but cannot enqueue a job.
                        return {'kind':p['kind'],'status':'confirmation_required','message':'请确认本次帧率与交付版本'}
                    return self.queue(pid,lid,p['kind'],options)
                return self.queue(pid,lid,p['kind'])
        if action in {'confirm_agent_fallback','job'}:
            with self.lock:
                return self.manage_job(pid,action,p)
        def mutate(d):
            l=self.store.lesson(d,lid) if lid else None
            def invalidate(lessons,composition=False,style=False):
                if any(s.get('locked') for x in lessons for s in x['scenes']):raise ValueError('本次变更影响已锁定画面，请先解锁')
                for x in lessons:
                    x['design_approval']=None
                    for s in x['scenes']:s['approval']=None
                    if composition:x['composition']=None;x['source_srt']=None
                    if style:reset_sample(x)
            if action=='confirm_stinger_pacing':
                from production_nle import learn_stinger_pacing,pacing_matches_sample
                from production_background_variants import options
                pacing=d.get('stinger_pacing')
                if p.get('refresh') is True:
                    sample=(d['shared'].get('sample_project') or {}).get('path')
                    if not sample:raise ValueError('请先关联样片工程')
                    path=self.store.owned_path(pid,sample)
                    d['stinger_pacing']=learn_stinger_pacing(path,transition_assets=options(d,'transition'))
                    d['stinger_pacing_analyzed']=str(path)
                elif p.get('confirmed') is True:
                    if (not pacing or not pacing_matches_sample(d) or pacing.get('stale')
                            or p.get('sample_sha256',pacing['sample_sha256'])!=pacing['sample_sha256']):
                        raise ValueError('样片已变化，请重新学习并确认转场节奏')
                    pacing.update(confirmed=True,confirmed_at=now())
                elif p.get('confirmed') is False:
                    if pacing:
                        pacing['confirmed']=False
                        pacing.pop('confirmed_at',None)
                else:raise ValueError('请选择重新学习、确认启用或恢复原速')
            elif action=='workflow_start':
                if type(p.get('expected_revision')) is not int:raise ValueError('请刷新课节后再继续')
                if not l or not materials_ready(material_checklist(d,l)):raise ValueError('请先补齐当前课节的必选素材')
                from production_pipeline import material_issues
                issues=material_issues(d,l,allow_recordings=True)
                if issues:raise ValueError('；'.join(issues))
                l['workflow_started']=True
            elif action=='manage_asset':
                if type(p.get('expected_revision')) is not int:raise ValueError('请刷新项目后管理素材')
                from production_asset_management import manage
                manage(d,l,p,invalidate,self.store.folder(pid)/'namebar-previews')
            elif action=='set_font_roles':
                if type(p.get('expected_revision')) is not int:raise ValueError('请刷新项目后修改字体用途')
                from production_asset_management import set_font_roles
                set_font_roles(d,p.get('assignments'),invalidate)
            elif action=='font_variants':
                from production_asset_management import add_fonts
                add_fonts(d,[str(self.store.owned_path(pid,path)) for path in p['paths']],p['import_id'])
            elif action=='sample_font_check':
                from course_fonts import local_font_library_candidates,postscript_font,font_details
                from production_asset_management import font_options,identity
                sample=d['shared'].get('sample_project') or {}
                reference=sample.get('font_reference')
                if not reference:raise ValueError('请先关联样片 Premiere 工程并提取字体')
                available={row['postscript_name'] for row in reference['fonts']}
                missing=p.get('missing_fonts')
                if not isinstance(missing,list) or len(missing)!=len(set(missing)) or not set(missing)<=available:
                    raise ValueError('缺失字体清单与样片工程不一致')
                supplied=p.get('replacements') or {}
                if not isinstance(supplied,dict) or not set(supplied)<=set(missing):raise ValueError('替代字体清单无效')
                uploaded={identity('font',row):row for row in font_options(d)}
                library={row['path']:row for row in local_font_library_candidates()}
                replacements={}
                for name,item in supplied.items():
                    if not isinstance(item,dict):raise ValueError('替代字体选择无效')
                    if item.get('kind')=='uploaded':asset=uploaded.get(item.get('asset_id'))
                    elif item.get('kind')=='local_library':asset=library.get(item.get('path'))
                    else:asset=None
                    if not asset:raise ValueError('替代字体未在上传或本机字体库中找到')
                    path=Path(asset['path'])
                    if not path.is_file() or path.suffix.lower() not in {'.ttf','.otf'}:raise ValueError('替代字体文件已缺失')
                    replacements[name]={'kind':item['kind'],'path':str(path),'fingerprint':fingerprint(path),
                                        'postscript_name':postscript_font(path),**font_details(path)}
                reference.update(missing_fonts=missing,replacements=replacements,checked_at=now(),
                                 check_status='checked_ok' if not missing else 'resolved' if len(replacements)==len(missing) else 'missing_unresolved')
                invalidate(d['lessons'],style=True)
            elif action=='asset_variants':
                from production_background_variants import add
                add(d,p['role'],[str(self.store.owned_path(pid,path)) for path in p['paths']],p['import_id'])
            elif action=='background_choice':
                from production_background_variants import manually_choose
                from production_render import _assets
                s=next((s for s in l['scenes'] if s['id']==p['scene_id']),None)
                if not s:raise ValueError('画面不存在')
                if s.get('locked'):raise ValueError('画面已锁定，请先解锁')
                if p.get('expected_signature')!=scene_signature(s):raise ValueError('画面已变化，请刷新后选择底板')
                role=p['role'];valid={'full'} if s['plan']['mode']=='full' else {'person_background','side'} if s['plan']['mode']=='side' else {'person_background'}
                if role not in valid:raise ValueError('当前画面未使用这类底板')
                history=copy.deepcopy({k:v for k,v in s.items() if k!='history'});manually_choose(d,s['plan'],role,p['asset_id']);work=self.store.folder(pid)/'background-previews'/uid();work.mkdir(parents=True)
                _assets(self,d,l,s['plan'],work);s.setdefault('history',[]).append(history);s['approval']=None;l['design_approval']=None
            elif action=='recording':
                invalidate([l],composition=True)
                if l['scenes']:raise ValueError('已有设计稿时请新增课节再合并录制段，避免重置已编辑内容')
                main=self.store.owned_path(pid,p['main']);side=self.store.owned_path(pid,p['side']) if p.get('side') else None
                if not main.is_file() or (side and not side.is_file()):raise ValueError('录制素材不存在')
                g={'id':uid(),'main':str(main),'side':str(side) if side else None,'selected_audio':None,'av_offset':0,'sync_confirmed':False};l['recordings'].append(g);l['input_version']+=1
                l.update(auditions_checked=False,auditions=[]);l.pop('recording_map',None)
            elif action=='recording_audio':
                invalidate([l],composition=True);g=next(g for g in l['recordings'] if g['id']==p['recording_id'])
                a=next((a for a in l.get('auditions',[]) if a.get('recording_id')==g['id'] and a['source']==p['path'] and a['stream_index']==int(p['stream_index']) and a['channel']==p['channel']),None)
                if not a:raise ValueError('请从本段已提取的试听音轨中选择')
                g.update(selected_audio={'path':a['source'],'stream_index':a['stream_index'],'channel':a['channel']},sync_confirmed=False);l['input_version']+=1
                g.pop('audio_confirmation',None)
                l.pop('recording_map',None);reset_transcript(l)
            elif action=='recording_sync':
                g=next(g for g in l['recordings'] if g['id']==p['recording_id']);offset=float(p['offset'])
                if not g.get('selected_audio') or not math.isfinite(offset) or abs(offset)>3600:raise ValueError('先选择本段收音，再填写有效偏移')
                if audio_confirmed(g) and offset==g.get('av_offset',0):
                    record_audio_confirmation(g);return
                invalidate([l],composition=True);g['av_offset']=offset;record_audio_confirmation(g);l['input_version']+=1
                l.pop('recording_map',None);reset_transcript(l)
            elif action=='asset':
                path=self.store.owned_path(pid,p['path']);role=p['role']
                from production_libraries import LIBRARY_ROLES
                if not path.is_file() and not (role in LIBRARY_ROLES and path.is_dir()):raise ValueError('素材文件不存在；素材库可关联文件夹')
                if role not in {'intro','outro','person_background','side','full','sample','sample_project','font','music','namebar','teacher_namebar','main_video','side_video','audio','script','ppt'}|LIBRARY_ROLES:raise ValueError('素材角色无效')
                from production_asset_management import change_link
                new={'path':str(path),'fingerprint':fingerprint(path),'is_directory':path.is_dir()}
                if p.get('import_id'):new.update(import_id=p['import_id'],imported_locally=True,display_name=p.get('display_name',path.name),file_count=p.get('file_count',1))
                if role=='font':
                    from course_fonts import assigned_fonts,font_details
                    from production_asset_management import apply_fonts
                    new.update(font_details(path))
                    apply_fonts(d,{**assigned_fonts(d),'body':new},invalidate)
                else:change_link(d,l,role,new,invalidate,self.store.folder(pid)/'namebar-previews')
            elif action=='audio':
                path=self.store.owned_path(pid,p['path']);index=int(p['stream_index']);channel=p.get('channel','stereo')
                from production_media import probe
                streams=probe(path)['streams']
                if not any(s['codec_type']=='audio' and s['index']==index for s in streams):raise ValueError('所选音轨不存在')
                if channel not in {'stereo','left','right'}:raise ValueError('声道选择无效')
                invalidate([l],composition=True);reset_transcript(l)
                l.update(selected_audio={'path':str(path),'stream_index':index,'channel':channel},sync_confirmed=False,input_version=l['input_version']+1)
                l.pop('audio_confirmation',None)
            elif action=='instructor':
                name=str(p.get('name','')).strip();unit=str(p.get('unit','')).strip();title=str(p.get('title','')).strip()
                if p.get('verified') and not name:raise ValueError('确认讲师资料前需要姓名')
                if len(name)>30 or len(unit)>60 or len(title)>30:raise ValueError('讲师资料过长')
                scope=p.get('scope','project')
                if scope not in {'project','lesson'} or (scope=='lesson' and not l):raise ValueError('讲师资料归属无效')
                affected=[l] if scope=='lesson' else d['lessons']
                if any(s.get('locked') and s['plan'].get('namebar',{}).get('required') for x in affected for s in x['scenes']):raise ValueError('讲师资料影响已锁定开场，请先解锁')
                (l if scope=='lesson' else d)['instructor']={'name':name,'unit':unit,'title':title,'verified':bool(p.get('verified'))}
                bar=d['shared'].get('namebar')
                if d.get('workflow_version')==2 and p.get('namebar_verified'):
                    raise ValueError('带老师姓名的人名条属于各老师专属，请上传到本课素材的「老师专属人名条」，不要放入项目公共素材')
                if bar:
                    bar['contains_name_verified']=False if d.get('workflow_version')==2 else bool(p.get('namebar_verified'))
                    if bar['contains_name_verified']:
                        from production_backgrounds import motion
                        from production_namebars import prepare_preview
                        if motion(bar['path']) and (not bar.get('motion') or not Path(bar['motion']['poster']['path']).is_file()):
                            bar['motion']=prepare_preview(bar['path'],self.store.folder(pid)/'namebar-previews')
                from production_render import _namebar
                for x in affected:
                    for s in x['scenes']:
                        if s['plan'].get('namebar',{}).get('required'):
                            _namebar(d,s['plan']);s['approval']=None;x['design_approval']=None;reset_sample(x)
            elif action=='sync_confirm':
                if not l.get('selected_audio'):raise ValueError('先选择主收音')
                offset=float(p.get('offset',l.get('av_offset',0)))
                if not math.isfinite(offset) or abs(offset)>3600:raise ValueError('偏移时间无效')
                if audio_confirmed(l) and offset==l.get('av_offset',0):
                    if not l.get('audio_confirmation'):record_audio_confirmation(l)
                    return
                if abs(offset-l.get('av_offset',0))>.000001:
                    invalidate([l],composition=True);reset_transcript(l)
                l['av_offset']=offset
                record_audio_confirmation(l)
                l['input_version']+=1
            elif action=='add_manual_cut' or (action=='cuts_confirm' and p.get('workspace_batch') is True):
                if not l or not l['assets'].get('main_video'):raise ValueError('请先关联正机位原片')
                if type(p.get('expected_revision')) is not int:raise ValueError('请刷新课节后再添加删剪')
                from production_media import probe
                main=self.store.owned_path(pid,l['assets']['main_video']['path'])
                duration=probe(main)['duration']
                ranges=p.get('ranges') if 'ranges' in p else [{'start':p.get('start'),'end':p.get('end')}]
                batch=action=='cuts_confirm'
                minimum=0 if batch else 1
                if not isinstance(ranges,list) or not minimum<=len(ranges)<=100 or any(not isinstance(r,dict) for r in ranges):
                    raise ValueError('请选择 1 至 100 段有效删剪区间')
                for r in ranges:
                    start,end=r.get('start'),r.get('end')
                    if any(type(v) not in (int,float) or not math.isfinite(v) for v in (start,end)) or not 0<=start<end or round(end*30)<=round(start*30):
                        raise ValueError('终点须晚于起点至少一帧，请重新标记')
                timebase=p.get('timebase','source')
                groups=[]
                if timebase=='rough':
                    from production_render import rounded_kept_spans
                    preview=l.get('rough_audio') or {}
                    if not rough_audio_current(l) or p.get('preview_signature')!=preview.get('signature'):
                        raise ValueError('粗剪试听已更新，请重新生成或刷新后再标记')
                    if p.get('preview_kind')=='video':
                        video=l.get('rough_video') or {}
                        if video.get('signature')!=preview['signature'] or not Path(video.get('path','')).is_file():
                            raise ValueError('粗剪视频已更新，请刷新后再标记')
                    kept=rounded_kept_spans(duration,l['cuts'])
                    for r in ranges:
                        in_frame,out_frame=round(r['start']*30),round(r['end']*30)
                        cursor=0;mapped=[]
                        for a,b in kept:
                            a,b=round(a*30),round(b*30)
                            lo,hi=max(cursor,in_frame),min(cursor+b-a,out_frame)
                            if hi>lo:mapped.append(((a+lo-cursor)/30,(a+hi-cursor)/30))
                            cursor+=b-a
                        if out_frame>cursor or not mapped:
                            raise ValueError('请选择粗剪音轨内至少一帧的区间')
                        groups.append(mapped)
                elif timebase=='source':
                    for r in ranges:
                        start,end=r['start'],r['end']
                        if end>duration or end-start<1/30:
                            raise ValueError('请标记原片内至少一帧的有效区间')
                        groups.append([(start,end)])
                else:raise ValueError('未知的删剪时间基准')
                reason=('从粗剪视频标记' if p.get('preview_kind')=='video' else '从粗剪试听标记') if timebase=='rough' else '手动标记'
                if batch or p.get('apply_immediately') is True:
                    if batch and not isinstance(p.get('selected_suggestions',[]),list):
                        raise ValueError('删剪建议已更新，请刷新后核对')
                    require_main_audio(l)
                    apply_cut_batch(l,groups,duration,reason,selection=p.get('selected_suggestions',[]) if batch else None)
                    if batch:l.update(cut_reviewed=True,rough_audio_required=True)
                else:
                    rows=l.setdefault('manual_cut_suggestions',[])
                    known=[*rows,*l['cuts'],*(l.get('cut_candidates') or [])]
                    additions=[]
                    for group in groups:
                        for a,b in group:
                            if any(abs(c['start']-a)<.001 and abs(c['end']-b)<.001 for c in known+additions):continue
                            additions.append({'id':uid(),'start':a,'end':b,'reason':reason,
                                              'source':'manual','enabled':False,'reviewed':False})
                    if not additions:raise ValueError('这段区间已在删剪清单里')
                    rows.extend(additions)
            elif action=='undo_cut_batch':
                undo_cut_batch(l,p.get('batch_id'))
            elif action=='cut':
                if any(s.get('locked') for s in l['scenes']):raise ValueError('撤销或改变删剪影响已锁定画面，请先解锁')
                ids=p.get('cut_ids',[p.get('cut_id')])
                if not isinstance(ids,list) or not ids or any(not isinstance(key,str) for key in ids):raise ValueError('请选择有效的删剪区间')
                rows=[c for c in l['cuts'] if c['id'] in ids]
                if len(rows)!=len(set(ids)) or any((c['start'],c['end'])!=(rows[0]['start'],rows[0]['end']) for c in rows):
                    raise ValueError('删剪记录已变化，请刷新后再试')
                for c in rows:c.update(enabled=bool(p['enabled']),status='user_selected')
                l['input_version']+=1;l['cut_reviewed']=False
                l['composition']=None;l['source_srt']=None;l['design_approval']=None
            elif action=='cuts_confirm':
                require_main_audio(l)
                if not l['assets'].get('main_video'):raise ValueError('请先关联正机位')
                if 'selected_suggestions' in p:
                    selected=p['selected_suggestions']
                    sources=[*(l.get('cut_candidates') or []),*l.get('manual_cut_suggestions',[])]
                    suggestions={c['id']:c for c in sources if not c.get('reviewed')}
                    if not isinstance(selected,list) or any(not isinstance(i,str) or i not in suggestions for i in selected):
                        raise ValueError('删剪建议已更新，请刷新后核对')
                    existing={(c['start'],c['end']) for c in l['cuts']}
                    additions=[]
                    for key in dict.fromkeys(selected):
                        c=suggestions[key];span=(c['start'],c['end'])
                        if span in existing:continue
                        existing.add(span)
                        additions.append({**c,'id':uid(),'enabled':True,'status':'user_selected'})
                    if additions:
                        from production_media import kept_spans,probe
                        main=self.store.owned_path(pid,l['assets']['main_video']['path'])
                        kept_spans(probe(main)['duration'],[*l['cuts'],*additions])
                        if any(s.get('locked') for s in l['scenes']):raise ValueError('删剪变更影响锁定画面，请先解锁')
                        l['cuts'].extend(additions)
                        l.update(input_version=l['input_version']+1,composition=None,source_srt=None,design_approval=None)
                        reset_sample(l)
                    for c in suggestions.values():
                        if c.get('source')!='manual' or c['id'] in selected:c['reviewed']=True
                l.update(cut_reviewed=True,rough_audio_required=True)
            elif action=='adopt_cut':
                if any(s.get('locked') for s in l['scenes']):raise ValueError('删剪变更影响锁定画面，请先解锁')
                candidate=next(c for c in l.get('cut_candidates',[]) if c['id']==p['cut_id']);l['cuts'].append({**candidate,'id':uid(),'enabled':bool(p.get('enabled',True)),'status':'user_selected'});l['cut_reviewed']=False;l['input_version']+=1;l['composition']=None;l['design_approval']=None
                l['source_srt']=None
            elif action=='reapply_typography':
                from production_pipeline import typography_plan
                for s in l['scenes']:
                    if s.get('locked'):raise ValueError('应用字号影响锁定画面，请先解锁')
                    plan=s['plan'];plan['blockers']=[b for b in plan['blockers'] if not b.startswith('P11')]
                    s['plan']=typography_plan(plan,d['typography']);s['approval']=None
                l['design_approval']=None
            elif action=='keying':
                color=str(p.get('color',''))
                if not re.fullmatch('0x[0-9a-fA-F]{6}',color):raise ValueError('色键颜色格式为0x加六位颜色')
                similarity=float(p.get('similarity',.16));blend=float(p.get('blend',.07))
                if not 0<=similarity<=1 or not 0<=blend<=1:raise ValueError('抠像参数范围0至1')
                invalidate([l] if l else d['lessons'],composition=True)
                cfg={**(l.get('keying',{}) if l else d.get('keying',{})),'color':color,'similarity':similarity,'blend':blend,'x':float(p.get('x',0)),'y':float(p.get('y',0))}
                cfg['scale']=float(p.get('scale',cfg.get('scale',1)))
                if any(not math.isfinite(cfg[k]) for k in ('x','y','scale')) or not .2<=cfg['scale']<=2:raise ValueError('人物大小倍数须在0.2至2之间，位置须为有效数值')
                if 'method' in p:
                    if p['method'] not in ('colorkey','chromakey'):raise ValueError('抠像方式无效')
                    cfg['method']=p['method']
                if 'crop' in p:
                    crop=p['crop']
                    if crop is None:cfg.pop('crop',None)
                    elif not isinstance(crop,list) or len(crop)!=4 or any(type(v) is not int for v in crop) or min(crop[:2])<0 or min(crop[2:])<4:
                        raise ValueError('裁边需要有效的 x,y,宽,高')
                    else:cfg['crop']=crop
                if l:
                    main=(l.get('assets') or {}).get('main_video') or {}
                    l['keying_source']=main.get('fingerprint') or main.get('path')
                    l['keying']=cfg;l['input_version']+=1;l.pop('key_preview',None)
                else:
                    raise ValueError('请在本次课节的讲师素材上确认色键')
            elif action in {'edit','edit_layer','confirm_visual_change','approve_scene','lock','unlock','undo','restore_history','natural','relayout_scene','confirm_skill_layout'}:
                s=next((s for s in l['scenes'] if s['id']==p['scene_id']),None)
                if not s:raise ValueError('分镜不存在')
                if (action in {'edit_layer','undo','restore_history','confirm_visual_change'} and s['plan'].get('mode')=='layered'
                        and l.get('storyboard_rework')):
                    raise ValueError('当前有退改重算任务，请先取消退改或等待新版回传后再手动调整')
                if (action in {'approve_scene','lock','relayout_scene'} or action=='natural' and 'expected_signature' in p) and p.get('expected_signature')!=scene_signature(s):raise ValueError('当前画面已有变化，请刷新并查看最新画面')
                if action=='unlock':s['locked']=False;return
                if s.get('locked') and action!='lock':raise ValueError('该画面已锁定，请先解锁')
                if action=='lock':
                    if s.get('approval')!=scene_signature(s):raise ValueError('先通过当前画面再锁定')
                    s['locked']=True;return
                if action=='confirm_visual_change':
                    from production_storyboard_job import confirm_visual_change
                    confirm_visual_change(self.store,d,l,s,p)
                    return
                if action=='edit_layer':
                    if s['plan'].get('mode')!='layered':raise ValueError('这张画面不是自由图层稿')
                    from production_layered_design import apply_edit,sync_storyboard_manual_edit
                    apply_edit(self.store,d,l,s,p)
                    sync_storyboard_manual_edit(self.store,d,l,s,p.get('label') if isinstance(p.get('label'),str) else '修改可编辑图层')
                    return
                layered=s['plan'].get('mode')=='layered'
                if layered and action not in {'undo','restore_history','approve_scene'}:
                    raise ValueError('请在可编辑图层面板调整当前画面')
                if action=='approve_scene':
                    from production_storyboard_job import require_current
                    require_current(self.store,d,l,scene_id=s['id'])
                    from production_pipeline import validate_scene
                    if layered:
                        from production_layered_design import validate_scene_deterministic
                        issues=validate_scene_deterministic(d,l,s)
                    else:
                        issues=validate_scene(d,s,explain_image=True)
                    if issues:raise ValueError('；'.join(issues))
                    if layered:
                        from production_layered_design import refresh_layer_previews
                        refresh_layer_previews(self.store,d,l,[s])
                    s['approval']=scene_signature(s);return
                if action=='undo':
                    if not s.get('history'):raise ValueError('没有可撤销的记录')
                    previous=s['history'][-1];history=s['history'];edit_log=list(s.get('edit_log') or [])
                    if layered:
                        from production_layered_design import check_layer_restore
                        check_layer_restore(d,l,s,previous)
                    s.clear();s.update(copy.deepcopy(previous));s['history']=history[:-1];s['edit_log']=edit_log[:-1];s['approval']=None
                    if layered:
                        from production_layered_design import refresh_layer_previews,sync_storyboard_manual_edit
                        refresh_layer_previews(self.store,d,l,[s])
                        l['design_approval']=None
                        sync_storyboard_manual_edit(self.store,d,l,s,'撤销图层修改')
                        return
                    if s['plan'].get('namebar',{}).get('video') or d['shared'].get('namebar',{}).get('motion'):
                        from production_render import _namebar
                        _namebar(d,s['plan'],self.store.folder(pid)/'namebar-previews')
                    if 'font_roles' in d:
                        from course_fonts import font_signature,using_project_font
                        from production_pipeline import typography_plan
                        with using_project_font(d):
                            if s['plan'].get('font_signature')!=font_signature():
                                s['plan']=typography_plan(s['plan'],d['typography'])
                    return
                if action=='restore_history':
                    hist=s.get('history') or []
                    try:index=int(p.get('index'))
                    except (TypeError,ValueError):raise ValueError('请选择有效的历史步骤')
                    if index<0 or index>len(hist):raise ValueError('历史步骤越界')
                    if index==len(hist):return
                    target=copy.deepcopy(hist[index])
                    if layered:
                        from production_layered_design import check_layer_restore,refresh_layer_previews,sync_storyboard_manual_edit
                        check_layer_restore(d,l,s,target)
                        hist.append(copy.deepcopy({k:v for k,v in s.items() if k not in ('history','edit_log')}))
                        s.setdefault('edit_log',[]).append({'at':now(),'label':'恢复旧版图层'})
                        s['plan']=target['plan']
                        s['approval']=l['design_approval']=None
                        refresh_layer_previews(self.store,d,l,[s])
                        sync_storyboard_manual_edit(self.store,d,l,s,'恢复旧版图层')
                        return
                    new_hist=hist[:index];new_log=list(s.get('edit_log') or [])[:index]
                    s.clear();s.update(target);s['history']=new_hist;s['edit_log']=new_log;s['approval']=None;l['design_approval']=None
                    if s['plan'].get('namebar',{}).get('video') or d['shared'].get('namebar',{}).get('motion'):
                        from production_render import _namebar
                        _namebar(d,s['plan'],self.store.folder(pid)/'namebar-previews')
                    return
                if action=='confirm_skill_layout':
                    if p.get('expected_signature')!=scene_signature(s):raise ValueError('当前画面已有变化，请查看最新排版再确认')
                    audit=s['plan'].get('design_skills')
                    if not audit:raise ValueError('当前画面尚无技能检查记录')
                    s.setdefault('history',[]).append(copy.deepcopy({k:v for k,v in s.items() if k!='history'}))
                    audit.update(human_layout_confirmed_at=now(),status='user_checked',reason='用户已核对本段排版；仍需本段设计审核')
                    s['plan']['blockers']=[b for b in s['plan']['blockers'] if not b.startswith('技能')];s['approval']=None;l['design_approval']=None;return
                patch=p.get('patch',{});layout_options=set()
                if action in {'natural','relayout_scene'}:
                    from production_scene_layout import feedback_options
                    if action=='relayout_scene':
                        layout_options={'reflow'}
                    else:
                        instruction=str(p.get('instruction','')).strip()
                        if not instruction or len(instruction)>2000:raise ValueError('请输入两千字以内的修改意见')
                        layout_options=feedback_options(instruction)
                if action=='natural':
                    from production_pipeline import parse_instruction
                    if not layout_options:patch=parse_instruction(instruction,s,p.get('selected_ids'))
                history=copy.deepcopy({k:v for k,v in s.items() if k not in ('history','edit_log')});s.setdefault('history',[]).append(history)
                label='重新排版' if layout_options else '修改画面'
                if not layout_options:
                    patch_keys=set((p.get('patch') or {}).keys())
                    if 'text_style' in patch_keys:
                        st=(p.get('patch') or {}).get('text_style') or {}
                        if 'font_size' in st or 'font_size_delta' in st:label='调整字号'
                        elif 'text_align' in st:label='文字对齐'
                        elif 'color' in st:label='改字色'
                        elif 'letter_spacing' in st or 'letter_spacing_delta' in st:label='字间距'
                        elif 'line_height' in st or 'line_height_delta' in st:label='行距'
                        else:label='文字样式'
                    elif 'group' in patch_keys:
                        op=((p.get('patch') or {}).get('group') or {}).get('operation')
                        label={'move':'移动文字','left':'左对齐框','center':'水平居中框','right':'右对齐框','top':'顶部齐框','middle':'垂直居中框','bottom':'底部齐框','distribute':'等距分布'}.get(op,'段落调整')
                    elif 'text' in patch_keys:label='改字'
                    elif 'node' in patch_keys:label='调整文字框'
                    elif 'image' in patch_keys:label='调整配图'
                s.setdefault('edit_log',[]).append({'label':label,'at':now()})
                if layout_options:
                    from production_scene_layout import refine
                    s['plan']=refine(d,l,s,layout_options,self.store.folder(pid)/'design-media'/'ppt-contrast')
                    s.setdefault('manual_edits',{})['layout']=True
                else:
                    from production_pipeline import edit_scene
                    edit_scene(d,s,patch)
                s['approval']=None;l['design_approval']=None
                if s['plan'].get('design_skills'):
                    audit=s['plan']['design_skills'];audit.update(status='manual_after_skills',reason='生成后已有人工调整，候选截图为上次技能生成记录');audit.pop('human_layout_confirmed_at',None)
                if any(key in patch for key in ('node','image','group','text_style','text')):s.setdefault('manual_edits',{})['layout']=True
                layout=s['plan'].get('layout') or {}
                if s['plan']['mode'] in {'side','full'} and layout.get('kind')=='ppt_editable_objects' and layout.get('nodes') and len(s['plan'].get('reveal_timing',{}).get('items',[]))!=len(layout['nodes']):
                    from rule_execution import anchor_layout_nodes
                    s['plan']['reveal_timing']=anchor_layout_nodes(s['plan']['scene'],l['words'],layout['nodes'])
                elif s['plan']['mode'] in {'side','full'} and not s['plan'].get('ppt_layout') and len(s['plan'].get('reveal_timing',{}).get('items',[]))!=len(s['plan']['scene']['points']):
                    from rule_execution import anchor_points
                    s['plan']['reveal_timing']=anchor_points(s['plan']['scene'],l['words'])
                    if s['plan']['reveal_timing']['unmatched_count']:s['plan']['blockers'].append('部分要点未找到口播锚点，请核对出现时机')
            elif action=='edit_word':
                index=int(p['word_index']);word=l['words'][index];value=str(p['value']).strip()
                if not value or len(value)>40:raise ValueError('字词校订须为一至四十字')
                affected=[s for s in l['scenes'] if s['plan']['scene']['start']<=word['start']<s['plan']['scene']['end']]
                if any(s.get('locked') for s in affected):raise ValueError('校订影响锁定画面，请先解锁对应段')
                l.setdefault('word_corrections',[]).append({'word_index':index,'source_start':word.get('source_start',word['start']),'before':word.get('display',word['text']),'after':value,'at':now(),'explicit_user_edit':True});word['display']=value
                for w in l.get('source_words',[]):
                    if abs(w['start']-word.get('source_start',word['start']))<.001 and w['text']==word['text']:w['display']=value
                l['source_srt']=None;l['design_approval']=None;l['input_version']+=1
                if (l.get('documents') or {}).get('script'):
                    from production_pipeline import recompute_script_differences
                    recompute_script_differences(l)
                for s in affected:s['approval']=None
            elif action=='defect_review':
                row=next(r for r in l.get('defect_candidates',[]) if r['id']==p['candidate_id']);row.update(reviewed=True,enabled=p.get('choice')=='cover')
                l['input_version']+=1
                for s in l['scenes']:
                    if row['id'] not in s['plan'].get('defect_candidate_ids',[]):continue
                    if s.get('locked'):raise ValueError('异常覆盖影响已锁定画面，请先解锁')
                    s['plan']['blockers']=[b for b in s['plan']['blockers'] if b!='人物异常候选 '+row['id']+' 待核对']
                    if not row['enabled']:s['plan']['blockers'].append('已取消人物异常覆盖，请重新生成本段')
                    s['approval']=None;l['design_approval']=None
            elif action=='confirm_content':
                s=next(s for s in l['scenes'] if s['id']==p['scene_id'])
                if s.get('locked'):raise ValueError('先解锁本段画面')
                s.setdefault('history',[]).append(copy.deepcopy({k:v for k,v in s.items() if k!='history'}))
                s['plan']['blockers']=[b for b in s['plan']['blockers'] if not any(t in b for t in ['模型引用不符','语义判断待核','要点提炼未通过引用检查'])]
                s['content_checked_by_user']=now();s['approval']=None
            elif action=='set_figure':
                s=next(s for s in l['scenes'] if s['id']==p['scene_id'])
                if s.get('locked'):raise ValueError('先解锁本段画面')
                path=self.store.owned_path(pid,p['path'])
                if path.suffix.lower() not in {'.png','.jpg','.jpeg','.webp','.bmp','.svg'} or not path.is_file():raise ValueError('请选择实际图片或SVG图表')
                artifact=next((a for a in l['artifacts'] if a.get('path')==str(path)),None)
                if artifact and artifact.get('figure_typography') and s['plan']['mode']!='full':raise ValueError('图表按全屏样片字号绘制，请先切换本段为全屏')
                s.setdefault('history',[]).append(copy.deepcopy({k:v for k,v in s.items() if k!='history'}))
                key=digest(str(path))[:16];d.setdefault('resources',{})[key]=str(path);plan=s['plan'];plan.update(figure_path=str(path));plan['scene']['figure']=str(path);plan.setdefault('asset_urls',{})['figure']='/api/production-media/'+pid+'/'+key
                plan.pop('formula',None);plan.pop('figure_missing',None);plan['blockers']=[b for b in plan['blockers'] if not b.startswith('本段配图缺失')]
                plan['figure_identity']=fingerprint(path);plan.pop('figure_typography',None)
                if artifact and artifact.get('figure_typography'):
                    plan['figure_typography']=artifact['figure_typography']
                if not plan['layout'].get('image'):
                    from production_visual_profile import record_fallback
                    box=plan['layout']['box']
                    image={**box,'w':max(1,round(box['w']/2))}
                    plan['layout']['image']=record_fallback(plan,'image.box',image,'新增图片尚未确认位置')
                    plan['blockers'].append('新增配图，请调整正文与图片避免互挡')
                s['approval']=None;l['design_approval']=None
            elif action=='merge_design_pages':
                if type(p.get('expected_revision')) is not int:raise ValueError('请刷新项目后合并')
                from production_review import merge_scenes
                merge_scenes(l,p.get('scene_ids'))
            elif action in {'approve_design','approve_all_scenes'}:
                if p.get('expected_design_signature')!=current_design_signature(l):raise ValueError('整条设计稿已有变化，请查看最新版本后再确认')
                if action=='approve_all_scenes':
                    if (l.get('layered_design') or {}).get('storyboard_review'):
                        raise ValueError('请逐幕通过当前画面，再确认整课设计稿')
                    if type(p.get('expected_revision')) is not int:raise ValueError('请刷新项目后确认整课')
                    for s in l['scenes']:
                        if s.get('locked') and s.get('approval')!=scene_signature(s):raise ValueError('存在待审的锁定画面，请先解锁')
                        s['approval']=scene_signature(s)
                self.check_gate(d,l,'design')
                from production_layered_design import refresh_layer_previews
                refresh_layer_previews(self.store,d,l,l['scenes'])
                l['design_approval']={'signature':current_design_signature(l),'at':now()}
                if l.get('layered_design'):
                    l['stage']='premiere'
            elif action=='approve_sample':
                self.check_gate(d,l,'sample');artifact=current_artifact(d,l,'sample')
                if not artifact:raise ValueError('没有当前设计版本的样片')
                if p.get('artifact_id')!=artifact['id']:raise ValueError('样片版本已有变化，请播放当前样片后再确认')
                l['sample_approval']={'artifact_id':artifact['id'],'style_version':d['style_version'],'at':now()}
            elif action=='style':
                if any(s.get('locked') for lesson in d['lessons'] for s in lesson['scenes']):raise ValueError('更换整套风格影响锁定画面，请先解锁')
                d['style_version']+=1
                for lesson in d['lessons']:
                    reset_sample(lesson);lesson['design_approval']=None
                    for s in lesson['scenes']:s['approval']=None
            elif action=='settings':
                if 'budget' in p:d['budget']=validate_budget(p['budget'])
                if l and 'lesson_budget' in p:l['budget']=validate_budget(p['lesson_budget'])
                prior=d['output'].copy()
                if 'fps' in p:
                    from production_premiere_layers import validate_fps
                    d['output']['fps']=validate_fps(p['fps'])
                    if 'fps_confirmed' in p and type(p['fps_confirmed']) is not bool:raise ValueError('fps_confirmed 必须为布尔值')
                    d['output']['fps_confirmed']=p.get('fps_confirmed') is not False
                elif 'fps_confirmed' in p:
                    from production_premiere_layers import validate_fps
                    validate_fps(d['output'].get('fps'))
                    if type(p['fps_confirmed']) is not bool:raise ValueError('fps_confirmed 必须为布尔值')
                    d['output']['fps_confirmed']=p['fps_confirmed']
                for k in ('burn_subtitles','subtitle_y','denoise','loudness','music_gain'):
                    if k in p:d['output'][k]=p[k]
                if not 0<=int(d['output']['subtitle_y'])<=1030:raise ValueError('字幕位置须在画面内')
                if prior!=d['output']:
                    for lesson in d['lessons']:reset_sample(lesson)
            elif action=='reconcile_call':
                record=next(c for c in d['calls'] if c['id']==p['call_id']);record['actual']=validate_budget(p['actual'])
                if record['actual'] is None:raise ValueError('请填写账单实际费用，可为零')
                record.update(status='reconciled',invoice_verified=True)
            elif action=='typography':
                if not isinstance(p.get('roles'),dict):raise ValueError('请提供项目字号')
                roles=dict(p['roles'])
                if d.get('workflow_version')==2:
                    for mode in ('side','full'):
                        body=roles.get(mode+'.body')
                        if body is not None:
                            for role in ('label','caption'):roles.setdefault(mode+'.'+role,body)
                needed={'side.title','side.body','side.label','side.caption','full.title','full.body','full.label','full.caption'}
                extra={'subtitle','namebar.name','namebar.detail','chart.title','chart.label','chart.value','chart.source'}
                if not needed.issubset(roles) or not set(roles).issubset(needed|extra) or any(not isinstance(v,(int,float)) or not math.isfinite(v) or not 10<=v<=160 for v in roles.values()):raise ValueError('请提供侧板/全屏的标题、正文、小标题和图注字号')
                if p.get('confirmed') is not True:raise ValueError('请核对并明确确认字号基准')
                sample=d['shared'].get('sample')
                measurement_source=p.get('measurement_source')
                if measurement_source is not None:
                    # Older pages can echo the generated preview link along with the source identity.
                    if isinstance(measurement_source,dict):
                        measurement_source={k:v for k,v in measurement_source.items() if k!='path_url'}
                    if not sample or not sample.get('fingerprint') or sample['fingerprint']!=measurement_source:
                        raise ValueError('当前项目样片与测量来源不同，请重新核对')
                if not sample and not p.get('basis'):raise ValueError('没有项目样片时，请说明所选风格的字号基准来源')
                if any(s.get('locked') for lesson in d['lessons'] for s in lesson['scenes']):raise ValueError('字号基准变更影响已锁定画面，请先解锁')
                if d['typography'].get('confirmed') and d['typography'].get('roles')==roles:return
                d['typography']={'roles':roles,'confirmed':True,'status':'confirmed','basis':p.get('basis','用户确认样片对应层级字号'),'source':sample,'confirmed_at':now(),'original_project_values_known':False if p.get('measurement_source') else None}
                from production_pipeline import typography_plan
                for lesson in d['lessons']:
                    reset_sample(lesson);lesson['design_approval']=None
                    for s in lesson['scenes']:
                        s['plan']=typography_plan(s['plan'],d['typography']);s['approval']=None
            elif action=='region':
                from production_visual_profile import box_values
                try:
                    box=box_values(p.get('box') or {},'文字区域',min_size=30)
                except ValueError as exc:
                    raise ValueError('文字区域请填写有效的位置和尺寸') from exc
                if p['role'] not in {'side','full'}:raise ValueError('文字区域类型无效')
                invalidate(d['lessons']);d['regions'][p['role']]={**box,'confirmed':True}
                from production_pipeline import typography_plan
                for x in d['lessons']:
                    for s in x['scenes']:
                        layout=s['plan'].get('layout')
                        if s['plan']['mode']!=p['role'] or not layout:continue
                        old=layout['box'];sx=box['w']/old['w'];sy=box['h']/old['h']
                        for n in layout['nodes']:n.update(x=box['x']+(n['x']-old['x'])*sx,y=box['y']+(n['y']-old['y'])*sy,w=n['w']*sx)
                        if layout.get('image'):
                            n=layout['image'];n.update(x=box['x']+(n['x']-old['x'])*sx,y=box['y']+(n['y']-old['y'])*sy,w=n['w']*sx,h=n['h']*sy)
                        layout['box']=box;s['plan']=typography_plan(s['plan'],d['typography'])
            else:raise ValueError('未支持的项目操作')
            if action in ('asset','manage_asset') and d.get('stinger_pacing'):
                from production_nle import pacing_matches_sample
                if not pacing_matches_sample(d):
                    d['stinger_pacing'].update(confirmed=False,stale=True)
        try:
            result=self.store.mutate(pid,action,mutate,p.get('expected_revision'))
        except ValueError as error:
            if lid and action in {'edit_layer','approve_scene','approve_design','approve_all_scenes','relayout_scene'}:
                from production_design_history import record_failure
                with self.store.client_operation(None, None), suppress(ValueError,OSError,KeyError):
                    record_failure(self.store,pid,lid,'review_design_check_failed',error)
            raise
        if action in {'cuts_confirm','undo_cut_batch'} or action=='add_manual_cut' and p.get('apply_immediately') is True:
            with self.lock:
                self._complete_rough_queue(pid,lid,requested=True)
        return result

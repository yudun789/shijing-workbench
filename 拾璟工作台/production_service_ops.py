"""Batch edits and multi-lesson operations shared by the production service."""
import copy
from pathlib import Path

from atomic_json import read as read_json
from decision_engine import digest
from production_delivery_index import KINDS, delivery_keys, load_index, sync_project_deliveries
from production_store import uid
from production_workflow import reset_sample, rough_audio_signature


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


class ProductionOperations:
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

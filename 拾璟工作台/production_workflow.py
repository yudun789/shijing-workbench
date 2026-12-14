"""Current, per-lesson milestones for guided production."""
from pathlib import Path
from decision_engine import digest
from production_store import current_design_signature,now,scene_signature

REQUIRED_MATERIALS={'intro':'片头','outro':'片尾','person_background':'人物背景板','side':'侧板','full':'全屏底板'}

def recording_groups(lesson):
    return [g for g in lesson.get('recordings',[]) if g.get('id') and g.get('main')]

def audio_identity(source):
    audio=source.get('selected_audio') or {}
    main=source.get('main') or (source.get('assets',{}).get('main_video') or {}).get('path')
    return {**{key:audio.get(key) for key in ('path','stream_index','channel')},
            'main':main,'offset':source.get('av_offset',0)}

def audio_confirmed(source):
    identity=audio_identity(source)
    if not (source.get('sync_confirmed') is True and identity['path'] and
            type(identity['stream_index']) is int and identity['channel'] in {'stereo','left','right'}):
        return False
    record=source.get('audio_confirmation')
    # Older projects recorded the selected track and explicit sync flag together.
    return record is None or record.get('source')==identity

def record_audio_confirmation(source):
    source['sync_confirmed']=True
    source['audio_confirmation']={'source':audio_identity(source),'at':now()}

def main_audio_ready(lesson):
    if not lesson or not audio_confirmed(lesson):
        return False
    groups=recording_groups(lesson)
    return not groups or (bool(lesson.get('recording_map')) and all(audio_confirmed(g) for g in groups))

def require_main_audio(lesson):
    if not main_audio_ready(lesson):
        raise ValueError('请到「剪辑与文稿」试听并选择主收音，核对音画同步后确认；多段录制需逐段确认并合并')

def material_checklist(project,lesson):
    from production_namebars import resolve_namebar_spec
    shared=project['shared'];spec=resolve_namebar_spec(project,lesson)
    missing=[label for role,label in REQUIRED_MATERIALS.items() if not shared.get(role)]
    main=bool(lesson.get('assets',{}).get('main_video') or recording_groups(lesson))
    named=spec['status']=='ready'
    # Older imported productions can have their own recorded opening review.
    legacy=lesson.get('workflow_started') is None and bool(lesson.get('composition') or lesson.get('scenes'))
    return {'missing_shared':missing,'main':main,'namebar':named or legacy}

def materials_ready(checks):
    return not checks['missing_shared'] and checks['main']

def data_disk_free_gb(store):
    from shutil import disk_usage
    if store is not None:
        try:
            return disk_usage(store.directory).free / 1024**3
        except OSError:
            pass
    return None


def lesson_readiness_preflight(project, lesson, store=None, *, quota_snapshot=None,
                               encoder_status=None, disk_free_gb=None):
    '''Describe local prerequisites without invoking a model, probing media or changing workflow gates.'''
    from production_agent_flow import require_sample_typography
    from production_agent_keying import ready as keying_ready
    from production_background_variants import keying_settings
    from production_media import fingerprint
    from production_namebars import resolve_namebar_spec
    from production_premiere_layers import resolve_project_fps
    from production_storyboard_p1 import style_identity
    from production_template_library import project_library

    groups = []
    counts = dict(ready=0, needs_confirm=0, blocked=0)
    blocked = set()
    items = []

    def check(key, label, ready, detail, target, *steps, severity='blocked', success='已就绪'):
        status = 'ready' if ready else severity
        counts[status] += 1
        if status == 'blocked':
            blocked.update(steps)
        items.append(dict(key=key, label=label, status=status, detail=success if ready else detail,
                          target=target, blocks_steps=[] if ready else list(steps)))

    def finish(key, title):
        issues = [item for item in items if item['status'] != 'ready']
        status = 'blocked' if any(item['status'] == 'blocked' for item in issues) else (
            'needs_confirm' if issues else 'ready')
        groups.append(dict(id=key, title=title, status=status, items=items.copy(),
                           summary='、'.join(item['label'] for item in issues) or '全部就绪'))
        items.clear()

    shared = project.get('shared') or {}
    missing = [title for key, title in REQUIRED_MATERIALS.items() if not shared.get(key)]
    check('packaging', '共享包装', not missing, '缺少' + '、'.join(missing), 'materials',
          'render_layers', 'premiere_produce')
    check('main_video', '主视频', (lesson.get('assets') or {}).get('main_video') or recording_groups(lesson),
          '请导入主机位视频', 'materials', 'cuts', 'plan_anchors')
    check('main_audio', '主收音与同步', main_audio_ready(lesson), '请试听主收音并确认同步偏移',
          'cuts', 'transcribe', 'rough_audio', 'plan_anchors')
    try:
        fps = resolve_project_fps(project, require_confirmed=True)
    except ValueError:
        fps = None
    check('fps', '输出帧率', fps, '生成工程前请确认本次帧率', 'output', 'premiere_produce',
          severity='needs_confirm', success=f'{fps} fps，出工程前再次确认')
    finish('materials_audio', '素材与声音')

    roles = document_roles(lesson)
    docs = lesson.get('documents') or {}
    for key, label in [('script', '文稿'), ('ppt', 'PPT')]:
        parsed = (key in docs and lesson.get('documents_ready') is not False) if docs else documents_ready(lesson)
        check(key, label, key not in roles or parsed, '已导入，解析待完成',
              'cuts', 'plan_anchors', success='已解析' if key in roles else '未提供，可选')
    check('script_diff', '口播差异', not lesson.get('script_diff_dirty') or ('script' not in roles and 'script' not in docs),
          '口播或文稿已变化，请重算差异', 'cuts', 'script_diff', severity='needs_confirm')
    finish('script_docs', '脚本与课件')

    try:
        require_sample_typography(project)
        typography = True
    except (ValueError, KeyError):
        typography = False
    check('typography', '字号基准', typography, '请确认当前样片字号', 'project_rules',
          'layout_image_plan', severity='needs_confirm')
    check('namebar', '讲师人名条', resolve_namebar_spec(project, lesson)['status'] == 'ready',
          '请补齐人名条或核对讲师姓名', 'materials', 'render_layers', severity='needs_confirm')
    keyed = keying_ready(project, lesson) if lesson.get('agent_keying') else bool(keying_settings(project, lesson))
    check('keying', '抠像参数', keyed, '请核对当前主视频的抠像参数', 'design',
          'render_layers', severity='needs_confirm')
    library = project.get('template_library')
    if library is None and store is not None and hasattr(store, 'folder'):
        library = project_library(store, project['id'])
    skin = (library or {}).get('approved_skin') if library is not None else project.get('approved_skin')
    try:
        style_identity(skin)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        check('skin', '项目皮肤与配图', False, str(exc) if isinstance(exc, ValueError) else '项目皮肤资料不完整',
              'project_skin', 'layout_image_plan', 'generate_images')
    else:
        check('skin', '项目皮肤与配图', True, '', 'project_skin', success=skin['image_style'])
    finish('design_lecturer', '设计与讲师')

    sample = shared.get('sample_project') or {}
    try:
        path = Path(sample.get('path') or '')
        current = path.is_file() and fingerprint(path) == sample.get('fingerprint')
    except (OSError, ValueError, TypeError):
        current = False
    check('sample_project', '样片工程', current, '请登记样片工程并核对文件指纹', 'materials', 'premiere_produce')
    encoder = encoder_status or {}
    actual = encoder.get('actual')
    check('encoder', '成片编码器', actual or encoder.get('ok') or encoder.get('status') == 'ready',
          '编码器尚未确认', 'output', 'premiere_movie', severity='needs_confirm',
          success=(actual or '可用') + ('（硬件编码不可用，使用软件编码）' if encoder.get('fallback_reason') else ''))
    if disk_free_gb is None:
        disk_free_gb = data_disk_free_gb(store)
    free = '余量未知' if disk_free_gb is None else f'剩余 {disk_free_gb:.2f} GB'
    check('disk', '数据盘空间', disk_free_gb is not None and disk_free_gb >= 5, free + '，请检查可用空间',
          'output', 'generate_images', 'render_layers', 'premiere_produce', 'premiere_movie',
          severity='blocked' if disk_free_gb is not None and disk_free_gb < 1 else 'needs_confirm', success=free)
    if quota_snapshot is None and store is not None:
        from production_quota import check_codex_quota
        quota_snapshot = check_codex_quota(project=project, settings_dir=store.directory)
    quota = quota_snapshot or {}
    check('codex_quota', 'Codex 额度', quota.get('status') == 'ok', quota.get('summary') or '请核对配图额度',
          'queue', 'generate_images', severity='needs_confirm', success=quota.get('summary') or '可派发')
    finish('output_runtime', '输出条件')
    status = 'blocked' if counts['blocked'] else 'needs_confirm' if counts['needs_confirm'] else 'ready'
    return dict(overall_status=status, counts=counts, blocked_steps=sorted(blocked), groups=groups)


def started(lesson):
    return lesson.get('workflow_started',bool(lesson.get('composition') or lesson.get('scenes') or lesson.get('transcript') or lesson.get('selected_audio')))

def reset_sample(lesson):
    lesson['sample_approval']=None
    lesson['sample_reset_at']=now()

def reset_transcript(lesson):
    lesson.update(script_differences=[],script_diff_basis=None,script_diff_dirty=True)
    lesson.update(transcript=None,source_words=[],words=[],source_srt=None,composition=None,cut_reviewed=False,design_approval=None)
    lesson.pop('cut_candidates',None)
    lesson.pop('manual_cut_suggestions',None)
    reset_sample(lesson)
    if lesson.get('scenes'):lesson.update(workflow_design_dirty='收音或同步已更新',workflow_refresh_content=True)

def document_roles(lesson):
    return set(lesson.get('assets',{})) & {'script','ppt'}

def documents_ready(lesson):
    roles=document_roles(lesson)
    if not roles or lesson.get('documents_ready'):return True
    if lesson.get('documents_ready') is False:return False
    if lesson.get('workflow_design_dirty')!='文稿、PPT 或素材库已更新':
        if lesson.get('scenes'):return True
        return roles.issubset(lesson.get('documents') or {})
    return False

def current_artifact(project,lesson,kind):
    design=current_design_signature(lesson);output=digest(project['output'])
    def output_matches(artifact):
        if kind=='premiere_project' and artifact.get('fps_confirmation'):
            # A later default for another lesson does not change this version's approved rate.
            frozen={**project['output'],'fps':artifact['fps'],'fps_confirmed':True}
            return artifact.get('output_signature')==digest(frozen)
        return artifact.get('output_signature',output)==output
    return next((a for a in reversed(lesson['artifacts']) if a['kind']==kind and
                 a.get('design_signature')==design and a.get('input_version',lesson['input_version'])==lesson['input_version'] and
                 output_matches(a) and a.get('style_version',project['style_version'])==project['style_version'] and
                 a.get('created',0)>=lesson.get('sample_reset_at',0)),None)

def lesson_stage(project,lesson,store=None):
    scenes=lesson.get('scenes') or []
    if not scenes:
        return lesson.get('stage','materials')
    if any(a.get('kind') in {'premiere_project','premiere_video'} for a in lesson.get('artifacts',[])):
        from production_knowledge import resolve_delivery
        delivery=resolve_delivery(store,project,lesson,display=True)
        if delivery['status']=='accepted' or (delivery['kind']=='premiere_video' and delivery['status']=='movie_ready'):
            return 'completed'
    if lesson.get('layered_design'):
        if not lesson.get('workflow_design_dirty') and all(s.get('approval')==scene_signature(s) for s in scenes):
            if (lesson.get('design_approval') or {}).get('signature')==current_design_signature(lesson):
                return 'premiere'
            return 'confirm_design'
    stage=lesson.get('stage','design_review')
    return 'design_review' if stage in {'completed','premiere','confirm_design'} else stage


def sample_approved(project,lesson):
    approval=lesson.get('sample_approval') or {}
    return bool(approval and approval.get('style_version')==project['style_version'])

def next_action(label,kind,value=None):
    return {'label':label,'kind':kind,'value':value}

def rough_audio_signature(lesson):
    audio=lesson.get('selected_audio') or {}
    main=lesson.get('assets',{}).get('main_video') or {}
    return digest([main.get('fingerprint') or main.get('path'),lesson.get('cuts',[]),lesson.get('av_offset',0),
                   {key:audio.get(key) for key in ('path','stream_index','channel')}])

def rough_audio_current(lesson):
    preview=lesson.get('rough_audio') or {}
    return bool(lesson.get('cut_reviewed') and preview.get('path') and
                preview.get('signature')==rough_audio_signature(lesson) and Path(preview['path']).is_file())

def state(project,lesson,blocked_scene_ids=()):
    from project_sample_rules import ready as sample_rules_ready,requires_regeneration,source_key
    from production_visual_profile import current as visual_current,keying_current,profile,required
    from production_preflight import ready as preflight_ready,report
    from production_agent_policy import active
    from production_agent_flow import design_matches_rough,reusable_report,require_sample_typography

    agent=active(project)
    checklist=material_checklist(project,lesson)
    ready=materials_ready(checklist);begun=started(lesson)
    cuts_open=ready and begun
    composed=bool(lesson.get('composition'))
    scenes=lesson['scenes'];dirty=lesson.get('workflow_design_dirty')
    audio_ready=main_audio_ready(lesson)
    rough_ready=rough_audio_current(lesson) if agent else False
    layered=bool(agent and lesson.get('layered_design'))
    design_open=cuts_open and audio_ready and bool(scenes) and not dirty
    if layered:
        design_open=bool(design_open and rough_ready and design_matches_rough(lesson)
                         and lesson['layered_design']['sample']==source_key(project))
    elif agent:
        design_open=bool(design_open and rough_ready and design_matches_rough(lesson) and reusable_report(project) and not requires_regeneration(project,lesson))
        if design_open:
            try:require_sample_typography(project)
            except ValueError:design_open=False
    else:
        design_open=bool(design_open and composed and project['typography'].get('confirmed'))
    pending=sum(s['id'] in blocked_scene_ids or s.get('approval')!=scene_signature(s) for s in scenes)
    rules_pending=not layered and requires_regeneration(project,lesson)
    visual_pending=not agent and not visual_current(project,lesson)
    keying_pending=not agent and not keying_current(project,lesson)
    profile_pending=not agent and required(project) and not profile(project)
    preflight_pending=not agent and not preflight_ready(project,lesson)
    preflight=report(project,lesson) if not agent else None
    def preflight_action():
        if not preflight:return next_action('生成本课预检样张','task','design_preflight')
        return next_action('查看预检问题' if preflight['issues'] else '查看并确认本课预检','goto','project_rules')
    rework=lesson.get('storyboard_rework')
    design_ok=bool(design_open and not (rules_pending or visual_pending or keying_pending or profile_pending or preflight_pending or rework) and not pending and
                   (lesson.get('design_approval') or {}).get('signature')==current_design_signature(lesson))
    sample=current_artifact(project,lesson,'sample') if design_ok and not agent else None
    approved=not agent and design_ok and sample_approved(project,lesson)
    full=current_artifact(project,lesson,'full') if approved else None
    materials={'open':True,'status':'已完成' if cuts_open else '可以继续' if ready else '待补素材',
               'hint':'补齐项目公共素材和本课正机位后即可进入剪辑。讲师资料可稍后补充。',
               'action':next_action('进入剪辑与文稿','goto','cuts') if cuts_open else
                        next_action('下一步 · 开始剪辑准备','start') if ready else None}
    cuts={'open':cuts_open,'status':'已完成' if design_open else '待处理' if cuts_open else '待素材准备'}
    if cuts_open:
        groups=recording_groups(lesson)
        has_history=bool(scenes or lesson.get('scene_templates') or lesson.get('kept_spans'))
        if groups and (not lesson.get('recording_map') or not all(audio_confirmed(g) for g in groups)):
            if not lesson.get('auditions_checked') and not lesson.get('auditions'):
                action=next_action('提取各录制段音轨','task','auditions')
                hint='先提取各录制段的试听音轨。'
            elif any(not audio_confirmed(g) for g in groups):
                action=next_action('核对各录制段收音','focus','workflow-recordings')
                hint='每个录制段都要选择音轨并确认同步。'
            else:
                action=next_action('合并已确认的录制段','task','assemble')
                hint='各段收音已确认，可以合并并准备转写。'
        elif not lesson.get('selected_audio'):
            if not lesson.get('auditions_checked') and not lesson.get('auditions'):
                action=next_action('提取音轨试听','task','auditions')
                hint='从正、侧机位和独立音频提取试听音轨。'
            else:
                action=next_action('选择主收音','focus','workflow-audio') if lesson.get('auditions') else next_action('重新提取音轨','task','auditions')
                hint='请试听并选择主收音。' if lesson.get('auditions') else '没有找到可用音轨。请回到素材页添加独立音频，再提取。'
        elif not audio_ready:
            action=next_action('去确认主收音','focus','av-offset')
            hint='试听当前收音，核对音画偏移，再点「我已核对同步」。'
        elif ((agent or not composed) and (not lesson.get('transcript') or
                                (not lesson.get('cut_reviewed') and lesson.get('cut_candidates') is None))) or not documents_ready(lesson):
            action=next_action('一键处理口播、文稿与删剪','task','prepare_editing')
            hint='依次准备主收音试听、转写口播、读取课件和识别删剪，已完成的步骤会复用。'
        elif (agent or not composed) and not lesson.get('cut_reviewed'):
            action=next_action('去核对并确认删剪','focus','workflow-cuts')
            hint='在画面和时间轴上核对智能建议，取消误删；应用后自动生成剪后音轨和画面。'
        elif (agent and not rough_ready) or (not composed and lesson.get('rough_audio_required') and not rough_audio_current(lesson)):
            action=next_action('生成剪后音轨','task','rough_audio')
            hint='按已应用的删剪记录拼接主收音，完成后进入设计稿环节。'
        elif agent:
            if not source_key(project):
                action=next_action('关联本项目样片','goto','materials')
                hint='首次生成设计稿时，分析 Agent 会先分析本项目样片。'
            elif not design_open:
                action=next_action('完成粗剪并生成设计稿','focus','workflow-rough-audio')
                hint='在画面和波形时间轴上完成删剪，然后由设计 Agent 生成本课设计稿。'
            else:
                action=next_action('下一步 · 审核设计稿','goto','design')
                hint='设计稿已就绪，可逐段查看与调整。'
        elif not composed and rough_audio_current(lesson):
            action=next_action('去听粗剪','focus','workflow-rough-audio')
            hint='粗剪音频已就绪，可以倍速核听。听完后在试听区继续抠像合成。'
        elif not composed:
            action=next_action('重新剪辑并合成人物' if has_history else '剪辑并合成人物','task','compose')
            hint='按确认的删剪记录和当前底板合成人物画面。'
        elif not project['typography'].get('confirmed'):
            action=next_action('去确认项目字号','goto','style')
            hint='粗剪已就绪。生成设计稿前请确认项目样片的层级字号。'
        elif not sample_rules_ready(project):
            action=next_action('去审核样片设计规则','goto','project_rules')
            hint='生成设计稿前，先查看样片截图并确认要采用的项目规则。'
        elif profile_pending:
            action=next_action('核对样片标题与正文区域','goto','project_rules') if source_key(project) else next_action('关联本项目样片','goto','materials')
            hint='先确定本项目的标题样式和正文安全框。'
        elif keying_pending:
            action=next_action('按新参数重新抠像合成','task','compose')
            hint='项目人物抠像参数已更新，请先重新合成人物。'
        elif preflight_pending:
            action=preflight_action()
            hint='核对本课版式和三处人物抠像，确认后再生成整课。'
        elif visual_pending and scenes:
            action=next_action('按项目版式更新整课','task','design')
            hint='按本项目的标题与 PPT 版式生成新版本，生成前校验文字区域。'
        elif rules_pending and scenes:
            action=next_action('按已确认样片规则重新生成','task','design')
            hint='目前的设计稿生成于样片规则确认之前，可以按确认后的规则更新。'
        elif not design_open:
            action=next_action('重新生成设计稿' if dirty or scenes else '下一步 · 生成设计稿','task','design')
            hint=(dirty+'，请按当前输入重新生成。') if dirty else '粗剪和字号已就绪，可以生成设计稿。'
        else:
            action=next_action('下一步 · 审核设计稿','goto','design')
            hint='设计稿已就绪，进入后可逐段检查与调整。'
        cuts.update(action=action,hint=hint)
    design={'open':bool(design_open),'status':'已通过' if design_ok else f'{pending} 段待审' if design_open and pending else '待整课确认' if design_open else '待生成设计稿',
            'hint':'逐段审核后确认整课。', 'pending':pending}
    if cuts_open and not audio_ready:
        design.update(status='待确认主收音',hint='在「剪辑与文稿」确认主收音后继续。',action=next_action('去核对主收音','goto','cuts'))
    if design_open:
        if rework:
            design.update(status='退改重算',hint='等新版回传后逐幕审核。',action=next_action('查看重算任务','goto','queue'))
        elif agent:
            design['action']=(next_action('进入 Premiere 制作','goto','output') if design_ok else
                              next_action('查看待审核画面','review') if pending else next_action('确认整课设计稿','approve_design'))
        elif not sample_rules_ready(project):
            design.update(status='待确认样片规则',hint='这版设计稿可查看。先审核样片规则，再按规则更新。',action=next_action('去审核样片设计规则','goto','project_rules'))
        elif keying_pending and visual_pending:
            design.update(status='旧版 · 有修正样张',hint='查看已修正的标题、PPT 版式和人物样张，再更新人物合成与整课。',action=next_action('查看修正样张','goto','project_rules'))
        elif profile_pending:
            design.update(status='待确认本项目版式',hint='先从本项目样片确认标题样式和正文安全框。',action=next_action('查看项目规则','goto','project_rules'))
        elif preflight_pending:
            status='预检发现问题' if preflight and preflight['issues'] else '待确认预检样张' if preflight else '待生成预检样张'
            design.update(status=status,hint='整课设计稿尚未重新生成。先处理或确认本课预检，现有单张仍可精修。',action=preflight_action())
        elif visual_pending:
            design.update(status='待更新项目版式',hint='人物合成已就绪，可以按项目规则更新整课。',action=next_action('按项目版式更新整课','task','design'))
        elif rules_pending:
            design.update(status='待应用样片规则',hint='旧版设计稿尚未应用已确认的样片规则。',action=next_action('按已确认样片规则重新生成','task','design'))
        else:
            design['action']=(next_action('下一步 · 制作样片','goto','output') if design_ok else
                              next_action('查看待审核画面','review') if pending else next_action('确认整课并进入样片制作','approve_design'))
    premiere_history=[a for a in (lesson.get('artifacts') or []) if a.get('kind') in {'premiere_project','premiere_video'} and Path(a.get('path') or '').is_file()]
    output={'open':bool(design_ok or layered and premiere_history),'status':'已出成片' if full else '样片已通过' if approved else '待审核样片' if sample else '待制作样片' if design_ok else '待设计稿通过',
            'sample_id':sample['id'] if sample else None,'sample_approved':approved}
    if not design_ok and layered and premiere_history:
        output.update(status=f'可查看历史版本（{len(premiere_history)} 版）',
                      hint='当前设计稿有未确认改动；历史 Premiere 工程和成片仍可查看与下载，确认整课设计稿后可生成新版。',
                      action=next_action('返回确认新版设计稿','goto','design'))
    elif design_ok and layered:
        from production_knowledge import resolve_delivery
        delivery=resolve_delivery(None,project,lesson,display=True)
        result=next((a for a in premiere_history if a.get('id') and a['id']==delivery['artifact_id']),None)
        if result and result['kind']=='premiere_project':
            status={'passed':'人工验收通过','failed':'人工验收未通过'}
            missing=not Path((result.get('movie') or {}).get('path') or '').is_file()
            label='成片失败' if result.get('delivery_status')=='movie_failed' else '工程已完成，待出成片' if missing else None
            review=status.get(result.get('host_review',{}).get('status'),'工程待人工验收')
            hint='工程已保留，可单独重试本版成片。' if label else '在 Premiere 人工核验对应版本，随后登记回执。'
            if delivery['status']=='needs_reverify' and not label:
                review='交付待复核'
                hint='；'.join(delivery['missing_reasons'])
            output.update(status=label or review,current_artifact_id=result['id'],hint=hint,
                          action=next_action('查看工程与回执','focus','workflow-artifact-'+result['id']))
        else:
            output.update(status='成片已发布' if result else '待后台生成 Premiere 工程',
                          current_artifact_id=result['id'] if result else None,
                          hint='查看历史 Premiere 工程和成片。' if result else '批准的分层稿将在本机后台生成可编辑工程。',
                          action=next_action('查看成片与工程','focus','workflow-artifact-'+result['id']) if result else
                                 next_action('后台生成 Premiere 工程','task','premiere_produce'))
    elif design_ok and agent:
        nle=current_artifact(project,lesson,'nle_project')
        nle=nle if nle and nle.get('premiere_finishing') else None
        output.update(status='时间线已导出' if nle else '可导出 Premiere 时间线',
                      hint='在 Premiere 中完成绿幕抠像、人物位置调整和成片导出。',
                      action=next_action('查看时间线包','focus','workflow-artifact-'+nle['id']) if nle else
                             next_action('导出 Premiere 时间线','task','export_nle'))
    elif design_ok:
        if full:
            output.update(hint='当前版本成片已生成，可下载或导出工程。',action=next_action('查看当前成片','focus','workflow-artifact-'+full['id']))
        elif approved:
            output.update(hint='样片已通过，可以按当前设计制作完整成片。',action=next_action('下一步 · 制作完整成片','task','full'))
        elif sample:
            output.update(hint='先播放并核对当前样片，再确认通过。',action=next_action('确认当前样片通过','approve_sample',sample['id']))
        else:
            previous=any(a['kind']=='sample' for a in lesson['artifacts'])
            output.update(hint='按当前设计制作开头三分钟样片，片头另计。',action=next_action('重新制作三分钟样片' if previous else '制作三分钟样片','task','sample'))
    return {'checklist':checklist,'steps':{'materials':materials,'cuts':cuts,'design':design,'output':output}}

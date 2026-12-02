"""Stage ownership for the second production workflow. No implicit model fallback."""
VERSION = 2
AGENT_TASKS = {'sample_rules', 'design', 'local_instruction', 'common_rules', 'storyboard'}
PREMIERE_TASKS = {'agent_keying', 'key_preview', 'defects', 'compose', 'sample', 'full', 'export', 'export_pr'}
RETIRED_TASKS = {'semantic', 'ai_content', 'ai_instruction'}


def active(project):
    return project.get('workflow_version') == VERSION


def require_task(project, kind, options=None):
    if not active(project):
        return
    options = options or {}
    if kind == 'design_preflight':
        raise ValueError('可在确认粗剪后直接生成设计稿')
    if kind in PREMIERE_TASKS:
        raise ValueError('请在 Premiere 制作页后台生成工程')
    if kind in RETIRED_TASKS:
        raise ValueError('新版流程由配置的 Agent 负责内容、设计和检查，请使用生成设计稿或调整这张排版')
    if kind in AGENT_TASKS and (options.get('allow_fallback') or options.get('force_skill_layout') or options.get('rebuild_mode') == 'skill'):
        raise ValueError('新版设计流程使用所配置的 Agent，不启用模型回退或实验技能重排')


def stopped(exc):
    from local_agent import AgentRouteError, classify_failure, REASON_LABELS
    if isinstance(exc, AgentRouteError):
        return AgentRouteError(exc.reason, str(exc))
    reason = classify_failure(exc)
    return ValueError('所选 Agent 未完成任务，已停止并保留进度。' + REASON_LABELS.get(reason, '请查看本次任务记录') + '；未调用 DeepSeek 或本机 Qwen')


def public_policy():
    return {'version': VERSION, 'design_owner': '配置的 Agent', 'design_fallback': False,
            'audio_owner': '本地语音模型与音频处理', 'cuts_owner': '本地模型',
            'premiere': '本机后台生成可编辑 Premiere 工程，宿主由制作方人工验收'}

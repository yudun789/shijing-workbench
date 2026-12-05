"""Project-scoped local agent contract and a replaceable process adapter.

The adapter receives a UTF-8 JSON request path and must write a UTF-8 JSON
response path. Each task resolves its configured backend before starting a
subprocess. SHIJING_AGENT_COMMAND is an explicit Codex adapter override;
it receives the same configuration and uses no shell.
"""
import json
import os
import re
import shlex
import subprocess
import time
from pathlib import Path

from atomic_json import write as write_json

from agent_routing import (AgentRouteError, DEFAULT_ADAPTER_TIMEOUT, TASK_ROUTES, adapter_command,
                           provenance, required_route, settings, validate_selection, validate_timeout)

TASKS = frozenset(TASK_ROUTES)
LOCAL_AGENT_TIMEOUT=480

REASON_LABELS={
    'usage_limit':'所选 Agent 账号用量已达上限，请在额度恢复后继续',
    'cli_missing':'所选 Agent CLI 不可用或无法启动',
    'route_missing':'请在 Agent 后端设置中完成配置',
    'backend_unavailable':'所选 Agent 后端不可用，请核对 CLI 与登录',
    'model_unavailable':'所选 Agent 型号或推理强度不可用，请核对 CLI 清单',
    'timeout_without_salvage':'本机 Agent 超时且未能抢救到完整答案',
    'command_line_too_long':'本机 Agent 启动失败：命令行过长（WinError 206）。提示词必须经文件或标准输入传递，不能放入命令行参数',
    'invalid_response':'本机 Agent 返回无法使用的结果',
    'agent_failed':'本机 Agent 未能完成任务',
}

COMMAND_LINE_TOO_LONG_MARKERS=(
    'winerror 206','error 206','winerror=206',
    '文件名或扩展名太长','filename or extension is too long',
    'command line too long','command_line_too_long',
    'must be passed via stdin',
)


class AgentAdapterError(RuntimeError):
    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def adapter_exit(main, args):
    try:
        main(*args)
    except AgentRouteError as exc:
        raise SystemExit(f'AGENT_ROUTE[{exc.reason}]: {str(exc).splitlines()[0]}') from None
    except Exception as exc:
        reason = classify_failure(exc)
        message = str(exc) if isinstance(exc, AgentAdapterError) else REASON_LABELS[reason]
        if reason not in ('invalid_response', 'timeout_without_salvage', 'usage_limit', 'agent_failed'):
            reason = 'agent_failed'
        if args:
            try:
                Path(args[0]).with_name('agent-error.txt').write_text(str(exc), encoding='utf-8')
            except OSError:
                pass
        raise SystemExit(f'AGENT_ERROR[{reason}]: {message}') from None


class FallbackConfirmRequired(Exception):
    def __init__(self,message,reason='agent_failed'):
        super().__init__(message)
        self.reason=reason


def is_command_line_too_long(exc):
    if getattr(exc,'winerror',None)==206:
        return True
    cause=getattr(exc,'__cause__',None) or getattr(exc,'__context__',None)
    if cause is not None and cause is not exc and getattr(cause,'winerror',None)==206:
        return True
    text=(str(exc) or '').lower()
    if cause is not None:
        text=text+' '+str(cause).lower()
    return any(mark in text for mark in COMMAND_LINE_TOO_LONG_MARKERS)


def classify_failure(exc):
    if isinstance(exc, (AgentRouteError, AgentAdapterError)):
        return exc.reason
    text=(str(exc) or '').lower()
    if any(marker in text for marker in ('usage limit', 'quota', '用量上限', 'resource_exhausted',
                                           'rate limit', 'rate_limit', 'too many requests', 'http 429')):
        return 'usage_limit'
    name=type(exc).__name__
    if is_command_line_too_long(exc):
        return 'command_line_too_long'
    # Do not match a bare "timeout": adapter tracebacks contain timeout=ADAPTER_TIMEOUT.
    if isinstance(exc,subprocess.TimeoutExpired) or 'timed out' in text or 'timeoutexpired' in text:
        return 'timeout_without_salvage'
    if 'codex cli unavailable' in text or 'not found' in text or 'cannot find' in text or 'no such file' in text:
        return 'cli_missing'
    if name in {'FileNotFoundError'} or 'winerror 2' in text:
        return 'cli_missing'
    if 'contract' in text or 'valid response' in text or 'executable rules' in text or 'json' in text or 'mismatch' in text:
        return 'invalid_response'
    return 'agent_failed'


def fallback_message(kind,reason):
    question=('本机 Agent 未能完成样片分析，是否改用在线 DeepSeek 和本机 Qwen？'
              if kind=='sample_rules' else
              '本机 Agent 未能完成设计稿生成，是否改用在线 DeepSeek 和本机 Qwen？')
    detail=REASON_LABELS.get(reason,REASON_LABELS['agent_failed'])
    return question+'（'+detail+'）'


def compact_error(exc):
    if is_command_line_too_long(exc):
        return 'CommandLineTooLong: WinError 206; prompt must be passed via stdin, not argv; see agent-prompt.txt / agent-error.txt'
    if isinstance(exc,subprocess.TimeoutExpired):
        seconds=getattr(exc,'timeout',None) or LOCAL_AGENT_TIMEOUT
        return f'TimeoutExpired: timed out after {seconds} seconds; see agent-cli-stderr.txt'
    text=type(exc).__name__+': '+str(exc)
    if 'timed out' in text.lower():
        prefix='TimeoutExpired: timed out. '
        rest=text.replace('\n',' ')
        return (prefix+rest)[:160]
    return text.replace('\n',' ')[:160]


def load_response(response,task):
    result=json.loads(Path(response).read_text(encoding='utf-8'))
    if not isinstance(result,dict) or result.get('version')!=1 or result.get('task')!=task:
        raise ValueError('Agent response contract mismatch')
    if task=='first_sample' and (not isinstance(result.get('rules'),dict) or not {'text_safe_box','title_style','font_hierarchy','decorative_text_overlap','speech_aligned_reveal'} <= result['rules'].keys()):
        raise ValueError('Agent executable rules missing')
    if task=='review_design' and (not isinstance(result.get('approved'),bool) or not isinstance(result.get('needs_rework'),bool)):
        raise ValueError('Agent review verdict missing')
    if task=='plan_design' and not isinstance(result.get('scenes'),list):
        raise ValueError('Agent design scenes missing')
    if task=='storyboard_plan' and (not isinstance(result.get('plan'),dict) or not isinstance(result.get('draft'),dict)):
        raise ValueError('分镜计划缺少 plan 或 draft')
    if task=='storyboard_review' and (type(result.get('approved')) is not bool or not isinstance(result.get('image_review'),dict)):
        raise ValueError('分镜审核缺少整课结论或配图审核证据')
    if task=='common_rules' and not isinstance(result.get('rules'),list):
        raise ValueError('Agent common rules missing')
    if task=='project_rule' and not isinstance(result.get('spec'),dict):
        raise ValueError('Agent project rule missing')
    if task=='refine_layers' and not isinstance(result.get('operations'),list):
        raise ValueError('Agent layer edit contract mismatch')
    if task=='refine_layout' and (not isinstance(result.get('operations'),list) or
        not isinstance(result.get('image_requests',[]),list) or
        (not result['operations'] and not result.get('image_requests'))):
        raise ValueError('Agent edit or image request missing')
    return result


def try_salvage_response(job_folder, task, stdout=b'', stderr=b'', started_at=None):
    """Recover only the current job's atomically completed response."""
    try:
        return load_response(Path(job_folder) / 'agent-response.json', task)
    except (OSError, ValueError):
        pass
    # Legacy adapters may complete the same answer on stdout before timing out.
    if stdout:
        from codex_agent_adapter import salvage_from_text
        raw = stdout.decode('utf-8', 'replace') if isinstance(stdout, bytes) else stdout
        answer = salvage_from_text(raw, task)
        if answer and answer.get('task') == task and answer.get('version') == 1:
            target = Path(job_folder) / 'agent-response.json'
            write_json(target, answer)
            return load_response(target, task)
    return None


def invoke(project_folder, job_folder, task, payload, progress=None, timeout=None, *,
           selection=None, settings_directory=None, adapter_timeout=None):
    if task not in TASKS:
        raise ValueError('Unknown local agent task')
    project_folder, job_folder = Path(project_folder).resolve(), Path(job_folder).resolve()
    log_folder = project_folder / 'agent-logs'
    log_folder.mkdir(parents=True, exist_ok=True)
    job_folder.mkdir(parents=True, exist_ok=True)
    request, response = (job_folder / name for name in ('agent-request.json', 'agent-response.json'))
    log = log_folder / (job_folder.name + '.jsonl')
    route = {}
    diagnostic = job_folder / 'agent-error.txt'
    failure_detail = b''

    def emit(status, message, result=None, reason=None):
        row = {'at': time.time(), 'task': task, 'task_type': TASK_ROUTES[task], 'status': status,
               'backend': route.get('backend'), 'requested_model': route.get('model'),
               'reasoning_effort': route.get('reasoning_effort'), 'message': message}
        if result is not None:
            row.update(provenance(result))
        if reason is not None:
            row['reason'] = reason
        with log.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')
        if progress:
            progress('agent', message)

    try:
        route = validate_selection(selection) if selection is not None else required_route(task, settings_directory)
        default_timeout = adapter_timeout if adapter_timeout is not None else (
            900 if task in ('storyboard_plan', 'storyboard_review') else DEFAULT_ADAPTER_TIMEOUT)
        timeout_key = TASK_ROUTES[task] + '_timeout_seconds'
        adapter_timeout = validate_timeout(settings(settings_directory).get(timeout_key, default_timeout))
        if timeout is None:
            timeout = adapter_timeout + LOCAL_AGENT_TIMEOUT - DEFAULT_ADAPTER_TIMEOUT
        template = os.environ.get('SHIJING_AGENT_COMMAND', '').strip() if route['backend'] == 'codex' else ''
        command = ([part.format(request=str(request), response=str(response))
                    for part in shlex.split(template, posix=False)] if template
                   else adapter_command(route['backend'], request, response))
        response.unlink(missing_ok=True)
        for filename in ('agent-cli-stdout.txt', 'agent-cli-stderr.txt', 'agent-error.txt', 'agent-session.json'):
            (job_folder / filename).unlink(missing_ok=True)
        write_json(request, {'version': 1, 'task': task, 'project_id': project_folder.name,
                            'agent': route, 'timeout_seconds': adapter_timeout, 'payload': payload})
        emit('running', f"{route['backend']} · {route['model']} · {route['reasoning_effort']} 正在处理 {task}")
        try:
            completed = subprocess.run(command, cwd=str(project_folder), capture_output=True,
                                       timeout=timeout, check=False,
                                       env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        except subprocess.TimeoutExpired as exc:
            native_stderr = job_folder / 'agent-cli-stderr.txt'
            with native_stderr.open('ab') as stream:
                stream.write(exc.stderr or b'')
            failure_detail = native_stderr.read_bytes()
            salvaged = try_salvage_response(job_folder, task, exc.stdout if template or route['backend'] == 'codex' else b'')
            if salvaged is None:
                raise AgentAdapterError('timeout_without_salvage', f'本机 Agent 等待 {timeout} 秒超时，未获得完整回复') from exc
            return finish(salvaged, route, task, response, emit)
        for name, raw in (('stdout', completed.stdout), ('stderr', completed.stderr)):
            target = job_folder / f'agent-cli-{name}.txt'
            if not target.is_file() or raw:
                with target.open('ab') as stream:
                    stream.write(raw or b'')
        if completed.returncode or not response.is_file():
            failure_detail = (job_folder / 'agent-cli-stderr.txt').read_bytes() or completed.stdout or b''
            detail = (completed.stderr or failure_detail).decode('utf-8', 'replace').strip()
            for line in reversed(detail.splitlines()):
                match = re.fullmatch(r'AGENT_(ROUTE|ERROR)\[([a-z_]+)\]: (.+)', line)
                if match:
                    kind, reason, message = match.groups()
                    error_type = AgentRouteError if kind == 'ROUTE' else AgentAdapterError
                    raise error_type(reason, message)
            reason = classify_failure(RuntimeError(detail)) if detail else 'invalid_response'
            summary = detail.partition('Traceback (most recent call last):')[0].strip().splitlines()
            note = '；' + summary[-1][:240] if summary else ''
            raise AgentAdapterError(reason, REASON_LABELS[reason] + note + '，详见 agent-error.txt')
        return finish(load_response(response, task), route, task, response, emit)
    except (OSError, ValueError, RuntimeError) as exc:
        with diagnostic.open('ab') as stream:
            stream.write(b'\n' + failure_detail + b'\n' + str(exc).encode('utf-8'))
        try:
            checkpoint = json.loads((job_folder / 'agent-session.json').read_text('utf-8')) if route else None
        except (OSError, ValueError):
            checkpoint = None
        emit('failed', compact_error(exc), result=checkpoint, reason=classify_failure(exc))
        raise


def finish(result, route, task, response, emit):
    if result.get('backend', route['backend']) != route['backend'] or (
        result.get('requested_model', route['model']) != route['model']
    ) or result.get('reasoning_effort', route['reasoning_effort']) != route['reasoning_effort']:
        raise AgentRouteError('model_unavailable', '适配器回传的后端、型号或推理档位与配置不一致')
    result.update(backend=route['backend'], requested_model=route['model'],
                  reasoning_effort=route['reasoning_effort'], task_type=TASK_ROUTES[task])
    write_json(response, result)
    emit('done', f"{route['backend']} 已完成 {task}", result=result)
    return result

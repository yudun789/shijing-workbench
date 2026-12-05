"""Antigravity ACP bridge with the workbench's JSON request/response files."""
import base64
import json
import mimetypes
import os
from pathlib import Path
import shutil
import sys
import time

from agent_routing import AgentRouteError, reject_unavailable, validate_selection, validate_timeout
from agent_stdio import RpcError, StdioRpc
from codex_agent_adapter import (ADAPTER_TIMEOUT, NonObjectResponse, cli_version, image_paths, parse_answer,
                                 prepare_prompt, save_answer, transport_metadata, write_prompt_file)
from atomic_json import write
from local_agent import AgentAdapterError, REASON_LABELS, classify_failure, adapter_exit


def find_antigravity():
    configured = os.environ.get('SHIJING_ANTIGRAVITY_EXECUTABLE')
    if configured:
        if Path(configured).is_file():
            return configured
        raise AgentRouteError('backend_unavailable', '登记的 Antigravity CLI 路径不可用')
    bundled = Path(__file__).resolve().parents[1] / '工具' / 'antigravity-cli' / 'agy.exe'
    installed = Path(os.environ.get('LOCALAPPDATA', '')) / 'agy' / 'bin' / 'agy.exe'
    for candidate in (shutil.which('agy'), installed, bundled):
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    raise AgentRouteError('backend_unavailable', '本机 Antigravity CLI 不可用，请配置 agy')


def options(response):
    return {row['id']: row for row in response.get('configOptions', [])}


def values(option):
    return {row['value'] for entry in option.get('options', []) for row in entry.get('options', [entry])}


def select_configuration(rpc, session, selection, mode='plan'):
    session_id = session['sessionId']
    available = options(session)
    model = selection['model']
    effort = selection['reasoning_effort']
    models = values(available.get('model', {}))
    exact_ids = {row['modelId'] for row in session.get('models', {}).get('availableModels', [])}
    if model not in models:
        base, tail = model.rsplit('-', 1) if '-' in model else ('', '')
        if model not in exact_ids or base not in models or tail != effort:
            raise AgentRouteError('model_unavailable', 'Antigravity 当前账号没有所选型号或型号档位不匹配：' + model)
        model = base

    def set_value(key, value):
        try:
            configured = options(rpc.call('session/set_config_option', {
                'sessionId': session_id, 'configId': key, 'value': value,
            }))
        except RpcError as exc:
            reject_unavailable('Antigravity CLI', str(exc))
            if classify_failure(exc) in ('usage_limit', 'timeout_without_salvage'):
                raise
            raise AgentRouteError('model_unavailable', 'Antigravity 未接受会话配置：' + str(exc)) from exc
        if configured.get(key, {}).get('currentValue') != value:
            raise AgentRouteError('model_unavailable', 'Antigravity 会话没有回读到所选配置：' + key)
        return configured

    configured = set_value('model', model)
    tier = configured.get('thought_level')
    if effort == 'fixed':
        if tier and values(tier):
            raise AgentRouteError('model_unavailable', 'Antigravity 所选型号要求明确配置推理档位')
    else:
        if effort not in values(tier or {}):
            raise AgentRouteError('model_unavailable', 'Antigravity 所选型号不支持推理强度：' + effort)
        configured = set_value('thought_level', effort)
    configured = set_value('mode', mode)
    if configured.get('model', {}).get('currentValue') != model or (
        effort != 'fixed' and configured.get('thought_level', {}).get('currentValue') != effort
    ):
        raise AgentRouteError('model_unavailable', 'Antigravity 最终会话配置与请求不符')
    return model, effort


def prompt_session(command, session_root, stderr, selection, blocks, trace, entry, chunks, deadline):
    work = session_root.parent
    updated = {}

    def collect(message):
        if message.get('method') != 'session/update':
            return
        params = message['params']
        if entry['session_id'] and params.get('sessionId', entry['session_id']) != entry['session_id']:
            return
        update = params['update']
        kind = update['sessionUpdate']
        counts = entry['event_counts']
        counts[kind] = counts.get(kind, 0) + 1
        if kind in ('agent_message_chunk', 'agent_thought_chunk'):
            content = update.get('content', [])
            for block in content if isinstance(content, list) else [content]:
                if not isinstance(block, dict) or block.get('type') != 'text':
                    continue
                value = block['text']
                if kind == 'agent_message_chunk':
                    chunks.append(value)
                    entry['message_chars'] += len(value)
                else:
                    entry['thought_chars'] += len(value)
        elif kind == 'config_option_update':
            updated.update(options(update))
        elif kind == 'error' or update.get('error'):
            raise RpcError(str(update.get('error') or update.get('message') or kind))
        elif kind == 'usage_update':
            entry['usage'] = update

    with StdioRpc(command, str(session_root), stderr, collect, entry['denied_requests'].append) as rpc:
        rpc.deadline = deadline
        try:
            init = rpc.call('initialize', {'protocolVersion': 1, 'clientCapabilities': {},
                            'clientInfo': {'name': 'shijing-workbench', 'version': '1.0.0'}})
            accepts_images = init.get('agentCapabilities', {}).get('promptCapabilities', {}).get('image')
            if not accepts_images and any(block['type'] == 'image' for block in blocks):
                raise AgentRouteError('backend_unavailable', '当前 Antigravity ACP 不支持图片附件')
            session = rpc.call('session/new', {'cwd': str(session_root), 'mcpServers': []})
        except RpcError as exc:
            reject_unavailable('Antigravity CLI', str(exc))
            if classify_failure(exc) in ('timeout_without_salvage', 'usage_limit'):
                raise
            raise AgentRouteError('backend_unavailable', 'Antigravity CLI 无法打开会话：' + str(exc)) from exc
        entry['session_id'] = session_id = session['sessionId']
        model, effort = select_configuration(rpc, session, selection, entry['mode'])
        trace['selected_model'] = model
        updated.clear()
        write(work / 'agent-session.json', transport_metadata(
            trace['task'], selection, trace['cli_version'], model, effort,
            'antigravity_acp_session_readback', session_id))
        write(work / 'agent-acp-trace.json', trace)
        result = rpc.call('session/prompt', {'sessionId': session_id, 'prompt': blocks}, deadline - time.monotonic())
        entry['prompt_result'] = result
        entry['stop_reason'] = result.get('stopReason')
        for key, wanted in (('model', model), ('thought_level', effort), ('mode', entry['mode'])):
            if key in updated and updated[key].get('currentValue') != wanted:
                raise AgentRouteError('model_unavailable', 'Antigravity 在执行期间更改了会话配置：' + key)
        if result.get('error'):
            raise RpcError(str(result['error']))
        if entry['stop_reason'] != 'end_turn':
            detail = 'Antigravity 未完成回答，停止原因为 ' + str(entry['stop_reason'])
            reject_unavailable('Antigravity CLI', detail)
            reason = classify_failure(RuntimeError(detail))
            raise AgentAdapterError(reason, detail)
    return model, effort, session_id


def main(request_path, response_path, *, mode='plan', max_attempts=2):
    if type(max_attempts) is not int or max_attempts not in (1, 2):
        raise ValueError('ACP 尝试次数须为 1 或 2')
    request = json.loads(Path(request_path).read_text(encoding='utf-8'))
    task, payload = request['task'], request['payload']
    timeout = validate_timeout(request.get('timeout_seconds', ADAPTER_TIMEOUT))
    selection = validate_selection(request.get('agent'))
    if selection['backend'] != 'antigravity':
        raise AgentRouteError('backend_unavailable', 'Antigravity 适配器收到不同的后端设置')
    work = Path(request_path).resolve().parent
    executable = find_antigravity()
    version = cli_version(executable)
    (work / 'agent-cli-version.txt').write_text(version, encoding='utf-8')
    prompt = prepare_prompt(task, payload)
    write_prompt_file(work, prompt)
    attachments = image_paths(payload)
    blocks = [{'type': 'text', 'text': prompt}]
    for path in attachments:
        mime = mimetypes.guess_type(path)[0]
        blocks.append({'type': 'image', 'mimeType': mime,
                       'data': base64.b64encode(Path(path).read_bytes()).decode('ascii')})
    trace = dict(task=task, backend=selection['backend'], requested_model=selection['model'],
                 selected_model=None, reasoning_effort=selection['reasoning_effort'],
                 cli_version=version, max_attempts=max_attempts, attempts=[])
    session_root = work / 'agent-acp-session'
    session_root.mkdir(exist_ok=True)
    command = [executable, 'acp', '--sandbox', '--disable-telemetry',
               '--include-default-customizations=false', '--log-file']
    deadline = time.monotonic() + timeout
    with (work / 'agent-cli-stderr.txt').open('w', encoding='utf-8') as stderr:
        for attempt in range(1, max_attempts + 1):
            started = time.monotonic()
            if started >= deadline:
                raise AgentAdapterError('timeout_without_salvage', '会话等待预算已耗尽')
            chunks = []
            raw_name = f'agent-response.antigravity.attempt-{attempt:02d}.txt'
            entry = dict(attempt=attempt, session_id=None, mode=mode, elapsed_seconds=0,
                         stop_reason=None, event_counts={}, thought_chars=0, message_chars=0,
                         denied_requests=[], raw_file=raw_name, outcome='running', error=None)
            trace['attempts'].append(entry)
            write(work / 'agent-acp-trace.json', trace)
            try:
                log_name = 'agent-acp.log' if attempt == 1 else f'agent-acp.attempt-{attempt:02d}.log'
                entry['log_file'] = log_name
                model, effort, session_id = prompt_session(
                    [*command, str(work / log_name)], session_root, stderr, selection, blocks,
                    trace, entry, chunks, deadline)
                raw = ''.join(chunks)
                try:
                    answer = parse_answer(raw, task, strict_numbers=True)
                except (json.JSONDecodeError, NonObjectResponse) as exc:
                    # Some CLIs deliver backend failures as plain text instead of an RPC error.
                    native_error = (work / 'agent-cli-stderr.txt').read_text(encoding='utf-8', errors='replace')
                    detail = raw + '\n' + native_error
                    reject_unavailable('Antigravity CLI', detail)
                    reason = classify_failure(RuntimeError(detail))
                    if reason in ('usage_limit', 'timeout_without_salvage'):
                        raise AgentAdapterError(reason, REASON_LABELS[reason]) from exc
                    entry.update(outcome='invalid_response', error='空回答或无法解析为 JSON 对象')
                    if attempt == max_attempts:
                        raise AgentAdapterError('invalid_response', entry['error'] + '，请查看逐次回复和 ACP 轨迹') from exc
                    if time.monotonic() >= deadline:
                        raise AgentAdapterError('timeout_without_salvage', '会话等待预算已耗尽') from exc
                    blocks = [*blocks, {'type': 'text', 'text': '请直接返回单个完整合法 JSON 对象，不要调用工具或读写文件。'}]
                    continue
                except ValueError as exc:
                    raise AgentAdapterError('invalid_response', '回复版本或任务与请求不符') from exc
                save_answer(response_path, answer, task, selection, version, model, effort,
                            'antigravity_acp_session_readback', session_id)
                entry['outcome'] = 'success'
                return
            except RpcError as exc:
                entry.update(outcome='failed', error=str(exc))
                reject_unavailable('Antigravity CLI', str(exc))
                raise
            except Exception as exc:
                entry.update(outcome=getattr(exc, 'reason', 'failed'), error=str(exc))
                raise
            finally:
                entry['elapsed_seconds'] = round(time.monotonic() - started, 3)
                raw = ''.join(chunks).encode('utf-8')
                (work / raw_name).write_bytes(raw)
                (work / 'agent-response.antigravity.txt').write_bytes(raw)
                write(work / 'agent-acp-trace.json', trace)


if __name__ == '__main__':
    adapter_exit(main, sys.argv[1:])

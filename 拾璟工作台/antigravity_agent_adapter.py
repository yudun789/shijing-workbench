"""Antigravity ACP bridge with the workbench's JSON request/response files."""
import base64
import json
import mimetypes
import os
from pathlib import Path
import shutil
import sys

from agent_routing import AgentRouteError, reject_unavailable, validate_selection, validate_timeout
from agent_stdio import RpcError, StdioRpc
from codex_agent_adapter import (ADAPTER_TIMEOUT, cli_version, image_paths, parse_answer,
                                 prepare_prompt, save_answer, transport_metadata, write_prompt_file)
from atomic_json import write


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


def select_configuration(rpc, session, selection):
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
    configured = set_value('mode', 'plan')
    if configured.get('model', {}).get('currentValue') != model or (
        effort != 'fixed' and configured.get('thought_level', {}).get('currentValue') != effort
    ):
        raise AgentRouteError('model_unavailable', 'Antigravity 最终会话配置与请求不符')
    return model, effort


def main(request_path, response_path):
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
    chunks = []
    updated = {}

    def collect(message):
        if message.get('method') != 'session/update':
            return
        update = message['params']['update']
        kind = update.get('sessionUpdate')
        if kind == 'agent_message_chunk' and update.get('content', {}).get('type') == 'text':
            chunks.append(update['content']['text'])
        if kind == 'config_option_update':
            updated.update(options(update))

    session_root = work / 'agent-acp-session'
    session_root.mkdir(exist_ok=True)
    with (work / 'agent-cli-stderr.txt').open('w', encoding='utf-8') as stderr:
        with StdioRpc([executable, 'acp', '--sandbox', '--disable-telemetry'], str(session_root), stderr, collect) as rpc:
            try:
                init = rpc.call('initialize', {'protocolVersion': 1, 'clientCapabilities': {},
                                'clientInfo': {'name': 'shijing-workbench', 'version': '1.0.0'}})
                session = rpc.call('session/new', {'cwd': str(session_root), 'mcpServers': []})
            except (OSError, RpcError) as exc:
                raise AgentRouteError('backend_unavailable', 'Antigravity CLI 无法打开会话：' + str(exc)) from exc
            if attachments and not init.get('agentCapabilities', {}).get('promptCapabilities', {}).get('image'):
                raise AgentRouteError('backend_unavailable', '当前 Antigravity ACP 不支持图片附件')
            model, effort = select_configuration(rpc, session, selection)
            updated.clear()
            session_id = session['sessionId']
            write(work / 'agent-session.json', transport_metadata(
                task, selection, version, model, effort, 'antigravity_acp_session_readback', session_id))
            try:
                result = rpc.call('session/prompt', {'sessionId': session_id, 'prompt': blocks}, timeout)
            except RpcError as exc:
                reject_unavailable('Antigravity CLI', str(exc))
                raise
            if result.get('stopReason') != 'end_turn':
                raise RuntimeError('Antigravity 未完成回答：' + str(result.get('stopReason')))
            for key, wanted in (('model', model), ('thought_level', effort)):
                if key in updated and updated[key].get('currentValue') != wanted:
                    raise AgentRouteError('model_unavailable', 'Antigravity 在执行期间更改了会话配置：' + key)
    raw = ''.join(chunks)
    (work / 'agent-response.antigravity.txt').write_text(raw, encoding='utf-8')
    answer = parse_answer(raw, task)
    save_answer(response_path, answer, task, selection, version, model, effort,
                'antigravity_acp_session_readback', session_id)


if __name__ == '__main__':
    try:
        main(sys.argv[1], sys.argv[2])
    except AgentRouteError as exc:
        sys.exit(f'AGENT_ROUTE[{exc.reason}]: {exc}')

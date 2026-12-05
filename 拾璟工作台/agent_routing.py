"""Per-stage Agent settings shared by the production UI and process adapters."""
import re
import sys
from pathlib import Path
from threading import RLock

from atomic_json import read, write

BACKENDS = {'codex': 'codex_agent_adapter.py', 'antigravity': 'antigravity_agent_adapter.py'}
LABELS = {'analysis': '样片与公共视频分析', 'design': '设计稿与制作审核'}
TASK_ROUTES = {
    'first_sample': 'analysis', 'common_rules': 'analysis',
    'lesson_outline': 'design', 'plan_design': 'design', 'review_design': 'design',
    'refine_layout': 'design', 'refine_layers': 'design', 'project_rule': 'design',
    'presenter_keying': 'design',
    'storyboard_plan': 'design', 'storyboard_review': 'design',
}
EFFORTS = ('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra', 'fixed')
SETTINGS_FILE = 'agent_routing.json'
DEFAULT_ADAPTER_TIMEOUT = 360
DEFAULT_DIRECTORY = Path(__file__).resolve().parents[1] / '拾璟数据' / '制作项目_v1'
_lock = RLock()


class AgentRouteError(ValueError):
    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def validate_selection(raw):
    if not isinstance(raw, dict) or set(raw) != {'backend', 'model', 'reasoning_effort'}:
        raise AgentRouteError('route_missing', '请完整设置 Agent 后端、型号与推理强度')
    backend, model, effort = (raw[key] for key in ('backend', 'model', 'reasoning_effort'))
    if not isinstance(backend, str) or backend not in BACKENDS:
        raise AgentRouteError('backend_unavailable', '所选 Agent 后端不可用')
    if not isinstance(model, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}', model):
        raise AgentRouteError('route_missing', '请输入 CLI 返回的准确型号 ID')
    if effort not in EFFORTS:
        raise AgentRouteError('model_unavailable', '请选择该型号实际支持的推理档位')
    return dict(raw)


def settings(directory=None):
    path = Path(directory or DEFAULT_DIRECTORY) / SETTINGS_FILE
    if not path.is_file():
        return {'revision': 0, 'routes': {key: None for key in LABELS}}
    try:
        data = read(path)
        if not isinstance(data, dict) or type(data.get('revision')) is not int or not isinstance(data.get('routes'), dict):
            raise ValueError('Invalid route settings')
        for key in ('analysis_timeout_seconds', 'design_timeout_seconds'):
            if key in data:
                validate_timeout(data[key])
        return data
    except (OSError, ValueError) as exc:
        raise AgentRouteError('route_missing', 'Agent 设置无法读取，请在设置页核对配置') from exc


def save_settings(directory, payload):
    routes = payload.get('routes') if isinstance(payload, dict) else None
    if not isinstance(routes, dict) or set(routes) != set(LABELS):
        raise ValueError('请分别提交分析与设计两类 Agent 路由')
    normalized = {key: None if value is None else validate_selection(value) for key, value in routes.items()}
    with _lock:
        current = settings(directory)
        revision = payload.get('expected_revision')
        if type(revision) is not int or revision != current['revision']:
            raise ValueError('Agent 设置已更新，请刷新后再保存')
        updated = {'revision': revision + 1, 'routes': normalized}
        image_route = payload.get('image_generation', current.get('image_generation'))
        if image_route is not None:
            updated['image_generation'] = validate_image_route(image_route)
        for key in ('analysis_timeout_seconds', 'design_timeout_seconds'):
            if key in payload or key in current:
                updated[key] = validate_timeout(payload.get(key, current.get(key)))
        write(Path(directory) / SETTINGS_FILE, updated)
        return updated


def validate_image_route(selection):
    route = validate_selection(selection)
    if route['backend'] != 'codex':
        raise AgentRouteError('backend_unavailable', '分镜配图使用已配置的 Codex CLI 原生生图')
    return route


def image_route(directory):
    route = settings(directory).get('image_generation')
    if route is None:
        raise AgentRouteError('route_missing', '请在 Agent 后端设置配置分镜生图的 Codex 型号与档位')
    return validate_image_route(route)


def validate_timeout(seconds):
    if type(seconds) is not int or seconds <= 0:
        raise ValueError('Agent 等待上限须为正整数秒')
    return seconds


def configured_route(task, directory=None):
    return settings(directory)['routes'].get(TASK_ROUTES[task])


def required_route(task, directory=None):
    route = configured_route(task, directory)
    if route is None:
        raise AgentRouteError('route_missing', '请在「Agent 后端设置」配置' + LABELS[TASK_ROUTES[task]])
    return validate_selection(route)


def adapter_command(backend, request, response):
    return [sys.executable, str(Path(__file__).with_name(BACKENDS[backend])), str(request), str(response)]


def reject_unavailable(backend, detail):
    lowered = detail.casefold()
    if any(marker in lowered for marker in ('authentication required', 'not authenticated', 'please log in',
                                            'unable to authenticate', 'unauthorized', 'http 401', 'unauthenticated',
                                            'authentication failed', 'sign in required', 'invalid api key', '鉴权失败')):
        raise AgentRouteError('backend_unavailable', backend + ' 无法使用当前登录')
    if any(marker in lowered for marker in ('invalid model', 'unsupported model', 'model_not_found',
                                            'model is not available', 'model is not supported')):
        raise AgentRouteError('model_unavailable', backend + ' 拒绝所选型号或档位')


def provenance(answer):
    return {name: answer.get(name) for name in (
        'task', 'task_type', 'backend', 'requested_model', 'selected_model', 'actual_model',
        'model_evidence', 'reasoning_effort', 'selected_reasoning_effort', 'cli_version', 'session_id',
    )}

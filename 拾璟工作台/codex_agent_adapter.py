"""Isolated Codex CLI backend for local_agent's JSON file contract."""
import json
from agent_routing import (AgentRouteError, DEFAULT_ADAPTER_TIMEOUT, TASK_ROUTES,
                           reject_unavailable, validate_selection, validate_timeout)
from agent_stdio import RpcError, StdioRpc
from local_agent import AgentAdapterError, REASON_LABELS, adapter_exit, classify_failure
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path


IMAGE_SUFFIXES={'.png','.jpg','.jpeg','.webp','.bmp','.gif'}
ADAPTER_TIMEOUT=DEFAULT_ADAPTER_TIMEOUT
SESSION_LINE_LIMIT=1_000_000


def find_codex():
    configured=os.environ.get('SHIJING_CODEX_EXECUTABLE','').strip()
    if configured:
        if Path(configured).is_file():
            return configured
        raise AgentRouteError('backend_unavailable', '登记的 Codex CLI 路径不可用')
    for name in ('codex','codex.exe'):
        found=shutil.which(name)
        if found:
            return found
    roots=[]
    local=os.environ.get('LOCALAPPDATA','').strip()
    if local:
        roots.append(Path(local)/'OpenAI'/'Codex'/'bin')
    home=Path.home()
    roots.append(home/'AppData'/'Local'/'OpenAI'/'Codex'/'bin')
    found=[]
    for root in roots:
        if root.is_dir():
            found.extend(p for p in root.glob('*/codex.exe') if p.is_file())
    if found:
        return str(max(found,key=lambda p:p.stat().st_mtime))
    raise AgentRouteError('backend_unavailable', '本机 Codex CLI 不可用')


def cli_version(executable):
    try:
        result=subprocess.run([executable,'--version'],stdin=subprocess.DEVNULL,capture_output=True,timeout=20,check=False)
        text=((result.stdout or result.stderr or b'')).decode('utf-8','replace').strip()
        return text or ''
    except (OSError,subprocess.TimeoutExpired):
        return ''


def image_paths(payload):
    paths=[]
    seen=set()
    def add(value):
        if not value:
            return
        path=Path(str(value))
        if path.suffix.lower() in IMAGE_SUFFIXES and path.is_file():
            resolved=str(path.resolve())
            if resolved not in seen:
                seen.add(resolved)
                paths.append(resolved)
    for frame in payload.get('frames') or []:
        if isinstance(frame,dict):
            add(frame.get('path') or (frame.get('frame') or {}).get('path'))
        else:
            add(frame)
    add(payload.get('preview_path') or payload.get('image_path') or payload.get('current_image'))
    return paths


def sample_instruction():
    from sample_video_evidence import VISUAL_REQUEST
    return (
        '直接观察项目样片抽帧，只描述可见内容，输出可执行规则。'
        '只输出一个 JSON 对象，含 version:1、task:first_sample。'
        '必须包含 rules 对象，键为 text_safe_box,title_style,font_hierarchy,decorative_text_overlap,speech_aligned_reveal。'
        '另给 frame_observations 数组，与输入截图顺序一致。'
        '每张必填 mode（只能是 opening、ending、presenter、side、full、other）、'
        'align（只能是 left、center、right、unknown）、observation（一句中文）。'
        '只要画面里看得见标题或正文，就要给出几何，包括全屏或侧板上的正文。'
        'title 为对象，含 box（1920×1080 画布上的整数 [x,y,w,h]，只包标题不含正文）、color（#RRGGBB）、'
        'align（left、center、right）、weight（400、550、700、800、850）；'
        'background 为独立标题底色（纯文本留空）、radius（0–80）；'
        'marker 为独立装饰条（含 box 和 color），没有则省略。'
        'body 必须是正文可用区域的数组 [x,y,w,h]，不要写成对象。'
        'body_color 为 #RRGGBB。side 画面可再给 side_board，同样是 [x,y,w,h]。'
        '不要自造 mode 或用中文写 align，不要把坐标写成字符串。'
        '另给 typography:{roles:{"side.title":数字,"side.body":数字,"side.label":数字,"side.caption":数字,"full.title":数字,"full.body":数字,"full.label":数字,"full.caption":数字},evidence:[{role:"side.title",frame_index:从0开始的截图编号}],confidence:"high或uncertain"}。'
        '字号为1920×1080画布的px估计值。重点量取本样片中侧板、全屏各自的标题和正文；这四项清晰且有证据时用 high，缺任一项用 uncertain。只填写实际观察到的层级，未出现的模式或层级省略，不从其他项目补齐。开场或人物画面确实可见人名条时，可填 namebar.name、namebar.detail 及其截图证据，只给字号。' + VISUAL_REQUEST
    )


def task_instruction(task):
    if task in {'storyboard_plan', 'storyboard_review'}:
        from production_storyboard_job import agent_instruction
        return agent_instruction(task)
    if task=='refine_layers':
        from production_layered_design import LAYER_EDIT_INSTRUCTION
        return LAYER_EDIT_INSTRUCTION
    if task=='lesson_outline':
        from production_agent_design import OUTLINE_INSTRUCTION
        return OUTLINE_INSTRUCTION
    if task=='presenter_keying':
        from production_agent_keying import INSTRUCTION
        return INSTRUCTION
    if task=='plan_design':
        from production_agent_design import PLAN_INSTRUCTION
        return PLAN_INSTRUCTION
    if task=='common_rules':
        from production_common_rules import INSTRUCTION
        return INSTRUCTION
    if task=='project_rule':
        return ('理解用户的本项目排版规则，只输出 JSON，version:1,task:project_rule,spec 与 explanation。'
                'spec 必须严格符合输入 contract，不能修改安全框、字号或标题样式，不能扩展到其他项目。'
                '资料不充分返回 spec:{} 并在 explanation 说明，不能猜测。')
    if task=='first_sample':
        return sample_instruction()
    from production_ai_proposals import EDIT_OPERATIONS
    if task=='review_design':
        return ('对照同项目样片审核。只输出 JSON 对象，含 version:1、task:review_design、'
                'approved 与 needs_rework 布尔值，以及可选 edits、issues。issues 是含 scene_id 和 message 的数组。'
                '若需返工，edits 为按输入画面 ID 索引的对象，每项含 summary 和 operations；'
                '也可用每项含 scene_id、summary、operations 的数组。'
                'operations 必须使用以下现有精修操作格式，不能输出自然语言字符串操作。'
                '每个画面的 edit_context 提供 selected_ids、节点数据、allowed_layouts 和 body_safe_box。'
                'body_safe_box 已从已确认安全框中扣除按实际渲染标题位置、字号和行高计算的标题保留带及间隙；正文与分点标识均须完整位于此区域。'
                '正文超出安全框属于现有操作可表达的排版问题，必须给出可执行 operations，'
                '可组合 node、move、gap、breaks、style 的行距等操作，使文字实际边界收进已确认的 body_safe_box。'
                '保持原文字内容和字号，不修改安全框本身，不补造侧板标题样式。'
                '只操作该画面 selected_ids 内的正文，配图存在时才可操作 image。'
                '只能在 allowed_layouts 中选择 layout。最多十二项操作。'
                '人名核实、口播锚点及缺少已确认标题样式的问题应保留具体审核说明，不能编造姓名或标题框。'
                '混合问题中，能够执行的排版修改仍须给出 operations；确实无法用现有操作表达的部分写在 summary 中。'
                + EDIT_OPERATIONS)
    return ('分析用户排版调整需求。只输出 JSON 对象，含 version:1、task:refine_layout、summary、operations 和可选 image_requests。'
            '排版改动写 operations；配图更换或生成写 image_requests，最多一项，'
            '格式为 {"target":"figure","prompt":"只描述所需内容图"}。现有图合适就优先复用。'
            '不要请求整页设计图；保留本项目底板、装饰、文字和口播时机。'
            '正文排版只使用以下操作，限 selected_ids 内的节点，最多十二项。'
            '正文超出安全框时，使用 node、move、gap、breaks 或 style 行距把文字收进 body_safe_box，保持字号和安全框。'
            '姓名核实、口播锚点、缺失的标题样式若无法表达，保留说明，不能编造信息。'
            + EDIT_OPERATIONS)


def first_sample_schema():
    return {
        'type':'object',
        'additionalProperties':True,
        'required':['version','task','rules','frame_observations'],
        'properties':{
            'version':{'type':'integer'},
            'task':{'type':'string'},
            'rules':{'type':'object'},
            'frame_observations':{
                'type':'array',
                'items':{
                    'type':'object',
                    'additionalProperties':True,
                    'required':['mode','align','observation'],
                    'properties':{
                        'mode':{'enum':['opening','ending','presenter','side','full','other']},
                        'align':{'enum':['left','center','right','unknown']},
                        'observation':{'type':'string'},
                        'title':{'type':'object'},
                        'body':{'type':'array'},
                        'body_color':{'type':'string'},
                        'side_board':{'type':'array'},
                    },
                },
            },
        },
    }


def write_bytes(path,data):
    path=Path(path)
    if data is None:
        data=b''
    if isinstance(data,str):
        data=data.encode('utf-8')
    path.write_bytes(data)


def strip_fence(raw):
    raw=(raw or '').strip()
    if raw.startswith('```'):
        raw=raw.partition('\n')[2].rsplit('```',1)[0].strip()
    return raw


class NonObjectResponse(ValueError):
    pass


def parse_answer(raw,task, *, strict_numbers=False):
    text=strip_fence(raw)
    def reject_constant(value):
        raise json.JSONDecodeError('Invalid JSON constant', text, text.index(value))
    decoder = json.JSONDecoder(parse_constant=reject_constant) if strict_numbers else json.JSONDecoder()
    try:
        answer=decoder.decode(text)
    except json.JSONDecodeError:
        start=text.find('{')
        end=text.rfind('}')
        if start<0 or end<=start:
            raise
        answer=decoder.decode(text[start:end+1])
    if not isinstance(answer,dict):
        raise NonObjectResponse('Agent response is not a JSON object')
    if answer.get('version', 1) != 1:
        raise ValueError('Agent response version mismatch')
    if answer.get('task') not in (None,task):
        raise ValueError('Agent response task mismatch')
    return answer


def iter_json_strings(value):
    if isinstance(value,str):
        yield value
    elif isinstance(value,dict):
        for item in value.values():
            yield from iter_json_strings(item)
    elif isinstance(value,list):
        for item in value:
            yield from iter_json_strings(item)


def extract_model(event,current=None):
    if not isinstance(event,dict):
        return current
    for key in ('model','model_name'):
        value=event.get(key)
        if isinstance(value,str) and value.strip():
            return value.strip()
    payload=event.get('payload') or event.get('turn_context') or {}
    if isinstance(payload,dict):
        for key in ('model','model_name'):
            value=payload.get(key)
            if isinstance(value,str) and value.strip():
                return value.strip()
        context=payload.get('turn_context') or {}
        if isinstance(context,dict) and isinstance(context.get('model'),str) and context['model'].strip():
            return context['model'].strip()
    return current


def salvage_from_text(raw,task):
    if not raw or not str(raw).strip():
        return None
    try:
        return parse_answer(raw,task)
    except (ValueError,json.JSONDecodeError):
        return None


def salvage_from_session(session_path,task):
    session_path=Path(session_path)
    if not session_path.is_file():
        return None,None
    candidates=[]
    model=None
    with session_path.open('r',encoding='utf-8') as stream:
        for line in stream:
            if len(line)>SESSION_LINE_LIMIT:
                continue
            text=line.strip()
            if not text.startswith('{'):
                continue
            try:
                event=json.loads(text)
            except json.JSONDecodeError:
                continue
            model=extract_model(event,model)
            for chunk in iter_json_strings(event):
                answer=salvage_from_text(chunk,task)
                if answer and (answer.get('task')==task or answer.get('version')==1):
                    candidates.append(answer)
    return (candidates[-1] if candidates else None),model


def newest_session(started_at,root=None):
    root=Path(root) if root else Path.home()/'.codex'/'sessions'
    if not root.is_dir():
        return None
    newest=None
    newest_mtime=started_at-5
    for path in root.rglob('rollout-*.jsonl'):
        try:
            mtime=path.stat().st_mtime
        except OSError:
            continue
        if mtime>=newest_mtime and (newest is None or mtime>=newest.stat().st_mtime):
            newest=path
            newest_mtime=mtime
    return newest


def salvage_answer(task,output_path,stdout,stderr,started_at,session_root=None):
    model=None
    output_path=Path(output_path)
    if output_path.is_file():
        answer=salvage_from_text(output_path.read_text(encoding='utf-8'),task)
        if answer:
            return answer,model
    for raw in (stdout,stderr):
        text=raw.decode('utf-8','replace') if isinstance(raw,(bytes,bytearray)) else (raw or '')
        answer=salvage_from_text(text,task)
        if answer:
            return answer,model
    session=newest_session(started_at,session_root)
    if session:
        answer,model=salvage_from_session(session,task)
        if answer:
            return answer,model
    return None,model


WINDOWS_CMDLINE_LIMIT=32767
ARGV_SOFT_LIMIT=8192
PROMPT_FILENAME='agent-prompt.txt'


def command_line_length(command):
    return len(subprocess.list2cmdline(list(command)))


def write_prompt_file(work,prompt):
    path=Path(work)/PROMPT_FILENAME
    path.write_bytes(prompt.encode('utf-8'))
    return path


def build_command(executable, output, images, prompt=None, schema_path=None, *, selection):
    """Keep the prompt off argv and enforce the selected model and effort."""
    selection = validate_selection(selection)
    model = selection['model']
    effort = selection['reasoning_effort']
    command = [executable, '-a', 'never', 'exec', '--skip-git-repo-check', '--sandbox', 'read-only',
               '--ephemeral', '--color', 'never', '--model', model,
               '-c', f'model_reasoning_effort="{effort}"', '-o', str(output)]
    if schema_path:
        command.extend(['--output-schema', str(schema_path)])
    for image in images:
        command.extend(['-i', image])
    command.append('-')
    return command


def check_available(executable, selection, work, images):
    try:
        with StdioRpc([executable, 'app-server', '--listen', 'stdio://'], work) as rpc:
            rpc.call('initialize', {'clientInfo': {'name': 'shijing-workbench', 'version': '1.0.0'}})
            rpc.send(method='initialized')
            cursor = None
            while True:
                params = {'includeHidden': False, 'limit': 100}
                if cursor:
                    params['cursor'] = cursor
                catalog = rpc.call('model/list', params)
                model = next((row for row in catalog['data'] if row['id'] == selection['model']), None)
                next_cursor = catalog.get('nextCursor')
                if model or not next_cursor:
                    break
                if next_cursor == cursor:
                    raise RpcError('model/list cursor did not advance')
                cursor = next_cursor
    except (OSError, KeyError, RpcError) as exc:
        raise AgentRouteError('backend_unavailable', 'Codex CLI 型号目录不可读取：' + str(exc)) from exc
    if not model:
        raise AgentRouteError('model_unavailable', 'Codex CLI 当前账号没有所选型号：' + selection['model'])
    if selection['reasoning_effort'] not in [item['reasoningEffort'] for item in model['supportedReasoningEfforts']]:
        raise AgentRouteError('model_unavailable', 'Codex CLI 所选型号不支持该推理强度')
    if images and 'image' not in model.get('inputModalities', ['text', 'image']):
        raise AgentRouteError('model_unavailable', 'Codex CLI 所选型号不支持图片输入')


def prepare_prompt(task, payload):
    if task in {'storyboard_plan', 'storyboard_review'}:
        from production_storyboard_job import curated_payload
        safe = curated_payload(payload)
    elif task == 'first_sample':
        if payload.get('template_study') is True:
            frames = [{k: row[k] for k in ('frame_id', 'second')} for row in payload['frames']]
            return (
                '逐张查看附图。仅用消息返回紧凑 JSON，勿调用工具。'
                '返回 version:1, task:first_sample, rules:{text_safe_box,title_style,font_hierarchy,'
                'decorative_text_overlap,speech_aligned_reveal}（每项短句，口播未知写待证）和 frame_observations。'
                '按原顺序，每帧填写 frame_id、second、mode（opening/ending/presenter/side/full/other）、'
                'align（left/center/right/unknown）、observation（中文短句）。'
                'content_type 只能是 introduction、definition、list、comparison、process、'
                'illustrated、example、formula、summary、other。判断依据是内容组织。'
                'visible_title 逐字抄录一个清晰标题或小标题，勿把字幕当标题。'
                '按 1920×1080 参考画布给边界 [x,y,w,h]。可辨时记录 '
                'title:{box,align,color,background,weight,radius,marker:{box,color}}、body（可见正文占用范围）、'
                'side_board、presenter_box、image_boxes（只含教学配图，无图填 []）、text_boxes。'
                '模糊的几何与风格字段省略。不要猜测字体名、无法辨别的字重或包装素材。'
                '\n输入帧：' + json.dumps(frames, ensure_ascii=False)
            )
        safe = {k: payload[k] for k in ('frames', 'required_rules', 'common_rules') if k in payload}
    elif task == 'review_design':
        safe = {k: payload[k] for k in ('frames', 'rules', 'scenes', 'checks', 'round',
                                        'instruction', 'common_rules', 'context') if k in payload}
    elif task == 'common_rules':
        safe = {**payload, 'frames': [{k: f[k] for k in ('video', 'second') if k in f}
                                      for f in payload.get('frames', [])]}
    else:
        safe = payload
    return task_instruction(task) + '\n不得读取或输出在线 AI 配置及密钥。输入：' + json.dumps(safe, ensure_ascii=False)


def transport_metadata(task, selection, version, model, effort, source, session_id):
    # These fields are transport evidence, never text self-reported by the model.
    return dict(task=task, task_type=TASK_ROUTES[task], backend=selection['backend'],
                cli_version=version, requested_model=selection['model'], model=model,
                selected_model=model, actual_model=None, reasoning_effort=selection['reasoning_effort'],
                selected_reasoning_effort=effort, model_evidence=source, session_id=session_id)


def save_answer(response_path, answer, task, selection, version, model, effort, source, session_id):
    from atomic_json import write
    answer.update(transport_metadata(task, selection, version, model, effort, source, session_id), version=1)
    write(response_path, answer)


def command_line_too_long_error(exc=None,length=None):
    if length is not None:
        detail=f'command line length {length}'
    elif exc is not None and getattr(exc,'winerror',None):
        detail=f'WinError {exc.winerror}'
    elif exc is not None and str(exc).strip():
        detail=str(exc).replace('\n',' ')[:200]
    else:
        detail='WinError 206'
    return RuntimeError(
        f'Codex CLI command line too long ({detail}). '
        f'Prompt was written to {PROMPT_FILENAME} and must be passed via stdin, not argv.'
    )


def run_codex(command,work,prompt_path,timeout=ADAPTER_TIMEOUT):
    length=command_line_length(command)
    if length>=WINDOWS_CMDLINE_LIMIT:
        raise command_line_too_long_error(length=length)
    try:
        with Path(prompt_path).open('rb') as stdin_file:
            return subprocess.run(command,cwd=str(work),stdin=stdin_file,capture_output=True,timeout=timeout,check=False)
    except FileNotFoundError as exc:
        if getattr(exc,'winerror',None)==206 or '206' in str(exc) or '太长' in str(exc) or 'too long' in str(exc).lower():
            raise command_line_too_long_error(exc) from exc
        raise
    except OSError as exc:
        if getattr(exc,'winerror',None)==206 or '太长' in str(exc) or 'too long' in str(exc).lower():
            raise command_line_too_long_error(exc) from exc
        raise


def looks_like_unknown_schema_flag(detail):
    text=(detail or '').lower()
    return 'output-schema' in text and any(mark in text for mark in ('unknown','unexpected','unrecognized','invalid'))


def main(request_path, response_path):
    request = json.loads(Path(request_path).read_text(encoding='utf-8'))
    task, payload = request['task'], request['payload']
    timeout = validate_timeout(request.get('timeout_seconds', ADAPTER_TIMEOUT))
    selection = validate_selection(request.get('agent'))
    if selection['backend'] != 'codex':
        raise AgentRouteError('backend_unavailable', 'Codex 适配器收到不同的后端设置')
    work = Path(request_path).parent
    executable = find_codex()
    version = cli_version(executable)
    images = image_paths(payload)
    (work / 'agent-cli-version.txt').write_text(version, encoding='utf-8')
    check_available(executable, selection, work, images)
    prompt_path = write_prompt_file(work, prepare_prompt(task, payload))
    output = Path(response_path).with_suffix('.codex.txt')
    output.unlink(missing_ok=True)
    command = build_command(executable, output, images, selection=selection)
    failure = None
    try:
        result = run_codex(command, work, prompt_path, timeout=timeout)
        stdout, stderr = result.stdout or b'', result.stderr or b''
    except subprocess.TimeoutExpired as exc:
        stdout, stderr = exc.stdout or b'', exc.stderr or b''
        failure = exc
    except RuntimeError as exc:
        write_bytes(work/'agent-cli-stderr.txt', str(exc))
        raise
    write_bytes(work/'agent-cli-stdout.txt', stdout)
    write_bytes(work/'agent-cli-stderr.txt', stderr)
    if failure is None and result.returncode:
        detail = (stderr or stdout).decode('utf-8', 'replace').strip()
        reject_unavailable('Codex CLI', detail)
        raise RuntimeError('Codex CLI failed: ' + detail)
    banner = stderr.decode('utf-8', 'replace')
    def banner_value(key):
        return next((line.split(':', 1)[1].strip() for line in banner.splitlines()
                     if line.startswith(key + ':')), None)

    model = banner_value('model')
    effort = banner_value('reasoning effort')
    if (model and model != selection['model']) or (effort and effort != selection['reasoning_effort']):
        raise AgentRouteError('model_unavailable', 'Codex CLI 实际会话型号或推理强度与请求不符')
    if model:
        from atomic_json import write
        write(work / 'agent-session.json', transport_metadata(
            task, selection, version, model, effort, 'codex_exec_banner', banner_value('session id')))
    answer = salvage_from_text(output.read_text(encoding='utf-8'), task) if output.is_file() else None
    if not answer and failure is not None:
        if model:
            answer = salvage_from_text(stdout.decode('utf-8', 'replace'), task)
        if not answer:
            raise AgentAdapterError('timeout_without_salvage', f'Codex CLI 等待 {timeout} 秒超时，未获得完整回复') from failure
    if not answer:
        reject_unavailable('Codex CLI', banner)
        if classify_failure(RuntimeError(banner)) == 'usage_limit':
            raise AgentAdapterError('usage_limit', REASON_LABELS['usage_limit'])
        raise AgentAdapterError('invalid_response', 'Codex CLI 没有返回有效 JSON 对象')
    save_answer(response_path, answer, task, selection, version, model, effort,
                'codex_exec_banner' if model else None, banner_value('session id'))


if __name__=='__main__':
    adapter_exit(main, sys.argv[1:])

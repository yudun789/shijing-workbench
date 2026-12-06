"""Recover native Codex output without permitting the agent to select arbitrary local files."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from shutil import copy2
import subprocess
import time

from PIL import Image

from atomic_json import write
from codex_agent_adapter import cli_version, find_codex
from production_storyboard_p1 import file_sha, ratio_matches


def generated_image(events, answer, generated_root):
    threads = {event.get('thread_id') for event in events if event.get('type') == 'thread.started'}
    if len(threads) != 1:
        raise ValueError('Codex 生图未返回唯一的新会话')
    session, = threads
    if not isinstance(session, str) or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', session):
        raise ValueError('Codex 生图会话 ID 无效')
    names = set(re.findall(r'\b(?:exec-[0-9a-f-]{36}|call_[0-9A-Za-z_-]{8,64})\.png\b', answer, re.I))
    root = Path(generated_root).resolve()
    session_root = (root / session).resolve()
    if len(names) != 1 or session_root.parent != root:
        raise ValueError('Codex 生图未指明该会话中唯一提交的原图')
    path = (session_root / names.pop()).resolve()
    if path.parent != session_root or not path.is_file():
        raise ValueError('Codex 生图原图不在本次会话的生成目录')
    return session, path


def generate(item, route, work, output):
    work.mkdir(parents=True, exist_ok=False)
    executable = find_codex()
    answer_path = work / '最终回复.txt'
    event_path = work / '事件.jsonl'
    prompt = ('调用本会话原生 image generation 工具生成一张图片。仅使用以下文字；'
              '勿读取其他项目文件或下载、裁切、缩放、代码绘制。'
              '构图底线：只画干净的教学主体插画或示意图，严禁自绘顶部标题栏、底部总结条、装饰边框或大段中文说明；'
              '若提示词要求简短部位标注，须严格忠于提示词，严禁自行编造未提及的因果箭头、对比结论或数值。'
              '完成后回复原生 PNG 的完整路径（仅一个），不需要复制。\n\n' + item['prompt'])
    (work / '完整提示词.txt').write_text(prompt, encoding='utf-8')
    args = [executable, 'exec', '--skip-git-repo-check', '--sandbox', 'workspace-write', '--ephemeral',
            '--json', '--color', 'never', '--model', route['model'], '-c',
            'model_reasoning_effort=' + json.dumps(route['reasoning_effort']), '--enable', 'image_generation',
            '-C', str(work), '-o', str(answer_path), '-']
    started = time.monotonic()
    record = {'backend': 'codex-cli', 'model': route['model'], 'reasoning_effort': route['reasoning_effort'],
              'cli_version': cli_version(executable), 'at': datetime.now(timezone.utc).isoformat(),
              'prompt_sha256': item['prompt_sha256'], 'full_prompt_sha256': sha256(prompt.encode()).hexdigest()}
    try:
        with event_path.open('wb') as events, (work / 'CLI诊断.log').open('wb') as errors:
            result = subprocess.run(args, input=prompt.encode(), stdout=events, stderr=errors, cwd=work,
                                    timeout=420, check=False)
        payloads = [json.loads(line) for line in event_path.read_text(encoding='utf-8').splitlines() if line.strip()]
        if result.returncode:
            failures = [event.get('message', '') for event in payloads if event.get('type') == 'error']
            if any('usage limit' in message.lower() or 'quota' in message.lower() for message in failures):
                raise ValueError('Codex 账号额度已用完，恢复后可从队列重试。已完成的同提示词配图将保留。')
            raise ValueError(f'Codex CLI 生图退出码 {result.returncode}，请查看任务的生图诊断记录')
        home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
        session, path = generated_image(payloads, answer_path.read_text(encoding='utf-8'), home / 'generated_images')
        with Image.open(path) as im:
            if im.format != 'PNG' or im.width * im.height > 1920 * 1080 * 8:
                raise ValueError('Codex 返回的原图不是支持的 PNG')
            pixels = im.size
            im.verify()
        record.update(execution_ref=session, image_sha256=file_sha(path), pixels=list(pixels))
        if not ratio_matches(pixels, item['slot']):
            raise ValueError(f'原图 {pixels[0]}×{pixels[1]} 与规划的槽位比例不符，请调整后重新生成')
        recovered = work / '原图.png'
        copy2(path, recovered)
        copy2(recovered, output)
        if record['image_sha256'] != file_sha(output):
            raise ValueError('回收成图指纹与会话原图不一致')
        record['status'] = 'passed'
        return record
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        record.update(status='blocked', error=str(exc))
        raise ValueError('Codex CLI 生图未通过：' + str(exc)) from exc
    finally:
        record['elapsed_seconds'] = round(time.monotonic() - started, 3)
        write(work / '生图回执.json', record)

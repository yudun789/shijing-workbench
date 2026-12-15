"""Production P1 job: plan with the configured Agent, generate images, then review evidence."""
import re
import time
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from shutil import copy2

from PIL import Image, ImageDraw, ImageFont, ImageOps

from agent_routing import image_route, provenance, required_route
from atomic_json import read, write
from decision_engine import digest
from local_agent import invoke
from production_storyboard_p1 import (
    FPS, checked_text, file_sha, source_join_evidence, verify_evidence,
)
from production_store import current_design_signature, scene_signature, now, uid
from production_quota import QuotaGuardPaused, check_codex_quota
from production_storyboard_images import IMAGE_POLICY_VERSION, image_cache_meta


PLAN = """为这节课制作可编辑分镜。仅用文本消息直接返回单个完整合法 JSON，不要调用任何工具或读写文件。返回 version:1,task:storyboard_plan,plan,draft。
配图数量与版式必须用项目带图统计、批准模板和规则决定。缺同类样片容量时用已有证据的版式或有教学理由的纯文字；不要编造阈值、色值证据、讲师姓名或批准。
按 candidate_order 依次参考同模式骨架，优先本项目主动加入、再本项目批准、最后公共批准。禁用 excluded_ids，allow_novel 为 false 且同模式有候选时必须选用。每幕在 not_selected_reasons 中逐条填写未采用候选的 skeleton_id 和具体教学原因 reason。
plan.scenes 与 draft.scenes 一一对应，从剪后 0 秒开始。每幕 plan 写 start_frame（30 帧时基）、visual_mode（full/side/presenter/full_presenter）、reason（是否配图的教学理由）、images，另填批准的 skeleton_id+skeleton_version 或 is_new_pattern:true+new_pattern_reason+new_pattern_evidence。人名条按 namebar_config 区分：teacher_asset 用本课专属单层，blank_shared_with_text 用公共无字条加上方原生姓名文字双层，并依据 namebar_reference 对齐位置与出入场。
每幅教学图写 layer_id（draft 当前幕中从 1 开始的图层位置）、slot:[x,y,w,h]（整数）、origin（generated/courseware/photograph）、content、anchor（口播原句）、anchor_frame（剪后整数帧，图片此时可见）。anchor_frame 优先选 words 中该词播报的起帧；仅为覆盖跳帧时可选紧邻词元 15 帧内的换气点，且必须落在当前幕内。只要有教学配图，只有 slots.images 存在的骨架才可引用。其余必须标注新创版式，使用项目同类容量证据。generated 再写 composition，source 在 draft 里填 illustration:planned。已有课件／实拍写 source_asset 与 source_reference。讲师同屏的图写 role:main。generated 配图只画干净的教学主体与必要简短部位名，禁止在图内自绘顶部标题栏、底部边条、装饰外框或大段中文句子与因果公式（完整文字解释与数据放旁边的可编辑正文层，避免各图各自画出不同顶栏底条或编造错误箭头/多车型混指）。
plan.multi_image_decisions 是数组，每段多图填 scene_starts（连续幕起帧）、mode（full_screen/lecturer_sequential/split_scenes）、relationship（comparison/listing）、detail（normal/high）、reason。全屏同屏多图用互不重叠的等大槽位，每图 caption_layer_id 对应可见文字。比例须在该项目版式计数的实测区间内，教学图可见宽至少 288px。原生出图优先用 CLI 可产的 3:2、2:3 或 1:1 槽位。比例（image_to_body = 教学图面积之和 ÷ 同幕全部正文与标签外接框面积，不是配图占画布面积比）须在该项目版式计数的实测区间内。side 侧板每幕最多 1 个 role:body 图层（简短一组正文提示，多行可合并在同一 body 图层内，多条较长要点应拆幕或换用 full 全屏板）。同课所有 origin:generated 配图的 composition 必须使用完全一致的画风、渲染媒介、底色与光照描述（例如全部统一为洁净浅色底三维工程渲染，或全部统一为扁平矢量图解），严禁同课内混用三维渲染与纯白底扁平图导致跨图风格割裂。
plan.jump_reviews 按输入 joins 的 ID 填 {status:confirmed/continuous/pending,observation,exception?}。用附带的相邻原片核对，比较人物在完整画面中的横纵位置。输入 known_jump_reviews 是与本轮粗剪指纹绑定的人工确认点。实际跳帧优先对齐全屏切换或可见的幕内变化，无覆盖时须有具体例外。pending 会阻断。不存在的接点不填。
draft 另含 fonts（若有候选字体，title、body 必须选择输入中的有效 ID）。每幕 draft 填 start（start_frame/30）、title、sample_ref（使用实际输入参考编号）、visual_mode、layers。每层须有 kind（text/image/rect/person）、x,y,w,h,opacity。文字再含 role（title/body/label/package）、text,size,weight（100–900 数字，如 400/500/700）,color,align,line_height。图片给 source，包装只用输入 assets 中登记的标识。人物是 kind:person；用人物背景串讲，知识点用侧板或全屏。有背景板时用人物收束；若背景对应样片是讲师开场，则保留讲师开场；若配置了人名条（namebar_config 或 opening_namebar），首次讲师开场与整课结尾（最后一幕）讲师收束均须在讲师图层上方放置对应人名条。
如需幕内变化，加 draft.scenes[].mid_changes:[{frame,trigger,description,layers:[{layer_id,after:{x,y,w,h,opacity 中参与变化的字段}}]}]。正文与口播先后须一致。未在口播中逐字出现的概括性分组小标题/标签，必须显式填写 reveal_at（秒），且不得晚于下方对应条目，避免自动词匹配造成实际出字倒序。分条出现的正文（body）与对应标签（label）也须显式填写相对本幕起点的 reveal_at，按阅读顺序（同行从左到右、多行自上而下）单调不减（同行左侧标签与右侧正文可填相同或递增秒数），避免正文留空退回短语自动匹配导致提前出字或倒序。所有 reveal_at 均为相对本幕起点 start 的秒数（从 0 开始，范围 0 至本幕时长减 1 帧，禁止填写整课绝对秒数）。不要做成整页截图或在设计稿内加转场。
对照实际 packaging 的分图（P 编号）选用已登记底板。按同类样片的实际用色与色块覆盖量组织标题、要点与编号。浅底包装用实样的轻描边、胶囊和小标记，勿用大面积深色替代（多个并列标签或卡片避免批量填充深色实底，以免渲染深底占比超标）。讲师头顶须完整，按画布或出镜框内沿保留上方空间，前景取景已裁掉的部分先修正再排。kind:person 未加出镜框（frame）时底层素材为 1920×1080 全幅抠像并按 contain 缩放，严禁填窄竖框（如 720×1020 会导致人物缩小并悬空截断）；侧板右置讲师须保持 16:9 比例并贴齐画布底边（y+h=1080，如 x:500..620, y:0, w:1920, h:1080，允许 x+w 超出 1920 仅将透明留白移出画外），使人物比例和底边衔接与同类样片一致。实际暗色占比、配色覆盖和讲师前景会在渲染后校验。有 prior 时，修改意见未涉及的图像内容、构图及槽位按原字段照录，这样可以重用原图。单幕退改有从 0 开始的 target_index。保持幕数、起帧和其他幕 JSON 原样，只改目标幕。若调整会波及其他幕或时间，请在 note 提示整课退改。"""

REVIEW = """逐幕对照提供的项目样片和实际渲染画面，独立核验整课配图。仅用文本消息直接返回单个完整合法 JSON，不要调用任何工具或读写文件。返回 version:1,task:storyboard_review。
返回 approved（布尔值）、note、design_issues（待改问题的文字数组）、sample_review（按 scenes 顺序逐幕填 {scene_id,sample_ref,approved,note}；每条 note 描述实见关系）、common_rule_review（逐条输入规则填 {rule_id,status:adopted/exception/not_applicable,note,scene_ids}）、project_rule_exceptions（只针对本轮测量违例，逐项 {rule_id,scene_id,reason}）。
返回 image_review:{consistent:boolean,note:string,items:[{image_id,scene_ids,accepted:boolean,note:string}]}。用带编号的实际配图联系图逐幅检查媒介、光照、色调、细节和构图，并跨图核对同课风格约束。逐幅 note 应描述可见证据，风格统一不等于教学内容正确；不合格就拒绝并指出具体不一致。无配图时 items=[] 并说明，不冒充已核对多图。
有 prior_feedback 时提供 learning，逐项 {issue,cause,change,next_check,rule,applies_when}，将修改整理成下一课可复用规则。只能声明从所附画面看得出的结论。程序门禁与人工审核继续独立执行。"""


def agent_instruction(task):
    return PLAN if task == 'storyboard_plan' else REVIEW


def check_skin_approval(store, project):
    from production_template_library import project_library
    from production_storyboard_p1 import style_identity
    if store is None:
        return
    skin = project_library(store, project['id']).get('approved_skin')
    style_identity(skin)


def storyboard_failure_guidance(error, has_existing_design=False):
    message = str(error or '')
    reason = getattr(error, 'reason', None)
    source = str(reason or message).lower()
    if not reason and 'Traceback (most recent call last):' in message:
        source = ''
    detail = message.strip()
    clean_detail = (isinstance(error, ValueError) and 0 < len(detail) <= 240
                    and detail == message and re.search(r'[\u4e00-\u9fff]', detail)
                    and not re.search(r'(?i)traceback|\b(?:[A-Za-z_][\w.]*(?:Error|Exception))\s*:', detail)
                    and not re.search(r'[/\\:\r\n\x00-\x1f]', detail))
    review = detail.startswith('设计 Agent 打回本版')
    review_safe = (review and isinstance(error, ValueError) and detail == message
                   and not re.search(r'(?i)traceback|\b(?:[A-Za-z_][\w.]*)?(?:Error|Exception)\s*:|\\|[A-Za-z]:|/(?:etc|Users|home|tmp|var)/|\.(?:py|js|json|exe|ps1)\b|[\x00-\x1f\x7f-\x9f]', detail))
    if review:
        brief = detail[:200] if review_safe else '审核意见包含无法安全展示的内容'
        code, summary, label, target = ('review_rejected', f'设计审核退改：{brief}。请点「继续」按审核意见自动重算。',
                                        '查看设计稿' if has_existing_design else '前往剪辑与文稿',
                                        'design' if has_existing_design else 'cuts')
    elif clean_detail and re.search(r'第\s*\d+\s*幕|实际出字倒序|出场顺序|reveal_at|storyboard-checks\.json|渲染包装|讲师头顶|讲师底边|悬空截断|图文比|侧板应使用', detail):
        code, summary, label, target = ('unknown', f'设计稿校验未通过：{detail}。请检查本课设计稿和任务设置后重试。',
                                        '查看设计稿' if has_existing_design else '前往剪辑与文稿',
                                        'design' if has_existing_design else 'cuts')
    elif clean_detail and ('生图未通过' in detail or 'Codex 生图' in detail):
        image_reason = detail.split('生图未通过', 1)[-1].lstrip('： ；') if '生图未通过' in detail else detail
        summary = '分镜配图生成未通过' + (f'：{image_reason}' if image_reason else '') + '。请检查生图设置后重试。'
        code, label, target = 'image_generation', '前往 Agent 设置', 'agent_settings'
    elif '项目配图风格尚未批准' in source or '项目皮肤' in source:
        code, summary, label, target = ('skin_unapproved', '项目皮肤或配图风格尚未批准，请先到项目皮肤确认。',
                                        '前往项目皮肤', 'project_skin')
    elif '样片' in source or '骨架' in source:
        code, summary, label, target = ('sample_missing', '项目样片或模板依据需要补齐，请检查两层模板库。',
                                        '前往两层模板库', 'template_library')
    elif any(term in source for term in ('usage_limit', '用量', '额度', '429')):
        code, summary, label, target = ('agent_quota', '设计 Agent 用量已达上限，请在额度恢复后重试。',
                                        '前往 Agent 设置', 'agent_settings')
    elif any(term in source for term in ('route_missing', 'backend_unavailable', 'model_unavailable',
                                         'cli_missing', '后端', '型号', '模型', 'cli', 'agent 设置', 'agent 后端设置', '配置')):
        code, summary, label, target = ('agent_config', '设计 Agent 配置不可用，请检查 Agent 设置。',
                                        '前往 Agent 设置', 'agent_settings')
    elif any(term in source for term in ('timeout_without_salvage', 'invalid_response', '超时',
                                         '无法使用的结果', '缺少 plan 或 draft')):
        code, summary, label, target = ('agent_timeout_or_format', '设计 Agent 超时或返回结果无法使用，请检查 Agent 设置后重试。',
                                        '前往 Agent 设置', 'agent_settings')
    elif '粗剪' in source or '删剪' in source or '口播' in source or '跳帧' in source:
        code, summary, label, target = ('cuts', '剪辑或口播时间依据需要核对，请返回剪辑与文稿。',
                                        '前往剪辑与文稿', 'cuts')
    elif '素材' in source or '文件' in source:
        code, summary, label, target = ('materials', '生成所需素材无法使用，请检查素材准备。',
                                        '前往素材准备', 'materials')
    else:
        code, summary, label, target = ('unknown', '设计稿生成未完成，请检查本课设计稿和任务设置后重试。',
                                        '查看设计稿' if has_existing_design else '前往剪辑与文稿',
                                        'design' if has_existing_design else 'cuts')
        if clean_detail:
            summary = f'设计稿校验未通过：{detail}。请检查本课设计稿和任务设置后重试。'
    return {'code': code, 'summary': summary, 'action_label': label, 'action_target': target}


def check_request(project, lesson, options, store=None):
    from production_agent_flow import require_inputs
    from production_agent_policy import active
    from production_layered_design import basis
    if not active(project):
        raise ValueError('当前项目未启用分层制作流程')
    check_skin_approval(store, project)
    if options.get('basis') != basis(project, lesson):
        raise ValueError('课节、素材或设计稿已变化，请刷新后重新提交')
    require_inputs(project, lesson)
    if any(scene.get('locked') for scene in lesson['scenes']):
        raise ValueError('当前课节有锁定画面，请先核对锁定状态')
    target = options.get('scene_id')
    prior = (lesson.get('layered_design') or {}).get('storyboard_review')
    if target and (not prior or target not in {scene['id'] for scene in lesson['scenes']}):
        raise ValueError('该画面暂无可逐幕重算的配图计划，请改用整课重算')
    if options.get('feedback'):
        checked_text(options['feedback'], '本次修改意见')


def prior_version(lesson):
    data = lesson.get('layered_design') or {}
    if not data.get('storyboard_review'):
        return None
    folder = Path(data['folder'])
    plan = read(folder / 'storyboard-plan.json')
    draft = read(folder / 'draft.json')
    if len(draft['scenes']) != len(lesson['scenes']) or len(plan['scenes']) != len(lesson['scenes']):
        raise ValueError('当前分镜数量与规划不一致，请使用整课退改')
    for row, scene in zip(draft['scenes'], lesson['scenes'], strict=True):
        current = scene['plan']
        row.update(start=current['scene']['start'], title=current['scene']['title'],
                   layers=deepcopy(current['layers']))
        for key in ('sample_ref', 'visual_mode'):
            if key in current:
                row[key] = current[key]
    return {'plan': plan, 'draft': draft, 'folder': folder}


def contact_frames(rows, folder, prefix, columns=3, limit=6):
    """Make labelled visual inputs without sending file paths to the reviewing model."""
    result = []
    width, height = (720, 445) if columns == 2 else (480, 310)
    font = ImageFont.load_default(size=20)
    for start in range(0, len(rows), limit):
        page = rows[start:start + limit]
        canvas = Image.new('RGB', (columns * width, ((len(page) + columns - 1) // columns) * height), '#f5f7fb')
        draw = ImageDraw.Draw(canvas)
        for i, row in enumerate(page):
            x, y = (i % columns) * width, (i // columns) * height
            with Image.open(row['path']) as img:
                pic = ImageOps.contain(img.convert('RGB'), (width - 8, height - 40))
                canvas.paste(pic, (x + (width - pic.width) // 2, y + 5))
            draw.text((x + 8, y + height - 36), row['id'], fill='#1f2937',font=font)
        path = folder / f'{prefix}-{start // limit + 1:02d}.jpg'
        canvas.save(path, quality=91)
        result.append({'frame_id': path.stem, 'path': str(path), 'order': [row['id'] for row in page]})
    return result


def phrase_windows(words):
    windows = []
    for start, end, text in words:
        if (windows and text and windows[-1][2] and start - windows[-1][1] <= 11
                and len(windows[-1][2]) + len(text) <= 12):
            windows[-1][1] = max(windows[-1][1], end)
            windows[-1][2] += text
        else:
            windows.append([start, end, text])
    return windows


def namebar_reference_for_prompt(value):
    if isinstance(value, dict):
        return {key: namebar_reference_for_prompt(item) for key, item in value.items()
                if key not in ('path', 'fingerprint')}
    if isinstance(value, list):
        return [namebar_reference_for_prompt(item) for item in value]
    if isinstance(value, str) and Path(value).is_absolute():
        return None
    return value


def curated_payload(payload):
    safe = {**payload, 'frames': [{k: item[k] for k in ('frame_id', 'order')} for item in payload['frames']]}
    if 'words' in payload:
        safe['words'] = phrase_windows(payload['words'])
    rules = payload.get('rules') or {}
    if 'common' in rules:
        fields = ('id', 'title', 'category', 'instruction', 'condition', 'check', 'exception',
                  'confidence', 'source_version')
        safe['rules'] = {**rules, 'common': [{k: row[k] for k in fields if k in row} for row in rules['common']]}
    if payload.get('namebar_reference'):
        safe['namebar_reference'] = namebar_reference_for_prompt(payload['namebar_reference'])
    config = payload.get('namebar_config')
    if config:
        fields = ('mode', 'status', 'scope', 'source', 'requires_text_layer', 'lecturer', 'reference')
        bar = {k: config[k] for k in fields if k in config}
        if bar.get('reference'):
            bar['reference'] = namebar_reference_for_prompt(bar['reference'])
        motion = config.get('motion') or (config.get('asset') or {}).get('motion')
        if motion:
            bar['motion'] = {k: motion[k] for k in ('duration', 'full_canvas') if k in motion}
        safe['namebar_config'] = bar
    if 'fonts' in payload:
        resolved = payload.get('resolved_design_fonts', {})
        fields = ('family', 'name', 'role', 'postscript_name', 'role_hint')
        fonts = {}
        for key, row in payload['fonts'].items():
            font = {k: row.get(k) or resolved.get(key, {}).get(k) for k in fields}
            fonts[key] = {k: value for k, value in font.items() if value}
        safe['fonts'] = fonts
    return safe


def known_jump_reviews(lesson, joins):
    existing = lesson.get('confirmed_rough_jumps') or {}
    if existing.get('rough_signature') != (lesson.get('rough_audio') or {}).get('signature'):
        return {}
    return {key: {'status': 'confirmed', 'observation': reason, 'source': 'human_review'}
            for key, reason in existing.get('points', {}).items()
            if key in {join['id'] for join in joins} and isinstance(reason, str) and reason.strip()}


def combined_feedback(user_feedback, prior_feedback):
    user = str(user_feedback).strip() if user_feedback is not None else ''
    prior = str(prior_feedback).strip() if prior_feedback is not None else ''
    if user and prior and user != prior:
        return (f'人工退改要求：\n{user}\n\n'
                f'上轮校验或视觉审核退改意见（须与人工要求一并满足）：\n{prior}')
    return user or prior or None


def plan_proposal(store, project, lesson, folder, context, job, previous, target, route, progress, work):
    from production_layered_design import lesson_timing
    from production_storyboard_p1 import style_identity
    timing = lesson_timing(lesson)
    frame_map = context['storyboard_p1']
    refs = [f for f in context['sample_frames'] if Path(f['path']).is_file()]
    # Keep each represented mode first, then include additional references across the lesson.
    firsts = {mode: next(f for f in refs if f.get('mode') == mode) for mode in dict.fromkeys(f.get('mode') for f in refs)}
    sample_refs = list(firsts.values())
    sample_refs += [f for f in refs if f not in sample_refs][:12]
    attachments = [{'id': f['id'], 'path': f['path']} for f in sample_refs]
    joins = source_join_evidence(lesson['assets']['main_video']['path'], frame_map['joins'], folder)
    frames = contact_frames(attachments, work, '项目样片')
    packaging = [{**row, 'id':f'P{i:02d}'} for i, row in enumerate(context['packaging_choices'], 1)
                 if Path(row['preview']).is_file()]
    frames += contact_frames([{'id':p['id'],'path':p['preview']} for p in packaging], work, '实际底板')
    for name, pair in joins.items():
        frames.extend(contact_frames([{'id': f'{name}-{label}', 'path': pair[label]['path']} for label in ('before', 'after')],
                                     work, name, columns=2, limit=2))
    capacity = frame_map['capacity_basis']
    skin = frame_map['skin']
    assessment = None
    if skin and skin.get('image_style') != '待后续确认':
        assessment = style_identity(skin)
    payload = {
        'lesson': lesson['name'], 'duration_frames': round(timing['duration'] * FPS),
        'transcript': context['transcript'],
        'words': [[round(w['start'] * FPS), round(w['end'] * FPS), w.get('display') or w.get('text')] for w in timing['words']],
        'references': [{k: f.get(k) for k in ('id', 'second', 'mode')} for f in sample_refs],
        'frames': frames, 'known_jump_reviews': known_jump_reviews(lesson, frame_map['joins']),
        'joins': frame_map['joins'], 'visual_candidates': frame_map['visual_candidates'],
        'capacity': {key: value['range'] for key, value in capacity['groups'].items()},
        'layout_regions': context['regions'], 'style': assessment,
        'fonts': {key: {k: f[k] for k in ('family', 'name', 'role') if k in f}
                  for key, f in context['fonts'].items()},
        'resolved_design_fonts':{key:{k:font.get(k) for k in ('source','postscript_name','role_hint','sizes')}
                                 for key,font in context['fonts'].items()},
        'assets': list(context['assets']), 'according_to_ppt': context['according_to_ppt'],
        'packaging': [{key:p[key] for key in ('id','source','role','name')} for p in packaging],
        'opening_namebar': context['reusable_namebar'], 'teacher_ending': context['teacher_ending'],
        'namebar_config':context.get('namebar_config'),'namebar_reference':context.get('namebar_reference'),
        'rules': context['production_rules'],
        'feedback': combined_feedback(job['options'].get('feedback'), (previous or {}).get('feedback')),
    }
    for field in ('candidate_order','preferred_ids','excluded_ids','allow_novel'):
        payload[field] = frame_map.get(field, True if field=='allow_novel' else [])
    payload['skeletons'] = {key: {k: row.get(k) for k in ('version', 'mode', 'content_type', 'slots', 'applies',
                                                         'priority_tier','recommend_reason')}
                            for key, row in frame_map['skeletons'].items()}
    if previous:
        payload.update(prior={'plan': previous['plan'], 'draft': {key: value for key, value in previous['draft'].items()
                                                                 if key in ('scenes', 'fonts')}},
                       target_index=target)
        # File locations and runtime receipts stay local.
        rows = deepcopy(previous['draft']['scenes'])
        for row in rows:
            for layer in row.get('layers', []):
                for key in ('path', 'url', 'fingerprint', 'source_alpha', 'moving_asset'):
                    layer.pop(key, None)
        payload['prior']['draft']['scenes'] = rows
    return invoke(store.folder(project['id']), work / '反重力规划', 'storyboard_plan',
                  payload, progress, selection=route, settings_directory=store.directory, adapter_timeout=900)


def scope_revision(plan, draft, previous, index):
    if index is None:
        return plan, draft
    for key, current in (('plan', plan), ('draft', draft)):
        old = previous[key]['scenes']
        rows = current.get('scenes')
        if not isinstance(rows, list) or len(rows) != len(old):
            raise ValueError('单幕退改涉及分镜切分，请使用整课退改')
        clock = 'start_frame' if key == 'plan' else 'start'
        if any(not isinstance(row, dict) or row.get(clock) != old[i][clock] for i, row in enumerate(rows)):
            raise ValueError('单幕退改涉及时间切分，请使用整课退改')
        # Only adopt the target row. Retained scenes and their shared timing data come from the prior version.
        current['scenes'] = [row if i == index else deepcopy(old[i]) for i, row in enumerate(rows)]
    if any(plan.get(key, []) != previous['plan'].get(key, []) for key in ('multi_image_decisions', 'jump_reviews')):
        raise ValueError('单幕退改涉及多图组或跳帧处理，请使用整课退改')
    if draft.get('fonts', {}) != previous['draft'].get('fonts', {}):
        raise ValueError('单幕退改涉及整课字体，请使用整课退改')
    for key in ('plan', 'draft'):
        current = plan if key == 'plan' else draft
        rows = current['scenes']
        current.clear()
        current.update(deepcopy(previous[key]), scenes=rows)
    return plan, draft


def check_before_images(draft, locked, context, timing, *, target=None):
    from production_layered_design import (checked_layer, checked_reveal_at, sample_style_rows, selected_fonts,
                                           validate_effective_reveal_order, validate_spoken_order,
                                           verify_opening_namebar, verify_teacher_ending)
    rows = draft.get('scenes')
    if not isinstance(rows, list) or len(rows) != len(locked['scenes']) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('配图计划与实际分镜不对应')
    selected_fonts(draft, context['fonts'])
    sample_style_rows(rows, context)
    verify_opening_namebar(rows, context)
    verify_teacher_ending(rows, context)
    starts = []
    preview_scenes = []
    for scene_index, (row, planned) in enumerate(zip(rows, locked['scenes'], strict=True), 1):
        at = row.get('start')
        if (type(at) not in (int, float) or abs(at * FPS - planned['start_frame']) > .06
                or row.get('visual_mode') != planned['visual_mode']):
            raise ValueError('分镜时点或版式与锁定方案不一致')
        starts.append(planned['start_frame'] / FPS)
        end = (locked['scenes'][scene_index]['start_frame'] / FPS
               if scene_index < len(rows) else timing['duration'])
        layers = deepcopy(row['layers'])
        if target is not None and scene_index - 1 != target:
            preview_scenes.append({'id': f'preview-{scene_index}', 'plan': {
                'scene': {'title': row['title'], 'start': starts[-1], 'end': end}, 'layers': layers}})
            continue
        for image in planned['images']:
            key = image.get('layer_id')
            if type(key) is not int or not 1 <= key <= len(layers) or layers[key - 1].get('kind') != 'image':
                raise ValueError('配图计划须与实际图片图层一一对应')
            layer = layers[key - 1]
            if [layer.get(k) for k in ('x', 'y', 'w', 'h')] != image['slot']:
                raise ValueError('计划槽位与分镜图层尺寸不一致')
            if image['origin'] == 'generated':
                layer['source'] = 'illustration:planned'
        preview_layers = []
        for index, layer in enumerate(layers, 1):
            checked = checked_layer(layer, index, {*context['assets'], 'person', 'illustration:planned'})
            if 'reveal_at' in layer:
                checked['reveal_at'] = checked_reveal_at(layer['reveal_at'], checked['kind'], starts[-1], end,
                                                        scene_index=scene_index)
            preview_layers.append(checked)
        text_ids = {layer['id'] for layer in preview_layers if layer['kind'] == 'text'}
        for raw, checked in zip(layers, preview_layers, strict=True):
            if 'cue_with' not in raw:
                continue
            ids = raw['cue_with']
            is_text_backing = checked['kind'] == 'rect' or (checked['kind'] == 'image' and checked.get('decoration'))
            if (not is_text_backing or not isinstance(ids, list) or not ids
                    or any(type(key) is not int or key not in text_ids for key in ids)):
                raise ValueError(f'第 {scene_index} 幕 cue_with 须引用同幕文字图层编号')
            checked['cue_with'] = list(dict.fromkeys(ids))
        preview_scenes.append({'id': f'preview-{scene_index}', 'plan': {
            'scene': {'title': row.get('title', ''), 'start': starts[-1], 'end': end},
            'layers': preview_layers}})
    words = timing.get('words') or []
    validate_spoken_order(rows, starts, timing['duration'], words)
    validate_effective_reveal_order(preview_scenes, words)


def _saved(path):
    try:
        value = read(path)
        return value if isinstance(value, dict) else {}
    except (ValueError, OSError):
        return {}


def _references(context):
    hashes = set(context.get('reference_hashes') or [])
    for frame in context.get('sample_frames') or []:
        path = Path(frame.get('path') or '')
        if path.is_file():
            hashes.add(file_sha(path))
    return sorted(hashes)


def _cached_images(folder, previous):
    cached = {}
    def add(path, receipt):
        if isinstance(receipt, dict) and receipt.get('status') == 'passed':
            key = receipt.get('cache_key', receipt.get('prompt_sha256'))
            if isinstance(key, str):
                cached.setdefault(key, []).append((path, receipt))
    for status in sorted((folder / 'image-jobs').glob('*/attempt-*/生图回执.json'), reverse=True):
        add(status.with_name('原图.png'), _saved(status))
    if previous and previous.get('folder'):
        proof = (previous.get('draft') or {}).get('storyboard_p1') or {}
        for source, receipt in proof.get('image_receipts', {}).items():
            add(Path(previous['folder']) / 'illustrations' / Path(source.split(':')[-1]).name, receipt)
    return cached


def _cache_hit(cached, meta, item, legacy):
    keys = [meta['cache_key']]
    if legacy:
        keys.append(item['prompt_sha256'])
    for key in keys:
        for path, receipt in cached.get(key, []):
            if 'cache_key' not in receipt and not legacy:
                continue
            if any(k in receipt and receipt[k] != v for k, v in meta.items()):
                continue
            if receipt.get('prompt_sha256') != item['prompt_sha256']:
                continue
            try:
                if path.is_file() and receipt.get('image_sha256') == file_sha(path):
                    return path, receipt
            except OSError:
                continue


class _ImageBatch:
    '''Freeze the exact route and keys used for both checkpointing and dispatch.'''
    def __init__(self, store, locked, target, context, references):
        self.route = None
        self.tasks = []
        for index, row in enumerate(locked['scenes']):
            if target is not None and index != target:
                continue
            for item in row.get('images', []):
                if item['origin'] != 'generated':
                    continue
                if self.route is None:
                    self.route = image_route(store.directory) if store else {}
                options = dict(style=locked.get('style'), route=self.route, reference_hashes=references,
                               policy_version=context.get('policy_version', locked.get('policy_version', IMAGE_POLICY_VERSION)))
                # Old, read-only attempts may only have a prompt fingerprint.
                prompt_item = {'prompt': '', **item}
                meta = image_cache_meta(prompt_item, **options)
                self.tasks.append((index, item, meta))


def _record_image_call(store, project, lesson_id, job_id, item, meta, outcome, started,
                       quota=None, failure=None, retry_reason=None, receipt=None):
    row = dict(id=uid(), project_id=(project or {}).get('id'), lesson_id=lesson_id, job_id=job_id,
               purpose='分镜配图', step='generate_images', source_model=meta['model'], model=meta['model'],
               reasoning_effort=meta['reasoning_effort'], backend='codex-cli',
               execution_ref=(receipt or {}).get('execution_ref'), cache_hit=outcome == 'reused',
               outcome=outcome, status=outcome, reserved=0.0, actual=0.0,
               elapsed_seconds=round(time.monotonic() - started, 3), failure_category=failure,
               retry_reason=retry_reason, quota_snapshot=quota, prompt_sha256=item['prompt_sha256'],
               cache_key=meta['cache_key'], at=now())
    if project is not None:
        def append(current):
            current.setdefault('calls', []).append(row)
        if row['project_id'] and lesson_id and hasattr(store, 'mutate'):
            store.mutate(row['project_id'], 'storyboard_image_call', append)
        if not project.get('calls') or project['calls'][-1] is not row:
            append(project)
    return row


def attach_images(store, locked, draft, folder, previous, progress, *, target=None, project=None,
                  lesson_id=None, job_id=None, context=None, allow_quota_override=False):
    from production_storyboard_images import generate
    if isinstance(context, _ImageBatch):
        batch = context
    else:
        if context is None:
            path = folder / 'lesson-context.json'
            context = read(path) if path.exists() else {}
        batch = _ImageBatch(store, locked, target, context, _references(context))
    destination = folder / 'illustrations'
    destination.mkdir(exist_ok=True)
    receipts = {}
    cached = _cached_images(folder, previous)
    for idx, (_, actual) in enumerate(zip(locked['scenes'], draft['scenes'], strict=True)):
        layers = actual.get('layers')
        if not isinstance(layers, list):
            raise ValueError('分镜草稿须提供可编辑图层')
        if target is not None and idx != target:
            old = previous['draft'].get('storyboard_p1', {}).get('image_receipts', {})
            for layer in layers:
                source = layer.get('source')
                if source in old and old[source].get('image_sha256') == file_sha(layer['path']):
                    receipts[source] = old[source]
                    copy2(layer['path'], destination / Path(source.split(':')[-1]).name)

    tasks = []
    for index, item, meta in batch.tasks:
        layers = draft['scenes'][index]['layers']
        lid = item.get('layer_id')
        if type(lid) is not int or not 1 <= lid <= len(layers) or layers[lid - 1].get('kind') != 'image':
            raise ValueError('生成图必须绑定同幕实际图片图层')
        name = f's{index + 1:03d}-l{lid:02d}.png'
        source = 'illustration:' + name
        layers[lid - 1]['source'] = source
        legacy = (project is None and not locked.get('style') and not batch.route
                  and not meta['reference_hashes'] and meta['policy_version'] == IMAGE_POLICY_VERSION)
        hit = _cache_hit(cached, meta, item, legacy)
        tasks.append((hit, index, source, destination / name, item, meta))
    hits = sum(bool(task[0]) for task in tasks)
    summary = dict(planned=len(tasks), cache_hits=hits, to_generate=len(tasks) - hits, generated=0,
                   reused=0, failed=0, quota_paused=0, quota_snapshot=None, calls=[])
    summary_path = folder / 'image-dispatch-summary.json'
    write(summary_path, summary)
    # Account for all verified hits even if the first new dispatch is paused.
    for hit, index, source, path, item, meta in sorted(tasks, key=lambda task: not task[0]):
        started = time.monotonic()
        quota = retry = failure = receipt = None
        outcome = 'failed'
        attempt = None
        if not hit:
            progress('storyboard_images', f'正在检查第 {index + 1} 幕配图额度')
        try:
            if hit:
                original, receipt = hit
                if original != path and (not path.is_file() or file_sha(path) != receipt['image_sha256']):
                    copy2(original, path)
                if file_sha(path) != receipt['image_sha256']:
                    raise ValueError('复用的原图指纹不一致')
                receipts[source] = {**receipt, 'reused': True}
                outcome = 'reused'
            else:
                if allow_quota_override is not True:
                    # A project threshold may change while a long image batch is running.
                    current = project
                    if project and project.get('revision') and lesson_id and hasattr(store, 'load'):
                        latest = store.load(project['id'])
                        if latest.get('revision', 0) > project['revision']:
                            current = latest
                    quota = check_codex_quota(project=current, settings_dir=getattr(store, 'directory', None))
                    summary['quota_snapshot'] = quota
                    if not quota['ok']:
                        raise QuotaGuardPaused(quota)
                else:
                    quota = summary['quota_snapshot'] = {'status': 'manual_override'}
                root = folder / 'image-jobs' / path.stem
                attempts = [int(p.name[8:]) for p in root.glob('attempt-*') if p.name[8:].isdigit()]
                if attempts:
                    retry = '上次尝试未通过或当前输入与缓存不符'
                attempt = root / f'attempt-{max(attempts, default=0) + 1:02d}'
                receipt = generate(item, batch.route, attempt, path, cache_meta=meta)
                receipts[source] = receipt
                outcome = 'retried' if retry else 'generated'
        except QuotaGuardPaused as exc:
            outcome, failure, retry = 'quota_paused', exc.category, str(exc)
            raise
        except Exception as exc:
            receipt = _saved(attempt / '生图回执.json') if attempt else {}
            failure = receipt.get('failure_category') or ('io_error' if isinstance(exc, OSError) else 'cli_error')
            raise
        finally:
            summary['generated' if outcome == 'retried' else outcome] += 1
            summary['calls'].append(_record_image_call(store, project, lesson_id, job_id, item, meta, outcome,
                                                        started, quota, failure, retry, receipt))
            write(summary_path, summary)
    draft['storyboard_p1'] = {'plan_digest': locked['digest'], 'image_receipts': receipts}
    return receipts


def image_review(answer, expected):
    report = answer['image_review']
    rows = report.get('items')
    if type(report.get('consistent')) is not bool or not isinstance(rows, list):
        raise ValueError('同课配图审核须给出整体一致性和逐图结果')
    note = checked_text(report.get('note'), '同课配图审核的可见依据')
    if len(rows) != len(expected) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('配图审核没有覆盖整课实际使用的每张图')
    remaining = set(expected)
    for row in rows:
        key = row.get('image_id')
        if (not isinstance(key, str) or key not in remaining or row.get('scene_ids') != expected[key]['scene_ids']
                or type(row.get('accepted')) is not bool):
            raise ValueError('配图审核引用了错误或重复的图片／分镜')
        checked_text(row.get('note'), '逐图审核的实际画面依据')
        remaining.remove(key)
    passed = report['consistent'] and all(row['accepted'] for row in rows)
    return {'status': 'passed' if expected and passed else 'blocked' if expected else 'no_images',
            'note': note, 'items': [{**expected[row['image_id']], 'accepted': row['accepted'], 'note': row['note'].strip()}
                                    for row in rows]}


def review_render(store, project, folder, context, manifest, route, feedback, progress, work):
    refs = {row['id']: row for row in context['sample_frames']}
    scenes = []
    expected = {}
    reviewed_slots = {}
    attachments = []
    used_refs = set()
    for scene in manifest['scenes']:
        plan = scene['plan']
        sid = scene['id']
        ref = plan['sample_ref']
        scenes.append({'scene_id': sid, 'sample_ref': ref, 'scene': plan['scene'],
                       'skeleton_decision':plan.get('skeleton_decision'),
                       'image_reason': plan['storyboard_p1']['planning']['reason']})
        attachments.append({'id': sid, 'path': plan['composition_preview']['path']})
        if ref not in used_refs:
            attachments.append({'id': ref, 'path': refs[ref]['path']})
            used_refs.add(ref)
        for layer in _teaching_images(scene):
            identity = file_sha(layer['path'])
            reviewed_slots[sid, layer['id']] = identity
            existing = next((row for row in expected.values() if row['sha256'] == identity), None)
            if existing:
                if sid not in existing['scene_ids']:
                    existing['scene_ids'].append(sid)
                continue
            key = f'I{len(expected) + 1:03d}'
            expected[key] = {'image_id': key, 'scene_ids': [sid], 'sha256': identity, 'path': layer['path']}
    frames = contact_frames(attachments, work, '分镜与样片') + contact_frames(
        [{'id': key, 'path': value['path']} for key, value in expected.items()], work, '整课配图')
    rules = context['production_rules']
    payload = {'frames': frames, 'scenes': scenes, 'rules': rules, 'prior_feedback': feedback,
               'image_ids': [{k: value[k] for k in ('image_id', 'scene_ids')} for value in expected.values()],
               'checks': read(folder / 'rule-checks.json')['project'],
               'style': read(folder / 'storyboard-plan.lock.json')['style']}
    answer = invoke(store.folder(project['id']), work / '反重力审核', 'storyboard_review',
                    payload, progress, selection=route, settings_directory=store.directory, adapter_timeout=900)
    visual = image_review(answer, expected)
    visual['bindings'] = _baseline_bindings(visual, manifest['scenes'], reviewed_slots)
    write(work / '视觉审核核验.json', visual)
    return answer, visual


def rejection_feedback(exc, folder):
    checks_path = folder / 'storyboard-checks.json'
    if not checks_path.is_file():
        return str(exc)
    try:
        checks = read(checks_path)
    except (OSError, ValueError):
        return str(exc)
    if not isinstance(checks, dict) or checks.get('status') != 'blocked' or not checks.get('issues'):
        return str(exc)
    scene_numbers = {row['scene_id']: i for i, row in enumerate(checks.get('scene_checks', []), 1)
                     if isinstance(row, dict) and row.get('scene_id')}
    details = []
    seen = set()
    for issue in checks['issues']:
        if not isinstance(issue, dict):
            continue
        scene, code, detail = (issue.get(key) for key in ('scene', 'code', 'detail'))
        key = (scene, code, detail)
        if key in seen or not code or not detail:
            continue
        seen.add(key)
        location = f'第 {scene_numbers[scene]} 幕（{scene}）' if scene in scene_numbers else (f'场景 {scene}' if scene else '全课')
        if issue.get('frame') is not None:
            location += f'，帧 {issue["frame"]}'
        suggestions = issue.get('adjustments') or []
        suggestion = f'；建议：{"、".join(suggestions)}' if suggestions else ''
        details.append(f'{location}｜{code}｜{detail}{suggestion}')
        if len(details) == 20:
            break
    return f'{exc}\n逐幕阻断明细：\n' + '\n'.join(details) if details else str(exc)


def review_rejection_feedback(note, issues, visual, review):
    sections = [note]
    pending = list(dict.fromkeys(issue.strip() for issue in (issues or [])
                                 if isinstance(issue, str) and issue.strip()))[:10]
    if pending:
        sections.append('待改清单：\n' + '\n'.join(f'- {issue}' for issue in pending))

    image_items = visual.get('items') if isinstance(visual, dict) else None
    image_details = []
    for item in image_items if isinstance(image_items, list) else []:
        if not isinstance(item, dict):
            continue
        image_id = item.get('image_id') or '未标识配图'
        scene_ids = item.get('scene_ids')
        scenes = '、'.join(str(scene) for scene in scene_ids) if isinstance(scene_ids, list) else ''
        status = ('通过可复用' if item.get('accepted') is True else
                  '打回须重改' if item.get('accepted') is False else '审核状态未标明')
        image_details.append(f'- {image_id}｜关联分镜：{scenes or "未标明"}｜{status}｜{item.get("note") or "未说明原因"}')
    if image_details:
        sections.append('逐图审核明细：\n' + '\n'.join(image_details))

    sample_review = review.get('sample_review') if isinstance(review, dict) else None
    scene_details = []
    for item in sample_review if isinstance(sample_review, list) else []:
        if isinstance(item, dict) and item.get('approved') is False:
            scene_details.append(f'- {item.get("scene_id") or "未标识分镜"}｜{item.get("note") or "未说明原因"}')
    if scene_details:
        sections.append('未通过分镜：\n' + '\n'.join(scene_details))
    return '\n'.join(sections)


STORYBOARD_STEPS = ('plan_anchors', 'layout_image_plan', 'generate_images', 'render_layers', 'visual_review')


class _Checkpoints:
    def __init__(self, folder, job):
        self.path = folder / 'step_checkpoints.json'
        saved = _saved(self.path)
        self.steps = job['step_checkpoints'] = {
            key: saved[key] if isinstance(saved.get(key), dict) else self.pending() for key in STORYBOARD_STEPS}

    @staticmethod
    def pending():
        return dict(status='pending', input_digest=None, output_digest=None, reused=False)

    def matches(self, key, inputs, output):
        old = self.steps[key]
        return (old.get('status') == 'passed' and old.get('input_digest') == digest(inputs)
                and output is not None and old.get('output_digest') == output)

    def invalidate_after(self, key):
        for later in STORYBOARD_STEPS[STORYBOARD_STEPS.index(key) + 1:]:
            self.steps[later] = self.pending()

    @contextmanager
    def run(self, key, inputs, reuse=False):
        if not reuse:
            self.steps[key] = self.pending()
            self.invalidate_after(key)
        row = self.steps[key]
        row.update(status='running', input_digest=digest(inputs), reused=reuse)
        write(self.path, self.steps)
        try:
            yield row
        except Exception as exc:
            row.update(status='quota_paused' if isinstance(exc, QuotaGuardPaused) else 'failed', reused=False)
            self.invalidate_after(key)
            raise
        else:
            row['status'] = 'passed'
        finally:
            write(self.path, self.steps)


def _layout_output(locked, plan_agent):
    return digest([locked, plan_agent]) if locked and 'digest' in locked else None


def _manifest_valid(folder, manifest):
    from production_media import fingerprint
    if not manifest.get('digest') or not isinstance(manifest.get('scenes'), list):
        return False
    if manifest.get('session') != _saved(folder / 'session.json'):
        return False
    if digest({k: v for k, v in manifest.items() if k != 'digest'}) != manifest['digest']:
        return False
    try:
        for scene in manifest['scenes']:
            plan = scene['plan']
            preview = plan['storyboard_p1']['rendered_preview']
            if file_sha(preview['path']) != preview['sha256']:
                return False
            for layer in plan['layers']:
                if layer.get('path'):
                    if fingerprint(layer['path']) != layer.get('fingerprint'):
                        return False
        if manifest.get('storyboard_p1'):
            verify_evidence(manifest['storyboard_p1'], folder, require_visual=True)
    except (OSError, KeyError, ValueError, TypeError):
        return False
    return True


def execute(service, job, project, lesson, work, progress):
    from production_layered_design import (lesson_timing, lock_session_image_plan, prepare, publish, render_session)
    store = service.store
    options = job['options']
    check_request(project, lesson, options, store=store)
    route = required_route('storyboard_plan', store.directory)
    job['execution_path'] = [' · '.join(route[k] for k in ('backend', 'model', 'reasoning_effort'))]
    prior = prior_version(lesson)
    target = next((i for i, s in enumerate(lesson['scenes']) if s['id'] == options.get('scene_id')), None)
    retained = ({s['id']: scene_signature(s) for i, s in enumerate(lesson['scenes']) if i != target}
                if target is not None else None)
    prep = prepare(store, project, lesson, according_to_ppt=options['according_to_ppt'],
                   session_id=job['id'], storyboard_job=job['id'])
    folder = Path(prep['folder'])
    context = read(folder / 'lesson-context.json')
    rejected = folder / 'storyboard-rejected.json'
    if rejected.is_file():
        rejected_data = read(rejected)
        if target is None:
            prior = {**rejected_data, 'folder': folder}
        elif prior and str(rejected_data.get('feedback') or '').strip():
            prior = {**prior, 'feedback': rejected_data['feedback']}
    run_count = max((int(p.name[8:]) for p in work.glob('attempt-*') if p.name[8:].isdigit()), default=0)
    work = work / f'attempt-{run_count + 1:02d}'
    work.mkdir()
    checkpoints = _Checkpoints(folder, job)
    job.pop('image_summary', None)
    frames = context['storyboard_p1']
    accepted = known_jump_reviews(lesson, frames['joins'])
    timing = lesson_timing(lesson)
    refs = _references(context)
    anchor_inputs = [project['id'], lesson['id'], job['id'], options, route, target, retained, accepted,
                     {k: lesson.get(k) for k in ('input_version', 'transcript', 'documents', 'cuts', 'words')},
                     timing, context.get('transcript'), frames['joins'], PLAN,
                     {k: v for k, v in (prior or {}).items() if k != 'folder'},
                     rejected.stat().st_mtime_ns if rejected.is_file() else None]
    plan = _saved(folder / 'storyboard-plan.json')
    locked = _saved(folder / 'storyboard-plan.lock.json')
    draft = _saved(folder / 'draft.json')
    agent = _saved(folder / 'storyboard-agent.json')
    plan_agent = agent.get('plan_agent')
    layout_basis = [project.get('style_version'), context, refs, IMAGE_POLICY_VERSION]
    anchors = checkpoints.steps['plan_anchors']
    layout = checkpoints.steps['layout_image_plan']
    reuse_plan = (checkpoints.matches('plan_anchors', anchor_inputs, digest([plan, timing.get('duration')]))
                  and checkpoints.matches('layout_image_plan', [anchors['output_digest'], layout_basis],
                                          _layout_output(locked, plan_agent))
                  and agent.get('job') == job['id'] and 'plan_agent' in agent
                  and 'scenes' in draft and layout.get('draft_digest') == digest(draft))
    with checkpoints.run('plan_anchors', anchor_inputs, reuse_plan) as anchor_step:
        if not reuse_plan:
            progress('storyboard_plan', '正在根据样片、口播和粗剪生成分镜与配图计划')
            result = plan_proposal(store, project, lesson, folder, context, job, prior, target, route, progress, work)
            if accepted:
                proposed = result['plan'].get('jump_reviews') or {}
                write(work / '跳帧意见核对.json', {'agent': proposed, 'confirmed': accepted})
                result['plan']['jump_reviews'] = {**proposed, **{
                    key: {**proposed.get(key, {}), **row} for key, row in accepted.items()}}
            plan, draft = scope_revision(result['plan'], result['draft'], prior, target)
            plan_agent = provenance(result)
            write(folder / 'storyboard-plan.json', plan)
            write(folder / 'storyboard-agent.json', {'job': job['id'], 'plan_agent': plan_agent})
            anchor_step['output_digest'] = digest([plan, timing.get('duration')])
    with checkpoints.run('layout_image_plan', [anchor_step['output_digest'], layout_basis], reuse_plan) as layout:
        if not reuse_plan:
            locked = lock_session_image_plan(store, folder)
            try:
                check_before_images(draft, locked, context, timing, target=target)
            except ValueError as exc:
                write(rejected, {'feedback': str(exc), 'stage': 'check_before_images',
                                 **({'plan': plan, 'draft': draft} if target is None else {})})
                raise
            write(folder / 'draft.json', draft)
            layout.update(output_digest=_layout_output(locked, plan_agent), draft_digest=digest(draft))

    # Planning and layout share one model response. Image dispatch has its own independently
    # verified receipts and may recover a partial batch even after a layout change.
    previous_proof = draft.get('storyboard_p1')
    old_images = checkpoints.steps['generate_images'].copy()
    with checkpoints.run('generate_images', [locked.get('digest')], old_images.get('status') == 'passed') as step:
        batch = _ImageBatch(store, locked, target, context, refs)
        inputs = [locked.get('digest'), [meta['cache_key'] for _, _, meta in batch.tasks]]
        step['input_digest'] = digest(inputs)
        if old_images.get('input_digest') != step['input_digest']:
            step['reused'] = False
            checkpoints.invalidate_after('generate_images')
        write(checkpoints.path, checkpoints.steps)

        def image_progress(phase, message):
            summary = _saved(folder / 'image-dispatch-summary.json')
            if summary:
                job['image_summary'] = summary
            progress(phase, message)

        try:
            receipts = attach_images(store, locked, draft, folder, prior, image_progress, target=target,
                                     project=project, lesson_id=lesson['id'], job_id=job['id'], context=batch)
        finally:
            job['image_summary'] = _saved(folder / 'image-dispatch-summary.json')
        images_digest = digest({key: r['image_sha256'] for key, r in receipts.items()})
        step['reused'] = bool(step['reused'] and not job['image_summary'].get('to_generate')
                              and step.get('output_digest') == images_digest)
        if step['reused']:
            # Reuse is a dispatch event. Keep the exact draft bytes bound to the render proof.
            if previous_proof is not None:
                draft['storyboard_p1'] = previous_proof
        else:
            checkpoints.invalidate_after('generate_images')
            write(folder / 'draft.json', draft)
            layout['draft_digest'] = digest(draft)
        step['output_digest'] = images_digest

    manifest = _saved(folder / 'manifest.json')
    session = _saved(folder / 'session.json')
    render_inputs = [digest(draft), images_digest, session, context.get('fonts'), context.get('packaging_choices'),
                     project.get('typography'), retained]
    reuse_render = (checkpoints.matches('render_layers', render_inputs, manifest.get('digest'))
                    and checkpoints.steps['render_layers'].get('file_digest') == digest(manifest)
                    and _manifest_valid(folder, manifest))
    with checkpoints.run('render_layers', render_inputs, reuse_render) as step:
        if not reuse_render:
            progress('storyboard_render', '正在渲染并检查每幕容量、图文比例与跳帧')
            try:
                render_session(store, folder, retained_signatures=retained)
            except ValueError as exc:
                write(rejected, {'feedback': rejection_feedback(exc, folder), 'stage': 'render_session',
                                 **({'plan': plan, 'draft': draft} if target is None else {})})
                raise
            manifest = read(folder / 'manifest.json')
            step.update(output_digest=manifest['digest'], file_digest=digest(manifest))

    review_inputs = [manifest['digest'], route, options.get('feedback'), refs, REVIEW]
    review = _saved(folder / 'review.json')
    reuse_review = (review.get('approved') is True and agent.get('manifest_digest') == manifest['digest']
                    and checkpoints.matches('visual_review', review_inputs, digest([review, agent])))
    with checkpoints.run('visual_review', review_inputs, reuse_review) as step:
        if reuse_review:
            visual = agent['visual']
        else:
            progress('storyboard_review', '正在审核实际渲染和同课配图风格')
            review, visual = review_render(store, project, folder, context, manifest, route,
                                           options.get('feedback'), progress, work)
            if not review['approved'] or visual['status'] == 'blocked':
                step['output_digest'] = digest([review, visual])
                issues = review.get('design_issues') or []
                note = checked_text(review.get('note'), '退改原因')
                write(rejected, {'plan': plan, 'draft': draft,
                                 'feedback': review_rejection_feedback(note, issues, visual, review),
                                 'review': provenance(review)})
                job['result'] = {'visual_review': visual['status'],
                                 'issues': [item for item in issues if isinstance(item, str)][:20]}
                raise ValueError('设计 Agent 打回本版，按审核意见退改重算：' + note)
            receipt = {'job': job['id'], 'plan_agent': plan_agent, 'review_agent': provenance(review),
                       'visual': visual, 'manifest_digest': manifest['digest']}
            review = {**review, 'manifest_digest': manifest['digest'],
                      'scene_ids': [s['id'] for s in manifest['scenes']],
                      'imagegen': {'status': 'used' if receipts else 'skipped', 'sources': list(receipts),
                                   'note': '已按锁定提示词登记 Codex 原图' if receipts else '本版按教学理由使用已有素材或纯文'},
                      'model': review['selected_model']}
            write(folder / 'storyboard-agent.json', receipt)
            write(folder / 'review.json', review)
            step['output_digest'] = digest([review, receipt])
    with service.lock, store.lock:
        progress('storyboard_publish', '正在登记新版待审设计稿')
        current = store.load(project['id'])
        job['result'] = publish(store, current, store.lesson(current, lesson['id']), prep['id'], background_job=job['id'],
                                target_scene_id=options.get('scene_id'), retained_signatures=retained)
    job['result']['visual_review'] = visual['status']
    rejected.unlink(missing_ok=True)


def _teaching_images(scene):
    from production_layered_design import is_packaging_source
    return [layer for layer in scene['plan']['layers']
            if layer['kind'] == 'image' and not is_packaging_source(layer.get('source'))]


def _placement(layer):
    geometry = {key: layer.get(key) for key in ('x', 'y', 'w', 'h')}
    geometry['opacity'] = layer.get('opacity', 1)
    return {'geometry': geometry, 'timing': {'reveal_at': layer.get('reveal_at', 0),
                                            'visible_for': layer.get('visible_for')}}


def _baseline_bindings(visual, scenes, reviewed_slots=None):
    # The model can reorder its answers. Image IDs were assigned in manifest order.
    items = sorted(visual.get('items', []), key=lambda i: i.get('image_id', ''))
    bindings = []
    for scene in scenes:
        sid = scene['id']
        slots = [i for i in items if sid in i.get('scene_ids', []) and i.get('accepted', True)]
        layers = _teaching_images(scene)
        if len(items) == len(scenes) == len(layers) == 1 and 'scene_ids' not in items[0]:
            slots = items
        for layer in layers:
            path = layer.get('path')
            item = next((i for i in slots if i.get('layer_id') == layer['id']), None)
            if reviewed_slots:
                item = next((i for i in slots if i['sha256'] == reviewed_slots[sid, layer['id']]), None)
            if not item:
                item = next((i for i in slots if 'layer_id' not in i and i['path'] == path), None)
            if not item:
                item = next((i for i in slots if 'layer_id' not in i), None)
            if not item:
                continue
            if not reviewed_slots:
                slots.remove(item)
            bindings.append({'scene_id': sid, 'layer_id': layer['id'], 'source': layer.get('source'),
                             'approved_path': item['path'], 'approved_sha256': item['sha256'],
                             'current_path': path, 'current_sha256': item['sha256'], **_placement(layer),
                             'status': 'approved', 'manual_override': None, 'stale_reason': None})
    return bindings


def visual_bindings(store, project, lesson, *, scene_id=None, label=''):
    design = lesson.get('layered_design') or {}
    receipt = design.get('storyboard_review')
    if not receipt:
        return []
    visual = receipt.setdefault('visual', {'items': []})
    items = visual.get('items', [])
    # The earliest single-image receipts supplied only a path and digest.
    unscoped = len(items) == 1 and 'scene_ids' not in items[0] and len(lesson['scenes']) == 1
    if 'bindings' not in visual or (unscoped and not any(
            b.get('approved_sha256') or b.get('manual_override') for b in visual['bindings'])):
        original = None
        if store and design.get('folder'):
            try:
                manifest = read(store.owned_path(project['id'], design['folder']) / 'manifest.json')
                if manifest.get('digest') == receipt.get('manifest_digest'):
                    original = manifest.get('scenes')
            except (OSError, ValueError):
                pass  # require_current independently enforces the manifest and its digest.
        if not original and label:
            # Older sessions can lack manifest scenes. Use the pre-edit layer
            # placement when available, never its image bytes as approval.
            original = [(s.get('history') or [s])[-1] if s['id'] == scene_id else s for s in lesson['scenes']]
        visual['bindings'] = _baseline_bindings(visual, original or lesson['scenes'])
    bindings = visual['bindings']
    by_key = {(b['scene_id'], b['layer_id']): b for b in bindings}
    result = []
    for scene in lesson['scenes']:
        sid = scene['id']
        if scene_id is not None and sid != scene_id:
            continue
        for layer in _teaching_images(scene):
            key = sid, layer['id']
            binding = by_key.get(key)
            if binding is None:
                binding = {'scene_id': sid, 'layer_id': layer['id'], 'source': layer.get('source'),
                           'approved_path': None, 'approved_sha256': None, 'manual_override': None,
                           **_placement(layer)}
                bindings.append(binding)
            path = layer.get('path')
            try:
                actual = file_sha(store.owned_path(project['id'], path) if store else path) if path else None
            except (OSError, ValueError):
                actual = None
            override = binding.get('manual_override') or {}
            approved = override.get('accepted_sha256') or binding.get('approved_sha256')
            binding.update(current_path=path, current_sha256=actual)
            if items and not override and approved and not any(
                    i.get('sha256') == approved and sid in i.get('scene_ids', [sid])
                    and i.get('accepted', True) for i in visual.get('items', [])):
                approved = None
            reason = None
            if not approved:
                reason = '新增教学图片缺少视觉审核记录'
            elif actual != approved:
                reason = ((label + '，配图文件变更或缺失') if label else
                          binding.get('stale_reason') or '配图文件变更或缺失')
            elif any(binding.get(k) != v for k, v in _placement(layer).items()):
                reason = '配图槽位或出现时间变更'
            elif binding.get('status') == 'stale' and not label:
                reason = binding.get('stale_reason') or '待人工复核'
            binding.update(status='stale' if reason else 'human_approved' if override else 'approved',
                           stale_reason=reason)
            result.append(binding)
    return result


def binding_issue(binding):
    previous = (binding.get('manual_override') or {}).get('accepted_sha256') or binding['approved_sha256']
    return (f"分镜 {binding['scene_id']}／图层 {binding['layer_id']} 配图与视觉审核回执不一致，"
            f"{binding['stale_reason']}（SHA-256 {(previous or '未绑定')[:12]} → "
            f"{(binding['current_sha256'] or '缺失')[:12]}）")


def confirm_visual_change(store, project, lesson, scene, request):
    from production_store import now, scene_signature
    if request.get('expected_signature') != scene_signature(scene):
        raise ValueError('当前画面已有变化，请刷新并查看最新画面')
    note = request.get('note')
    if not isinstance(note, str) or not note.strip():
        raise ValueError('请填写配图核对意见')
    rows = visual_bindings(store, project, lesson, scene_id=scene['id'])
    row = next((b for b in rows if b['layer_id'] == request.get('layer_id')), None)
    if not row or row['status'] != 'stale':
        raise ValueError('当前图层没有待确认的配图差异')
    if not row['current_sha256'] or request.get('current_sha256') != row['current_sha256']:
        raise ValueError('当前配图 SHA-256 已变化，请刷新后重新核对')
    layer = next(layer for layer in scene['plan']['layers'] if layer['id'] == row['layer_id'])
    previous = (row['manual_override'] or {}).get('accepted_sha256') or row['approved_sha256']
    override = {'confirmed_at': now(), 'previous_sha256': previous, 'accepted_sha256': row['current_sha256'],
                'accepted_path': row['current_path'], 'note': note.strip()}
    row.update(status='human_approved', manual_override=override, stale_reason=None, **_placement(layer))
    scene.setdefault('edit_log', []).append({'at': override['confirmed_at'], 'label': '人工确认配图差异',
                                             'layer_id': layer['id'], 'manual_override': override})
    scene['approval'] = lesson['design_approval'] = None


def require_current(store, project, lesson, scene_id=None):
    from production_design_rules import check_snapshot
    from production_layered_design import checked_context, lesson_timing, session_image_plan
    from production_media import fingerprint
    design = lesson.get('layered_design') or {}
    if lesson.get('storyboard_rework'):
        raise ValueError('已退回重算，请先审核回传的新设计稿')
    receipt = design.get('storyboard_review')
    if not receipt:
        return
    for binding in visual_bindings(store, project, lesson, scene_id=scene_id):
        if binding['status'] == 'stale':
            scene = next(s for s in lesson['scenes'] if s['id'] == binding['scene_id'])
            preview = scene['plan'].get('storyboard_p1', {}).get('rendered_preview', {})
            issue = binding_issue(binding)
            if preview.get('path') == binding['current_path'] and preview.get('sha256') != binding['current_sha256']:
                issue += '，已审核的分镜预览文件变化，请重算设计稿'
            raise ValueError(issue)
    folder = store.owned_path(project['id'], design['folder'])
    try:
        saved = read(folder / 'session.json')
        manifest = read(folder / 'manifest.json')
        proof = manifest['storyboard_p1']
        context = checked_context(folder, saved)
        check_snapshot(store.directory, project, lesson, saved, context.get('production_rules'))
        locked = session_image_plan(store, project, lesson, lesson_timing(lesson), folder)
        from production_layered_design import library_digest, packaging_digest
        if saved.get('library_digest') != library_digest(project, lesson) or saved.get('packaging_digest') != packaging_digest(project, lesson):
            raise ValueError('项目素材或包装已更新，请重算设计稿')
        if (proof.get('status') != 'passed' or receipt['manifest_digest'] != manifest['digest'] or
                digest({key: manifest[key] for key in ('session', 'scenes', 'storyboard_p1')}) != manifest['digest']
                or receipt['design_signature'] != current_design_signature(lesson)
                or proof['plan_digest'] != locked['digest']
                or proof['draft_digest'] != digest(read(folder / 'draft.json'))):
            raise ValueError('分镜依据或待审版本已修改，请重算设计稿')
        verify_evidence(proof, folder, require_visual=True)
        for image in receipt['visual']['items']:
            if scene_id is not None and scene_id not in image.get('scene_ids', [scene_id]):
                continue
            if file_sha(store.owned_path(project['id'], image['path'])) != image['sha256']:
                raise ValueError('审核时使用的教学图片已变化，请重算设计稿')
        for scene in lesson['scenes']:
            if scene_id is not None and scene['id'] != scene_id:
                continue
            png = scene['plan']['storyboard_p1']['rendered_preview']
            if file_sha(store.owned_path(project['id'], png['path'])) != png['sha256']:
                raise ValueError('已审核的分镜预览文件变化，请重算设计稿')
            for layer in scene['plan']['layers']:
                if layer.get('path') and fingerprint(layer['path']) != layer.get('fingerprint'):
                    raise ValueError('设计稿的图层素材已变化，请重算设计稿')
    except (OSError, KeyError, TypeError) as exc:
        raise ValueError('找不到完整的配图或跳帧审核证据，请重算设计稿') from exc

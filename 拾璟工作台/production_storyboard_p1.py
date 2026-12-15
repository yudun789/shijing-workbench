"""Validate the illustrated storyboard pilot against approved skins and registered samples."""
from collections import defaultdict
from copy import deepcopy
from hashlib import file_digest, sha256
from pathlib import Path
import math

from PIL import Image, ImageChops

from atomic_json import write
from decision_engine import digest
from production_asset_registry import classify_source, is_teaching_source, source_role
from production_timing import rough_joins

WIDTH, HEIGHT = 1920, 1080
FPS = 30  # Layered design preview timebase, independent of delivery frame rate.
ANCHOR_BREATH_TOLERANCE_FRAMES = 15
MIN_WIDTH = {'value': WIDTH * .15, 'source': 'fallback', 'reference': 'V2 任务书 §6.2'}
STYLE_SUFFIXES = {
    '写实为主': '统一写实摄影质感和光照，避免卡通、插画与混合媒介。',
    '统一插画': '全课统一采用项目已审核的插画风格，保持同一媒介、线条与光照。',
    '以现有课件或实拍为主': '优先复用项目课件或实拍素材，保持项目已审核的视觉风格。',
}


def file_sha(path):
    with Path(path).open('rb') as handle:
        return file_digest(handle, 'sha256').hexdigest()


def box_area(box):
    return box[2] * box[3]


def capacity_basis(library):
    """Measure like-for-like teaching image and body slots in normalized sample geometry."""
    groups = defaultdict(list)
    distributions = defaultdict(lambda: {'frames': 0, 'with_images': 0})
    for sample in library['samples'].values():
        for row in sample['observations']:
            layout = row['layout']
            mode = row['mode']
            images = layout.get('images') or []
            body = layout.get('body')
            count = len(images)
            distribution = distributions[mode + '/' + row['content_type']]
            distribution['frames'] += 1
            distribution['with_images'] += bool(images)
            if not images or not body or not box_area(body):
                continue
            evidence = {key: row[key] for key in (
                'sample_id', 'video_sha256', 'project_sha256', 'second', 'frame_index', 'frame_sha256', 'objects')}
            evidence.update(
                body=body, images=images,
                image_widths_1080p=[round(box[2] * WIDTH, 2) for box in images],
                image_heights_1080p=[round(box[3] * HEIGHT, 2) for box in images],
                image_to_body=round(sum(map(box_area, images)) / box_area(body), 6),
            )
            groups[f'{mode}/{count}'].append(evidence)
    for row in distributions.values():
        row['illustrated_rate_in_selected_frames'] = round(row['with_images'] / row['frames'], 6)
    return {'source': 'project_sample', 'method': '教学配图框面积之和／正文框面积，不计标题；归一化画面换算至 1920×1080',
            'distribution': dict(distributions), 'minimum_visible_width': MIN_WIDTH,
            'groups': {key: {'range': [min(v['image_to_body'] for v in values),
                                      max(v['image_to_body'] for v in values)], 'frames': values,
                             'sample_count': len({v['sample_id'] for v in values})}
                       for key, values in sorted(groups.items())}}


def checked_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'请填写{label}')
    return value.strip()


ILLUSTRATION_REQUIRED = {'medium': '媒介', 'line_style': '线条', 'palette': '用色'}
ILLUSTRATION_OPTIONAL = {'texture': '材质', 'perspective': '透视', 'references': '参考图', 'forbidden': '禁用项'}
ILLUSTRATION_DESCRIPTION = '项目皮肤批准的具体插画媒介、线条及用色约束'


def normalize_illustration_style(spec=None, description=None):
    if spec is not None and not isinstance(spec, dict):
        raise ValueError('插画风格须为包含媒介、线条及用色的对象')
    if not spec:
        return None, checked_text(description, ILLUSTRATION_DESCRIPTION)
    clean = {}
    parts = []
    for key, label in (ILLUSTRATION_REQUIRED | ILLUSTRATION_OPTIONAL).items():
        value = spec.get(key)
        if key in ILLUSTRATION_OPTIONAL and (value is None or isinstance(value, str) and not value.strip()):
            continue
        value = checked_text(value, '插画' + label)
        if len(value) > 200:
            raise ValueError(f'插画{label}不能超过 200 字')
        clean[key] = value
        parts.append(f'{label}：{value}')
    if description is None or isinstance(description, str) and not description.strip():
        description = '；'.join(parts)
    return clean, checked_text(description, ILLUSTRATION_DESCRIPTION)


def frame_number(value, label):
    if type(value) is not int or value < 0:
        raise ValueError(f'{label}须为剪后时间轴的非负整数帧')
    return value


def anchor_near_speech(anchor_frame, words):
    if not words:
        return True
    anchor_time = anchor_frame / FPS
    tolerance = ANCHOR_BREATH_TOLERANCE_FRAMES / FPS
    eps = 1e-6
    return any(w['start'] - tolerance - eps <= anchor_time <= w['end'] + tolerance + eps
               for w in words)


def style_identity(skin):
    if not skin or skin.get('image_style') not in STYLE_SUFFIXES:
        raise ValueError('项目配图风格尚未批准，请先审核项目皮肤')
    mode = skin['image_style']
    colors = sorted({part['color'] for part in skin.get('roles', {}).values()
                     if isinstance(part, dict) and part.get('color')})
    base = STYLE_SUFFIXES[mode]
    if colors:
        base += '项目参考色：' + '、'.join(colors) + '。'
    if mode == '统一插画':
        description = skin.get('image_style_description')
        if isinstance(description, str) and description.strip():
            base += checked_text(description, ILLUSTRATION_DESCRIPTION)
        else:
            base += normalize_illustration_style(skin.get('image_style_spec'), description)[1]
    return {'mode': mode, 'token': skin['token'], 'version': skin['version'], 'suffix': base}


def image_prompt(item, style):
    w, h = item['slot'][2:]
    divisor = math.gcd(w, h)
    return '\n'.join((
        '图片内容：' + checked_text(item.get('content'), '每幅教学配图的内容'),
        f'槽位比例与构图：{w // divisor}:{h // divisor}，目标槽位 {w}×{h}，'
        + checked_text(item.get('composition'), '每幅生图的构图要求'),
        '项目风格：' + style['suffix'],
    ))


def image_spec(item, style):
    if not isinstance(item, dict):
        raise ValueError('配图条目无效')
    slot = item.get('slot')
    if (not isinstance(slot, list) or len(slot) != 4 or any(type(n) is not int for n in slot)
            or not 1 <= slot[2] <= WIDTH or not 1 <= slot[3] <= HEIGHT):
        raise ValueError('每幅图片需要有效的 [x,y,宽,高] 槽位')
    checked_text(item.get('anchor'), '每幅配图对应的口播原句')
    checked_text(item.get('content'), '每幅教学配图的内容')
    frame_number(item.get('anchor_frame'), '配图口播帧')
    origin = item.get('origin')
    if origin == 'generated':
        prompt = image_prompt(item, style)
        return {**item, 'prompt': prompt, 'prompt_sha256': sha256(prompt.encode('utf-8')).hexdigest()}
    if origin in ('courseware', 'photograph'):
        checked_text(item.get('source_reference'), '课件或实拍的登记出处')
        return item
    raise ValueError('配图来源须标明为生成、课件或实拍')


def validate_planning(row, policy):
    selected = row.get('skeleton_id')
    if selected in policy['excluded_ids']:
        raise ValueError('本项目已排除该骨架，不能选用')
    matches = [item for item in policy['candidates'] if item.get('mode') == row['visual_mode']]
    if not selected and matches and not policy['allow_novel']:
        raise ValueError('本项目不允许新创版式，请选用当前模式的批准骨架')
    first = matches[0] if matches else {}
    reasons = {r.get('skeleton_id'):r.get('reason') for r in row.get('not_selected_reasons', [])
               if isinstance(r, dict) and isinstance(r.get('reason'),str)}
    skipped = []
    source = 'novel'
    for item in matches:
        key = item['id']
        if key == selected:
            source = item['priority_tier']
            continue
        reason = reasons.get(key) or row.get('new_pattern_reason')
        if not reason:
            reason = ('缺少教学配图槽位' if row.get('images') and not (item.get('slots') or {}).get('images')
                      else '本幕选用了其他骨架，规划未提供单独理由')
        skipped.append(dict(skeleton_id=key, reason=reason))
    return dict(candidate_order=[item['id'] for item in matches], recommended_id=first.get('id'),
                recommended_reason=first.get('recommend_reason','没有匹配当前模式的批准骨架'),
                selected_id=selected, selected_source=source, not_selected_reasons=skipped,
                novel_reason=row.get('new_pattern_reason') if not selected else None)


def prepare_plan(document, library, public, timing):
    """Freeze planning inputs before generated images exist."""
    if not isinstance(document, dict) or not isinstance(document.get('scenes'), list):
        raise ValueError('缺少逐幕配图规划')
    rows = document['scenes']
    if not 1 <= len(rows) <= 100 or any(not isinstance(row, dict) for row in rows):
        raise ValueError('配图规划须为一到一百幕')
    duration = round(timing['duration'] * FPS)
    starts = [frame_number(row.get('start_frame'), '分镜起点') for row in rows]
    if starts[0] or any(end <= start for start, end in zip(starts, starts[1:] + [duration])):
        raise ValueError('配图规划须按剪后时间从首帧连续覆盖全课')
    from production_template_library import skeleton_candidates
    policy = skeleton_candidates(library, public)
    approved = {r['id']:r for r in policy['candidates']}
    illustrated = any(row.get('images') for row in rows)
    style = style_identity(library.get('approved_skin')) if illustrated else None
    basis = capacity_basis(library)
    joins = rough_joins(timing['kept_spans'], FPS)
    prepared = []
    for row, start, end in zip(rows, starts, starts[1:] + [duration]):
        row = deepcopy(row)
        mode = row.get('visual_mode')
        if mode not in {'side', 'full', 'full_presenter', 'presenter'}:
            raise ValueError('配图规划须明确画面版式')
        checked_text(row.get('reason'), '本幕是否配图的教学理由')
        row['skeleton_decision'] = validate_planning(row, policy)
        skeleton_id = row.get('skeleton_id')
        skeleton = approved.get(checked_text(skeleton_id, '已批准骨架编号')) if skeleton_id is not None else None
        if row.get('skeleton_id'):
            if (not skeleton or not skeleton.get('version') or skeleton['version'] != row.get('skeleton_version')
                    or skeleton.get('mode') != mode or row.get('is_new_pattern')):
                raise ValueError('骨架未批准、版本过期或与本幕版式不符')
        elif row.get('is_new_pattern') is True:
            checked_text(row.get('new_pattern_reason'), '新创版式的理由')
            checked_text(row.get('new_pattern_evidence'), '新创版式的参考依据')
        else:
            raise ValueError('每幕须引用批准骨架或标注新创版式')
        images = row.get('images')
        if not isinstance(images, list) or len(images) > 40:
            raise ValueError('配图须逐幅登记')
        if skeleton and images and not (skeleton.get('slots') or {}).get('images'):
            raise ValueError('该批准骨架没有教学配图槽位，请另选已批准的带图骨架或注明新创版式')
        row['images'] = [image_spec(item, style) for item in images]
        if any(not start <= item['anchor_frame'] < end for item in row['images']):
            raise ValueError('配图口播锚点须落在该幕实际时间内')
        for image in row['images']:
            windows = timing.get('words') or []
            if not anchor_near_speech(image['anchor_frame'], windows):
                raise ValueError('配图锚点没有对应到剪后口播')
        row.update(end_frame=end, duration_seconds=(end - start) / FPS)
        row['ratio_targets'] = {k: {key: value[key] for key in ('range', 'sample_count')}
                                for k, value in basis['groups'].items() if k.startswith(mode + '/')}
        row['nearby_joins'] = [j['id'] for j in joins if start <= j['frame'] < end]
        prepared.append(row)
    reviews = document.get('jump_reviews', {})
    if not isinstance(reviews, dict) or any(not isinstance(item, dict) for item in reviews.values()):
        raise ValueError('删剪接点核对须逐点登记')
    content = {'schema': 1, 'fps': FPS, 'scenes': prepared, 'rough_digest': digest([timing['kept_spans'], timing.get('words')]),
               'joins': joins, 'capacity_basis': basis, 'style': style,
               'visual_candidates': timing.get('storyboard_visual_candidates', []),
               'multi_image_decisions': document.get('multi_image_decisions', []),
               'jump_reviews': reviews}
    return {**content, 'digest': digest(content)}


def visual_candidates(lesson, timing):
    from production_defects import for_scene
    from production_timing import source_intersections
    spans = timing['kept_spans']
    return [{**row, 'rough_intervals': source_intersections(row['source_start'], row['source_end'], spans)}
            for row in for_scene(lesson, {'source_kept_spans': spans}) if row['id'].startswith('jump-')]


def visible_layers(layers, local_frame):
    return [layer for layer in layers if layer['opacity'] > 0 and
            round(layer.get('reveal_at', 0) * FPS) <= local_frame]


def clipped_box(layer, source_size=None):
    x, y, w, h = (layer[key] for key in ('x', 'y', 'w', 'h'))
    if source_size:
        sw, sh = source_size
        scale = min(w / sw, h / sh)
        x, y = x + (w - sw * scale) / 2, y + (h - sh * scale) / 2
        w, h = sw * scale, sh * scale
    return max(0, x), max(0, y), max(0, min(x + w, WIDTH) - max(x, 0)), max(0, min(y + h, HEIGHT) - max(y, 0))


def text_ink_box(layer):
    """Bound visible glyphs in a pre-wrapped, top-aligned SVG foreignObject."""
    from decision_engine import wrap_text
    from semantic_layout_feedback import font_at

    x, y, w, h = (layer[key] for key in ('x', 'y', 'w', 'h'))
    size = layer.get('size', 32)
    step = size * layer.get('line_height', 1.2)
    align = {'center': .5, 'right': 1}.get(layer.get('align'), 0)
    text = layer.get('text', '')

    class EstimatedFont:
        def getlength(self, value):
            return sum(.55 if c.isascii() else 1 for c in value) * size

        def getbbox(self, value):
            return 0, 0, self.getlength(value), size

        def getmetrics(self):
            return size, 0

    def measure(font):
        ascent, descent = font.getmetrics()
        top = (step - ascent - descent) / 2
        boxes = []
        for index, line in enumerate(wrap_text(text, w, font)):
            if index * step >= h:
                break
            if not line.strip():
                continue
            left = (w - font.getlength(line)) * align + font.getlength(line[:len(line)-len(line.lstrip())])
            a, b, c, d = font.getbbox(line.strip())
            row = top + index * step
            boxes.append((left + a, row + b, left + c, row + d))
        if not boxes:
            return 0, 0, 0, 0
        x1 = max(0, min(box[0] for box in boxes))
        y1 = max(0, min(box[1] for box in boxes))
        x2 = min(w, max(box[2] for box in boxes))
        y2 = min(h, max(box[3] for box in boxes))
        return clipped_box(dict(x=x+x1, y=y+y1, w=max(0, x2-x1), h=max(0, y2-y1)))

    try:
        role = 'title' if layer.get('role') == 'title' else 'body'
        return measure(font_at(round(size), layer.get('weight', 500), role))
    except (OSError, ValueError, AttributeError, TypeError):
        return measure(EstimatedFont())


def bounds_area(boxes):
    if not boxes:
        return 0
    return ((max(x + w for x, y, w, h in boxes) - min(x for x, y, w, h in boxes))
            * (max(y + h for x, y, w, h in boxes) - min(y for x, y, w, h in boxes)))


def decoded_image(layer):
    with Image.open(layer['path']) as image:
        image.load()
        pixels = image.size
        if 'A' in image.getbands() or 'transparency' in image.info:
            return pixels, image.convert('RGBA').getchannel('A').getbbox()
    return pixels, (0, 0, *pixels)


def content_box(layer, size, alpha_box):
    if not alpha_box:
        return (0, 0, 0, 0)
    sw, sh = size
    ax, ay, bx, by = alpha_box
    scale = min(layer['w'] / sw, layer['h'] / sh)
    return clipped_box({'x': layer['x'] + (layer['w'] - sw * scale) / 2 + ax * scale,
                        'y': layer['y'] + (layer['h'] - sh * scale) / 2 + ay * scale,
                        'w': (bx - ax) * scale, 'h': (by - ay) * scale})


def ratio_matches(pixels, slot):
    sw, sh = pixels
    w, h = slot[2:]
    return abs(sw * h - sh * w) <= max(w, h)  # Permit one source pixel of rounding.


def add_issue(issues, scene, frame, code, detail, *suggestions):
    issues.append({'scene': scene, 'frame': frame, 'code': code, 'detail': detail,
                   'adjustments': list(suggestions)})


def teaching_layers(layers):
    return [layer for layer in layers if layer['kind'] == 'image'
            and is_teaching_source(layer['source'])
            and not layer.get('decoration')]


def binds_images(row, layers, receipts, issues, sid):
    actual = {layer['id']: layer for layer in teaching_layers(layers)}
    planned = {}
    for item in row['images']:
        key = frame_number(item.get('layer_id'), '配图图层编号')
        if key in planned or key not in actual:
            add_issue(issues, sid, row['start_frame'], 'binding', '计划须与实际教学配图图层一一对应')
            continue
        layer = actual[key]
        planned[key] = item
        if [layer[k] for k in ('x', 'y', 'w', 'h')] != item['slot']:
            add_issue(issues, sid, row['start_frame'], 'slot', '实际图层和已规划槽位不一致', '改回规划槽位或重做配图计划')
        if item['origin'] == 'generated':
            receipt = receipts.get(layer['source']) or {}
            if (not isinstance(receipt, dict) or not classify_source(layer['source'])['generated']
                    or receipt.get('image_sha256') != file_sha(layer['path'])
                    or receipt.get('prompt_sha256') != item['prompt_sha256']
                    or not all(isinstance(receipt.get(k), str) and receipt[k].strip()
                               for k in ('backend', 'model', 'execution_ref'))):
                add_issue(issues, sid, row['start_frame'], 'generation_receipt', '生成图缺少与提示词及实际文件对应的执行留痕')
            pixels, _ = decoded_image(layer)
            if not ratio_matches(pixels, item['slot']):
                add_issue(issues, sid, row['start_frame'], 'aspect', f'生成图实际为 {pixels[0]}×{pixels[1]}，与槽位宽高比不符',
                          '按槽位原生比例重新生图', '改用有实证支持且比例匹配的版式')
        elif item.get('source_asset') != layer['source']:
            add_issue(issues, sid, row['start_frame'], 'source', '实际使用的课件或实拍图与登记素材不一致')
    if actual.keys() != planned.keys():
        add_issue(issues, sid, row['start_frame'], 'binding', '有实际教学图未在配图计划中登记')
    return planned


def overlap(a, b):
    return min(a[0] + a[2], b[0] + b[2]) > max(a[0], b[0]) and min(a[1] + a[3], b[1] + b[3]) > max(a[1], b[1])


def measure_state(row, layers, planned, frame, issues, sid, *, check_ratio=True):
    from production_layered_design import layered_visual_mode
    mode = layered_visual_mode(layers)
    text = {layer['id']: clipped_box(layer) for layer in layers
            if layer['kind'] == 'text' and layer['role'] in {'body', 'label'}}
    image_layers = teaching_layers(layers)
    boxes = [content_box(layer, *decoded_image(layer)) for layer in image_layers]
    count = len(boxes)
    if count and mode not in {'side', 'full', 'full_presenter'}:
        add_issue(issues, sid, frame, 'mode_capacity', '此可见状态的版式没有教学配图容量', '换用有教学图区的版式')
    if mode in {'side', 'full_presenter'} and count > 1:
        add_issue(issues, sid, frame, 'person_capacity', f'讲师同屏时出现 {count} 张教学图，同一状态最多一张主图',
                  '换全屏板', '拆成多张分镜', '顺序展示')
    if mode in {'side', 'full_presenter'} and count == 1 and planned.get(image_layers[0]['id'], {}).get('role') != 'main':
        add_issue(issues, sid, frame, 'main_image', '讲师同屏的配图应是本次讲解的主图', '保留一张主图或改用全屏板')
    if mode == 'side' and len([layer for layer in layers if layer['kind'] == 'text' and layer['role'] == 'body']) > 1:
        add_issue(issues, sid, frame, 'side_copy', '侧板应使用简短的一组正文提示', '删减文字', '拆幕或换全屏板')
    if mode == 'full' and count > 1:
        slot_sizes = {(layer['w'], layer['h']) for layer in image_layers}
        occupied = [clipped_box(layer) for layer in image_layers]
        label_ids = [planned.get(layer['id'], {}).get('caption_layer_id') for layer in image_layers]
        if (len(slot_sizes) != 1 or any(overlap(a, b) for i, a in enumerate(occupied) for b in occupied[i+1:])
                or len(set(label_ids)) != count or not all(key in text for key in label_ids)):
            add_issue(issues, sid, frame, 'grid', '全屏多图须为不重叠的等大槽位并逐图配图注', '改为等大网格并逐图加图注', '拆幕')
    for layer, box in zip(image_layers, boxes):
        if box[2] < MIN_WIDTH['value']:
            add_issue(issues, sid, frame, 'image_size', f'图层 {layer["id"]} 可见宽 {box[2]:.1f}px，低于 288px',
                      '放大图', '换更大板式', '拆成多张分镜')
    area = bounds_area([box for box in text.values() if box_area(box)])
    ratio = round(sum(map(box_area, boxes)) / area, 6) if count and area else None
    basis = row['ratio_targets'].get(f'{mode}/{count}')
    if check_ratio and count and (not basis or ratio is None):
        add_issue(issues, sid, frame, 'ratio_basis', '该版式、图数或无正文状态缺少可复核的图文比依据',
                  '补测同类样片', '换用有图文比实测依据的版式')
    elif check_ratio and count and not basis['range'][0] <= ratio <= basis['range'][1]:
        low, high = basis['range']
        add_issue(issues, sid, frame, 'ratio_range', f'图文比 {ratio:.4f} 超出实测区间 {low:.4f}–{high:.4f}',
                  '放大图或删减文字' if ratio < low else '适量缩图或拆分镜',
                  '换用容量合适的板式')
    return {'frame': frame, 'mode': mode, 'image_count': count, 'image_to_body': ratio,
            'ratio_target': basis, 'body_area': area,
            'images': [{'layer_id': layer['id'], 'visible_box': [round(x, 3) for x in box]}
                       for layer, box in zip(image_layers, boxes)]}


def mid_changes(raw, layers, row):
    if not isinstance(raw, list) or len(raw) > 30 or any(not isinstance(value, dict) for value in raw):
        raise ValueError('幕内变化须为有时点和前后状态的条目')
    active = {layer['id']: layer for layer in deepcopy(layers)}
    previous = row['start_frame']
    for item in raw:
        frame = frame_number(item.get('frame'), '幕内变化帧')
        if not previous < frame < row['end_frame']:
            raise ValueError('幕内变化时点须在本幕内且按帧递增')
        previous = frame
        checked_text(item.get('trigger'), '触发变化的口播')
        checked_text(item.get('description'), '幕内变化的画面描述')
        edits = item.get('layers')
        if not isinstance(edits, list) or not edits or any(not isinstance(edit, dict) for edit in edits):
            raise ValueError('幕内变化须登记实际修改的图层')
        delta = []
        seen = set()
        for edit in edits:
            key = frame_number(edit.get('layer_id'), '幕内变化的图层编号')
            current = active.get(key)
            after = edit.get('after')
            limits = {'x': (-WIDTH, WIDTH), 'y': (-HEIGHT, HEIGHT), 'w': (1, WIDTH), 'h': (1, HEIGHT), 'opacity': (0, 1)}
            if (not current or key in seen or not isinstance(after, dict) or not after
                    or any(k not in limits or type(v) not in (int, float) or not limits[k][0] <= v <= limits[k][1]
                           for k, v in after.items())):
                raise ValueError('幕内变化须绑定不同的真实图层并给出有效位置、尺寸或透明度')
            before = {k: current[k] for k in after}
            if before == after:
                raise ValueError('幕内变化前后参数相同')
            current.update(after)
            seen.add(key)
            delta.append({'layer_id': key, 'before': before, 'after': after})
        yield {**item, 'layers': delta}


def state_at(layers, changes, frame, start):
    override = defaultdict(dict)
    for item in changes:
        if item['frame'] <= frame:
            for change in item['layers']:
                override[change['layer_id']].update(change['after'])
    return visible_layers([{**layer, **override[layer['id']]} for layer in layers], frame - start)


def multi_decisions(locked, states, issues):
    rows = locked['scenes']
    decisions = locked['multi_image_decisions']
    if not isinstance(decisions, list) or any(not isinstance(value, dict) for value in decisions):
        raise ValueError('多图展示须逐段登记方式与理由')
    assigned = set()
    checked = []
    for item in decisions:
        members = item.get('scene_starts')
        if (not isinstance(members, list) or not members or any(type(n) is not int for n in members)
                or members != sorted(set(members)) or assigned.intersection(members)):
            raise ValueError('多图展示的分镜起帧须唯一、连续且按时间排列')
        group = [row for row in rows if row['start_frame'] in members]
        if (len(group) != len(members) or any(a['end_frame'] != b['start_frame'] for a, b in zip(group, group[1:]))
                or sum(len(row['images']) for row in group) < 2):
            raise ValueError('多图展示须关联实际含至少两张图片的连续分镜')
        checked_text(item.get('reason'), '多图展示选择该方式的理由')
        if item.get('relationship') not in {'comparison', 'listing'} or item.get('detail') not in {'high', 'normal'}:
            raise ValueError('多图展示须记录对比／罗列关系与细节程度')
        start, end = members[0], group[-1]['end_frame']
        discontinuities = [join['id'] for join in locked['joins'] if start < join['frame'] < end
                           and locked['jump_reviews'].get(join['id'], {}).get('status') != 'continuous']
        choice = item.get('mode')
        if choice == 'lecturer_sequential':
            valid = (all(row['visual_mode'] in {'side', 'full_presenter'} for row in group)
                     and not discontinuities and item['relationship'] != 'comparison'
                     and all(state['image_count'] <= 1 for at in members for state in states[at])
                     and all(len({image['anchor_frame'] for image in row['images']}) == len(row['images']) for row in group))
        elif choice == 'full_screen':
            valid = all(row['visual_mode'] == 'full' for row in group)
            if item['relationship'] == 'comparison':
                valid = valid and any(s['image_count'] > 1 for at in members for s in states[at])
        elif choice == 'split_scenes':
            valid = len(members) > 1 and all(len(row['images']) == 1 for row in group)
        else:
            raise ValueError('多图展示须选择讲师同屏顺序、全屏展示或拆幕')
        for row in group:
            tally = defaultdict(int)
            for state, following in zip(states[row['start_frame']], [*states[row['start_frame']][1:], {'frame': row['end_frame']}]):
                for image in state['images']:
                    if image['visible_box'][2] >= MIN_WIDTH['value']:
                        tally[image['layer_id']] += following['frame'] - state['frame']
            if any(tally[image['layer_id']] <= 0 for image in row['images']):
                valid = False
        if not valid:
            add_issue(issues, None, start, 'multi_mode', '多图选择与画面、口播或跳帧条件不一致',
                      '改用全屏对比', '拆成独立讲解分镜')
        assigned.update(members)
        checked.append({**item, 'duration_seconds': (end - start) / FPS, 'interruptions': discontinuities,
                        'anchors': [image['anchor_frame'] for row in group for image in row['images']]})
    for row in rows:
        if len(row['images']) > 1 and row['start_frame'] not in assigned:
            add_issue(issues, None, row['start_frame'], 'multi_decision', '多图分镜没有登记展示方式和理由')
    return checked


def source_join_evidence(video, joins, folder):
    from core import MEDIA_BIN
    from production_media import run
    root = folder / 'rough-join-frames'
    root.mkdir(exist_ok=True)
    evidence = {}
    if not joins:
        return evidence
    source_sha = file_sha(video)
    for join in joins:
        pair = {}
        for label, second in (('before', max(0, join['left_source_end'] - 1 / FPS)),
                              ('after', join['right_source_start'])):
            path = root / (join['id'] + '-' + label + '.png')
            run([MEDIA_BIN / 'ffmpeg.exe', '-nostdin', '-v', 'error', '-y', '-ss', f'{second:.9f}',
                 '-i', video, '-map', '0:v:0', '-frames:v', '1',
                 '-vf', 'scale=960:540:force_original_aspect_ratio=decrease', path], timeout=60)
            with Image.open(path) as image:
                image.verify()
            pair[label] = {'path': str(path), 'source_time': second, 'sha256': file_sha(path)}
        evidence[join['id']] = {'source_sha256': source_sha, **pair}
    return evidence


def full_cover(layers):
    from production_layered_design import layered_visual_mode
    if layered_visual_mode(layers) != 'full':
        return False
    for layer in layers:
        if layer['opacity'] != 1 or (layer['kind'] != 'rect' and source_role(layer.get('source')) != 'full'):
            continue
        if layer['kind'] == 'rect':
            if layer.get('radius'):
                continue
            box = clipped_box(layer)
        else:
            size, alpha = decoded_image(layer)
            if alpha != (0, 0, *size):
                continue
            with Image.open(layer['path']) as image:
                if image.convert('RGBA').getchannel('A').getextrema() != (255, 255):
                    continue
            box = content_box(layer, size, alpha)
        if box == (0, 0, WIDTH, HEIGHT):
            return True
    return False


def frame_evidence(path, rendered=False):
    with Image.open(path) as image:
        image.load()
        if rendered and image.size != (WIDTH, HEIGHT):
            raise ValueError('分镜状态图必须为完整的 1920×1080 画布')
        return {'path': str(path), 'sha256': file_sha(path), 'size': list(image.size)}


def visible_difference(a, b):
    with Image.open(a['path']) as before, Image.open(b['path']) as after:
        return before.size != after.size or ImageChops.difference(before.convert('RGB'), after.convert('RGB')).getbbox() is not None


def measure_scene_states(scene, row, changes, planned, issues):
    sid = scene['id']
    layers = scene['plan']['layers']
    start, end = row['start_frame'], row['end_frame']
    boundaries = {start, *(start + round(layer.get('reveal_at', 0) * FPS) for layer in layers),
                  *(item['frame'] for item in changes)}
    state_layers = {frame: state_at(layers, changes, frame, start) for frame in sorted(boundaries) if frame < end}
    frames = list(state_layers)
    change_frames = {change['frame'] for change in changes}
    measurements = []
    for i, frame in enumerate(frames):
        value = state_layers[frame]
        next_frame = frames[i + 1] if i + 1 < len(frames) else None
        check_ratio = (next_frame is None or next_frame in change_frames
                       or {layer['id'] for layer in teaching_layers(value)} !=
                       {layer['id'] for layer in teaching_layers(state_layers[next_frame])})
        measurements.append(measure_state(row, value, planned, frame, issues, sid, check_ratio=check_ratio))
    for image in planned.values():
        anchor_state = state_at(layers, changes, image['anchor_frame'], start)
        if image['layer_id'] not in {layer['id'] for layer in teaching_layers(anchor_state)}:
            add_issue(issues, sid, image['anchor_frame'], 'anchor_visibility', '口播提到该教学图时图层未显示',
                      '让配图在对应口播帧可见')
    return state_layers, measurements


def check_edit_states(project, lesson, scene):
    """Re-evaluate the visible states without rewriting the approved evidence."""
    from tempfile import TemporaryDirectory
    from production_layered_design import capture_scenes, validate_layers
    from production_storyboard_visual import check_states

    plan = scene['plan']
    audit = plan.get('storyboard_p1') or {}
    layers = plan['layers']
    interval = plan['scene']
    start, end = (round(interval[key] * FPS) for key in ('start', 'end'))
    row = {'start_frame': start, 'end_frame': end, 'ratio_targets': {}, **(audit.get('planning') or {})}
    changes = list(mid_changes(audit.get('mid_changes', []), layers, row))
    planned = {item['layer_id']: item for item in row.get('images', [])}
    issues = []
    states, _ = measure_scene_states(scene, row, changes, planned, issues)
    problems = []
    for visible in states.values():
        problems.extend(validate_layers(project, visible))
        teaching = teaching_layers(visible)
        ink = {layer['id']: text_ink_box(layer) for layer in visible if layer['kind'] == 'text'}
        for i, layer in enumerate(visible):
            if layer['kind'] == 'person' and layer['y'] < 0 and not layer.get('source_alpha'):
                problems.append(f'图层 {layer["id"]} 讲师头顶越出画布')
            if layer['kind'] != 'text' and layer not in teaching:
                continue
            box = ink[layer['id']] if layer['kind'] == 'text' else content_box(layer, *decoded_image(layer))
            for above in visible[i + 1:]:
                if above['kind'] != 'text' and above not in teaching and not (
                        above['kind'] == 'rect' and above['opacity'] == 1):
                    continue
                if above['kind'] == 'text':
                    other = ink[above['id']]
                else:
                    other = content_box(above, *decoded_image(above)) if above in teaching else clipped_box(above)
                if overlap(box, other):
                    problems.append(f'图层 {layer["id"]} 与图层 {above["id"]} 的文字或关键元素遮挡')
    for key, image in planned.items():
        at = image['anchor_frame']
        if not start <= at < end or not anchor_near_speech(at, lesson.get('words')):
            problems.append(f'图层 {key} 配图锚点没有对应到剪后口播')
        layer = next((item for item in layers if item['id'] == key), None)
        if layer and image.get('origin') == 'generated':
            if not ratio_matches(decoded_image(layer)[0], [layer[k] for k in ('x', 'y', 'w', 'h')]):
                problems.append(f'图层 {key} 生成图与槽位宽高比不符')

    def covered(frame):
        for candidate in lesson.get('scenes') or [scene]:
            source = scene if candidate['id'] == scene['id'] else candidate
            p = source['plan']
            a, b = (round(p['scene'][key] * FPS) for key in ('start', 'end'))
            if a <= frame < b:
                edits = p.get('storyboard_p1', {}).get('mid_changes', [])
                return full_cover(state_at(p['layers'], edits, frame, a))
        return False

    folder = (lesson.get('layered_design') or {}).get('folder')
    review = (lesson.get('layered_design') or {}).get('storyboard_review') or {}
    for join in review.get('jump_cut_coverage', []):
        at = join['frame']
        if join.get('status') != 'confirmed' or join.get('exception') or not start <= at <= end:
            continue
        if covered(at - 1) or covered(at):
            continue
        if any(item['frame'] == at for item in changes):
            views = [{'id': f'jump-{frame}', 'plan': {'scene': {'start': frame / FPS},
                      'layers': state_at(layers, changes, frame, start)}} for frame in (at - 1, at)]
            with TemporaryDirectory(dir=folder) as tmp:
                capture_scenes(project, views, Path(tmp))
                if visible_difference(*(frame_evidence(v['plan']['composition_preview']['path'], rendered=True)
                                        for v in views)):
                    continue
        problems.append(f'第 {at} 帧已确认跳帧无有效覆盖')

    refs = []
    for entry in audit.get('visual_audit', []):
        if entry['kind'] == 'skin':
            profile = entry['profile']
            refs.append({'id': profile['sample_id'], 'second': profile['sample_second'],
                         'mode': 'side' if plan.get('visual_mode') == 'side' else 'full',
                         'path': profile['reference']['path']})
    if refs or any(layer.get('source_alpha') for layer in layers):
        with TemporaryDirectory(dir=folder) as tmp:
            entries = [(scene, frame, visible) for frame, visible in states.items()]
            check_states(project, entries, {'sample_frames': refs}, Path(tmp), capture_scenes, issues)
    return problems + [item['detail'] for item in issues if audit.get('planning') or
                       item['code'] not in {'ratio_basis', 'main_image', 'mode_capacity'}]


def check_rendered(project, scenes, raw_rows, locked, submission, video, folder, capture, *,
                   visual_context=None, retained_signatures=None):
    if not isinstance(submission, dict) or submission.get('plan_digest') != locked['digest']:
        raise ValueError('先生成配图计划锁定版，并在草稿中绑定该版本')
    receipts = submission.get('image_receipts', {})
    reviews = locked['jump_reviews']
    if not isinstance(receipts, dict) or not isinstance(reviews, dict):
        raise ValueError('生图或跳帧核对记录须按键登记')
    if set(reviews) - {join['id'] for join in locked['joins']}:
        raise ValueError('跳帧核对记录有不属于当前粗剪的接点')
    if len(scenes) != len(locked['scenes']):
        raise ValueError('草稿与配图计划分镜数不一致')
    checks = []
    issues = []
    views = []
    pairs = {}
    timeline = {}
    visual_states = []
    retained_alpha = set()
    states = {}
    for scene, raw, row in zip(scenes, raw_rows, locked['scenes'], strict=True):
        sid = scene['id']
        plan = scene['plan']
        layers = plan['layers']
        start, end = row['start_frame'], row['end_frame']
        if (round(plan['scene']['start'] * FPS), round(plan['scene']['end'] * FPS), plan.get('visual_mode')) != (start, end, row['visual_mode']):
            raise ValueError(f'{sid} 的实际起止或版式与锁定的配图计划不一致')
        if sid in (retained_signatures or {}):
            # Render the live, previously reviewed layers. A manual replacement is
            # bound by its human receipt, never by the old generation prompt.
            from production_store import scene_signature
            if scene_signature(scene) != retained_signatures[sid]:
                raise ValueError('非目标幕与原审核稿不一致')
            planned = {image['layer_id']: image for image in row['images']}
        else:
            planned = binds_images(row, layers, receipts, issues, sid)
        changes = list(mid_changes(raw.get('mid_changes', []), layers, row))
        state_layers, measurements = measure_scene_states(scene, row, changes, planned, issues)
        timeline.update(state_layers)
        if visual_context is not None:
            for frame, visible in state_layers.items():
                if sid in (retained_signatures or {}):
                    from shutil import copy2
                    visible = deepcopy(visible)
                    for layer in visible:
                        if layer.get('source_alpha'):
                            # Evidence verification is intentionally session-local.
                            dest = folder / 'layers' / f'{sid}-{layer["id"]}.source-alpha.png'
                            if dest not in retained_alpha:
                                copy2(layer['source_alpha'], dest)
                                retained_alpha.add(dest)
                            layer['source_alpha'] = str(dest)
                visual_states.append((scene, frame, visible))
        states[start] = measurements
        for change in changes:
            frame = change['frame']
            pair = []
            for label, at in (('before', frame - 1), ('after', frame)):
                snapshot = {'id': f'{sid}-f{frame}-{label}',
                            'plan': {'scene': {'start': at / FPS}, 'layers': state_at(layers, changes, at, start)}}
                views.append(snapshot)
                pair.append(snapshot)
            pairs[frame] = (change, pair)
        scene['plan']['skeleton_decision'] = row.get('skeleton_decision')
        checks.append({'scene_id': sid, 'skeleton_id': row.get('skeleton_id'),
                       'skeleton_decision': row.get('skeleton_decision'),
                       'is_new_pattern': bool(row.get('is_new_pattern')), 'states': measurements, 'mid_changes': changes})
    multi = multi_decisions(locked, states, issues)
    # Always save useful capacity errors before attempting to render proof images.
    report = {'plan_digest': locked['digest'], 'rough_digest': locked['rough_digest'],
              'fps': FPS, 'scene_checks': checks, 'multi_image_decisions': multi,
              'visual_candidates': locked['visual_candidates'],
              'jump_cut_coverage': [], 'issues': issues}
    report_path = folder / 'storyboard-checks.json'
    report['status'] = 'blocked' if issues else 'rendering_evidence'
    write(report_path, report)
    if issues:
        raise ValueError(f'{issues[0]["detail"]}。逐幕原因与调整建议见 storyboard-checks.json')
    state_root = folder / 'storyboard-states'
    if views:
        state_root.mkdir(exist_ok=True)
        capture(project, views, state_root)
    effective_changes = set()
    for frame, (change, pair) in pairs.items():
        pair_files = [frame_evidence(s['plan']['composition_preview']['path'], rendered=True) for s in pair]
        change['state_images'] = {'before': pair_files[0], 'after': pair_files[1]}
        if visible_difference(*pair_files):
            effective_changes.add(frame)
        else:
            add_issue(issues, None, frame, 'state_images', '幕内前后状态实渲染一致，不能证明实际变化',
                      '检查图层是否可见或被其他图层遮挡')
    if visual_context is not None:
        from production_storyboard_visual import check_states, TOLERANCES, VERSION
        visual = check_states(project,visual_states,visual_context,folder,capture,issues)
        report['visual_contract'] = {'version':VERSION, 'tolerances':TOLERANCES}
        for check in checks:
            check['visual_audit'] = visual.get(check['scene_id'], [])
    sources = source_join_evidence(video, locked['joins'], folder)
    boundaries = sorted(timeline)
    scene_starts = {row['start_frame'] for row in locked['scenes']}
    from bisect import bisect_right
    for join in locked['joins']:
        frame = join['frame']
        review = reviews.get(join['id'], {})
        if not isinstance(review, dict) or review.get('status') not in (None, 'confirmed', 'continuous', 'pending'):
            raise ValueError('删剪接点须登记已确认跳帧、画面连续或待核')
        status = review.get('status', 'pending')
        reason = review.get('observation')
        if status in {'confirmed', 'continuous'}:
            checked_text(reason, '核对接点前后画面的具体观察')
        before = timeline[boundaries[bisect_right(boundaries, frame - 1) - 1]]
        after = timeline[boundaries[bisect_right(boundaries, frame) - 1]]
        method = None
        if status == 'confirmed':
            if not visible_difference(sources[join['id']]['before'], sources[join['id']]['after']):
                add_issue(issues, None, frame, 'jump_evidence', '已确认跳帧的实际相邻画面完全相同，请重新核对时间点')
            if full_cover(before) or full_cover(after):
                method = 'scene_switch' if frame in scene_starts and before != after else 'full_screen_cover'
            elif frame in effective_changes:
                method = 'rendered_mid_change'
            elif isinstance(review.get('exception'), str) and review['exception'].strip():
                method = 'reasoned_exception'
            else:
                add_issue(issues, None, frame, 'uncovered_jump', '已确认跳帧无有效覆盖或具体例外理由',
                          '把全屏切换移到该剪后帧', '安排可见的幕内变化')
        elif status == 'pending':
            add_issue(issues, None, frame, 'pending_jump', '实际删剪接点的相邻画面尚待核对',
                      '核对两张相邻源画面并登记是否跳帧')
        report['jump_cut_coverage'].append({**join, 'status': status, 'observation': reason,
                                           'method': method, 'aligned_frame': frame if method not in (None, 'reasoned_exception') else None,
                                           'exception': review.get('exception'), 'source_frames': sources[join['id']]})
    for scene, row, check in zip(scenes, locked['scenes'], checks, strict=True):
        check['rendered_preview'] = frame_evidence(scene['plan']['composition_preview']['path'], rendered=True)
        scene['plan']['storyboard_p1'] = {'plan_digest': locked['digest'], 'planning': row, **check}
    report['status'] = 'blocked' if issues else 'passed'
    write(report_path, report)
    if issues:
        raise ValueError(f'{issues[0]["detail"]}。逐点记录见 storyboard-checks.json')
    return report


def verify_evidence(report, folder, *, require_visual=False):
    from core import within
    pairs = [change['state_images'] for check in report['scene_checks'] for change in check['mid_changes']]
    pairs += [{key: cut['source_frames'][key] for key in ('before', 'after')} for cut in report['jump_cut_coverage']]
    if require_visual:
        from production_storyboard_visual import VERSION
        if (report.get('visual_contract') or {}).get('version') != VERSION:
            raise ValueError('画稿缺少当前的样片配色和讲师安全区校验，请退改重算')
        for check in report['scene_checks']:
            covered = {(audit['frame'],audit['kind']) for audit in check['visual_audit']}
            for state in check['states']:
                mode = state['mode']
                if (mode in {'full','side','full_presenter'} and (state['frame'],'skin') not in covered
                        or mode in {'presenter','side','full_presenter'} and (state['frame'],'head') not in covered):
                    raise ValueError('可见分镜状态缺少样片配色或讲师安全区证据，请退改重算')
            for audit in check['visual_audit']:
                if audit['kind']=='skin':
                    if not audit['dark_passed'] or not audit['palette_passed']:
                        raise ValueError('样片配色或深底面积校验未通过，请退改重算')
                    pairs.append({'packaging':audit['rendered'],'reference':audit['profile']['reference']})
                elif audit['kind']=='head':
                    if audit['status']!='passed':
                        raise ValueError('讲师头顶安全区校验未通过，请退改重算')
                    pairs.append({'foreground':audit['rendered'],'source':audit['source_alpha']})
    for pair in pairs:
        for item in pair.values():
            path = within(item['path'], folder)
            if not path.is_file() or file_sha(path) != item['sha256']:
                raise ValueError('分镜状态图或粗剪取证图已变化，请重跑分镜校验')

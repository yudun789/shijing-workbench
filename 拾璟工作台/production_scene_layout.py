"""Reflow one existing design without rebuilding the lesson."""
import copy
import re

from production_visual_profile import geometry_issues, title_bottom, usable_body_box
from semantic_layout_feedback import node


def feedback_options(instruction):
    options = set()
    unchanged = r'(?:版式|排版|布局|位置)(?:保持)?(?:不改(?:变)?|不变|不动|原样|不要改|别动)|(?:不改|不要改|保持原有)(?:版式|排版|布局|位置)'
    parts = re.split(r'[，,。；;！!、\n]+', instruction.strip())
    for part in filter(str.strip, parts):
        part, preserve = re.subn(unchanged,'',part)
        if preserve:
            options.add('preserve_layout')
        if not part.strip():
            continue
        reflow = re.search(r'重叠|互相遮挡|互挡|越框|超出.*(?:安全框|边界)|重新排|重排', part)
        contrast = re.search(r'对比(?:度|更强|大|高|清楚|明显)|(?:提高|增强|拉开).*对比|(?:颜色|字色|文字|字体).*(?:背景|底色).*(?:拉开|区分|看清|分开)', part)
        if reflow:
            options.add('reflow')
        if contrast:
            options.add('contrast')
        if not (reflow or contrast):
            return set()
    if 'preserve_layout' in options and 'reflow' in options:
        raise ValueError('“重新排版”和“版式不改”是两种操作。只想调字色时，可写“提高文字对比度，版式不改”')
    return options if {'reflow','contrast'} & options else set()


def _ppt_text(lesson, page, title):
    slides = (lesson.get('documents', {}).get('ppt') or {}).get('pages', [])
    slide = next((slide for slide in slides if slide['page'] == page), {})
    lines = [s.strip() for s in slide.get('text', '').splitlines() if s.strip()]
    if lines and lines[0] == title:
        lines.pop(0)
    paragraphs = []
    marker = ''
    for line in lines:
        if re.fullmatch(r'[①-⑳]|\d+[.、]', line):
            if marker:
                paragraphs.append(marker)
            marker = line
        else:
            paragraphs.append(f'{marker} {line}' if marker else line)
            marker = ''
    if marker:
        paragraphs.append(marker)
    if not paragraphs:
        raise ValueError('没读到该页 PPT 的正文，请先重新读取文稿与 PPT')
    return paragraphs


def _text_areas(box, image, top, bottom):
    x, y, w, h = (box[k] for k in ('x', 'y', 'w', 'h'))
    y2 = min(y + h, bottom)
    y = max(y, top)
    if not image:
        return [(x, y, w, y2 - y)]
    ix, iy, iw, ih = (image[k] for k in ('x', 'y', 'w', 'h'))
    return [
        (x, y, ix - x - 20, y2 - y),
        (ix + iw + 20, y, x + w - ix - iw - 20, y2 - y),
        (x, y, w, iy - y - 20),
        (x, max(y, iy + ih + 20), w, y2 - max(y, iy + ih + 20)),
    ]


def _fit_side(project, plan, areas, size):
    from paragraph_markers import geometry as marker_geometry, inset as marker_inset
    from production_pipeline import typography_plan
    from text_editing import MIN_LINE_HEIGHT, MIN_PARAGRAPH_GAP

    layout = plan['layout']
    originals = layout['nodes']
    leading = layout['line_height']
    # Preserve visible gaps when they are tighter than historical group_gap metadata.
    gaps = [right['y'] - left['y'] - left['h'] for left, right in zip(originals, originals[1:])
            if all(key in left for key in ('y', 'h')) and 'y' in right]
    preferred_gap = max(MIN_PARAGRAPH_GAP, layout.get('group_gap', 20))
    if gaps and min(gaps) >= -0.1:
        preferred_gap = min(preferred_gap, max(MIN_PARAGRAPH_GAP, min(gaps)))
    # First retain widths and line heights, then try wider node boxes. Only then
    # reduce line heights in 0.05 steps down to the existing editing contract floor.
    height_limits = [None]
    highest = max(old.get('line_height', leading) for old in originals)
    next_limit = round(highest - 0.05, 4)
    while next_limit > MIN_LINE_HEIGHT:
        height_limits.append(next_limit)
        next_limit = round(next_limit - 0.05, 4)
    height_limits.append(MIN_LINE_HEIGHT)
    for limit in height_limits:
        for expand_width in (False, True):
            for x, y, width, height in areas:
                if width < max(150, size * 5) or height < size:
                    continue
                arranged = []
                for old in originals:
                    inset = max(14, marker_inset(old) + 12)
                    left = x + inset
                    if not expand_width:
                        left = max(left, min(old.get('x', left), x + width - 14 - old.get('w', width)))
                    available_width = x + width - 14 - left
                    node_width = available_width if expand_width else min(old.get('w', available_width), available_width)
                    node_leading = max(MIN_LINE_HEIGHT, old.get('line_height', leading))
                    if limit is not None:
                        node_leading = min(node_leading, limit)
                    arranged.append(node(old, left, y, node_width, old.get('font_size', size),
                                         node_leading, parts=None, line_height=node_leading,
                                         text_align=old.get('text_align', 'left')))
                candidate = copy.deepcopy(plan)
                candidate['layout'].update(nodes=arranged, pages=[[n['id'] for n in arranged]],
                                           issues=[], split_review_required=False)
                candidate = typography_plan(candidate, project['typography'])
                arranged = candidate['layout']['nodes']
                if any(n['font_size'] != old.get('font_size', size) for n, old in zip(arranged, originals)):
                    raise ValueError('侧板重排不能修改现有字号')
                occupied = []
                for item in arranged:
                    marker = marker_geometry(item, item['font_size'])
                    occupied.append(max(item['h'], marker['y'] + marker['h'] if marker else 0))
                total = sum(occupied)
                if total > height + 0.01:
                    continue
                padding = min(10, max(0, height - total))
                available_gap = (height - padding - total) / (len(arranged) - 1) if len(arranged) > 1 else preferred_gap
                gap = max(MIN_PARAGRAPH_GAP, min(preferred_gap, available_gap))
                cursor = y + padding
                for item, occupied_height in zip(arranged, occupied):
                    item['y'] = cursor
                    cursor += occupied_height + gap
                candidate['layout']['group_gap'] = gap
                if not geometry_issues(candidate, project=project):
                    from production_visual_profile import recorded_blockers
                    candidate['layout']['issues'] = []
                    candidate['blockers'] = recorded_blockers(candidate)
                    return candidate
    raise ValueError('按当前字号放不下全部文字：已尝试段间距最低 0px、行高最低 1.05 倍及可用宽度；保持确认安全框和标题保留带，请精简正文或拆分画面')


def refine(project, lesson, scene, options, work=None, *, region='all', selected_ids=None):
    from decision_engine import point_text
    from production_pipeline import typography_plan
    from paragraph_markers import inset as marker_inset

    plan = copy.deepcopy(scene['plan'])
    layout = plan.get('layout')
    if not layout or plan['mode'] not in {'full', 'side'}:
        raise ValueError('当前是讲师画面，切换到侧板或全屏画面后可重排正文')
    if 'contrast' in options and 'reflow' not in options:
        from production_contrast import adjust_body_colors
        adjust_body_colors(project,lesson,plan,work,region,selected_ids)
        return plan
    native = layout['kind'] == 'native_ppt_layout'
    if layout['kind'] == 'ppt_editable_objects':
        # Already split into editable nodes; reflow in place like normal text.
        native = False
    if native:
        paragraphs = _ppt_text(lesson, plan['ppt_layout']['page'], plan['scene']['title'])
        plan['scene'].update(points=paragraphs, figure=None)
        plan['ppt_layout']['reflow_text'] = True
        for field in ('figure_path', 'figure_identity', 'figure_typography', 'figure_missing', 'formula'):
            plan.pop(field, None)
        plan.get('asset_urls', {}).pop('figure', None)
        plan['reveal_timing'] = {'items': [], 'unmatched_count': 0, 'matched_count': 0, 'fps': 30}
        layout.update(kind='ppt_editable_text', image=None, decorations=[], reserved_regions=[])
        layout['nodes'] = [{'id': i, 'text': text} for i, text in enumerate(paragraphs)]
    rebuild = not layout['nodes'] or any('未能安全放入全部正文' in b for b in plan.get('blockers', []))
    if rebuild:
        original = {item['id']: item for item in layout['nodes']}
        layout['nodes'] = [original.get(i, {'id': i, 'text': point_text(text)})
                           for i, text in enumerate(plan['scene']['points'])]
    if not layout['nodes']:
        raise ValueError('这张画面没有可重排的正文')

    nodes = layout['nodes']
    if 'contrast' in options:
        for item in nodes:
            item.update(contrast_backdrop=True)
            for part in item.get('parts') or []:
                part['contrast_backdrop'] = True
    size = project['typography']['roles'][plan['mode'] + ('.caption' if layout['kind']=='image_caption' else '.body')]
    leading = layout['line_height']
    previous_issues = set(layout.get('issues', []))
    plan['blockers'] = [b for b in plan.get('blockers', []) if b not in previous_issues and
                        not any(t in b for t in ('正文需要分页', '未能安全放入全部正文', '单项正文无法放入', '正文排版失败'))]
    if native:
        plan['blockers'] = [b for b in plan['blockers'] if '未找到口播锚点' not in b]

    top = title_bottom(plan) + 20
    box = usable_body_box(project,plan)
    layout['box'] = box
    layout['copy_box'] = dict(box)
    areas = _text_areas(box, layout.get('image'), top, box['y'] + box['h'])
    areas = sorted(areas, key=lambda area: max(0, area[2]) * max(0, area[3]), reverse=True)
    if plan['mode'] == 'side':
        return _fit_side(project, plan, areas, size)
    balanced = sorted(range(1, len(nodes)), key=lambda i: abs(len(nodes) / 2 - i))
    if native:
        headings = r'^(?:本[讲课节](?:小结|总结|回顾)|(?:课后)?思考题|下[讲课节]预告|知识回顾|小结|总结)(?:\s|$)'
        # Keep a heading and its explanation in one column when the slide has named sections.
        balanced.sort(key=lambda i: not re.match(headings, nodes[i]['text']))
    divisions = [0] if plan['mode']=='side' or len(nodes)<4 else [*balanced, 0]
    for x, y, width, height in areas:
        for split in divisions:
            groups = (nodes[:split], nodes[split:]) if split else (nodes,)
            column = (width - (len(groups)-1)*36) / len(groups)
            if column < max(150, size*5) or height < size:
                continue
            arranged = []
            for i, group in enumerate(groups):
                cursor = y + 10
                for old in group:
                    inset = max(14, marker_inset(old)+12)
                    text = node(old, x+i*(column+36)+inset, cursor, column-inset-14, size,
                                old.get('line_height', leading), parts=None, text_align='left')
                    arranged.append(text)
                    cursor += text['h'] + (12 if native else 20)
            layout.update(nodes=arranged, pages=[[n['id'] for n in arranged]], issues=[],
                          split_review_required=False)
            candidate = typography_plan(plan, project['typography'])
            if not geometry_issues(candidate,project=project):
                return candidate
    raise ValueError('按当前字号放不下全部文字。请缩短正文、调整配图或改用更大的安全框后再重排')

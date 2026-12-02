"""Word-evidenced reveal timing and template-aware safety checks.

Lexical anchoring reuses aligned speech. It does not infer teaching intent or
silently correct terminology. Template regions are inspected project data.
"""
import copy
import math
import re
import json
import shutil
import subprocess
import unicodedata
from pathlib import Path
from PIL import ImageFont
from course_fonts import active_font
from decision_engine import FONT, point_text, wrap_text, digest

STOP = {'专用', '相关', '各种', '其他', '以及', '根据', '我们', '可以', '内容', '常规'}
# Old integrations import this symbol. No project geometry is carried into new plans.
SIDE_REGIONS = {'reserved':[]}


def execution_rule_bindings(rules, compiled, policy_hash):
    if compiled['catalog_hash'] != policy_hash:
        raise ValueError('规则目录已变化，需先核对执行映射')
    states = {}
    for rid in ('G06', 'G09', 'P07'):
        rule = next((r for r in rules if r.get('origin', '').rsplit(':', 1)[-1] == rid), None)
        if not rule or rule['status'] == 'disabled':
            raise ValueError(rid + '不存在或已停用，本轮未执行')
        if compiled['bindings'].get(rid, {}).get('text_action_hash') != digest({'condition': rule['condition'], 'action': rule['action']}):
            raise ValueError(rid + '内容已变更，需先核对执行映射')
        states[rid] = {'library_version': rule['version'], 'knowledge_status': rule.get('knowledge_status', 'pending_user_review'),
                       'status': rule['status'], 'binding_checked': True, 'trial_only': True}
    return states


def norm(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', str(text)) if c.isalnum())


def overlap(a, b):
    return min(a['x'] + a['w'], b['x'] + b['w']) > max(a['x'], b['x']) + .1 and min(a['y'] + a['h'], b['y'] + b['h']) > max(a['y'], b['y']) + .1


def safe_layout(plan, regions=None):
    if plan.get('layout') is None:
        raise ValueError('当前没有可排版的画面。请明确指定画面类型或提供适用的已批准规则。')
    result = copy.deepcopy(plan['layout'])
    if result.get('manual_feedback_layout'):
        return result
    if plan['mode'] != 'side':
        result['safety_profile'] = '原全屏文字区域'
        features=plan.get('features',{})
        if plan['mode']=='full' and result.get('image') and len(result['nodes'])==1 and len(result['pages'])==1 and any(features.get(k) for k in ('needs_relationship','needs_process','needs_detail','visual_primary')):
            box=result['box'];node=result['nodes'][0]
            font=ImageFont.truetype(str(active_font(FONT)),result['font_size'])
            try:font.set_variation_by_axes([550])
            except (AttributeError,ValueError,OSError):pass
            lines=wrap_text(node['text'],box['w']-12,font);height=len(lines)*result['font_size']*result['line_height'];y=box['y']+box['h']-height
            if box['h']-height-24>100:
                result['image']={'x':box['x'],'y':box['y'],'w':box['w'],'h':box['h']-height-24}
                node.update(x=box['x'],y=y,w=box['w']-12,h=height,lines=lines)
                result['kind']='image_dominant_relation';result['safety_profile']='全屏关系/细节任务优先配图，说明置底'
        return result
    if regions is None:
        box=result.get('box')
        if not box:
            box={'x':0,'y':0,'w':1920,'h':1080}
            result.setdefault('fallbacks',[]).append({'source':'fallback','field':'body.box','value':dict(box),'reason':'未登记区域，仅在预览画布试排','usage':'trial_layout'})

        copy_box=result.get('copy_box') or box
        regions={'id':'当前版式正文区域','safe_box':box,'text_regions':[copy_box],
                 'image':result.get('image'),'reserved':result.get('reserved_regions',[])}
    if result['kind'] != 'image_explanation':
        font=ImageFont.truetype(str(active_font(FONT)),result['font_size'])
        try:font.set_variation_by_axes([750])
        except (AttributeError,ValueError,OSError):pass
        zones=regions['text_regions']
        nodes=[];pages=[[]];zone_index=0;page=0;y=zones[0]['y'];issues=[]
        for old in result['nodes']:
            from paragraph_markers import inset as marker_inset
            inset=46 if result['kind']=='sequence' else marker_inset(old)
            for attempt in range(len(zones)+1):
                zone=zones[zone_index];width=zone['w']-12-inset
                lines=wrap_text(old['text'],width,font);height=len(lines)*result['font_size']*result['line_height']
                if y+height<=zone['y']+zone['h']+.1:
                    nodes.append({**old,'x':zone['x']+inset,'y':y,'w':width,'h':height,'lines':lines,'page':page})
                    pages[page].append(old['id']);y+=height+20;break
                zone_index+=1
                if zone_index==len(zones):
                    if not pages[page]:issues.append('单项正文无法放入底板安全区域，需拆分或精简');break
                    page+=1;pages.append([]);zone_index=0
                y=zones[zone_index]['y']
            else:issues.append('正文排版失败，需人工处理')
        if len(nodes)!=len(result['nodes']):issues.append('未能安全放入全部正文，禁止静默丢弃内容')
        result.update(box=copy.deepcopy(regions['safe_box']),copy_box=copy.deepcopy(regions['safe_box']),nodes=nodes,pages=pages,
                      group_gap=20,issues=issues,split_review_required=len(pages)>1,safety_profile=regions['id'],reserved_regions=copy.deepcopy(regions['reserved']))
        return result
    font = ImageFont.truetype(str(active_font(FONT)), result['font_size'])
    try:
        font.set_variation_by_axes([550])
    except (AttributeError, ValueError, OSError):
        pass
    line = result['font_size'] * result['line_height']
    nodes, pages = [], [[]]
    zone_index, y, page = 0, regions['text_regions'][0]['y'], 0
    issues = []
    for old in result['nodes']:
        from paragraph_markers import inset as marker_inset
        inset=marker_inset(old)
        for attempt in range(len(regions['text_regions']) + 1):
            zone = regions['text_regions'][zone_index]
            width = zone['w'] - 12 - inset
            lines = wrap_text(old['text'], width, font)
            h = len(lines) * line
            if y + h <= zone['y'] + zone['h'] + .1:
                node = {**old, 'x': zone['x']+inset, 'y': y, 'w': width, 'h': h, 'lines': lines, 'page': page}
                nodes.append(node); pages[page].append(node['id']); y += h + 20
                break
            zone_index += 1
            if zone_index == len(regions['text_regions']):
                if not pages[page]:
                    issues.append('单项正文无法放入底板安全区域，需拆分或精简')
                    break
                page += 1; pages.append([]); zone_index = 0
            y = regions['text_regions'][zone_index]['y']
        else:
            issues.append('正文排版失败，需人工处理')
    if len(nodes) != len(result['nodes']):
        issues.append('未能安全放入全部正文，禁止静默丢弃内容')
    image = copy.deepcopy(regions['image'])
    for node in nodes:
        if any(overlap(node, mask) for mask in regions['reserved']) or (image and overlap(node, image)):
            issues.append('正文与图片或底板装饰重叠')
    result.update(box=copy.deepcopy(regions['safe_box']), image=image, nodes=nodes, pages=pages,
                  group_gap=20, issues=list(dict.fromkeys(issues)), split_review_required=len(pages) > 1,
                  safety_profile=regions['id'], reserved_regions=copy.deepcopy(regions['reserved']))
    return result


def segment_terms(points):
    node = shutil.which('node') or 'C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
    script = "const fs=require('fs');const a=JSON.parse(fs.readFileSync(0,'utf8'));const s=new Intl.Segmenter('zh',{granularity:'word'});process.stdout.write(JSON.stringify(a.map(t=>[...s.segment(t)].filter(x=>x.isWordLike).map(x=>x.segment))));"
    result = subprocess.run([node, '-e', script], input=json.dumps([point_text(p) for p in points], ensure_ascii=False).encode(), capture_output=True, check=True, timeout=20)
    return json.loads(result.stdout)


def anchor_points(scene, words, fps=30, terms=None):
    start, end = float(scene['start']), float(scene['end'])
    if not math.isfinite(start + end) or end <= start:
        raise ValueError('口播分段时间无效')
    selected = [(i, w) for i, w in enumerate(words) if start <= float(w['start']) < end]
    text, mapping = '', []
    for i, word in selected:
        value = norm(word.get('text', word.get('display', '')))
        text += value; mapping.extend([i] * len(value))
    items = []
    terms = terms if terms is not None else segment_terms(scene['points'])
    for index, point in enumerate(scene['points']):
        value = norm(point_text(point))
        # Word boundaries prevent false anchors such as the tail of “试验” plus the head of “大纲”.
        candidates = {norm(t) for t in terms[index] if len(norm(t)) >= 2} - STOP
        if len(value) >= 2:
            candidates.add(value)
        matches = []
        for phrase in candidates:
            offset = text.find(phrase)
            while offset >= 0:
                ids = list(dict.fromkeys(mapping[offset:offset + len(phrase)]))
                refs = [words[i] for i in ids]
                # Never invent a phrase by joining across a long silence or a removed source span.
                contiguous = all(b['start'] - a['end'] <= 1.0 and a.get('kept_span') == b.get('kept_span') for a, b in zip(refs, refs[1:]))
                if contiguous:
                    matches.append({'phrase': phrase, 'start': refs[0]['start'], 'end': refs[-1]['end'], 'item_indices': ids})
                offset = text.find(phrase, offset + 1)
        matches.sort(key=lambda m: (m['start'], -len(m['phrase']), m['phrase']))
        if not matches:
            items.append({'point_id': index, 'text': point_text(point), 'status': 'unmatched_needs_review', 'reveal_at': None})
            continue
        chosen = matches[0]
        local = round((chosen['start'] - start) * fps) / fps
        items.append({'point_id': index, 'text': point_text(point), 'status': 'lexically_anchored',
                      'reveal_at': max(0, local), 'spoken_start': chosen['start'], 'spoken_end': chosen['end'],
                      'matched_phrase': chosen['phrase'], 'source_item_indices': chosen['item_indices'],
                      'source_word_items': [{k: words[i].get(k) for k in ('text', 'start', 'end', 'source_item', 'source_start', 'source_end', 'kept_span')} for i in chosen['item_indices']],
                      'method': '原逐字对齐词面匹配；不是教学语义理解', 'needs_review': True})
    return {'items': items, 'matched_count': sum(i['reveal_at'] is not None for i in items),
            'unmatched_count': sum(i['reveal_at'] is None for i in items), 'fps': fps,
            'equal_time_distribution_used': False, 'terminology_corrected': False}



def anchor_layout_nodes(scene, words, nodes, fps=30):
    """Map editable layout/PPT nodes onto spoken words; fall back to reading-order estimates.

    Used by sample/PPT object pages so 三分钟样片 can reveal blocks with the narration
    instead of showing the whole page at once. Lexical hits win; short labels inherit the
    next content block; remaining gaps interpolate between neighbors. If nothing matches,
    all nodes stay visible from t=0 and whole_page_fallback is set.
    """
    nodes = list(nodes or [])
    empty = {'items': [], 'matched_count': 0, 'unmatched_count': 0, 'fps': fps,
             'equal_time_distribution_used': False, 'terminology_corrected': False,
             'scope': 'layout_nodes', 'estimated_count': 0, 'whole_page_fallback': False}
    if not nodes:
        return empty
    seeded = anchor_points({**scene, 'points': [node.get('text', '') for node in nodes]}, words, fps=fps)
    items = [{**item, 'point_id': node['id']} for item, node in zip(seeded['items'], nodes)]
    order = sorted(range(len(nodes)), key=lambda index: (float(nodes[index].get('y', 0) or 0),
                                                         float(nodes[index].get('x', 0) or 0),
                                                         nodes[index]['id']))
    label_re = re.compile(r'^(?:\d{1,2}|[①-⑳]|0?\d)$')
    for position, index in enumerate(order):
        item = items[index]
        if item.get('reveal_at') is not None:
            continue
        text = norm(item.get('text', ''))
        if len(text) <= 2 or label_re.fullmatch(text):
            x = float(nodes[index].get('x', 0) or 0)
            y = float(nodes[index].get('y', 0) or 0)
            # Prefer the next lexically matched block in the same column (common PPT 01/标题结构).
            column = [other for other in order
                      if other != index
                      and items[other].get('reveal_at') is not None
                      and abs(float(nodes[other].get('x', 0) or 0) - x) <= 120
                      and float(nodes[other].get('y', 0) or 0) >= y - 1]
            inherited = items[column[0]]['reveal_at'] if column else next(
                (items[other]['reveal_at'] for other in order[position + 1:]
                 if items[other].get('reveal_at') is not None), None)
            if inherited is None:
                item.update(reveal_at=0.0, status='visible_from_start',
                            method='短标签未匹配口播，开场即显', needs_review=True)
            else:
                item.update(reveal_at=inherited, status='inherited_label',
                            method='短标签随同列内容出现', needs_review=True)
    known = [(position, items[index]['reveal_at']) for position, index in enumerate(order)
             if items[index].get('reveal_at') is not None]
    lexical = any(item.get('status') == 'lexically_anchored' for item in items)
    duration = max(0.0, float(scene['end']) - float(scene['start']))
    if not lexical:
        for item in items:
            item.update(reveal_at=0.0, status='unmatched_show_all',
                        method='本页文字未能对齐口播，暂整页同显', needs_review=True)
        for item in items:
            item['reveal_at'] = 0.0
        return {'items': items, 'matched_count': len(items), 'unmatched_count': 0, 'fps': fps,
                'equal_time_distribution_used': False, 'terminology_corrected': False,
                'scope': 'layout_nodes', 'estimated_count': 0, 'whole_page_fallback': True}
    for position, index in enumerate(order):
        item = items[index]
        if item.get('reveal_at') is not None:
            continue
        before = next(((pos, at) for pos, at in reversed(known) if pos < position), None)
        after = next(((pos, at) for pos, at in known if pos > position), None)
        if before and after and after[0] != before[0]:
            ratio = (position - before[0]) / (after[0] - before[0])
            at = before[1] + (after[1] - before[1]) * ratio
        elif before:
            at = min(max(0.0, duration - 1 / fps), before[1] + 0.5)
        elif after:
            at = max(0.0, after[1] - 0.5)
        else:
            at = 0.0
        at = round(at * fps) / fps
        item.update(reveal_at=at, status='order_estimated',
                    method='口播未直接命中，按阅读顺序夹在相邻锚点之间估计', needs_review=True)
        known.append((position, at)); known.sort()
    estimated = sum(item.get('status') == 'order_estimated' for item in items)
    limit = max(0.0, duration - 1 / fps)
    for item in items:
        if item.get('reveal_at') is None:
            continue
        item['reveal_at'] = min(max(0.0, float(item['reveal_at'])), limit)
    return {'items': items, 'matched_count': sum(item.get('reveal_at') is not None for item in items),
            'unmatched_count': 0, 'fps': fps, 'equal_time_distribution_used': False,
            'terminology_corrected': False, 'scope': 'layout_nodes',
            'estimated_count': estimated, 'whole_page_fallback': False}


def boundary_check(before, after, captions, fps=30):
    boundary = float(after['start'])
    candidates = [c for c in captions if abs(float(c['start']) - boundary) <= .8]
    if not candidates:
        return {'status': 'no_nearby_clause_needs_review', 'proposed': boundary}
    cue = min(candidates, key=lambda c: abs(float(c['start']) - boundary))
    earlier = [c for c in captions if before['start'] <= c['start'] < cue['start']]
    previous_end = max((c['end'] for c in earlier), default=before['start'])
    at = round(float(cue['start']) * fps) / fps
    return {'status': 'existing_boundary_checked_against_speech', 'proposed': boundary, 'frame_aligned': at,
            'clause_start': cue['start'], 'clause_text': cue['text'], 'previous_clause_end': previous_end,
            'visual_task_cut_short': at < previous_end - 1 / fps,
            'source': '已有知识段边界＋口播句首校验；未自动发现新知识点'}


def execute_plan(plan, words):
    result = copy.deepcopy(plan)
    result['layout'] = safe_layout(plan)
    result['reveal_timing'] = anchor_points(result['scene'], words)
    result['blockers'] = list(result['blockers']) + result['layout']['issues']
    if result['layout']['split_review_required']:
        result['blockers'].append('本轮动态桥接不静默决定分页时机，需先审核分页')
    if result['reveal_timing']['unmatched_count']:
        result['blockers'].append('存在未匹配口播的要点，禁止均分时长或虚构入点')
    result['execution_trace'] = [
        {'id': 'G06', 'status': 'word_anchored_reveal', 'evidence': result['reveal_timing']},
        {'id': 'P07', 'status': 'template_region_reflow_and_geometry_check', 'profile': result['layout'].get('safety_profile')},
    ]
    result['full_semantic_understanding_implemented'] = False
    result['precise_reveal_timing_generated'] = True
    result['reveal_timing_scope'] = '逐字词面锚点映射到30fps入点，仍待人工审核相关性'
    result['reveal_timing_verified_by_user'] = False
    result['formal_design_approved'] = False
    return result

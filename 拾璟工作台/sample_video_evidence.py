"""Summarize visual observations in a 1920 × 1080 reference canvas."""
import math
import re
from collections import Counter, defaultdict
from statistics import median

FRAME_FIELDS = ('title_box', 'body_box', 'title_size', 'body_size', 'title_color', 'body_color',
                'title_weight', 'title_background', 'title_radius', 'title_marker_box',
                'title_marker_color', 'title_background_state', 'title_radius_state', 'title_marker_state',
                'align', 'presenter_box', 'presenter_fraction', 'side_board', 'image_count',
                'image_width', 'image_height', 'image_aspect', 'image_to_text_area', 'title_body_gap')
VISUAL_REQUEST = ('请区分片头 opening、片尾 ending、讲师 presenter、侧板 side、全屏 full 与其他。'
                  '在 1920×1080 参考画布标明可见讲师主体框 presenter_box、每张教学配图的外框 image_boxes、'
                  '实际文字占用框 text_boxes（逐个互不重叠的文字块）、title_size/body_size（可辨字的估计像素）。'
                  '教学图片不含包装和讲师；明确无图写 []，无法判断省略字段。')


def box(value):
    if isinstance(value, dict):
        value = value.get('box')
    if not isinstance(value, (tuple, list)) or len(value) != 4:
        return None
    if not all(type(v) in (int, float) and math.isfinite(v) for v in value):
        return None
    x, y, w, h = value
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x+w > 1920 or y+h > 1080:
        return None
    return list(value)


def measured_fields(raw):
    fields = {}
    presenter = box(raw.get('presenter_box'))
    if presenter:
        fields['presenter_box'] = presenter
    for field in ('image_boxes', 'text_boxes'):
        values = raw.get(field)
        if isinstance(values, list) and all(box(b) for b in values):
            fields[field] = [box(b) for b in values]
    for field in ('title_size', 'body_size'):
        v = raw.get(field)
        if type(v) in (float, int) and math.isfinite(v) and 0 < v <= 1080:
            fields[field] = v
    return fields


def title_observations(title):
    """Use only explicit image observations, including explicitly absent markers."""
    if not isinstance(title, dict):
        return {}
    reported = title.get('field_sources')
    if not isinstance(reported,dict):
        reported = {}
    values = {}
    for key, low, high in (('weight', 100, 1000), ('radius', 0, 1080)):
        val = title.get(key)
        if reported.get(key) != 'unobserved' and type(val) in (int, float) and math.isfinite(val) and low <= val <= high:
            values['title_'+key] = val
    background = title.get('background')
    if (reported.get('background') != 'unobserved' and isinstance(background, str)
            and re.fullmatch(r'#[0-9A-Fa-f]{6}', background)):
        values['title_background'] = background.upper()
    marker = title.get('marker')
    if isinstance(marker, dict) and reported.get('marker') != 'unobserved':
        geometry = box(marker)
        color = marker.get('color')
        if geometry:
            values['title_marker_box'] = geometry
        if isinstance(color, str) and re.fullmatch(r'#[0-9A-Fa-f]{6}',color):
            values['title_marker_color'] = color.upper()
    for key in ('background_state', 'radius_state', 'marker_state'):
        if title.get(key) in ('present','absent','uncertain'):
            values['title_'+key] = title[key]
    return values


def measurements(frame):
    title = frame.get('title') or {}
    title_box = box(frame.get('title_box')) or box(title)
    body = box(frame.get('body'))
    for key, value in [('title_box', title_box), ('body_box', body), ('title_color', frame.get('title_color') or title.get('color')),
                       ('body_color', frame.get('body_color')), ('side_board', box(frame.get('side_board'))),
                       ('align', frame.get('align'))]:
        if value and value != 'unknown':
            yield key, value
    if title_box and body:
        yield 'title_body_gap', body[1] - title_box[1] - title_box[3]
    yield from (frame.get('title_visual_observations') or title_observations(title)).items()
    data = measured_fields(frame)
    for key in ('title_size', 'body_size', 'presenter_box'):
        if key in data:
            yield key, data[key]
    if 'presenter_box' in data:
        _, _, w, h = data['presenter_box']
        yield 'presenter_fraction', w*h/(1920*1080)
    if 'image_boxes' in data:
        images = data['image_boxes']
        yield 'image_count', len(images)
        for _, _, w, h in images:
            yield 'image_width', w
            yield 'image_height', h
            yield 'image_aspect', w/h
        text_area = sum(b[2]*b[3] for b in data.get('text_boxes', []))
        if text_area:
            yield 'image_to_text_area', sum(b[2]*b[3] for b in images)/text_area


def statistic(values):
    if isinstance(values[0], str):
        return {'mode': Counter(values).most_common(1)[0][0], 'counts': dict(Counter(values))}
    def rounded(f):
        if isinstance(values[0], list):
            return [round(f(col), 4) for col in zip(*values)]
        return round(f(values), 4)
    return {'median': rounded(median), 'min': rounded(min), 'max': rounded(max)}


def summarize(frames):
    by_mode = defaultdict(list)
    for frame in frames:
        by_mode[frame['mode']].append(frame)
    groups = {}
    for mode, rows in by_mode.items():
        samples = defaultdict(list)
        for frame in rows:
            for key, value in measurements(frame):
                samples[key].append((frame['second'], value))
        metrics = {}
        for key, pairs in samples.items():
            seconds, values = zip(*pairs)
            metrics[key] = {**statistic(values), 'n': len(values), 'frame_count': len(set(seconds)),
                            'source_seconds': sorted(set(seconds))}
            if key in {'title_weight','title_background','title_radius','title_marker_box',
                       'title_marker_color','title_background_state','title_radius_state','title_marker_state'}:
                metrics[key]['source'] = 'sample_visual_estimate'
        # Choose actual frames across each semantic class, including typical and different image densities.
        ordered = sorted(rows, key=lambda f: (len(f.get('image_boxes', [])), f['second']))
        choices = sorted({ordered[i]['second'] for i in (0, len(ordered)//2, len(ordered)-1)})
        groups[mode] = {'frames': len(rows), 'representative_seconds': choices, 'metrics': metrics,
                        'unobserved': [key for key in FRAME_FIELDS if key not in metrics]}
    return groups

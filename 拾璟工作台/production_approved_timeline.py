"""Frame-domain decisions shared by the native project and offline preview."""

from copy import deepcopy
from math import isfinite

RENDERER_VERSION = 'stage3-v1'


def build_audio_plan(project, lesson, *, fps, body_offset_frames, total_frames,
                     voice_path, voice_duration_seconds, music_path=None, music_duration_seconds=None):
    output = project.get('output') or {}
    scope = output.get('music_scope', 'body')
    if scope not in ('body', 'full'):
        raise ValueError('music_scope 只允许 body 或 full')
    gain = float(output.get('music_gain', 1.0))
    if not isfinite(gain) or gain < 0:
        raise ValueError('背景音乐增益无效')
    offset = float(lesson.get('av_offset', 0))
    limit = round(voice_duration_seconds * fps)
    spans = []
    cursor = 0
    for span in lesson['kept_spans']:
        start = round(span['output_start'] * fps)
        end = round(span['output_end'] * fps)
        if start != cursor or end <= start:
            raise ValueError('讲师粗剪接点未连续覆盖整课')
        cursor = end
        length = end - start
        audio_start = round((span['source_start'] + offset) * fps)
        leading = max(0, -audio_start)
        source_in = max(0, audio_start)
        available = max(0, min(length - leading, limit - source_in))
        spans.append({'out_start': start, 'out_end': end, 'span_frames': length,
                      'audio_start_frame': audio_start, 'leading_silence_frames': leading,
                      'source_in_frame': source_in, 'available_frames': available,
                      'trailing_silence_frames': max(0, length - leading - available)})
    if not spans or ('duration' in lesson and cursor != round(lesson['duration'] * fps)):
        raise ValueError('讲师粗剪长度与已确认课节不一致')
    if body_offset_frames < 0 or body_offset_frames + cursor > total_frames:
        raise ValueError('正文音频超出主序列范围')
    music = None
    if music_path:
        length = round((music_duration_seconds or 0) * fps)
        if length <= 0:
            raise ValueError('背景音乐不足一帧')
        start = body_offset_frames if scope == 'body' else 0
        music = {'path': str(music_path), 'scope': scope, 'gain': gain,
                 'start_frame': start, 'end_frame': start + cursor if scope == 'body' else total_frames,
                 'duration_frames': length}
    return {'fps': fps, 'body_offset_frames': body_offset_frames, 'body_frames': cursor,
            'total_frames': total_frames, 'voice_path': str(voice_path), 'voice_duration_frames': limit,
            'spans': spans, 'music': music}


DISSOLVES = {'Cross Dissolve', 'AE.ADBE Cross Dissolve New', 'ADBE Cross Dissolve'}
DIPS = {'Dip to Black', 'AE.ADBE Dip to Black'}


def transition_category(name):
    if name in DISSOLVES | DIPS | {'ADBE Push', 'Constant Power', 'Constant Gain', 'Exponential Fade'} or name.startswith('AE.ADBE '):
        return 'builtin'
    return 'third_party'


def animation_parameter(row):
    match, key = row['match_name'], str(row['parameter_id'])
    if match == 'AE.ADBE Opacity' and key in {'0', '1', 'opacity'}:
        return 'opacity'
    if match in {'AE.ADBE Motion', 'AE.ADBE Graphic Group'}:
        return {'1': 'position', '2': 'scale', 'position': 'position', 'scale': 'scale'}.get(key)


def summarize_known_differences(transitions, animations=()):
    groups = {}
    for kind, rows in (('transition', transitions), ('animation', animations)):
        for row in rows:
            name = row['match_name']
            category = row.get('category') or transition_category(name)
            param = None
            if kind == 'transition':
                if category == 'third_party':
                    approximation = 'directional_soft_wipe_fade'
                    reason = '平滑方向擦除与渐隐近似'
                elif name in DISSOLVES | DIPS and not row.get('previous_clip'):
                    continue
                else:
                    approximation, reason = 'linear_fade', '线性渐变近似'
            else:
                param = row['parameter_id']
                if not animation_parameter(row):
                    approximation, reason = 'static_parameter', '静态参数'
                elif row.get('easing', 'linear') != 'linear':
                    approximation, reason = 'linear_interpolation', '线性插值近似'
                else:
                    continue
            group = groups.setdefault((kind, name, param), dict(
                kind=kind, match_name=name, category=category, count=0, scenes=set(),
                approximation=approximation, preview_only=True, host_authoritative=True,
                note=f'离线预览使用{reason}，最终效果以 Premiere 宿主渲染为准'))
            if param is not None:
                group['parameter_id'] = param
            group['count'] += 1
            group['scenes'].add(row['scene_id'])
    return [{**row, 'scenes': sorted(row['scenes'])} for row in groups.values()]


def _validate_effect(row, total, animation):
    a, b = row.get('start_frame'), row.get('end_frame')
    if type(a) is not int or type(b) is not int or not 0 <= a < b <= total:
        raise ValueError('转场或动画帧窗超出已批准时间线')
    frames = row.get('frames', b-a if animation else None)
    if type(frames) is not int or frames != b-a:
        raise ValueError('转场或动画帧数与帧窗不一致')
    if not animation:
        if row.get('edge') not in ('head', 'tail'):
            raise ValueError('转场端点无效')
        return
    keys = row.get('keyframes', [])
    if len(keys) < 2:
        raise ValueError('动画关键帧不足')
    previous = a-1
    for key in keys:
        frame = key.get('frame')
        values = key.get('value')
        values = values if isinstance(values, list) else [values]
        param = animation_parameter(row)
        if (type(frame) is not int or not previous < frame <= b or not values
                or (param == 'position' and len(values) != 2)
                or (param in ('opacity','scale') and isinstance(key.get('value'), list))
                or not all(type(v) in (int, float) and isfinite(v) for v in values)):
            raise ValueError('动画关键帧时间或数值无效')
        previous = frame


def transition_overlay(row, clip_id, path, sha256):
    return {'clip_id': clip_id, 'name': row['name'], 'path': str(path), 'sha256': sha256,
            'start_frame': row['start'], 'end_frame': row['end'],
            'in_frame': row['in'], 'out_frame': row['out'], 'frames': row['end']-row['start'],
            'motion_asset': bool(row.get('motion_asset', True))}


def _validate_overlay(row, total):
    start, end, first, last = (row.get(k) for k in ('start_frame', 'end_frame', 'in_frame', 'out_frame'))
    if any(type(v) is not int for v in (start, end, first, last)) or not 0 <= start < end <= total:
        raise ValueError('转场素材帧窗无效或超出已批准时间线')
    frames = row.get('frames', end-start)
    if type(frames) is not int or frames != end-start or first < 0 or last-first != frames:
        raise ValueError('转场素材入出点与主序列帧数不一致')
    if not isinstance(row.get('path'), str) or not row['path'].strip():
        raise ValueError('转场素材路径无效')


def build_approved_timeline(lesson, *, version, audio_plan, encoder, objects, transitions=(),
                            animations=(), known_differences=None, transition_overlays=()):
    """Detach the snapshot from editable layers, cuts and renderer state."""
    timing = {key: audio_plan[key] for key in ('fps', 'body_offset_frames', 'body_frames', 'total_frames')}
    transitions, animations = list(transitions), list(animations)
    for row in transitions:
        _validate_effect(row, timing['total_frames'], False)
    for row in animations:
        _validate_effect(row, timing['total_frames'], True)
    transition_overlays = list(transition_overlays)
    for row in transition_overlays:
        _validate_overlay(row, timing['total_frames'])
    if known_differences is None:
        known_differences = summarize_known_differences(transitions, animations)
    return deepcopy({'schema_version': 1, 'renderer_version': RENDERER_VERSION,
                     'delivery_role': 'offline_preview', 'version': version, **timing,
                     'objects': objects, 'kept_spans': lesson['kept_spans'], 'audio_plan': audio_plan,
                     'encoder': encoder, 'transitions': transitions, 'animations': animations,
                     'known_differences': known_differences, 'transition_overlays': transition_overlays})

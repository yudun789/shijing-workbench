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


def build_approved_timeline(lesson, *, version, audio_plan, encoder, objects):
    """Detach the snapshot from editable layers, cuts and renderer state."""
    timing = {key: audio_plan[key] for key in ('fps', 'body_offset_frames', 'body_frames', 'total_frames')}
    return deepcopy({'schema_version': 1, 'renderer_version': RENDERER_VERSION,
                     'delivery_role': 'offline_preview', 'version': version, **timing,
                     'objects': objects, 'kept_spans': lesson['kept_spans'], 'audio_plan': audio_plan,
                     'encoder': encoder, 'transitions': [], 'animations': [], 'known_differences': []})

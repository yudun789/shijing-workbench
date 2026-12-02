"""Build traceable layout observations from paired video and Premiere samples."""
from collections import Counter
from fractions import Fraction
from pathlib import Path, PureWindowsPath
import math
from uuid import uuid4

from atomic_json import read, write
from decision_engine import digest
from production_media import fingerprint, probe, sha
from project_sample_rules import check_frame, scene_change_times, representative_times
from production_premiere_layers import read_project
from sample_pr_evidence import inspect_project
from sample_pr_instances import flatten
from sample_video_evidence import box

CONTENT_TYPES = (
    'introduction', 'definition', 'list', 'comparison', 'process',
    'illustrated', 'example', 'formula', 'summary', 'other',
)
SAMPLE_MODES = ('opening', 'ending', 'presenter', 'side', 'full', 'other')
ANALYSIS_BATCH = 8
REPRESENTATIVE_FRAMES = 16
REFERENCE = (1920, 1080)
ROLE_FIELDS = {'title': 'title_box', 'body': 'body', 'presenter': 'presenter_box', 'side_board': 'side_board'}
REQUIRED_RULES = ['text_safe_box', 'title_style', 'font_hierarchy', 'decorative_text_overlap', 'speech_aligned_reveal']


def verified_file(path, expected=None):
    before = fingerprint(path)
    checksum = sha(path)
    if fingerprint(path) != before:
        raise ValueError('计算指纹期间样品发生变化')
    if expected and checksum != expected:
        raise ValueError('样品 SHA-256 与登记不一致')
    return checksum


def register(store, project_id, supplied):
    if not isinstance(supplied, list) or not 1 <= len(supplied) <= 10:
        raise ValueError('每次登记 1–10 对同课的成片与 Premiere 工程')
    records = []
    used = set()
    for row in supplied:
        if not isinstance(row, dict):
            raise ValueError('样品条目须提供课节、视频和工程')
        label = str(row.get('label') or '').strip()
        video = store.owned_path(project_id, row.get('video') or '')
        project = store.owned_path(project_id, row.get('project_file') or '')
        if not 1 <= len(label) <= 120 or video.suffix.lower() not in {'.mp4', '.mov', '.mxf', '.mkv'} or project.suffix.lower() != '.prproj':
            raise ValueError('请填写课节名并选择成片视频及 .prproj 工程')
        if not video.is_file() or not project.is_file():
            raise ValueError('成片或工程不可读取')
        v_sha = verified_file(video, row.get('video_sha256'))
        p_sha = verified_file(project, row.get('project_sha256'))
        if (v_sha, p_sha) in used:
            continue
        used.add((v_sha, p_sha))
        records.append({'sample_id': digest([project_id, v_sha, p_sha])[:24], 'project_id': project_id,
                        'label': label, 'video': str(video), 'project_file': str(project),
                        'video_sha256': v_sha, 'project_sha256': p_sha, 'sequence_uid': row.get('sequence_uid') or None})
    return records


def map_box(bounds, source, target):
    """Map x, y, width, height between two verified active picture rectangles."""
    x, y, w, h = bounds
    sx, sy, sw, sh = source
    tx, ty, tw, th = target
    if min(w, h, sw, sh, tw, th) <= 0 or x < sx or y < sy or x+w > sx+sw or y+h > sy+sh:
        raise ValueError('形状超出已核对的有效画幅')
    return [tx+(x-sx)*tw/sw, ty+(y-sy)*th/sh, w*tw/sw, h*th/sh]


def choose_sequence(analysis, uid, duration, fps):
    rows = [row for row in analysis['sequences'] if row.get('fps') and row.get('duration') is not None]
    if uid:
        matched = [r for r in rows if r['id'] == uid]
    else:
        matched = [r for r in rows if abs(r['duration']-duration) <= max(1/r['fps'], 1/fps)+1e-7]
    if len(matched) != 1:
        raise ValueError('无法唯一确定同课主序列，请核对并登记主序列 UID')
    return matched[0]


def _normalized_text(text):
    return ''.join(c for c in str(text) if c.isalnum())


def text_matches(observation, sequence, components, second):
    title = _normalized_text(observation.get('visible_title', ''))
    if len(title) < 4:
        return []
    candidates = []
    for layer in sequence['layers']:
        start, end = layer['span']
        if start is None or end is None or not start <= second < end:
            continue
        for key in flatten(layer['components'], components):
            item = components[key]
            graphic = item.get('text') or {}
            runs = graphic.get('runs', [])
            for run in runs:
                text = _normalized_text(run['text'])
                if len(text) >= 4 and (text in title or title in text) and min(len(text),len(title))/max(len(text),len(title)) >= .65:
                    candidates.append({'source_ref': layer['source_ref'], 'span': layer['span'],
                                       'component_id': key, 'text': run['text'], 'font': run.get('font'),
                                       'color': run.get('color'), 'size': run.get('size'),
                                       'component_transform': item.get('transform', {}),
                                       'clip_components': layer['components']})
    return candidates if len(candidates) == 1 else []


def _frames(video, work, duration, fps, progress):
    from production_render import _poster
    cuts = scene_change_times(video, duration)
    result = []
    for number, (second, shot) in enumerate(representative_times(cuts, duration, REPRESENTATIVE_FRAMES), 1):
        name = f'{number:02d}'
        index = min(math.floor(duration*fps)-1, max(0, round(second*fps)))
        second = index/fps
        progress('template_frames', f'提取镜头代表帧 {number}')
        path = _poster(video, second, work/f'frame-{name}.png')
        result.append({'frame_id': name, 'second': second, 'frame_index': index,
                       'path': str(path), 'sha256': sha(path), 'shot': shot})
    return result, len(cuts)


def observe(frames, samples, work, directory, progress):
    from agent_routing import provenance
    from local_agent import invoke
    observations, sessions = [], []
    for offset in range(0, len(frames), ANALYSIS_BATCH):
        selected = frames[offset:offset+ANALYSIS_BATCH]
        batch = work/f'视觉-{offset//ANALYSIS_BATCH+1:02d}'
        batch.mkdir(exist_ok=True)
        attempt = batch/uuid4().hex[:12]
        agent = invoke(samples, attempt, 'first_sample', {
            'template_study': True,
            'frames': [{key: f[key] for key in ('frame_id', 'second', 'path')} for f in selected],
            'required_rules': REQUIRED_RULES,
        }, progress, settings_directory=directory)
        returned = agent.get('frame_observations')
        if not isinstance(returned, list) or len(returned) != len(selected):
            raise ValueError('样片帧观察数量与输入不一致')
        for original, result in zip(selected, returned):
            if (not isinstance(result, dict) or result.get('frame_id') != original['frame_id']
                    or type(result.get('second')) not in (int, float)
                    or not math.isfinite(result['second'])
                    or abs(result['second']-original['second']) > .001 or result.get('mode') not in SAMPLE_MODES
                    or result.get('align') not in ('left','center','right','unknown')
                    or result.get('content_type') not in CONTENT_TYPES):
                raise ValueError('样片帧编号、时间码或内容类别未通过校验')
            checked = check_frame(result, None)
            checked['content_type'] = result['content_type']
            observations.append(checked)
        sessions.append({**provenance(agent), 'attempt':attempt.relative_to(work).as_posix(),
                         'frame_sha256':[f['sha256'] for f in selected]})
    return observations, sessions


def combine(sample, video, sequence, analysis, frames, observations, sessions, cut_count):
    if len(frames) != len(observations):
        raise ValueError('样片观察覆盖不完整')
    seq_rect = [int(n) for n in sequence['frame_rect'].split(',')]
    seq_width, seq_height = seq_rect[2]-seq_rect[0], seq_rect[3]-seq_rect[1]
    src_width, src_height, fps, duration = video
    roles = []
    for frame, raw in zip(frames, observations):
        role_boxes = {}
        for role, field in ROLE_FIELDS.items():
            bounds = box(raw.get(field) or (raw.get('title') if role == 'title' else None))
            if bounds:
                role_boxes[role] = map_box(bounds, [0,0,*REFERENCE], [0,0,1,1])
        images = raw.get('image_boxes')
        if images:
            role_boxes['images'] = [map_box(a, [0,0,*REFERENCE], [0,0,1,1])
                                    for a in sorted(images,key=lambda a:(a[1],a[0]))]
        refs = text_matches(raw, sequence, analysis['components'], frame['second'])
        roles.append({'frame': frame, 'observation': raw, 'layout': role_boxes, 'project_matches': refs,
                      'geometry_status':'visual_estimate'})
    return {'schema': 1, 'sample': sample, 'video': {'size': [src_width,src_height], 'fps': fps, 'duration': duration},
            'sequence': {k:sequence[k] for k in ('id', 'name', 'duration', 'fps', 'frame_rect')},
            'timeline_size': [seq_width,seq_height], 'sessions': sessions, 'scene_cuts': cut_count,
            'frame_coordinate_source': '1920×1080 参考画布的图像估计',
            'coordinate_spaces':{'visual_reference':list(REFERENCE),'video_frame':[src_width,src_height],
                                 'sequence_canvas':seq_rect, 'public_layout':'normalized_picture',
                                 'project_components':'native_component_space',
                                 'full_frame_scale_candidate':[seq_width/src_width,seq_height/src_height],
                                 'full_frame_scale_requires':'方像素且已核对裁切、留边与可比锚点'},
            'frame_stats': dict(Counter(r['observation']['mode'] for r in roles)), 'frames': roles}


def media_index(path):
    root = read_project(path)
    assets = []
    for media in root.findall('Media'):
        source = media.findtext('FilePath')
        if not source:
            continue
        filename = PureWindowsPath(source).name
        if not PureWindowsPath(filename).suffix:
            continue
        neighbor = Path(path).parent/filename
        hint = next((role for word,role in (
            ('片头','opening'),('片尾','ending'),('人名条','namebar'),('侧板','side_board'),
            ('全屏','full_board'),('背景','background'),('遮罩','matte'),
        ) if word in filename),None)
        assets.append({'name':filename, 'media_uid':media.get('ObjectUID'), 'role_hint':hint,
                       'relative_path':filename if neighbor.is_file() else None,
                       'source':'pr_media_reference', 'host_link':'pending'})
    return assets


def analyze_sample(sample, samples, work, directory, progress):
    from agent_routing import required_route, settings
    route = {'selection':required_route('first_sample',directory),
             'timeout_seconds':settings(directory).get('analysis_timeout_seconds')}
    work.mkdir(parents=True, exist_ok=True)
    for key, filename in (('video_sha256', 'video'), ('project_sha256', 'project_file')):
        verified_file(sample[filename], sample[key])
    receipt = work/'sample-analysis.json'
    if receipt.is_file():
        saved = read(receipt)
        if (saved['sample'] == sample and saved.get('analysis_route')==route
                and all(Path(x['frame']['path']).is_file() and sha(x['frame']['path']) == x['frame']['sha256']
                        for x in saved['frames'])):
            return saved
    metadata = probe(sample['video'])
    stream = next((s for s in metadata['streams'] if s['codec_type'] == 'video'), None)
    if not stream:
        raise ValueError('样片没有可读视频轨')
    fps = float(Fraction(stream['r_frame_rate']))
    duration = float(stream['duration'] or metadata['duration'])
    if not (fps > 0 and duration*fps >= 1):
        raise ValueError('样片帧率或时长无效')
    analysis = inspect_project(sample['project_file'], inventory={'status':'宿主核对留到生成前'})
    sequence = choose_sequence(analysis, sample['sequence_uid'], duration, fps)
    frames, cut_count = _frames(sample['video'], work, duration, fps, progress)
    assets = media_index(sample['project_file'])
    write(work/'input-evidence.json', {
        'sample':sample, 'frames':frames, 'scene_cuts':cut_count, 'video':stream,
        'sequence':{key:sequence[key] for key in ('id','name','duration','fps','frame_rect')},
        'media_index':assets,
    })
    observed, sessions = observe(frames, samples, work, directory, progress)
    record = combine(sample, (stream['width'], stream['height'], fps, duration), sequence, analysis,
                     frames, observed, sessions, cut_count)
    record['media_index'] = assets
    record['analysis_route'] = route
    for key, filename in (('video_sha256', 'video'), ('project_sha256', 'project_file')):
        verified_file(sample[filename], sample[key])
    write(receipt, record)
    return record

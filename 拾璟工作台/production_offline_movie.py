"""Render a reviewable MP4 from media already prepared for the offline PR project."""

from fractions import Fraction
from functools import lru_cache
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import numpy as np
from atomic_json import write

from PIL import Image

from core import MEDIA_BIN
from decision_engine import digest
from production_media import probe, run, sha
from production_approved_timeline import (DIPS, RENDERER_VERSION, animation_parameter,
    build_approved_timeline, build_audio_plan, summarize_known_differences, transition_category,
    transition_overlay)
from production_asset_registry import source_role
from production_nle import presenter_spans
from production_premiere_layers import cue_layers, validate_fps


SIZE = (1920, 1080)


def probe_nvenc_support():
    encoder = {'requested': 'h264_nvenc', 'actual': 'h264_nvenc', 'fallback_reason': None}
    try:
        run([MEDIA_BIN/'ffmpeg.exe', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
             # Some NVENC drivers reject a coded height of 36 even for one frame.
             'color=black:s=64x36:r=30', '-vf', 'pad=160:128', '-frames:v', '1', '-pix_fmt', 'yuv420p',
             '-c:v', 'h264_nvenc', '-f', 'null', '-'], timeout=15)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        encoder.update(actual='libx264', fallback_reason=str(exc).strip() or type(exc).__name__)
    return encoder


class RenderCache:
    def __init__(self, service, project, work, fps, codec):
        store = getattr(service, 'store', None)
        root = store.folder(project['id']) if hasattr(store, 'folder') else work
        self.root = root/'cache'/'render'
        self.root.mkdir(parents=True, exist_ok=True)
        self.settings = (RENDERER_VERSION, SIZE, fps, codec)
        self.fingerprint = lru_cache(maxsize=None)(sha)
        self.stats = dict(intro_outro_hits=0, segment_hits=0, segment_misses=0)

    def get(self, kind, inputs, render):
        # run() publishes validated media via a unique temporary file and replace().
        # A missing or mismatched checksum (including an interrupted write) is a miss.
        key = digest([self.settings, inputs])
        path = self.root/f'{kind}-{key}.mp4'
        stamp = path.with_suffix('.json')
        try:
            hit = json.loads(stamp.read_text(encoding='utf-8'))['sha256'] == sha(path)
        except (OSError, ValueError, KeyError, TypeError):
            hit = False
        if hit:
            self.stats['segment_hits' if kind == 'segment' else 'intro_outro_hits'] += 1
        else:
            if kind == 'segment':
                self.stats['segment_misses'] += 1
            render(path)
            write(stamp, {'sha256': sha(path)})
        return path


def _encode(args, output, *, codec, audio=False, frames=None):
    common = ['-pix_fmt', 'yuv420p']
    if audio:
        common += ['-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-ac', '2']
    if frames is not None:
        common += ['-frames:v', str(frames)]
    options = ['-preset', 'veryfast', '-crf', '20'] if codec == 'libx264' else []
    run([MEDIA_BIN/'ffmpeg.exe', '-v', 'error', '-y', *args, '-c:v', codec, *options,
         *common, '-movflags', '+faststart', output])


def _layer_file(layer, folder, prepared):
    key = digest({k: v for k, v in layer.items() if k not in {'id', 'url', 'decoration', '_clip_id'}})[:20]
    cached = folder/'图层'/(key+'.png')
    # A clip may refer to a shared graphic or an intermediate canvas. Only
    # the layer-specific cache can substitute for a registered still image.
    if not cached.is_file() and not layer.get('path') and prepared and prepared.is_file():
        cached = prepared
    return cached if cached.is_file() else Path(layer['path'])


def _layer_image(layer, folder, prepared=None):
    source = _layer_file(layer, folder, prepared)
    if source != Path(layer.get('path') or ''):
        with Image.open(source) as image:
            return image.convert('RGBA').copy()
    with Image.open(source) as image:
        image = image.convert('RGBA')
        x, y, w, h = (round(layer[key]) for key in ('x', 'y', 'w', 'h'))
        scale = min(w/image.width, h/image.height)
        size = (max(1, round(image.width*scale)), max(1, round(image.height*scale)))
        image = image.resize(size, Image.Resampling.LANCZOS)
        opacity = float(layer.get('opacity', 1))
        if opacity != 1:
            image.putalpha(image.getchannel('A').point(lambda value: round(value*opacity)))
        canvas = Image.new('RGBA', SIZE)
        canvas.alpha_composite(image, (x+(w-size[0])//2, y+(h-size[1])//2))
        return canvas


def _targets(row, sid, layer):
    if row.get('board_role') == 'side' or row['layer_id'] == 'board:side':
        from production_premiere_timeline import board_role
        return board_role(layer) == 'side'
    return row['scene_id'] == sid and row['layer_id'] == layer['id']


def _windows(project, lesson, scene, cues, fps, timeline):

    layers = scene['plan']['layers']
    duration = round(scene['plan']['scene']['end']*fps)-round(scene['plan']['scene']['start']*fps)
    bar = next((layer for layer in layers if source_role(layer.get('source')) in {'namebar', 'teacher_namebar'}), None)
    # The prepared one-shot can be shorter than the learned display window.
    # Follow its actual clip for both the closing bar and accompanying text.
    origin = timeline.get('bodyOffset', 0)+round(scene['plan']['scene']['start']*fps)
    bar_clip = next((clip for track in timeline.get('video', []) for clip in track.get('clips', [])
                     if bar and clip.get('scene_id') == scene['id'] and clip.get('layer_id') == bar['id']
                     and origin <= clip.get('start', -1) < clip.get('end', -1) <= origin+duration), None)
    learned = (((project.get('shared') or {}).get('sample_project') or {}).get('namebar_reference') or {})
    result = []
    for layer in layers:
        windows = [row for row in timeline.get('layer_windows', ())
                   if row['start_frame'] < origin+duration and row['end_frame'] > origin
                   and _targets(row, scene['id'], layer)]
        if windows and layer['kind'] != 'person':
            for row in windows:
                result.append(({**layer, '_clip_id': row.get('clip_id')}, max(0, row['start_frame']-origin),
                               min(duration, row['end_frame']-origin)))
            continue
        if layer['kind'] == 'person':
            if layer.get('opacity', 1)>0:
                result.append(({**layer, '_lesson': lesson}, 0, duration))
            continue
        role = source_role(layer.get('source'))
        namebar = role in {'namebar', 'teacher_namebar'} or layer.get('namebar_role') == 'text'
        anchor = bar or layer if namebar else layer
        first = round(float(anchor.get('reveal_at', 0))*fps) if namebar else cues.get(layer['id'], (0,))[0]
        visible = (anchor.get('visible_for') or learned.get('duration_seconds') or 5) if namebar else layer.get('visible_for')
        if visible is None:
            visible = duration/fps
        if namebar and scene is lesson['scenes'][-1] and scene is not lesson['scenes'][0] and 'reveal_at' not in anchor:
            first = max(0, duration-round(float(visible)*fps))
        last = min(duration, first+round(float(visible)*fps))
        if namebar and bar_clip:
            first, last = bar_clip['start']-origin, bar_clip['end']-origin
        if last > first:
            result.append((layer, max(0, first), last))
    return result, duration


def _moving_inputs(rows, first, last, scene_start, fps, timeline, scene_id):
    from production_premiere_timeline import board_role

    files = {row['id']: Path(row['path']) for row in timeline.get('files', [])}
    nests = {row['id']: row for row in timeline.get('nestedSequences', [])}
    at = timeline.get('bodyOffset', 0) + round(scene_start*fps) + first
    active = [clip for track in timeline.get('video', []) for clip in track.get('clips', [])
              if clip.get('start', 0) <= at < clip.get('end', 0)]
    result = {}
    for layer, begin, end in rows:
        if not layer.get('moving_asset') or not begin <= first < end:
            continue
        role = board_role(layer)
        key = layer['id']
        clip = (next((c for c in active if c.get('scene_id') == scene_id and c.get('layer_id') == key), None)
                or next((c for c in active if role and c.get('board_role') == role), None)
                or next((c for c in active if 'scene_id' not in c and c.get('layer_id') == key), {}))
        path = files.get(clip.get('fileId'))
        nest = nests.get(clip.get('sequenceId'))
        if nest:
            path = next((files[c['fileId']] for lane in nest['video'] for c in lane['clips']
                         if c.get('fileId') in files), None)
        prepared = bool(path and path.is_file())
        if not prepared:
            path = Path(layer['moving_asset']['path'])
        span = clip.get('loop_span')
        elapsed = max(0, at-span['origin_frame']) if span else first-begin
        result[key] = path, prepared and not role, elapsed, span
    return result


def _motion_feed(layer, motion, frames, fps):
    path, positioned, elapsed, span = motion
    once = layer['moving_asset'].get('once')
    args = []
    filters = [f'fps={fps}']
    if once:
        args = ['-ss', elapsed/fps]
    elif span:
        start, stop, cycle = span['first'], span['end'], span['cycle']
        phase = elapsed % cycle
        if phase+frames <= cycle:
            args = ['-ss', (start+phase)/fps]
        else:
            # Repeat only the stable interval, excluding fades at both ends.
            filters += [f'trim=start_frame={start}:end_frame={stop}', 'setpts=PTS-STARTPTS',
                        f'loop=loop=-1:size={cycle}:start=0', f'trim=start_frame={phase}', 'setpts=PTS-STARTPTS']
    else:
        cycle = max(1, round(probe(path)['duration']*fps))
        args = ['-stream_loop', '-1', '-ss', (elapsed % cycle)/fps]
    position = '0:0'
    if positioned:
        filters.append('format=rgba')
    else:
        x, y, w, h = (round(layer[k]) for k in ('x', 'y', 'w', 'h'))
        filters += [f'scale={w}:{h}:force_original_aspect_ratio=decrease', 'format=rgba',
                    f'colorchannelmixer=aa={float(layer.get("opacity", 1))}']
        position = f'x={x}+({w}-overlay_w)/2:y={y}+({h}-overlay_h)/2'
    return [*args, '-i', path], ','.join(filters), position, 'eof_action=pass' if once else 'shortest=1'


def _presenter_feed(args, graph, input_index, layer, source, keying,
                    scene_start, first, last, fps, work, index):
    from production_background_variants import keying_filters

    # Source is the frame-aligned full take. Map output time through the approved rough-cut spans.
    interval = {'start': scene_start+first/fps, 'end': scene_start+last/fps}
    spans = list(presenter_spans(layer['_lesson'], interval, fps=fps))
    if not spans:
        raise ValueError('出镜幕缺少讲师粗剪素材区间')
    cfg = layer.get('frame_keying' if layer.get('frame') else 'keying') or keying
    if not cfg:
        raise ValueError('讲师出镜缺少已确认的抠像参数')
    if layer.get('frame'):
        from production_presenter_frame import render_video
        framed = [render_video(source, round(source_at*fps)/fps,
                               round(end*fps)-round(start*fps), layer, cfg, work, fps=fps)
                  for start, end, source_at in spans]
        prepared = framed[0]
        if len(framed)>1:
            prepared = work/f'framed-{index:04d}.mov'
            _concat(framed, prepared, work)
        args += ['-i', prepared]
        return f'{input_index}:v', '0:0'
    else:
        args += ['-i', source]
        if len(spans)>1:
            graph.append(f'[{input_index}:v]split={len(spans)}'+''.join(f'[source{n}]' for n in range(len(spans))))
        chunks = []
        for n, (start, end, source_at) in enumerate(spans):
            length = round(end*fps)-round(start*fps)
            at = round(source_at*fps)
            feed = f'source{n}' if len(spans)>1 else f'{input_index}:v'
            graph.append(f'[{feed}]fps={fps},trim=start_frame={at}:end_frame={at+length},setpts=PTS-STARTPTS[v{n}]')
            chunks.append(f'[v{n}]')
        graph.append(''.join(chunks)+f'concat=n={len(chunks)}:v=1:a=0[rough]')
        x, y, w, h = (round(layer[k]) for k in ('x', 'y', 'w', 'h'))
        filters = ','.join(keying_filters(cfg))
        graph.append(f'[rough]{filters},scale={w}:{h}:force_original_aspect_ratio=decrease,'
                     f'format=rgba,colorchannelmixer=aa={float(layer.get("opacity",1))}[person]')
        return 'person', f'x={x}+({w}-overlay_w)/2:y={y}+({h}-overlay_h)/2'


def _effects(timeline, sid, layer, start, stop):
    for field in ('transitions', 'animations'):
        for row in timeline.get(field, ()):
            if row['start_frame'] >= stop or row['end_frame'] <= start:
                continue
            if layer.get('_clip_id') and row.get('clip_id'):
                if row['clip_id'] == layer['_clip_id']:
                    yield row
            elif _targets(row, sid, layer):
                yield row


def _transition_overlays(timeline):
    if timeline.get('transition_overlays') is not None:
        return timeline['transition_overlays']
    files = {row['id']: Path(row['path']) for row in timeline.get('files', ())}
    overlays = []
    for track in timeline.get('video', ()):
        for row in track.get('clips', ()):
            if row.get('production_transition') is not True or not row.get('enabled', True):
                continue
            path = files.get(row['fileId'])
            if not path or not path.is_file():
                raise ValueError('转场素材文件缺失：'+row['name'])
            overlays.append(transition_overlay(row, row.get('clip_id', row.get('id')), path, sha(path)))
    return sorted(overlays, key=lambda row: row['start_frame'])


def _overlapping_overlays(timeline, start, stop):
    return sorted((o for o in timeline.get('transition_overlays', ())
                   if o['start_frame'] < stop and o['end_frame'] > start),
                  key=lambda o: o['start_frame'])


def _overlay_feed(overlay, fps, source_frame, frames):
    from production_namebars import input_args

    path = Path(overlay['path'])
    if overlay.get('motion_asset', True):
        stream = next((s for s in probe(path)['streams'] if s['codec_type'] == 'video'), None)
        if not stream:
            raise ValueError(f'转场素材缺少视频轨：{path}')
        args = input_args(path, stream['codec_name'])
        # Cut on the sequence frame grid, including inter-frame WebM and nonzero source ins.
        filters = (f'fps={fps},trim=start_frame={source_frame}:end_frame={source_frame+frames},'
                   'setpts=PTS-STARTPTS,')
    else:
        args = ['-loop', '1', '-framerate', str(fps), '-i', path]
        filters = ''
    return args, filters+'scale=1920:1080:force_original_aspect_ratio=decrease,format=rgba'


def _render_segment(rows, source, keying, folder, work, index, first, last,
                    scene_start, scene_id, timeline, rendered, fps, *, codec='libx264', cache=None):
    active = [layer for layer, begin, end in rows if begin <= first < end]
    motion = _moving_inputs(rows, first, last, scene_start, fps, timeline, scene_id)
    start = timeline.get('bodyOffset', 0)+round(scene_start*fps)+first
    overlays = _overlapping_overlays(timeline, start, start+last-first)
    effects = {}
    for layer in active:
        rows_here = list(_effects(timeline, scene_id, layer, start, start+last-first))
        # A native parameter retains the last written value up to the next curve.
        # Cache just that value for a plateau, never an unrelated curve's history.
        params = {animation_parameter(r) for r in rows_here if 'keyframes' in r}
        held = {}
        for row in _effects({'animations': timeline.get('animations', ())}, scene_id, layer, 0, start):
            param = animation_parameter(row)
            if param and param not in params and row['end_frame'] <= start:
                if param not in held or row['end_frame'] > held[param]['end_frame']:
                    held[param] = row
        for param, row in held.items():
            value = row['keyframes'][-1]['value']
            baseline = row['keyframes'][0]['value'] if param == 'position' else 100
            if value != baseline:
                rows_here.append(dict(match_name=row['match_name'], parameter_id=row['parameter_id'],
                                      baseline=baseline, keyframes=[dict(frame=start, value=value)]))
        effects[layer['id']] = rows_here

    def draw(output):
        _draw_segment(active, motion, source, keying, folder, work, index, first, last,
                      scene_start, scene_id, rendered, fps, codec, output, start, effects, overlays)

    if cache is None:
        output = work/f'segment-{index:04d}.mp4'
        draw(output)
        return output
    layers = []
    for layer in active:
        key = layer['id']
        data = {k: v for k, v in layer.items() if k not in {'_lesson', '_clip_id', 'url', 'path'}}
        if layer['kind'] == 'person':
            path = source
            interval = {'start': scene_start+first/fps, 'end': scene_start+last/fps}
            data['cuts'] = list(presenter_spans(layer['_lesson'], interval, fps=fps))
            data['keying_settings'] = keying
        elif key in motion:
            path, positioned, elapsed, loop = motion[key]
            data['motion'] = (positioned, elapsed, loop)
        else:
            path = _layer_file(layer, folder, _prepared(rendered, scene_id, key))
        layers.append((data, cache.fingerprint(path)))
    window = [round(scene_start*fps), first, last]
    slices = [(key, start, rows) for key, rows in effects.items() if rows]
    inputs = [window, layers, slices]
    if overlays:
        inputs.append((start, [(o.get('sha256') or cache.fingerprint(o['path']), o['start_frame'],
                               o['end_frame'], o['in_frame'], o.get('motion_asset', True)) for o in overlays]))
    return cache.get('segment', inputs, draw)


def _prepared(rendered, scene_id, key):
    return rendered.get((scene_id, key)) or rendered.get((scene_id, str(key)))


def _curve_expression(row, start, variable, axis=None):
    keys = row['keyframes']
    values = [k['value'] if axis is None else k['value'][axis] for k in keys]
    expr = str(values[0])
    for left, right, a, b in zip(keys, keys[1:], values, values[1:]):
        expr += f"+({b-a})*clip(({variable}+({start-left['frame']}))/{right['frame']-left['frame']},0,1)"
    return expr


def _effect_feed(args, graph, feed, position, effects, start, frames, fps, mask_path, n):
    # Only one scanline per frame is generated. FFmpeg expands it to the cropped
    # layer and multiplies its existing alpha, including transparent glyph edges.
    at = np.arange(start, start+frames)[:, None]
    mask = None
    shift = ['0', '0']
    scale = None
    for row in effects:
        if 'keyframes' in row:
            param = animation_parameter(row)
            keys = row['keyframes']
            if param == 'position':
                for axis, dimension in enumerate(SIZE):
                    base = row.get('baseline', keys[0]['value'])[axis]
                    value = _curve_expression(row, start, '(n-1)', axis)
                    shift[axis] = f'(({value})-({base}))*{dimension}'
                continue
            if param == 'scale':
                scale = _curve_expression(row, start, 'n')
                continue
            if param != 'opacity':
                continue
            opacity = np.interp(at, [k['frame'] for k in keys], [k['value'] for k in keys])/100
        else:
            head = row['edge']=='head'
            elapsed = at-row['start_frame']
            if row['match_name'] in DIPS:
                # Drive fade by PTS so a segment starting halfway through a dip
                # resumes at the correct brightness, even with a new input.
                offset = start-row['start_frame']
                kind = 'in' if head else 'out'
                graph.extend([f'[{feed}]format=rgba,split[colors{n}][matte{n}]',
                              f'[matte{n}]alphaextract[dipa{n}]',
                              f'[colors{n}]format=rgb24,setpts=PTS+{offset}/({fps}*TB),'
                              f'fade=t={kind}:st=0:d={row["frames"]/fps},format=rgb24,'
                              f'setpts=PTS-STARTPTS[black{n}]',
                              f'[black{n}][dipa{n}]alphamerge[dip{n}]'])
                feed = f'dip{n}'
                continue
            if (row.get('category') or transition_category(row['match_name'])) == 'third_party':
                p = np.clip(elapsed/max(1, row['frames']-1), 0, 1)
                x = np.linspace(0, 1, 256)
                if row.get('direction') == 'right_to_left':
                    x = 1-x
                u = np.clip((p*1.24-x)/.24, 0, 1)
                wipe = u*u*(3-2*u)
                opacity = wipe*p if head else (1-wipe)*(1-p)
            else:
                p = np.clip(elapsed/row['frames'], 0, 1)
                opacity = p if head else 1-p
        mask = opacity if mask is None else mask*opacity
    if mask is not None:
        np.rint(np.clip(mask, 0, 1)*255).astype('uint8').tofile(mask_path)
        i = args.count('-i')
        args += ['-f','rawvideo','-pixel_format','gray','-video_size',f'{mask.shape[1]}x1',
                 '-framerate',str(fps),'-i',mask_path]
        graph.extend([f'[{feed}]format=rgba,split=3[rgb{n}][alpha{n}][ref{n}]',
                      f'[{i}:v][ref{n}]scale=w=rw:h=rh:flags=bilinear,format=gray[mask{n}]',
                      f'[alpha{n}]alphaextract[a{n}]',
                      f'[a{n}][mask{n}]blend=all_mode=multiply:shortest=1[m{n}]',
                      f'[rgb{n}][m{n}]alphamerge=shortest=1[masked{n}]'])
        feed = f'masked{n}'
    if scale:
        graph.append(f"[{feed}]scale=w='max(1,round(iw*({scale})/100))':h=-1:eval=frame[scaled{n}]")
        feed = f'scaled{n}'
    x, y = position.split(':')
    return feed, f"x='{x.removeprefix('x=')}+{shift[0]}':y='{y.removeprefix('y=')}+{shift[1]}'"


def _draw_segment(active, motion, source, keying, folder, work, index, first, last,
                  scene_start, scene_id, rendered, fps, codec, output, start, effects, overlays):
    from itertools import groupby

    frames = last-first
    args = ['-f', 'lavfi', '-i', f'color=black:s=1920x1080:r={fps}']
    graph = []
    current = '0:v'

    def batch_key(layer):
        return layer['id'] if effects[layer['id']] or layer.get('moving_asset') or layer['kind']=='person' else None

    for n, (key, group) in enumerate(groupby(active, batch_key), 1):
        output_label = f'base{n}'
        i = args.count('-i')
        png = work/f'batch-{index:04d}-{n:02d}.png'
        if key is None:
            canvas = Image.new('RGBA', SIZE)
            for layer in group:
                prepared = _prepared(rendered, scene_id, layer['id'])
                canvas.alpha_composite(_layer_image(layer, folder, prepared))
            canvas.save(png, compress_level=1)
            args += ['-framerate', str(fps), '-i', png]
            graph.append(f'[{current}][{i}:v]overlay=0:0[{output_label}]')
        else:
            layer = next(group)
            eof = 'shortest=1'
            if layer['kind']=='person':
                feed, position = _presenter_feed(args, graph, i, layer, source, keying,
                                                 scene_start, first, last, fps, work, index)
            elif key in motion:
                inputs, filters, position, eof = _motion_feed(layer, motion[key], frames, fps)
                args += inputs
                feed = f'move{n}'
                graph.append(f'[{i}:v]{filters}[{feed}]')
            else:
                image = _layer_image(layer, folder, _prepared(rendered, scene_id, key))
                x, y, right, bottom = image.getchannel('A').getbbox() or (0, 0, 1, 1)
                image.crop((x, y, right, bottom)).save(png, compress_level=1)
                args += ['-framerate', str(fps), '-i', png]
                feed = f'still{n}'
                graph.append(f'[{i}:v]loop=loop=-1:size=1:start=0,setpts=N/({fps}*TB)[{feed}]')
                position = f'{x}+({right-x}-overlay_w)/2:{y}+({bottom-y}-overlay_h)/2'
            if effects[key]:
                feed, position = _effect_feed(args, graph, feed, position, effects[key], start, frames,
                                               fps, png.with_suffix('.gray'), n)
            graph.append(f'[{current}][{feed}]overlay={position}:{eof}[{output_label}]')
        current = output_label
    for n, overlay in enumerate(overlays):
        i = args.count('-i')
        source_frame = overlay['in_frame'] + start - overlay['start_frame']
        inputs, filters = _overlay_feed(overlay, fps, source_frame, frames)
        args += inputs
        graph.append(f'[{i}:v]{filters}[asset{n}]')
        graph.append(f'[{current}][asset{n}]overlay=x=(1920-overlay_w)/2:y=(1080-overlay_h)/2:'
                     f'eof_action=pass[top{n}]')
        current = f'top{n}'
    if not graph:
        graph.append('[0:v]null[base]')
        current = 'base'
    _encode([*args, '-filter_complex_threads', '4', '-filter_complex', ';'.join(graph), '-map', f'[{current}]', '-an',
             '-r', str(fps)], output, frames=frames, codec=codec)


def _concat(paths, output, work):
    listing = work/(output.stem+'-concat.txt')
    listing.write_text(''.join("file '"+path.as_posix().replace("'", "'\\''")+"'\n" for path in paths), encoding='utf-8')
    args = ['-f', 'concat', '-safe', '0', '-i', listing]
    run([MEDIA_BIN/'ffmpeg.exe', '-v', 'error', '-y', *args, '-c', 'copy', output])


def _voice_track(plan, selected, prepared, work):
    fps = plan['fps']
    samples = 48000 // fps
    stream = selected.get('stream_index') if not prepared else None
    audio_map = ['-map', f'0:{stream}'] if stream is not None else ['-map', '0:a:0']
    channel = selected.get('channel') if not prepared else None
    pan = (f'pan=stereo|c0=c{int(channel=="right")}|c1=c{int(channel=="right")},'
           if channel in {'left', 'right'} else '')
    parts = []
    for n, span in enumerate(plan['spans']):
        length = span['span_frames'] * samples
        available = span['available_frames'] * samples
        silence = span['leading_silence_frames'] * samples
        path = work/f'voice-{n:04d}.wav'
        if available:
            args = ['-ss', span['source_in_frame']/fps, '-i', plan['voice_path'], *audio_map,
                    '-af', f'{pan}aresample=48000,atrim=end_sample={available},asetpts=PTS-STARTPTS,'
                           f'adelay={silence}S:all=1,apad,atrim=end_sample={length}']
        else:
            args = ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-af', f'atrim=end_sample={length}']
        run([MEDIA_BIN/'ffmpeg.exe', '-v', 'error', '-y', *args,
             '-c:a', 'pcm_s24le', '-ar', '48000', '-ac', '2', path])
        parts.append(path)
    voice = work/'body-voice.wav'
    _concat(parts, voice, work)
    return voice


def _normalize_end(source, output, frames, fps, codec):
    args = ['-i', source]
    if any(s['codec_type'] == 'audio' for s in probe(source)['streams']):
        args += ['-map', '0:v:0', '-map', '0:a:0']
    else:
        args += ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-map', '0:v:0', '-map', '1:a:0']
    _encode([*args, '-vf', f'scale=1920:1080,fps={fps},setsar=1,tpad=stop_mode=clone:stop=1',
             '-af', 'apad', '-t', frames/fps], output, codec=codec, audio=True)


def _compose(movie, body, voice, ends, plan, subtitle, codec):
    # Trim decoded audio before joining. AAC priming/padding must never shift a cut.
    fps = plan['fps']
    samples = 48000 // fps
    args, graph, video, audio = [], [], [], []
    pieces = []
    if 'intro' in ends:
        pieces.append((ends['intro'], plan['body_offset_frames']))
    pieces.append((body, plan['body_frames']))
    if 'outro' in ends:
        pieces.append((ends['outro'], plan['total_frames']-plan['body_offset_frames']-plan['body_frames']))
    for n, (path, frames) in enumerate(pieces):
        args += ['-i', path]
        sound = len(pieces) if path == body else n
        graph.append(f'[{n}:v]trim=end_frame={frames},setsar=1,setpts=PTS-STARTPTS[v{n}]')
        graph.append(f'[{sound}:a]aresample=48000,apad,atrim=end_sample={frames*samples},asetpts=PTS-STARTPTS[a{n}]')
        video.append(f'[v{n}]')
        audio.append(f'[a{n}]')
    args += ['-i', voice]
    filters = f'concat=n={len(video)}:v=1:a=0,setpts=N/({fps}*TB)'
    if subtitle:
        escaped = subtitle.as_posix().replace(':', r'\:').replace("'", r"\'")
        filters += f",subtitles='{escaped}'"
    graph.append(''.join(video)+filters+'[video]')
    graph.append(''.join(audio)+f'concat=n={len(audio)}:v=0:a=1[voice]')
    music = plan['music']
    label = '[voice]'
    if music:
        args += ['-i', music['path']]
        start = music['start_frame'] * samples
        length = (music['end_frame']-music['start_frame']) * samples
        cycle = min(length, music['duration_frames'] * samples)
        graph.append(f'[{len(pieces)+1}:a:0]aresample=48000,apad,atrim=end_sample={cycle},'
                     f'asetpts=PTS-STARTPTS,aloop=loop=-1:size={cycle},atrim=end_sample={length},'
                     f'adelay={start}S:all=1,volume={music["gain"]}[m]')
        graph.append('[voice][m]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.98:level=0:latency=1[a]')
        label = '[a]'
    _encode([*args, '-filter_complex', ';'.join(graph), '-map', '[video]', '-map', label, '-r', fps],
            movie, audio=True, codec=codec)


def _preview_audio_plan(project, lesson, folder, timeline, ends, fps):
    if timeline.get('audio_plan'):
        return timeline['audio_plan']
    # Standalone renders and pre-stage-3 engineering projects have no embedded plan.
    lengths = {}
    for role, path in ends.items():
        info = probe(path)
        stream = next(s for s in info['streams'] if s['codec_type'] == 'video')
        lengths[role] = round(float(stream.get('duration') or info['duration']) * fps)
    offset = timeline.get('bodyOffset', lengths.get('intro', 0))
    total = offset + round(lesson['duration']*fps) + lengths.get('outro', 0)
    sound = folder/'讲师完整收音.wav'
    if not sound.is_file():
        sound = Path(lesson['selected_audio']['path'])
    music = ((project.get('shared') or {}).get('music') or {}).get('path')
    return build_audio_plan(project, lesson, fps=fps, body_offset_frames=offset,
                            total_frames=timeline.get('durationFrames', total),
                            voice_path=sound, voice_duration_seconds=probe(sound)['duration'],
                            music_path=music, music_duration_seconds=probe(music)['duration'] if music else None)


def render_offline_movie(service, project, lesson, timeline, keying, folder, work, progress, *, version=1, fps=30, on_approved=None):
    """Render the approved design at the confirmed frame rate without browser captures."""
    fps = validate_fps(fps)
    folder, work = Path(folder), Path(work)
    work.mkdir(parents=True, exist_ok=True)
    cues = cue_layers(lesson, fps=fps)
    media = {row['id']: Path(row['path']) for row in timeline.get('files', [])}
    rendered = {}
    for track in timeline.get('video', []):
        for clip in track.get('clips', []):
            scene_id = clip.get('scene_id')
            if not scene_id:
                continue
            path = media.get(clip.get('fileId'))
            if path:
                for layer_id in [clip.get('layer_id'), *(clip.get('layer_ids') or [])]:
                    if layer_id is not None:
                        rendered[(scene_id,layer_id)] = path
            for layer_id, graphic_path in (clip.get('graphic_files') or {}).items():
                rendered[(scene_id,layer_id)] = Path(graphic_path)
    raw = folder/'正机位-未抠像.mp4'
    if not raw.is_file():
        raw = Path(lesson['assets']['main_video']['path'])
    shared = project.get('shared') or {}
    sources = {}
    for role in ('intro', 'outro'):
        if shared.get(role):
            path = folder/(role+'.mp4')
            sources[role] = path if path.is_file() else Path(shared[role]['path'])
    plan = _preview_audio_plan(project, lesson, folder, timeline, sources, fps)
    offset, total = plan['body_offset_frames'], plan['total_frames']
    lengths = {'intro': offset, 'outro': total-offset-plan['body_frames']}
    if (fps != plan['fps'] or offset != timeline.get('bodyOffset', offset)
            or total != timeline.get('durationFrames', total)
            or set(sources) != {role for role, length in lengths.items() if length > 0}):
        raise ValueError('音频规划与主序列时长或片头片尾不一致')
    scenes = sorted(lesson['scenes'], key=lambda row: row['plan']['scene']['start'])
    ordered_lesson = {**lesson, 'scenes': scenes}
    objects, windows = [], []
    cursor = 0
    for scene in scenes:
        start = scene['plan']['scene']['start']
        rows, duration = _windows(project, ordered_lesson, scene, cues[scene['id']], fps, timeline)
        if round(start*fps) != cursor:
            raise ValueError('分镜没有连续覆盖正文')
        for layer, first, last in rows:
            objects.append({'scene_id': scene['id'], 'layer_id': layer['id'],
                            'start_frame': offset+cursor+first, 'end_frame': offset+cursor+last,
                            'layer': {k: v for k, v in layer.items() if not k.startswith('_')}})
        windows.append((scene['id'], start, rows, duration))
        cursor += duration
    if not windows or cursor != plan['body_frames']:
        raise ValueError('分镜与正文音频长度不一致')
    encoder = probe_nvenc_support()
    overlays = _transition_overlays(timeline)
    approved = build_approved_timeline(lesson, version=version, audio_plan=plan, encoder=encoder,
        objects=objects, transitions=timeline.get('transitions', ()), animations=timeline.get('animations', ()),
        known_differences=timeline.get('known_differences'), transition_overlays=overlays)
    codec = encoder['actual']
    cache = RenderCache(service, project, work, fps, codec)
    for overlay in approved['transition_overlays']:
        if overlay.get('sha256') and cache.fingerprint(overlay['path']) != overlay['sha256']:
            raise ValueError('转场素材指纹已变化：'+overlay['path'])
    if 'layer_windows' in timeline:
        approved['layer_windows'] = [dict(row) for row in timeline['layer_windows']]
    if on_approved:
        on_approved(approved)
    else:
        write(work/f'课节-V{version}-已批准时间线.json', approved)
    plan = approved['audio_plan']
    timeline = {**timeline, **approved, 'bodyOffset': offset}
    segments = []
    for sid, start, rows, duration in windows:
        progress('premiere_produce', '渲染成片画面：'+sid)
        origin = offset+round(start*fps)
        bounds = {0, duration} | {point for _, a, b in rows for point in (a, b)}
        for overlay in _overlapping_overlays(timeline, origin, origin+duration):
            bounds.update(max(0, min(duration, overlay[key]-origin)) for key in ('start_frame', 'end_frame'))
        for layer, a, b in rows:
            for effect in _effects(timeline, sid, layer, origin+a, origin+b):
                bounds.update(max(a, min(b, effect[key]-origin)) for key in ('start_frame','end_frame'))
        bounds = sorted(bounds)
        for first, last in zip(bounds, bounds[1:]):
            segments.append(_render_segment(rows, raw, keying, folder, work, len(segments)+1,
                                            first, last, start, sid, timeline, rendered, fps,
                                            codec=codec, cache=cache))
    body = work/'body-video.mp4'
    _concat(segments, body, work)
    prepared = Path(plan['voice_path']) == folder/'讲师完整收音.wav'
    voice = _voice_track(plan, lesson.get('selected_audio') or {}, prepared, work)
    ends = {}
    for role, source in sources.items():
        frames = lengths[role]
        ends[role] = cache.get(role, [cache.fingerprint(source), frames],
                               lambda path: _normalize_end(source, path, frames, fps, codec))
    movie = work/f'课节-V{version}.mp4'
    subtitle = folder/'字幕.srt'
    burn = (project.get('output') or {}).get('burn_subtitles') and subtitle.is_file()
    _compose(movie, body, voice, ends, plan, subtitle if burn else None, codec)
    return verify_offline_movie(movie, fps, total, version=version, lesson=ordered_lesson,
                                project=project, timeline=timeline, folder=folder, rendered=rendered,
                                source=raw, keying=keying, body_start=offset, body_frames=plan['body_frames'],
                                encoder=encoder, cache_stats=cache.stats)


def measure_audio(path, *, start=0, duration=None, check_black=False):
    args = [str(MEDIA_BIN/'ffmpeg.exe'), '-nostdin', '-hide_banner', '-nostats',
            '-xerror', '-ss', str(start)]
    if duration is not None:
        args.extend(['-t', str(duration)])
    args.extend(['-i', str(path)])
    if check_black:
        args.extend(['-map', '0:v:0', '-vf', 'blackdetect=d=2:pix_th=0.03'])
    args.extend(['-map', '0:a:0?', '-af', 'volumedetect', '-f', 'null', '-'])
    result = subprocess.run(args, capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    log = result.stderr.decode('utf-8', 'replace')
    if result.returncode:
        raise ValueError('音视频检测失败，' + log[-400:])
    levels = {k+'_volume_db': float(v) for k, v in re.findall(r'(max|mean)_volume:\s*(-?\d+(?:\.\d+)?) dB', log)}
    return levels, [float(v) for v in re.findall(r'black_duration:([\d.]+)', log)]


def _rgb_frame(path, at):
    data = run([MEDIA_BIN/'ffmpeg.exe', '-v', 'error', '-ss', at, '-i', path, '-frames:v', 1,
                '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'])
    return np.frombuffer(data, np.uint8).reshape(SIZE[1], SIZE[0], 3)


def _visibility_samples(movie, fps, body_start, lesson, project, timeline, folder, rendered, source, keying, codec):
    from production_premiere_timeline import board_role

    cues = cue_layers(lesson, fps=fps)
    with TemporaryDirectory(dir=movie.parent) as tmp:
        for scene in lesson['scenes']:
            sid = scene['id']
            start = scene['plan']['scene']['start']
            rows, _ = _windows(project, lesson, scene, cues[sid], fps, timeline)
            for layer, begin, end in rows:
                if layer.get('moving_asset') and board_role(layer) == 'side':
                    role = 'side_board'
                elif source_role(layer.get('source')) in {'namebar', 'teacher_namebar'}:
                    role = 'namebar'
                else:
                    continue
                if layer.get('opacity', 1) <= 0:
                    continue
                if (layer.get('moving_asset') or {}).get('once'):
                    motion = _moving_inputs(rows, begin, end, start, fps, timeline, sid)[layer['id']]
                    end = min(end, begin+round(probe(motion[0])['duration']*fps))
                origin = body_start+round(start*fps)
                stable = np.ones(max(0, end-begin), dtype=bool)
                for overlay in _overlapping_overlays(timeline, origin+begin, origin+end):
                    left = max(0, overlay['start_frame']-origin-begin)
                    stable[left:overlay['end_frame']-origin-begin] = False
                uncovered = np.flatnonzero(stable)
                for effect in _effects(timeline, sid, layer, origin+begin, origin+end):
                    left = max(0, effect['start_frame']-origin-begin)
                    stable[left:effect['end_frame']-origin-begin] = False
                candidates = np.flatnonzero(stable)
                if not candidates.size:
                    candidates = uncovered
                mid = begin+int(candidates[len(candidates)//2]) if candidates.size else (begin+end)//2
                at = (body_start+round(start*fps)+mid)/fps
                # Compare to the same composition with just this layer removed. Text,
                # the presenter and other motion must not stand in for the target.
                others = [row for row in rows if row[0] is not layer]
                control = _render_segment(others, source, keying, folder, Path(tmp), 0, mid, mid+1,
                                          start, sid, timeline, rendered, fps, codec=codec)
                x,y,w,h = (round(layer[k]) for k in ('x','y','w','h'))
                roi = np.s_[max(0,y):max(0,min(y+h,SIZE[1])), max(0,x):max(0,min(x+w,SIZE[0]))]
                actual = _rgb_frame(movie, at)[roi]
                base = _rgb_frame(control, 0)[roi]
                delta = np.abs(actual.astype(np.int16)-base).mean(axis=2)
                # Transparent packaging can occupy only part of its canvas.
                score = float(np.percentile(delta, 97)) if delta.size else 0
                yield {'scene_id': sid, 'layer_id': layer['id'], 'role': role, 'at_seconds': at,
                       'diff_score': round(score, 2), 'passed': score > 10}


def _transition_samples(movie, fps, timeline, lesson):
    """Prefer large, independently visible targets over tiny text on a changing board."""
    objects = timeline.get('objects') or [
        dict(scene_id=s['id'], layer=layer) for s in (lesson or {}).get('scenes', [])
        for layer in s['plan']['layers']]
    groups = {}
    for row in timeline.get('transitions', ()):
        category = row.get('category') or transition_category(row['match_name'])
        mid = (row['start_frame']+row['end_frame'])//2
        layer = next((obj['layer'] for obj in objects
                      if obj.get('start_frame', 0) <= mid < obj.get('end_frame', mid+1)
                      and _targets(row, obj['scene_id'], obj['layer'])), {})
        area = layer.get('w', 0)*layer.get('h', 0)
        covered = _overlapping_overlays(timeline, row['start_frame'], row['end_frame'])
        priority = (not covered, row['frames']>=3, bool(layer), layer.get('kind')!='text', area)
        groups.setdefault(category, []).append((priority, row, layer))
    for category, choices in groups.items():
        _, row, layer = max(choices, key=lambda choice: choice[0])
        start, stop = row['start_frame'], row['end_frame']
        mid = (start+stop)//2
        x, y = round(layer.get('x', 0)), round(layer.get('y', 0))
        right, bottom = x+round(layer.get('w', SIZE[0])), y+round(layer.get('h', SIZE[1]))
        roi = np.s_[max(0,y):max(0,min(bottom,SIZE[1])), max(0,x):max(0,min(right,SIZE[0]))]
        head, middle, tail = (_rgb_frame(movie, t/fps)[roi].astype(np.int16) for t in (start,mid,stop-1))
        # Restrict the test to pixels whose endpoints actually differ. The two
        # halves of a wipe need not change the same pixels simultaneously.
        change = np.abs(head-tail).max(axis=2)
        visible = change > 18
        def score(a, b):
            return round(float(np.abs(a-b).max(axis=2)[visible].mean()), 2) if visible.any() else 0
        delta, left, right = score(head, tail), score(middle, head), score(middle, tail)
        yield {**{k: row[k] for k in ('scene_id','layer_id','edge','match_name','start_frame','end_frame')},
               'category': category, 'mid_frame': mid, 'tail_frame': stop-1, 'head_diff': delta,
               'mid_vs_head': left, 'mid_vs_tail': right,
               'passed': min(left, right) > max(4, .09*delta)}


def _transition_overlay_samples(movie, fps, timeline):
    """Compare the first stinger's most opaque frame against the encoded delivery."""
    overlays = _transition_overlays(timeline)
    if not overlays:
        return
    overlay = min(overlays, key=lambda o: o['start_frame'])
    first = overlay['in_frame']
    frames = overlay['out_frame']-first
    k = 0
    if overlay.get('motion_asset', True):
        args, filters = _overlay_feed(overlay, fps, first, frames)
        # Put alpha in the Y plane so FFmpeg returns just one mean per frame.
        stats = (filters+',format=yuva444p,shuffleplanes=3:1:2:0,signalstats,'
                 'metadata=mode=print:key=lavfi.signalstats.YAVG:file=-')
        data = run([MEDIA_BIN/'ffmpeg.exe', '-v', 'error', *args, '-an', '-vf', stats, '-f', 'null', '-'])
        means = [float(v) for v in re.findall(rb'lavfi\.signalstats\.YAVG=(\S+)', data)]
        if not means:
            raise ValueError('转场素材入出点内没有可读取的画面')
        k = int(np.argmax(means))
    args, filters = _overlay_feed(overlay, fps, first+k, 1)
    filters += ',pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=black@0'
    raw = run([MEDIA_BIN/'ffmpeg.exe', '-v', 'error', *args, '-vf', filters, '-frames:v', 1,
               '-pix_fmt', 'rgba', '-f', 'rawvideo', 'pipe:1'])
    source = np.frombuffer(raw, np.uint8).reshape(SIZE[1], SIZE[0], 4)
    peak = overlay['start_frame']+k
    actual = _rgb_frame(movie, peak/fps)
    alpha = source[:, :, 3]
    mask = alpha >= 220
    if not mask.any():
        mask = alpha >= 128
    diff = float(np.abs(actual[mask].astype(np.int16)-source[mask, :3]).mean()) if mask.any() else None
    yield {**{key: overlay.get(key) for key in ('name', 'clip_id', 'path', 'start_frame', 'end_frame')},
           'peak_frame': peak, 'peak_alpha_coverage': float(alpha.mean()/255),
           'opaque_pixel_diff': diff, 'passed': diff is not None and diff < 25}


def verify_offline_movie(movie, fps, expected_frames, *, version=1, body_start=0, body_frames=None,
                         lesson=None, project=None, timeline=None, folder=None, rendered=None,
                         source=None, keying=None, allow_silent_test=False, encoder=None, cache_stats=None):
    movie = Path(movie)
    output = movie.parent/f'课节-V{version}-成片回读.json'
    checks = dict.fromkeys(('stream_format', 'frame_rate', 'frame_count', 'duration',
                            'audio_audible', 'black_screen', 'keyframe_visibility', 'transitions'), False)
    issues, samples = [], []
    timeline = timeline or {}
    checks['transition_overlays'] = not timeline.get('transition_overlays')
    differences = timeline.get('known_differences')
    if differences is None:
        differences = summarize_known_differences(timeline.get('transitions', ()), timeline.get('animations', ()))
    report = {'version': version, 'movie_path': str(movie), 'target_fps': fps,
              'delivery_role': 'offline_preview', 'known_differences': differences, 'transition_samples': [],
              'transition_overlay_samples': [],
              'expected_frames': expected_frames, 'expected_duration': expected_frames/fps,
              'checks': checks, 'issues': issues, 'keyframe_samples': samples}
    if encoder:
        report.update(encoder=encoder, cache_stats=cache_stats)
    try:
        report['movie_sha256'] = sha(movie)
        data = json.loads(run([MEDIA_BIN/'ffprobe.exe', '-v', 'error', '-count_frames',
                               '-show_streams', '-show_format', '-of', 'json', movie]))
        streams = data['streams']
        v = next((s for s in streams if s['codec_type']=='video'), {})
        a = next((s for s in streams if s['codec_type']=='audio'), {})
        rate = float(Fraction(v.get('avg_frame_rate') or '0'))
        frames = int(v.get('nb_read_frames', 0))
        duration = float(data['format'].get('duration', 0))
        video = {'codec': v.get('codec_name'), 'width': v.get('width'), 'height': v.get('height'),
                 'fps': rate, 'start_time': float(v.get('start_time', 0))}
        audio = {'codec': a.get('codec_name'), 'sample_rate': int(a.get('sample_rate', 0)),
                 'channels': a.get('channels'), 'start_time': float(a.get('start_time', 0)),
                 'max_volume_db': None, 'mean_volume_db': None}
        report.update(actual_frames=frames, frame_delta=frames-expected_frames, actual_duration=duration,
                      video=video, audio=audio)
        checks['stream_format'] = ((video['codec'], video['width'], video['height']) == ('h264', *SIZE)
                                   and (audio['codec'], audio['sample_rate'], audio['channels']) == ('aac', 48000, 2))
        checks['frame_rate'] = abs(rate-fps) <= .05
        checks['frame_count'] = abs(frames-expected_frames) <= 2
        checks['duration'] = abs(duration-expected_frames/fps) <= max(.15, 3/fps)
        length = body_frames if body_frames is not None else expected_frames-body_start
        levels, blacks = measure_audio(movie, start=body_start/fps, duration=length/fps, check_black=True)
        audio.update(levels)
        checks['audio_audible'] = bool(a and (levels.get('max_volume_db', -100) > -60 or allow_silent_test))
        checks['black_screen'] = not any(d > 2 for d in blacks)
        report['black_durations'] = blacks
        if lesson:
            samples.extend(_visibility_samples(movie, fps, body_start, lesson, project or {}, timeline or {},
                                               Path(folder or movie.parent), rendered or {}, source, keying,
                                               encoder['actual'] if encoder else 'libx264'))
        checks['keyframe_visibility'] = all(row['passed'] for row in samples)
        report['transition_samples'].extend(_transition_samples(movie, fps, timeline, lesson))
        checks['transitions'] = all(row['passed'] for row in report['transition_samples'])
        if timeline.get('transition_overlays'):
            overlay_samples = report['transition_overlay_samples']
            overlay_samples.extend(_transition_overlay_samples(movie, fps, timeline))
            checks['transition_overlays'] = bool(overlay_samples) and all(row['passed'] for row in overlay_samples)
    except (ValueError, OSError, KeyError, TypeError, ZeroDivisionError, subprocess.SubprocessError) as exc:
        issues.append(str(exc))
    reasons = {'stream_format':'编码、画幅或音轨格式不符', 'frame_rate':'帧率不符', 'frame_count':'帧数不符',
               'duration':'时长不符', 'audio_audible':'正文无有效声音', 'black_screen':'正文黑屏超过 2 秒',
               'keyframe_visibility':'侧板或人名条可见性未通过', 'transitions':'转场未检出渐进变化',
               'transition_overlays':'顶轨转场素材峰值帧像素核验未通过'}
    issues.extend(reasons[k] for k, passed in checks.items() if not passed)
    report['status'] = 'failed' if issues else 'passed'
    write(output, report)
    if issues:
        raise ValueError('成片回读未通过，'+'；'.join(issues)+f'。详见 {output}')
    return {'path': str(movie), 'sha256': report['movie_sha256'], 'duration': duration, 'encoder': encoder,
            'delivery_role': 'offline_preview', 'known_differences': differences,
            'report': {'path': str(output), 'sha256': sha(output), 'status': 'passed'}}

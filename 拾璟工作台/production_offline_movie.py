"""Render a reviewable MP4 from media already prepared for the offline PR project."""

from fractions import Fraction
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
from production_nle import presenter_spans
from production_premiere_layers import cue_layers, validate_fps


SIZE = (1920, 1080)


def _encode(args, output, *, audio=False, frames=None):
    common = ['-pix_fmt', 'yuv420p']
    if audio:
        common += ['-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-ac', '2']
    if frames is not None:
        common += ['-frames:v', str(frames)]
    for codec in (['-c:v', 'h264_nvenc'], ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20']):
        try:
            run([MEDIA_BIN/'ffmpeg.exe', '-v', 'error', '-y', *args, *codec, *common,
                 '-movflags', '+faststart', output])
            return
        except ValueError:
            if codec[1] == 'libx264':
                raise


def _layer_image(layer, folder, prepared=None):
    key = digest({k: v for k, v in layer.items() if k not in {'id', 'url', 'decoration'}})[:20]
    cached = folder/'图层'/(key+'.png')
    # A clip may refer to a shared graphic or an intermediate canvas. Only
    # the layer-specific cache can substitute for a registered still image.
    if not cached.is_file() and not layer.get('path') and prepared and prepared.is_file():
        cached = prepared
    if cached.is_file():
        with Image.open(cached) as image:
            return image.convert('RGBA').copy()
    source = Path(layer['path'])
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


def _windows(project, lesson, scene, cues, fps, timeline):
    from production_layered_design import source_role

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


def _presenter_feed(args, graph, current, input_index, output_label, layer, source, keying,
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
        graph.append(f'[{current}][{input_index}:v]overlay=0:0:shortest=1[{output_label}]')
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
        graph.append(f'[{current}][person]overlay=x={x}+({w}-overlay_w)/2:y={y}+({h}-overlay_h)/2:shortest=1[{output_label}]')


def _render_segment(rows, source, keying, folder, work, index, first, last,
                    scene_start, scene_id, timeline, rendered, fps):
    from itertools import groupby

    frames = last-first
    active = [layer for layer, begin, end in rows if begin <= first < end]
    motion = _moving_inputs(rows, first, last, scene_start, fps, timeline, scene_id)
    args = ['-f', 'lavfi', '-i', f'color=black:s=1920x1080:r={fps}']
    graph = ['[0:v]format=rgba[base]']
    current = 'base'

    def batch_key(layer):
        return layer['id'] if layer.get('moving_asset') or layer['kind']=='person' else None

    for n, (key, group) in enumerate(groupby(active, batch_key), 1):
        output_label = f'base{n}'
        if key is None:
            canvas = Image.new('RGBA', SIZE)
            for layer in group:
                prepared = rendered.get((scene_id, layer['id'])) or rendered.get((scene_id, str(layer['id'])))
                canvas.alpha_composite(_layer_image(layer, folder, prepared))
            png = work/f'batch-{index:04d}-{n:02d}.png'
            canvas.save(png)
            args += ['-loop', '1', '-framerate', str(fps), '-i', png]
            graph.append(f'[{current}][{n}:v]overlay=0:0:shortest=1[{output_label}]')
        else:
            layer = next(group)
            if layer['kind']=='person':
                _presenter_feed(args, graph, current, n, output_label, layer, source, keying,
                                scene_start, first, last, fps, work, index)
            else:
                inputs, filters, position, eof = _motion_feed(layer, motion[key], frames, fps)
                args += inputs
                graph.append(f'[{n}:v]{filters}[move{n}]')
                graph.append(f'[{current}][move{n}]overlay={position}:{eof}[{output_label}]')
        current = output_label
    output = work/f'segment-{index:04d}.mp4'
    _encode([*args, '-filter_complex', ';'.join(graph), '-map', f'[{current}]', '-an',
             '-r', str(fps)], output, frames=frames)
    return output


def _concat(paths, output, work, *, audio=False, fps=None):
    listing = work/(output.stem+'-concat.txt')
    listing.write_text(''.join("file '"+path.as_posix().replace("'", "'\\''")+"'\n" for path in paths), encoding='utf-8')
    args = ['-f', 'concat', '-safe', '0', '-i', listing]
    if audio:
        # AAC priming shifts concat timestamps by about half a frame. Rebuild
        # video PTS on the confirmed grid so muxing cannot duplicate frame zero.
        _encode([*args, '-map', '0:v:0', '-map', '0:a:0', '-vf', f'setpts=N/({fps}*TB)',
                 '-r', fps], output, audio=True)
    else:
        run([MEDIA_BIN/'ffmpeg.exe', '-v', 'error', '-y', *args, '-c', 'copy', output])


def render_offline_movie(service, project, lesson, timeline, keying, folder, work, progress, *, version=1, fps=30):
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
    sound = folder/'讲师完整收音.wav'
    prepared_sound = sound.is_file()
    if not prepared_sound:
        sound = Path(lesson['selected_audio']['path'])
    scenes = sorted(lesson['scenes'], key=lambda row: row['plan']['scene']['start'])
    # The closing namebar rule depends on scene order, not object identity from the caller.
    ordered_lesson = {**lesson, 'scenes': scenes}
    segments = []
    counter = 0
    for scene in scenes:
        progress('premiere_produce', '渲染成片画面：'+scene['id'])
        rows, duration = _windows(project, ordered_lesson, scene, cues[scene['id']], fps, timeline)
        boundaries = {0, duration}
        for _, a, b in rows:
            boundaries.update((a, b))
        bounds = sorted(boundaries)
        for first, last in zip(bounds, bounds[1:]):
            if last <= first:
                continue
            counter += 1
            segments.append(_render_segment(rows, raw, keying, folder, work, counter,
                                            first, last, scene['plan']['scene']['start'], scene['id'],
                                            timeline, rendered, fps))
    if not segments:
        raise ValueError('已确认课节没有可渲染的正文画面')
    body_video = work/'body-video.mp4'
    _concat(segments, body_video, work)
    total_frames = sum(round(scene['plan']['scene']['end']*fps)-round(scene['plan']['scene']['start']*fps) for scene in scenes)
    # One audio segment per approved cut; pad any unavailable offset with silence.
    audio_parts = []
    sound_length = probe(sound)['duration']
    offset = float(lesson.get('av_offset', 0))
    selected = lesson.get('selected_audio') or {}
    audio_map = (['-map', f"0:{selected['stream_index']}"]
                 if not prepared_sound and selected.get('stream_index') is not None else [])
    channel = selected.get('channel') if not prepared_sound else None
    channel_filter = (f'pan=stereo|c0=c{int(channel=="right")}|c1=c{int(channel=="right")},'
                      if channel in {'left','right'} else '')
    for n, span in enumerate(lesson['kept_spans']):
        frames = round(span['output_end']*fps)-round(span['output_start']*fps)
        start = round((span['source_start']+offset)*fps)/fps
        silence = max(0, round(-start*fps))
        available = max(0, min(frames-silence, round(sound_length*fps)-max(0, round(start*fps))))
        path = work/f'voice-{n:04d}.wav'
        if available:
            run([MEDIA_BIN/'ffmpeg.exe', '-v', 'error', '-y', '-ss', max(0,start), '-i', sound,
                 *audio_map, '-af', channel_filter+f'atrim=duration={available/fps},asetpts=PTS-STARTPTS,'
                        f'adelay={round(silence*1000/fps)}:all=1,apad,atrim=duration={frames/fps}',
                 '-ar', '48000', '-ac', '2', path])
        else:
            run([MEDIA_BIN/'ffmpeg.exe', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                 'anullsrc=r=48000:cl=stereo', '-t', frames/fps, path])
        audio_parts.append(path)
    voice = work/'body-voice.wav'
    _concat(audio_parts, voice, work)
    shared = project.get('shared') or {}
    args = ['-i', body_video, '-i', voice]
    if shared.get('music'):
        args += ['-stream_loop', '-1', '-i', shared['music']['path']]
        gain = float((project.get('output') or {}).get('music_gain', 1))
        args += ['-filter_complex', f'[2:a]volume={gain}[music];[1:a][music]amix=inputs=2:duration=first[a]',
                 '-map', '0:v:0', '-map', '[a]']
    else:
        args += ['-map', '0:v:0', '-map', '1:a:0']
    body = work/'body.mp4'
    _encode([*args, '-t', total_frames/fps], body, audio=True)
    pieces = []
    for role in ('intro', 'outro'):
        if shared.get(role):
            source = folder/(role+'.mp4')
            if not source.is_file():
                source = Path(shared[role]['path'])
            info = probe(source)
            normalized = work/(role+'-normalized.mp4')
            args = ['-i', source]
            if not any(stream['codec_type']=='audio' for stream in info['streams']):
                args += ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-shortest',
                         '-map', '0:v:0', '-map', '1:a:0']
            else:
                args += ['-map', '0:v:0', '-map', '0:a:0']
            _encode([*args, '-vf', f'scale=1920:1080,fps={fps},setsar=1'], normalized, audio=True)
            pieces.append((role, normalized))
    ordered = [next((path for name,path in pieces if name=='intro'), None), body,
               next((path for name,path in pieces if name=='outro'), None)]
    movie = work/f'课节-V{version}.mp4'
    subtitle = folder/'字幕.srt'
    if (project.get('output') or {}).get('burn_subtitles') and subtitle.is_file():
        combined = work/'body-with-ends.mp4'
        _concat([path for path in ordered if path], combined, work, audio=True, fps=fps)
        escaped = subtitle.as_posix().replace(':', r'\:').replace("'", r"\'")
        _encode(['-i', combined, '-vf', f"subtitles='{escaped}'", '-map', '0:v:0', '-map', '0:a:0'], movie, audio=True)
    else:
        _concat([path for path in ordered if path], movie, work, audio=True, fps=fps)
    ends = {}
    for role, path in pieces:
        info = probe(path)
        stream = next(s for s in info['streams'] if s['codec_type']=='video')
        ends[role] = round(float(stream.get('duration') or info['duration'])*fps)
    expected = timeline.get('durationFrames', total_frames+sum(ends.values()))
    return verify_offline_movie(movie, fps, expected, version=version, lesson=ordered_lesson,
                                project=project, timeline=timeline, folder=folder, rendered=rendered,
                                source=raw, keying=keying, body_start=timeline.get('bodyOffset', ends.get('intro', 0)),
                                body_frames=total_frames)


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


def _visibility_samples(movie, fps, body_start, lesson, project, timeline, folder, rendered, source, keying):
    from production_layered_design import source_role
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
                mid = (begin+end)//2
                at = (body_start+round(start*fps)+mid)/fps
                # Compare to the same composition with just this layer removed. Text,
                # the presenter and other motion must not stand in for the target.
                others = [row for row in rows if row[0] is not layer]
                control = _render_segment(others, source, keying, folder, Path(tmp), 0, mid, mid+1,
                                          start, sid, timeline, rendered, fps)
                x,y,w,h = (round(layer[k]) for k in ('x','y','w','h'))
                roi = np.s_[max(0,y):max(0,min(y+h,SIZE[1])), max(0,x):max(0,min(x+w,SIZE[0]))]
                actual = _rgb_frame(movie, at)[roi]
                base = _rgb_frame(control, 0)[roi]
                delta = np.abs(actual.astype(np.int16)-base).mean(axis=2)
                # Transparent packaging can occupy only part of its canvas.
                score = float(np.percentile(delta, 97)) if delta.size else 0
                yield {'scene_id': sid, 'layer_id': layer['id'], 'role': role, 'at_seconds': at,
                       'diff_score': round(score, 2), 'passed': score > 10}


def verify_offline_movie(movie, fps, expected_frames, *, version=1, body_start=0, body_frames=None,
                         lesson=None, project=None, timeline=None, folder=None, rendered=None,
                         source=None, keying=None, allow_silent_test=False):
    movie = Path(movie)
    output = movie.parent/f'课节-V{version}-成片回读.json'
    checks = dict.fromkeys(('stream_format', 'frame_rate', 'frame_count', 'duration',
                            'audio_audible', 'black_screen', 'keyframe_visibility'), False)
    issues, samples = [], []
    report = {'version': version, 'movie_path': str(movie), 'target_fps': fps,
              'expected_frames': expected_frames, 'expected_duration': expected_frames/fps,
              'checks': checks, 'issues': issues, 'keyframe_samples': samples}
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
                                               Path(folder or movie.parent), rendered or {}, source, keying))
        checks['keyframe_visibility'] = all(row['passed'] for row in samples)
    except (ValueError, OSError, KeyError, TypeError, ZeroDivisionError, subprocess.SubprocessError) as exc:
        issues.append(str(exc))
    reasons = {'stream_format':'编码、画幅或音轨格式不符', 'frame_rate':'帧率不符', 'frame_count':'帧数不符',
               'duration':'时长不符', 'audio_audible':'正文无有效声音', 'black_screen':'正文黑屏超过 2 秒',
               'keyframe_visibility':'侧板或人名条可见性未通过'}
    issues.extend(reasons[k] for k, passed in checks.items() if not passed)
    report['status'] = 'failed' if issues else 'passed'
    write(output, report)
    if issues:
        raise ValueError('成片回读未通过，'+'；'.join(issues)+f'。详见 {output}')
    return {'path': str(movie), 'sha256': report['movie_sha256'], 'duration': duration,
            'report': {'path': str(output), 'sha256': sha(output), 'status': 'passed'}}

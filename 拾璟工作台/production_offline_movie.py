"""Render a reviewable MP4 from media already prepared for the offline PR project."""

from pathlib import Path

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
    if not cached.is_file() and prepared and prepared.is_file():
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


def _windows(project, lesson, scene, cues, fps):
    from production_layered_design import source_role

    layers = scene['plan']['layers']
    duration = round(scene['plan']['scene']['end']*fps)-round(scene['plan']['scene']['start']*fps)
    bar = next((layer for layer in layers if source_role(layer.get('source')) in {'namebar', 'teacher_namebar'}), None)
    learned = (((project.get('shared') or {}).get('sample_project') or {}).get('namebar_reference') or {})
    result = []
    for layer in layers:
        if layer['kind'] == 'person':
            continue
        role = source_role(layer.get('source'))
        namebar = role in {'namebar', 'teacher_namebar'} or layer.get('namebar_role') == 'text'
        anchor = bar or layer if namebar else layer
        first = round(float(anchor.get('reveal_at', 0))*fps) if namebar else cues.get(layer['id'], (0,))[0]
        visible = anchor.get('visible_for', learned.get('duration_seconds') or 5) if namebar else layer.get('visible_for', duration/fps)
        if namebar and scene is lesson['scenes'][-1] and scene is not lesson['scenes'][0] and 'reveal_at' not in anchor:
            first = max(0, duration-round(float(visible)*fps))
        last = min(duration, first+round(float(visible)*fps))
        if last > first:
            result.append((layer, max(0, first), last))
    return result, duration


def _state_image(rows, at, folder, destination, rendered, scene_id, *, transparent=False):
    canvas = Image.new('RGBA', SIZE, (0, 0, 0, 0) if transparent else (0, 0, 0, 255))
    for layer, first, last in rows:
        if first <= at < last and not layer.get('moving_asset'):
            prepared = rendered.get((scene_id,layer['id'])) or rendered.get((scene_id,str(layer['id'])))
            canvas.alpha_composite(_layer_image(layer, folder, prepared))
    canvas.convert('RGBA' if transparent else 'RGB').save(destination)


def _moving_inputs(rows, first, last, scene_start, fps, timeline):
    """Use the prepared packaging file when available, then its registered source."""
    files = {row['id']: Path(row['path']) for row in timeline.get('files', [])}
    nests = {row['id']: row for row in timeline.get('nestedSequences', [])}
    from production_premiere_timeline import board_role
    result = []
    at = timeline.get('bodyOffset',0)+round(scene_start*fps)+first
    for layer, begin, end in rows:
        if not layer.get('moving_asset') or end <= first or begin >= last:
            continue
        role = board_role(layer)
        found = None
        pre_positioned = False
        for track in timeline.get('video', []):
            for clip in track.get('clips', []):
                if clip.get('layer_id') != layer['id'] and (not role or clip.get('board_role') != role):
                    continue
                if clip.get('layer_id') != layer['id'] and not clip.get('start',0) <= at < clip.get('end',0):
                    continue
                found = files.get(clip.get('fileId'))
                if found is None and clip.get('sequenceId') in nests:
                    nest = nests[clip['sequenceId']]
                    found = next((files.get(item.get('fileId')) for lane in nest.get('video', [])
                                  for item in lane.get('clips', []) if files.get(item.get('fileId'))), None)
                if found and found.is_file():
                    pre_positioned = clip.get('layer_id') == layer['id'] and not role
                    break
                found = None
            if found:
                break
        path = found or Path(layer['moving_asset']['path'])
        result.append((layer, path, begin, end, pre_positioned))
    return result


def _render_segment(rows, person, source, keying, folder, work, index, first, last,
                    scene_start, scene_id, timeline, rendered, fps):
    from production_background_variants import keying_filters

    frames = last-first
    png = work/f'state-{index:04d}.png'
    split = rows.index(person) if person else len(rows)
    lower = rows[:split]
    upper = rows[split+1:] if person else []
    lower_motion = _moving_inputs(lower, first, last, scene_start, fps, timeline)
    _state_image(lower, first, folder, png, rendered, scene_id, transparent=bool(lower_motion))
    args = (['-f', 'lavfi', '-i', f'color=black:s=1920x1080:r={fps}']
            if lower_motion else [])
    args += ['-loop', '1', '-framerate', str(fps), '-i', png]
    graph = ['[0:v]format=rgba[base]']
    current = 'base'
    input_index = 2 if lower_motion else 1
    for layer, path, begin, end, pre_positioned in lower_motion:
        once = layer['moving_asset'].get('once')
        args += (['-ss', max(0, first-begin)/fps] if once else ['-stream_loop', '-1']) + ['-i', path]
        x, y, w, h = (round(layer[k]) for k in ('x', 'y', 'w', 'h'))
        filters = (f'fps={fps},format=rgba' if pre_positioned else
                   f'fps={fps},scale={w}:{h}:force_original_aspect_ratio=decrease,'
                   f'format=rgba,colorchannelmixer=aa={float(layer.get("opacity", 1))}')
        position = '0:0' if pre_positioned else f'x={x}+({w}-overlay_w)/2:y={y}+({h}-overlay_h)/2'
        graph.append(f'[{input_index}:v]{filters}[move{input_index}]')
        graph.append(f'[{current}][move{input_index}]overlay={position}:'
                     f'{"eof_action=pass" if once else "shortest=1"}:'
                     f'enable=\'between(t,{max(0,begin-first)/fps},{(min(last,end)-first-1)/fps})\'[base{input_index}]')
        current = f'base{input_index}'
        input_index += 1
    if lower_motion:
        graph.append(f'[{current}][1:v]overlay=0:0:shortest=1[lower]')
        current = 'lower'
    if person:
        # Source is the frame-aligned full take. Map output time through the approved rough-cut spans.
        interval = {'start': scene_start+first/fps, 'end': scene_start+last/fps}
        spans = list(presenter_spans(person[0]['_lesson'], interval, fps=fps))
        if not spans:
            raise ValueError('出镜幕缺少讲师粗剪素材区间')
        layer = person[0]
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
            graph.append(f'[{current}][{input_index}:v]overlay=0:0:shortest=1[withperson]')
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
            graph.append(f'[{current}][person]overlay=x={x}+({w}-overlay_w)/2:y={y}+({h}-overlay_h)/2:shortest=1[withperson]')
        current = 'withperson'
        input_index += 1
    if upper:
        top = work/f'foreground-{index:04d}.png'
        _state_image(upper, first, folder, top, rendered, scene_id, transparent=True)
        args += ['-loop', '1', '-framerate', str(fps), '-i', top]
        graph.append(f'[{current}][{input_index}:v]overlay=0:0:shortest=1[front]')
        current = 'front'
        input_index += 1
        for layer, path, begin, end, pre_positioned in _moving_inputs(upper, first, last, scene_start, fps, timeline):
            once = layer['moving_asset'].get('once')
            args += (['-ss', max(0, first-begin)/fps] if once else ['-stream_loop', '-1']) + ['-i', path]
            x, y, w, h = (round(layer[k]) for k in ('x', 'y', 'w', 'h'))
            filters = (f'fps={fps},format=rgba' if pre_positioned else
                       f'fps={fps},scale={w}:{h}:force_original_aspect_ratio=decrease,'
                       f'format=rgba,colorchannelmixer=aa={float(layer.get("opacity", 1))}')
            position = '0:0' if pre_positioned else f'x={x}+({w}-overlay_w)/2:y={y}+({h}-overlay_h)/2'
            graph.append(f'[{input_index}:v]{filters}[move{input_index}]')
            graph.append(f'[{current}][move{input_index}]overlay={position}:'
                         f'{"eof_action=pass" if once else "shortest=1"}:'
                         f'enable=\'between(t,{max(0,begin-first)/fps},{(min(last,end)-first-1)/fps})\'[front{input_index}]')
            current = f'front{input_index}'
            input_index += 1
    output = work/f'segment-{index:04d}.mp4'
    _encode([*args, '-filter_complex', ';'.join(graph), '-map', f'[{current}]', '-an',
             '-r', str(fps)], output, frames=frames)
    return output


def _concat(paths, output, work, *, audio=False):
    listing = work/(output.stem+'-concat.txt')
    listing.write_text(''.join("file '"+path.as_posix().replace("'", "'\\''")+"'\n" for path in paths), encoding='utf-8')
    args = ['-f', 'concat', '-safe', '0', '-i', listing]
    if audio:
        _encode([*args, '-map', '0:v:0', '-map', '0:a:0'], output, audio=True)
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
        rows, duration = _windows(project, ordered_lesson, scene, cues[scene['id']], fps)
        person_layer = next((layer for layer in scene['plan']['layers']
                             if layer['kind']=='person' and layer.get('opacity',1)>0), None)
        person = None
        if person_layer:
            person_layer = {**person_layer, '_lesson': lesson}
            person = next(((layer, a, b) for layer, a, b in rows if layer['id']==person_layer['id']), None)
            rows = [*rows, (person_layer, 0, duration)]
            rows.sort(key=lambda item: scene['plan']['layers'].index(next(layer for layer in scene['plan']['layers'] if layer['id']==item[0]['id'])))
            person = next(item for item in rows if item[0]['id']==person_layer['id'])
        boundaries = {0, duration}
        for _, a, b in rows:
            boundaries.update((a, b))
        bounds = sorted(boundaries)
        for first, last in zip(bounds, bounds[1:]):
            if last <= first:
                continue
            counter += 1
            segments.append(_render_segment(rows, person, raw, keying, folder, work, counter,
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
        _concat([path for path in ordered if path], combined, work, audio=True)
        escaped = subtitle.as_posix().replace(':', r'\:').replace("'", r"\'")
        _encode(['-i', combined, '-vf', f"subtitles='{escaped}'", '-map', '0:v:0', '-map', '0:a:0'], movie, audio=True)
    else:
        _concat([path for path in ordered if path], movie, work, audio=True)
    info = probe(movie)
    video = next((row for row in info['streams'] if row['codec_type']=='video'), None)
    audio = next((row for row in info['streams'] if row['codec_type']=='audio'), None)
    if not video or (video['codec_name'],video['width'],video['height']) != ('h264',*SIZE) or not audio or audio['codec_name']!='aac' or info['duration']<=0:
        raise ValueError('成片回读的编码、画幅、音轨或时长不符')
    return {'path': str(movie), 'sha256': sha(movie), 'duration': info['duration']}

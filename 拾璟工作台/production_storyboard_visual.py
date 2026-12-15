"""Sample-based packaging measurements and post-render lecturer framing checks."""
from copy import deepcopy
from pathlib import Path
from shutil import copy2

import numpy as np
from PIL import Image, ImageFilter

from decision_engine import digest


VERSION = 1
# These are measurement/working tolerances. Sample colors and the observed area are read from pixels.
TOLERANCES = {'source': 'fallback', 'dark_to_sample_median': .60, 'area_margin': .02,
              'palette_rgb_distance': 34, 'headroom_fraction': .05, 'render_pixel_error': 4}
ANALYSIS_SIZE = (480, 270)


def rgb_pixels(path):
    with Image.open(path) as image:
        rgb = image.convert('RGB').resize(ANALYSIS_SIZE, Image.Resampling.BOX)
        return np.asarray(rgb.filter(ImageFilter.MedianFilter(3)), dtype=np.float32)


def luminance(pixels):
    return pixels @ np.array([.2126, .7152, .0722], dtype=np.float32)


def palette_distance(pixels, colors):
    nearest = np.full(pixels.shape[:2], np.inf, dtype=np.float32)
    for color in colors:
        nearest = np.minimum(nearest, np.square(pixels - color).sum(axis=2))
    return nearest > TOLERANCES['palette_rgb_distance'] ** 2


def sample_skin(path):
    pixels = rgb_pixels(path)
    median = float(np.median(luminance(pixels)))
    threshold = median * TOLERANCES['dark_to_sample_median']
    # Quantized groups identify actual representative sample colors. Keep measured RGB medians,
    # rather than the colors of the quantizer bin edges.
    quantized = (pixels // 16).astype(np.int32)
    code = quantized @ np.array([256, 16, 1])
    counts = np.bincount(code.ravel(), minlength=4096)
    order = sorted(np.flatnonzero(counts), key=lambda key: (-counts[key], key))[:32]
    colors = [np.median(pixels[code == key], axis=0).astype(int).tolist() for key in order]
    dark_area = float(np.mean(luminance(pixels) < threshold))
    outside_area = float(np.mean(palette_distance(pixels, colors)))
    return {'median_luma': median, 'dark_threshold': threshold, 'palette': colors,
            'observed_dark_share': dark_area, 'observed_outside_palette_share': outside_area,
            'dark_limit': min(1, dark_area + TOLERANCES['area_margin']),
            'palette_limit': min(1, outside_area + TOLERANCES['area_margin'])}


def measure_skin(path, profile):
    with Image.open(path) as image:
        rgba = image.convert('RGBA')
        if rgba.getchannel('A').getextrema()[0] >= 128:
            # Preserve the original sampling and median filtering for opaque frames.
            pixels = rgb_pixels(path)
        else:
            data = np.asarray(rgba)
            visible = data[data[:, :, 3] >= 128, :3]
            pixels = visible.reshape(-1, 1, 3).astype(np.float32)
    dark = float(np.mean(luminance(pixels) < profile['dark_threshold'])) if pixels.size else 0.0
    off_palette = float(np.mean(palette_distance(pixels, profile['palette']))) if pixels.size else 0.0
    return {'dark_share': dark, 'off_palette_share': off_palette,
            'dark_passed': dark <= profile['dark_limit'], 'palette_passed': off_palette <= profile['palette_limit']}


def neutral_picture(path, color, work):
    # Preserve the picture's true transparency and aspect so it still hides any packaging behind it.
    from production_storyboard_p1 import file_sha
    target = work / ('neutral-' + digest([file_sha(path), color])[:16] + '.png')
    if not target.is_file():
        with Image.open(path) as original:
            rgba = original.convert('RGBA')
            neutral = Image.new('RGB', rgba.size, tuple(color))
            neutral.putalpha(rgba.getchannel('A'))
            neutral.save(target)
    return str(target)


def crown_box(path):
    with Image.open(path) as image:
        if image.mode == 'L':
            alpha = np.asarray(image)
        elif 'A' in image.getbands():
            alpha = np.asarray(image.getchannel('A'))
        else:
            return None
    mask = alpha >= 160
    mass = mask.mean()
    if mass < .001 or mass > .85:
        return None
    # Use the first sustained silhouette, starting at its actual first row. Isolated
    # keying specks are too small to make three consecutive coherent rows.
    row = mask.sum(axis=1)
    occupied = row >= max(3, min(15, mask.shape[1] // 128))
    first = np.flatnonzero(occupied[:-2] & occupied[1:-1] & occupied[2:])
    if not first.size:
        return None
    top = int(first[0])
    slab = mask[top:top + max(3, round(.012 * mask.shape[0]))]
    columns = np.flatnonzero(slab.any(axis=0))
    if not columns.size:
        return None
    return [int(columns[0]), top, int(columns[-1])+1, top + len(slab)]


def silhouette_bottom(path):
    with Image.open(path) as image:
        if image.mode == 'L':
            alpha = np.asarray(image)
        elif 'A' in image.getbands():
            alpha = np.asarray(image.getchannel('A'))
        else:
            return None
    mask = alpha >= 160
    mass = mask.mean()
    if mass < .001 or mass > .85:
        return None
    occupied = mask.sum(axis=1) >= max(3, min(15, mask.shape[1] // 128))
    last = np.flatnonzero(occupied[:-2] & occupied[1:-1] & occupied[2:])
    return int(last[-1] + 2) if last.size else None


def projected_top(layer, poster_size, crown):
    from production_presenter_frame import radius
    x, y, w, h = (layer[k] for k in ('x', 'y', 'w', 'h'))
    frame = layer.get('frame')
    if frame:
        border = frame['stroke_width']
        fx, fy, fw, fh = x+border, y+border, w-2*border, h-2*border
        cx, cy, cw, ch = frame['crop']
        scale = max(fw/cw, fh/ch)
        px = fx + (fw-scale*cw)/2 - cx*scale
        py = fy + (fh-scale*ch)/2 - cy*scale
    else:
        fx, fy, fw, fh = 0, 0, 1920, 1080
        sw, sh = poster_size
        scale = min(w/sw, h/sh)
        px, py = x + (w-scale*sw)/2, y + (h-scale*sh)/2
    left, right = px + crown[0]*scale, px + crown[2]*scale
    top = py + crown[1]*scale
    edge = fy
    if frame:
        u = min(.99999, max(abs(left-fx-fw/2), abs(right-fx-fw/2))/(fw/2))
        if frame['shape'] == 'ellipse':
            edge += (fh/2)*(1-np.sqrt(1-u*u))
        elif frame['shape'] == 'rounded':
            r = radius('rounded', fw, fh)
            overlap = min(r, max(0, fx+r-left, right-(fx+fw-r)))
            edge += r-np.sqrt(r*r-overlap*overlap)
    return {'top': float(top), 'left': float(left), 'right': float(right), 'top_edge': float(edge),
            'side_bounds': [max(0, fx), min(1920, fx+fw)],
            'min_headroom': round(max(3, TOLERANCES['headroom_fraction']*fh), 2)}


def measure_head(layer, rendered):
    from production_storyboard_p1 import frame_evidence
    source = Path(layer.get('source_alpha') or '.')
    if not source.is_file():
        return {'status': 'unverified', 'reason': '缺少画布定位前的讲师前景证据'}
    source_info = frame_evidence(source)
    raw = crown_box(source)
    poster = crown_box(layer['path'])
    actual = crown_box(rendered)
    result = {'source_alpha': source_info, 'source_crown': raw, 'poster_crown': poster, 'rendered_crown': actual}
    if not raw or not poster or not actual:
        return {**result, 'status': 'unverified', 'reason': '无法在扣像或渲染前景中可靠定位头顶'}
    if raw[1] <= 1 or raw[0] <= 1 or raw[2] >= source_info['size'][0]-1:
        return {**result, 'status': 'cropped', 'reason': '定位前源前景的头顶已贴边或截断，先改源片取景／扣像裁剪'}
    with Image.open(layer['path']) as image:
        if poster[1] <= 1 or poster[0] <= 1 or poster[2] >= image.width-1:
            return {**result, 'status': 'cropped', 'reason': '讲师前景放入预览画布时头顶已截断，先调整扣像定位'}
        projection = projected_top(layer, image.size, poster)
    clearance = actual[1] - projection['top_edge']
    result.update(projection=projection, rendered_headroom=round(clearance, 2))
    displaced = abs(actual[1]-projection['top']) > TOLERANCES['render_pixel_error']
    left, right = projection['side_bounds']
    if (projection['left'] < left or projection['right'] > right or displaced
            or clearance < projection['min_headroom']):
        return {**result, 'status': 'cropped', 'reason': '渲染后讲师头顶超出画框或上沿留白不足'}
    if not layer.get('frame'):
        raw_bottom = silhouette_bottom(source)
        actual_bottom = silhouette_bottom(rendered)
        if (raw_bottom is not None and actual_bottom is not None
                and raw_bottom >= source_info['size'][1] - 2 and actual_bottom < 1080 - 20):
            return {**result, 'status': 'floating', 'source_bottom': raw_bottom,
                    'rendered_bottom': actual_bottom,
                    'reason': '无出镜框的半身讲师底边悬空截断，请保持宽屏比例并将讲师图层贴齐画布底边'}
    return {**result, 'status': 'passed'}


def check_states(project, entries, context, folder, capture, issues):
    from production_layered_design import layered_visual_mode, source_role
    from production_storyboard_p1 import add_issue, file_sha, frame_evidence, teaching_layers

    root = folder / 'visual-proof'
    root.mkdir(exist_ok=True)
    profiles = {}
    views = []
    measured = []
    refs = context['sample_frames']
    for scene, frame, layers in entries:
        mode = layered_visual_mode(layers)
        sid = scene['id']
        style_mode = 'full' if mode == 'full_presenter' else mode
        if style_mode in {'full', 'side'}:
            peer = [r for r in refs if r.get('mode') == style_mode and Path(r['path']).is_file()]
            chosen = next((r for r in peer if r['id'] == scene['plan'].get('sample_ref')), peer[0] if peer else None)
            if not chosen:
                add_issue(issues, sid, frame, 'skin_reference', '该版式缺可复核的同类皮肤参考帧', '补同类样片截图后重算')
            else:
                if chosen['id'] not in profiles:
                    source = Path(chosen['path'])
                    frozen = root / ('reference-' + file_sha(source)[:16] + source.suffix.lower())
                    copy2(source, frozen)
                    profiles[chosen['id']] = {'reference': frame_evidence(frozen), 'sample_id': chosen['id'],
                                              'sample_second': chosen['second'], **sample_skin(frozen)}
                profile = profiles[chosen['id']]
                actual_teaching = {l['id'] for l in teaching_layers(layers)}
                packaging = []
                for layer in layers:
                    if layer['kind'] == 'text':
                        continue
                    if (layer['kind'] == 'person' or layer['id'] in actual_teaching
                            or (layer.get('kind') == 'image' and layer.get('path')
                                and (source_role(layer.get('source')) in {'namebar', 'teacher_namebar'}
                                     or layer.get('namebar_role') == 'bar'
                                     or (not layer.get('decoration') and source_role(layer.get('source'))
                                         in {'full', 'side', 'person_background'})))):
                        layer = {**layer, 'path': neutral_picture(layer['path'], profile['palette'][0], root)}
                    packaging.append(layer)
                view = {'id': f'{sid}-f{frame}-skin', 'plan': {'layers': packaging, 'scene': {'start':frame/30}}}
                views.append(view)
                measured.append((scene, frame, 'skin', profile, view))
        for layer in (l for l in layers if l['kind'] == 'person'):
            silhouette = deepcopy(layer)
            if silhouette.get('frame'):
                silhouette['frame'].update(stroke='none',fill='none')
            view = {'id': f'{sid}-f{frame}-p{layer["id"]}',
                    'plan': {'layers': [silhouette], 'scene': {'start':frame/30}}}
            views.append(view)
            measured.append((scene, frame, 'head', layer, view))
    if views:
        capture(project, views, root)
    report = {}
    for scene, frame, kind, item, view in measured:
        sid = scene['id']
        path = view['plan']['composition_preview']['path']
        result = {'frame':frame, 'kind':kind, 'rendered':frame_evidence(path, rendered=True)}
        if kind == 'skin':
            details = measure_skin(path, item)
            if not details['dark_passed']:
                add_issue(issues,sid,frame,'skin_dark_area',
                          f'渲染包装深底占比 {details["dark_share"]:.2%}，超过样片口径上限 {item["dark_limit"]:.2%}',
                          '缩小深底色块', '改为样片浅色描边或胶囊标题')
            if not details['palette_passed']:
                add_issue(issues,sid,frame,'skin_palette','渲染包装偏离同类样片的实读配色',
                          '从登记样片取色后重算')
            result.update(profile=item, **details)
        else:
            details = measure_head(item, path)
            if details['status'] != 'passed':
                add_issue(issues,sid,frame,'presenter_head',details['reason'],
                          '下移或缩小讲师图层', '复核原片和取景裁剪后重渲')
            result.update(layer_id=item['id'], **details)
        report.setdefault(sid, []).append(result)
    return report

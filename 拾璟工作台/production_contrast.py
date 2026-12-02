"""Adjust text colors against the current preview without moving any objects."""
import json
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from core import within
from decision_engine import digest
from production_media import fingerprint


def _place(canvas, image, box):
    x, y, width, height = box
    scale = min(width/image.width, height/image.height)
    size = (max(1, round(image.width*scale)), max(1, round(image.height*scale)))
    left, top = round(x+(width-size[0])/2), round(y+(height-size[1])/2)
    canvas.alpha_composite(image.resize(size, Image.Resampling.BILINEAR), (left, top))
    return left, top, size[0]/image.width, size[1]/image.height


def _preview_background(project, plan):
    from production_visual_profile import side_box

    canvas = Image.new('RGBA', (1920, 1080), '#edf4f8')
    urls = plan.get('asset_urls', {})
    layers = [('full', (0, 0, 1920, 1080))] if plan['mode']=='full' else [
        ('portrait', (0, 0, 1920, 1080)), ('side', side_box(plan))]
    for role, box in layers:
        url = urls.get(role)
        file = project.get('resources', {}).get(url.rsplit('/',1)[-1]) if url else None
        if not file:
            if role=='portrait':
                continue
            raise ValueError('缺少这张画面的背景预览，请先重新生成画面或换用已有底板')
        with Image.open(within(file)) as picture:
            _place(canvas, picture.convert('RGBA'), box)
    return canvas


def _luminance(rgb):
    values = np.asarray(rgb, dtype=float)/255
    linear = np.where(values<=.04045, values/12.92, ((values+.055)/1.055)**2.4)
    return linear @ [0.2126, 0.7152, 0.0722]


def _replacement(canvas, box, foreground):
    x, y, width, height = box
    left, top = max(0, int(x)), max(0, int(y))
    right, bottom = min(canvas.shape[1], round(x+width)), min(canvas.shape[0], round(y+height))
    if right<=left or bottom<=top:
        return None
    pixels = canvas[top:bottom, left:right, :3].reshape(-1,3)
    # Omit glyph-colored pixels so the current lettering does not skew the background estimate.
    background = pixels[np.max(np.abs(pixels.astype(int)-foreground),axis=1)>16]
    if len(background) < len(pixels)*.5:
        background = pixels
    level = float(np.median(_luminance(background)))

    def contrast(color):
        other = float(_luminance(color))
        return (max(level,other)+.05)/(min(level,other)+.05)

    if contrast(foreground)>=4.5:
        return None
    candidates = [(18,37,32), (248,250,247)]
    best = max(candidates,key=contrast)
    return best if contrast(best)>=4.5 else max([(0,0,0), (255,255,255)],key=contrast)


def _within_region(region, x, width):
    return region=='all' or (x+width<=960 if region=='left' else x>=960)


def adjust_body_colors(project, lesson, plan, work, region='all', selected_ids=None):
    layout = plan['layout']
    canvas = _preview_background(project,plan)
    if layout['kind']=='native_ppt_layout':
        _adjust_ppt(project,lesson,plan,canvas,work,region)
        return
    if not layout['nodes']:
        raise ValueError('这张画面没有可调色的正文')
    pixels = np.asarray(canvas)
    changed = False
    for node in layout['nodes']:
        if (selected_ids and node['id'] not in selected_ids) or not _within_region(region,node['x'],node['w']):
            continue
        backdrop = np.full((1,1,3),(244,248,242),dtype=np.uint8) if node.get('contrast_backdrop') else None
        for part in node.get('parts') or [node]:
            color = str(part.get('color') or node.get('color') or '#000000')
            try:
                original = tuple(bytes.fromhex(color.removeprefix('#')))
            except ValueError:
                continue
            if len(original)!=3:
                continue
            x,y = (node['x']+part['x'], node['y']+part['y']) if part is not node else (node['x'],node['y'])
            replacement = _replacement(backdrop,(0,0,1,1),original) if backdrop is not None else _replacement(
                pixels,(x,y,part['w'],part['h']),original)
            if replacement:
                part['color'] = '#'+bytes(replacement).hex()
                changed = True
    if not changed:
        raise ValueError('这张预览中没有检测到需要调色的正文')


def ppt_context(project,lesson,plan,work):
    from production_ppt_layout import page_title,page_objects
    from production_visual_profile import profile

    asset=lesson.get('assets',{}).get('ppt')
    if not asset or not plan.get('figure_path'):raise ValueError('缺少原 PPT 或整页图层，无法保版式修改')
    source=within(asset['path']);source_identity=fingerprint(source)
    if asset.get('fingerprint') and asset['fingerprint']!=source_identity:
        raise ValueError('原 PPT 文件已变动，请重新关联课件并确认当前版式')
    page=plan['ppt_layout']['page'];settings=profile(project).get('ppt_body') or {}
    crop=tuple(settings.get('source_box',[0,0,1920,1080]))
    titles={page:page_title(lesson,page)} if settings.get('native_without_title',True) else None
    return source,page,crop,titles,page_objects(source,page,titles,work)


def _render_ppt(source,page,crop,titles,colors,moves,work):
    from production_ppt_layout import export_pages,save_body_layer

    key=digest([fingerprint(source),page,crop,titles,colors,moves])[:20]
    target=work/f'ppt-render-{key}.png'
    if not target.is_file():
        with tempfile.TemporaryDirectory(dir=work,prefix='export-') as tmp:
            folder=Path(tmp);args=[]
            for flag,values in (('TextColors',colors),('TextMoves',moves)):
                if values:
                    spec=folder/(flag+'.json');spec.write_text(json.dumps(values),encoding='utf-8')
                    args+=['-'+flag,spec]
            export_pages(source,folder,[page],titles,args)
            save_body_layer(folder,page,crop,target)
    return target


def _run_key(run):
    return (run['key'],run['start'],run['length'])


def _run_pixels(run,crop,offset,pad=0):
    import math
    x,y,w,h=run['box']
    x+=offset.get('dx',0)-crop[0];y+=offset.get('dy',0)-crop[1]
    return (slice(max(0,math.floor(y)-pad),max(0,math.ceil(y+h)+pad)),
            slice(max(0,math.floor(x)-pad),max(0,math.ceil(x+w)+pad)))


def _rgba(path):
    with Image.open(within(path)) as image:return np.array(image.convert('RGBA'))


def _rgb_channels(color):
    return tuple((color>>shift)&255 for shift in (0,8,16))


def _rgb_number(rgb):
    return sum(int(channel)<<shift for channel,shift in zip(rgb,(0,8,16)))


def _legacy_colors(committed,source_layer,runs,crop,offsets):
    """Recover colors from opaque glyph cores when old drafts saved only a PNG."""
    recovered=[]
    if committed.shape!=source_layer.shape:return recovered
    for run in runs:
        if not 0<=run['rgb']<=0xffffff:continue
        area=_run_pixels(run,crop,offsets.get(run['key'],{}))
        original=source_layer[area];current=committed[area];rgb=_rgb_channels(run['rgb'])
        mask=(original[...,3]>=245)&(current[...,3]>=245)&(np.max(np.abs(original[...,:3].astype(int)-rgb),axis=2)<=4)
        if np.count_nonzero(mask)<5:continue
        colors,counts=np.unique(current[...,:3][mask],axis=0,return_counts=True)
        index=int(np.argmax(counts));winner=colors[index]
        if counts[index]>=len(current[...,:3][mask])*.6 and np.max(np.abs(winner.astype(int)-rgb))>16:
            recovered.append({**{k:run[k] for k in ('key','start','length')},'rgb':_rgb_number(winner)})
    return recovered


def _adjust_ppt(project, lesson, plan, canvas, work, region, panel=None):
    from production_ppt_layout import center_panel
    from production_render import _resource
    source,page,crop,titles,objects=ppt_context(project,lesson,plan,work)
    meta=plan['ppt_layout']
    current_moves=meta.get('text_position_overrides',[])
    prior_moves={move['key']:move for move in current_moves}
    current_colors=meta.get('text_color_overrides',[])
    committed=_rgba(plan['figure_path'])
    if meta.get('text_contrast') and 'text_color_overrides' not in meta:
        original=_rgba(_render_ppt(source,page,crop,titles,[],current_moves,work))
        current_colors=_legacy_colors(committed,original,objects['runs'],crop,prior_moves)
    known_colors={_run_key(item):item for item in current_colors}
    moves=current_moves
    if panel:
        notices=[]
        moves=center_panel(objects,crop,panel['region'],panel.get('panel_id'),moves,axis=panel.get('axis','both'),notices=notices)
        meta['alignment_notices']=notices
    image_box = plan['layout']['image']
    changes=[]
    if region:
        with Image.open(within(plan['figure_path'])) as picture:
            left,top,sx,sy = _place(canvas,picture.convert('RGBA'),tuple(image_box[k] for k in ('x','y','w','h')))
        pixels=np.asarray(canvas)
        runs=objects['runs']
        if not runs:
            raise ValueError('原 PPT 页没有可单独改色的文字。图片里的文字需要修改原图')
        for run in runs:
            x,y,w,h = run['box']
            prior=prior_moves.get(run['key'],{})
            x+=prior.get('dx',0);y+=prior.get('dy',0)
            if not _within_region(region,left+(x-crop[0])*sx,w*sx):
                continue
            color=known_colors.get(_run_key(run),run)['rgb']
            if not 0<=color<=0xffffff:
                continue
            old=_rgb_channels(color)
            replacement = _replacement(pixels,(left+(x-crop[0])*sx,top+(y-crop[1])*sy,w*sx,h*sy),old)
            if replacement:
                rgb=_rgb_number(replacement)
                changes.append({**{k:run[k] for k in ('key','start','length')},'rgb':rgb})
        if not changes:
            raise ValueError('这张预览中没有检测到需要调色的 PPT 文字')
    merged=known_colors.copy()
    merged.update((_run_key(item),item) for item in changes)
    changes=list(merged.values())
    key=digest([fingerprint(plan['figure_path']),fingerprint(source),page,crop,titles,current_colors,current_moves,changes,moves])[:20]
    target=work/f'ppt-edit-{key}.png'
    if not target.is_file():
        before=_rgba(_render_ppt(source,page,crop,titles,current_colors,current_moves,work))
        after=_rgba(_render_ppt(source,page,crop,titles,changes,moves,work))
        if committed.shape!=before.shape or before.shape!=after.shape:
            raise ValueError('当前已保存图层和 PPT 输出尺寸不同，未生成会覆盖旧修改的候选')
        next_moves={move['key']:move for move in moves}
        allowed=np.zeros(committed.shape[:2],dtype=bool)
        for run in objects['runs']:
            old=prior_moves.get(run['key'],{});new=next_moves.get(run['key'],{})
            if old!=new or known_colors.get(_run_key(run))!=merged.get(_run_key(run)):
                allowed[_run_pixels(run,crop,old,8)]=True
                allowed[_run_pixels(run,crop,new,8)]=True
        update=allowed & np.any(before!=after,axis=2)
        committed[update]=after[update]
        Image.fromarray(committed,'RGBA').save(target)
    plan['figure_path'] = str(target)
    plan['scene']['figure'] = str(target)
    plan['figure_identity'] = fingerprint(target)
    plan['asset_urls']['figure'] = _resource(project,target)
    if changes:meta.update(text_contrast=True,text_color_overrides=changes)
    if moves:meta['text_position_overrides']=moves

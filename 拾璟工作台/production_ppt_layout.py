"""Render complete PPT body layouts via the local PowerPoint installation."""
from pathlib import Path
import json
import tempfile

import numpy as np
from PIL import Image

from core import ROOT,within
from decision_engine import digest
from production_media import fingerprint,run


def export_pages(source, folder, pages, titles=None, options=()):
    script=ROOT/'拾璟工作台/export_ppt_layout.ps1'
    title_args=[]
    if titles:
        title_file=folder/'titles.json'
        title_file.write_text(json.dumps(titles),encoding='utf-8')
        title_args=['-TitleFile',title_file]
    run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',script,
         '-Source',source,'-Output',folder,'-PageList',','.join(map(str,pages)),*title_args,*options],120)


def save_body_layer(folder, page, crop, target):
    with Image.open(folder/f'dark-{page}.png') as img:dark=np.asarray(img.convert('RGB').crop(crop),dtype=np.float32)
    with Image.open(folder/f'light-{page}.png') as img:light=np.asarray(img.convert('RGB').crop(crop),dtype=np.float32)
    alpha=np.clip(255-np.median(light-dark,axis=2),0,255)
    rgb=np.clip(dark*255/np.maximum(alpha[:,:,None],1),0,255)
    if not np.any(alpha>16):raise ValueError(f'PPT 第 {page} 页正文区域没有可用内容')
    result=Image.fromarray(np.dstack((rgb,alpha)).round().astype(np.uint8),'RGBA')
    temporary=folder/f'body-{page}.png'
    result.save(temporary)
    temporary.replace(target)


def native_pages(project,lesson,work,pages,cache_dir=None):
    from production_visual_profile import profile
    settings=profile(project).get('ppt_body')
    if not settings or not pages:return {}
    asset=lesson['assets'].get('ppt')
    if not asset:raise ValueError('本项目要求保留 PPT 原页排版，请先关联 PPT')
    path=within(asset['path']);source=fingerprint(path)
    crop=tuple(settings['source_box'])
    strip_title=settings.get('native_without_title')
    key=digest([source,crop,'native-alpha-v2' if strip_title else 'native-alpha-v1'])[:20]
    cache=within(cache_dir) if cache_dir else work/'ppt-layout'
    cache.mkdir(parents=True,exist_ok=True)
    targets={page:cache/f'{key}-{page}.png' for page in sorted(set(pages))}
    missing=[page for page,target in targets.items() if not target.is_file()]
    if not missing:return targets
    with tempfile.TemporaryDirectory(dir=cache,prefix='export-') as export:
        folder=Path(export)
        titles={page:page_title(lesson,page) for page in missing} if strip_title else None
        export_pages(path,folder,missing,titles)
        for page in missing:
            save_body_layer(folder,page,crop,targets[page])
    return targets


def page_title(lesson,page):
    slides=lesson.get('documents',{}).get('ppt',{}).get('pages',[])
    slide=next((row for row in slides if row['page']==page),None)
    return next((line.strip() for line in (slide or {}).get('text','').splitlines() if line.strip()),None)


def page_objects(source, page, titles, work, detext_crop=None):
    """Export text/panel JSON; optionally also a de-texted alpha body PNG for underlay.

    When detext_crop is set, the returned dict includes 'detext_underlay' pointing at a
    cropped RGBA PNG of the slide with glyphs cleared but fills/pictures kept. Editable
    text nodes are layered on top — never pair editable text with a text-bearing PNG.
    """
    work.mkdir(parents=True,exist_ok=True)
    cache=work/('ppt-objects-v3-'+digest([fingerprint(source),page,titles,'fill-v3-bullet'])[:16]+'.json')
    blank_target=None
    if detext_crop is not None:
        blank_key=digest([fingerprint(source),page,titles,tuple(detext_crop),'detext-alpha-v1'])[:20]
        blank_target=work/f'{blank_key}-blank-{page}.png'
    have_obj=cache.is_file()
    have_blank=blank_target is None or blank_target.is_file()
    if have_obj and have_blank:
        value=json.loads(cache.read_text(encoding='utf-8'))
        if blank_target is not None:
            value={**value,'detext_underlay':str(blank_target)}
        return value
    with tempfile.TemporaryDirectory(dir=work,prefix='objects-') as folder:
        folder=Path(folder); runs=folder/'text.json'; shapes=folder/'panels.json'
        options=[]
        if not have_obj:
            options+=['-TextInfo',str(runs),'-PanelInfo',str(shapes)]
        if blank_target is not None and not have_blank:
            options+=['-DetextBody']
        export_pages(source,folder,[page],titles,options)
        if not have_obj:
            value={k:json.loads(path.read_text(encoding='utf-8-sig')) for k,path in [('runs',runs),('shapes',shapes)]}
            cache.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8')
        else:
            value=json.loads(cache.read_text(encoding='utf-8'))
        if blank_target is not None and not have_blank:
            try:
                save_body_layer(folder,page,tuple(detext_crop),blank_target)
            except Exception:
                # Text-only slides may have no remaining pixels after glyph clear.
                blank_target = None
    if blank_target is not None and blank_target.is_file():
        value={**value,'detext_underlay':str(blank_target)}
    return value



def text_panels(objects, crop):
    panels=[]
    for shape in objects['shapes']:
        x,y,w,h=shape['box']
        if shape['text'] or w<120 or h<50:continue
        x1,y1,x2,y2=max(x,crop[0]),max(y,crop[1]),min(x+w,crop[2]),min(y+h,crop[3])
        if x2-x1<120 or y2-y1<45:continue
        panels.append({'id':shape['key'],'source':(x,y,w,h),'visible':(x1,y1,x2,y2),'items':[]})
    for shape in (s for s in objects['shapes'] if s['text']):
        x,y,w,h=shape['box']
        containing=[p for p in panels if p['source'][0]<=x+w/2<=p['source'][0]+p['source'][2]
                    and p['source'][1]-4<=y<=p['source'][1]+p['source'][3]]
        if containing:min(containing,key=lambda p:p['source'][2]*p['source'][3])['items'].append(shape)
    return [p for p in panels if p['items']]


def center_panel(objects,crop,region,panel_id=None,previous=(),*,axis='both',notices=None):
    panels=text_panels(objects,crop)
    if panel_id:
        matches=[p for p in panels if p['id']==panel_id]
    else:
        xmid=(crop[0]+crop[2])/2;ymid=(crop[1]+crop[3])/2
        def belongs(panel):
            x1,y1,x2,y2=panel['visible']
            return {'top':(y1+y2)/2<ymid,'bottom':(y1+y2)/2>=ymid,
                    'left':(x1+x2)/2<xmid,'right':(x1+x2)/2>=xmid,'all':True}[region]
        matches=[p for p in panels if belongs(p)]
    if len(matches)!=1:
        raise ValueError('无法唯一定位要居中的 PPT 框。请指出框在画面哪一侧，或说出框里的文字')
    panel=matches[0];x1,y1,x2,y2=panel['visible']
    old={item['key']:item for item in previous}
    glyphs=[]
    for item in panel['items']:
        boxes=[r['box'] for r in objects['runs'] if r['key']==item['key']]
        if not boxes:raise ValueError('无法测量选中框内的全部文字，未移动正文')
        glyphs.append((item['key'],min(x for x,y,w,h in boxes),min(y for x,y,w,h in boxes),
                       max(x+w for x,y,w,h in boxes),max(y+h for x,y,w,h in boxes)))
    horizontal=axis in ('horizontal','both');vertical=axis in ('vertical','both')
    top=min(t for _,_,t,_,_ in glyphs);bottom=max(b for _,_,_,_,b in glyphs)
    if (vertical and bottom-top>y2-y1-12) or (horizontal and any(r-l>x2-x1-12 for _,l,_,r,_ in glyphs)):
        raise ValueError('框内的文字按原字号放不下。请允许扩大文字区域或精简文字')
    dy=round((y1+y2-top-bottom)/2,3)
    for key,left,_,right,_ in glyphs:
        prior=old.get(key,{})
        old[key]={'key':key,'dx':round((x1+x2-left-right)/2,3) if horizontal else prior.get('dx',0),
                  'dy':dy if vertical else prior.get('dy',0)}
    if notices is not None:
        if not vertical and any(t+old[k]['dy']<y1 or b+old[k]['dy']>y2 for k,_,t,_,b in glyphs):
            notices.append('已保持纵向位置。仍有文字纵向超出方框，本次水平居中不会消除该裁切。')
        if not horizontal and any(l+old[k]['dx']<x1 or r+old[k]['dx']>x2 for k,l,_,r,_ in glyphs):
            notices.append('已保持横向位置。仍有文字横向超出方框，本次垂直居中不会消除该裁切。')
    return list(old.values())


def ppt_rgb_hex(rgb, default=None):
    """PowerPoint stores RGB as BGR integers."""
    if rgb is None:
        return default
    try:
        value = int(rgb)
    except (TypeError, ValueError):
        return default
    r, g, b = value & 255, (value >> 8) & 255, (value >> 16) & 255
    return f'#{r:02x}{g:02x}{b:02x}'



def placed_crop_box(crop, body_box):
    """Uniform-scale placement of the PPT crop inside the body box (xMidYMid meet).

    Text nodes and the de-texted underlay must share this rectangle so panels and glyphs stay aligned.
    """
    cx0, cy0, cx1, cy1 = crop
    crop_w, crop_h = cx1 - cx0, cy1 - cy0
    if crop_w <= 0 or crop_h <= 0:
        return dict(body_box)
    bx, by, bw, bh = (body_box[k] for k in ("x", "y", "w", "h"))
    scale = min(bw / crop_w, bh / crop_h)
    pw, ph = crop_w * scale, crop_h * scale
    return {
        "x": round(float(bx + (bw - pw) / 2), 2),
        "y": round(float(by + (bh - ph) / 2), 2),
        "w": round(float(pw), 2),
        "h": round(float(ph), 2),
    }


def _shape_has_bullet(shape):
    """True only when PPT marked the shape (or any of its paragraphs) as a real bullet list."""
    if shape.get("bullet"):
        return True
    for para in shape.get("paragraphs") or []:
        if para.get("bullet"):
            return True
    return False


def _shape_font_size(shape, crop, body_box, fallback):
    """Prefer exported PPT font size (already mapped to the 1920 canvas in export)."""
    raw = shape.get("font_size")
    try:
        size = float(raw)
    except (TypeError, ValueError):
        size = 0
    if size <= 0:
        return fallback
    cx0, cy0, cx1, cy1 = crop
    crop_h = max(1.0, cy1 - cy0)
    placed = placed_crop_box(crop, body_box)
    # Scale with the same uniform factor used for the underlay placement.
    scaled = size * (placed["h"] / crop_h)
    return round(float(max(16.0, min(scaled, 120.0))), 2)


def _contrast_color(foreground_hex, background_hex):
    """Return a readable hex against background, or None if already OK."""
    def parse(value, default=(34, 67, 25)):
        try:
            raw = str(value or "").removeprefix("#")
            if len(raw) != 6:
                return default
            return tuple(int(raw[i:i+2], 16) for i in (0, 2, 4))
        except Exception:
            return default

    def lum(rgb):
        vals = [c / 255 for c in rgb]
        lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in vals]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    fg = parse(foreground_hex)
    bg = parse(background_hex, (237, 244, 248))
    fl, bl = lum(fg), lum(bg)
    ratio = (max(fl, bl) + 0.05) / (min(fl, bl) + 0.05)
    if ratio >= 4.5:
        return None
    dark, light = (18, 37, 32), (248, 250, 247)
    def c(color):
        other = lum(color)
        return (max(bl, other) + 0.05) / (min(bl, other) + 0.05)
    best = dark if c(dark) >= c(light) else light
    if c(best) < 4.5:
        best = (0, 0, 0) if bl > 0.5 else (255, 255, 255)
    return "#%02x%02x%02x" % best


def _panel_fill_behind(objects, shape):
    """Nearest filled non-text panel that contains the text shape center."""
    sx, sy, sw, sh = shape["box"]
    cx, cy = sx + sw / 2, sy + sh / 2
    candidates = []
    for panel in objects.get("shapes") or []:
        fill = ppt_rgb_hex(panel.get("fill_rgb"))
        if not fill:
            continue
        if str(panel.get("text") or "").strip() and panel.get("key") == shape.get("key"):
            # Own fill counts too (text box with solid fill).
            return fill
        if str(panel.get("text") or "").strip():
            continue
        px, py, pw, ph = panel["box"]
        if px <= cx <= px + pw and py <= cy <= py + ph:
            candidates.append((pw * ph, fill))
    if not candidates:
        own = ppt_rgb_hex(shape.get("fill_rgb"))
        return own
    return min(candidates, key=lambda item: item[0])[1]


def apply_readable_text_colors(nodes, objects):
    """Auto-fix unreadable PPT text colors against local panel fills. No white bars."""
    changed = 0
    for node in nodes:
        key = node.get("ppt_shape_key")
        shape = next((s for s in objects.get("shapes") or [] if s.get("key") == key), None)
        background = _panel_fill_behind(objects, shape) if shape else "#edf4f8"
        if not background:
            background = "#edf4f8"
        replacement = _contrast_color(node.get("color"), background)
        if replacement:
            node["color"] = replacement
            node.pop("contrast_backdrop", None)
            changed += 1
        else:
            node.pop("contrast_backdrop", None)
    return changed


def _map_box(box, crop, body_box):
    cx0, cy0, cx1, cy1 = crop
    crop_w, crop_h = cx1 - cx0, cy1 - cy0
    if crop_w <= 0 or crop_h <= 0:
        return None
    bx, by, bw, bh = (body_box[k] for k in ("x", "y", "w", "h"))
    sx, sy, sw, sh = box
    x1, y1 = max(sx, cx0), max(sy, cy0)
    x2, y2 = min(sx + sw, cx1), min(sy + sh, cy1)
    if x2 - x1 < 2 or y2 - y1 < 2:
        return None
    nx = bx + (x1 - cx0) * bw / crop_w
    ny = by + (y1 - cy0) * bh / crop_h
    nw = (x2 - x1) * bw / crop_w
    nh = (y2 - y1) * bh / crop_h
    return {
        "x": round(float(nx), 2),
        "y": round(float(ny), 2),
        "w": round(float(max(nw, 1)), 2),
        "h": round(float(max(nh, 1)), 2),
    }


def decorations_from_objects(objects, crop, body_box):
    """Non-text filled shapes become SVG decorations (fallback when no detext underlay)."""
    decorations = []
    for shape in objects.get("shapes", []):
        if str(shape.get("text") or "").strip():
            continue
        fill = ppt_rgb_hex(shape.get("fill_rgb"))
        if not fill:
            continue
        mapped = _map_box(shape["box"], crop, body_box)
        if not mapped:
            continue
        # Skip near-invisible hairlines unless they are accent bars.
        if mapped["w"] < 3 and mapped["h"] < 24:
            continue
        if mapped["h"] < 2 and mapped["w"] < 40:
            continue
        decorations.append({
            **mapped,
            "fill": fill,
            "ppt_shape_key": shape.get("key"),
        })
    return decorations


def shape_run_color(objects, shape_key, default):
    for run in objects.get("runs") or []:
        if run.get("key") == shape_key:
            return ppt_rgb_hex(run.get("rgb"), default)
    return default


def editable_nodes_from_objects(objects, crop, body_box, font_size, body_color="currentColor", title_text=None, leading=1.3):
    """Map PPT text shapes into editable layout nodes aligned to the placed underlay box."""
    from decision_engine import wrap_text
    from semantic_layout_feedback import ParagraphFont

    cx0, cy0, cx1, cy1 = crop
    crop_w, crop_h = cx1 - cx0, cy1 - cy0
    if crop_w <= 0 or crop_h <= 0:
        return [], {"status": "fallback", "reason": "invalid ppt crop"}
    placed = placed_crop_box(crop, body_box)
    bx, by, bw, bh = (placed[k] for k in ("x", "y", "w", "h"))
    shapes = [s for s in objects.get("shapes", []) if str(s.get("text") or "").strip()]
    shapes = sorted(shapes, key=lambda s: (s["box"][1], s["box"][0], s.get("key")))
    nodes = []
    skipped_title = False
    title = (title_text or "").strip()
    for shape in shapes:
        text = str(shape["text"]).replace("\r", "\n")
        # Normalize PPT paragraph breaks without inventing list structure.
        while "\n\n\n" in text:
            text = text.replace("\n\n\n", "\n\n")
        text = text.strip()
        if not text:
            continue
        first = text.splitlines()[0].strip()
        if title and not skipped_title and (text == title or first == title):
            skipped_title = True
            continue
        sx, sy, sw, sh = shape["box"]
        margins = shape.get("margins") or [0, 0, 0, 0]
        try:
            ml, mt, mr, mb = [float(v) for v in margins[:4]]
        except Exception:
            ml = mt = mr = mb = 0.0
        # Content box = shape box inset by TextFrame margins (already in 1920 space).
        content = [sx + ml, sy + mt, max(8.0, sw - ml - mr), max(8.0, sh - mt - mb)]
        x1, y1 = max(content[0], cx0), max(content[1], cy0)
        x2, y2 = min(content[0] + content[2], cx1), min(content[1] + content[3], cy1)
        if x2 - x1 < 24 or y2 - y1 < 14:
            continue
        nx = bx + (x1 - cx0) * bw / crop_w
        ny = by + (y1 - cy0) * bh / crop_h
        nw = (x2 - x1) * bw / crop_w
        nh = (y2 - y1) * bh / crop_h
        # Keep coordinates faithful; only nudge if fully outside placed box by float noise.
        if nx + nw < bx or ny + nh < by or nx > bx + bw or ny > by + bh:
            continue
        size = _shape_font_size(shape, crop, body_box, font_size)
        color = shape_run_color(objects, shape.get("key"), body_color)
        node = {
            "id": len(nodes),
            "text": text,
            "x": round(float(nx), 2),
            "y": round(float(ny), 2),
            "w": round(float(max(nw, 24)), 2),
            "page": 0,
            "font_size": size,
            "text_role": "body",
            "text_align": "left",
            "color": color,
            "line_height": leading,
            "ppt_shape_key": shape.get("key"),
            "source_box": [round(float(sx), 2), round(float(sy), 2), round(float(sw), 2), round(float(sh), 2)],
        }
        # Prefer PPT's own line breaks when they fit; otherwise wrap with the PPT-scaled size.
        ppt_lines = [line for line in text.splitlines() if line.strip() or line == ""]
        ppt_lines = [ln if ln != "" else " " for ln in ppt_lines] or [text]
        font = ParagraphFont(node, size)
        if all(font.getlength(ln) <= node["w"] + 1 for ln in ppt_lines):
            lines = ppt_lines
        else:
            lines = wrap_text(text, node["w"], font)
        node["lines"] = lines
        node["h"] = round(max(nh, len(lines) * size * leading), 2)
        # Bullet only when PPT itself marked this shape as a list item — never "every newline".
        if _shape_has_bullet(shape):
            from paragraph_markers import has_inline_marker
            if not has_inline_marker(text):
                node["marker"] = "dot"
                node["marker_rule"] = "ppt-bullet"
        nodes.append(node)
    if not nodes:
        return [], {"status": "fallback", "reason": "no editable text shapes", "shape_count": len(shapes),
                    "placed_box": placed}
    apply_readable_text_colors(nodes, objects)
    return nodes, {"status": "objects", "count": len(nodes), "shape_count": len(shapes), "placed_box": placed}



def try_editable_ppt_nodes(project, lesson, page, work, body_box, font_size, body_color, title_text=None, leading=1.3):
    """Best-effort object split. Falls back quietly when PowerPoint export is unavailable.

    Returns (nodes, decorations, meta). On success meta may include detext_underlay: a
    glyph-cleared body PNG for visual replica. Never pairs editable text with a text-bearing PNG.
    """
    from production_visual_profile import profile
    asset = (lesson.get("assets") or {}).get("ppt")
    settings = profile(project).get("ppt_body") or {}
    if not asset or not settings:
        return [], [], {"status": "fallback", "reason": "missing ppt asset or crop"}
    try:
        source = within(asset["path"])
        crop = tuple(settings.get("source_box") or (0, 0, 1920, 1080))
        titles = {page: title_text} if settings.get("native_without_title", True) and title_text else None
        objects = page_objects(source, page, titles, Path(work), detext_crop=crop)
        nodes, meta = editable_nodes_from_objects(objects, crop, body_box, font_size, body_color, title_text, leading)
        underlay = objects.get("detext_underlay") if meta.get("status") == "objects" else None
        if underlay and not Path(underlay).is_file():
            underlay = None
        placed = meta.get("placed_box") or placed_crop_box(crop, body_box)
        # Prefer de-texted raster underlay for PPT look; SVG decorations only if underlay missing.
        if meta.get("status") == "objects" and underlay:
            decorations = []
            meta = {**meta, "detext_underlay": underlay, "decoration_count": 0, "underlay_kind": "detexted",
                    "placed_box": placed}
        elif meta.get("status") == "objects":
            decorations = decorations_from_objects(objects, crop, placed)
            if decorations:
                meta = {**meta, "decoration_count": len(decorations), "placed_box": placed}
            else:
                meta = {**meta, "placed_box": placed}
        else:
            decorations = []
        return nodes, decorations, meta
    except Exception as exc:
        return [], [], {"status": "fallback", "reason": "object split failed: %s" % exc}

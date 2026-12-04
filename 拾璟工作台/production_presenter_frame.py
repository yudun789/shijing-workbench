"""Shared geometry for a framed presenter in the storyboard and Premiere."""

import re
from math import isfinite


SIZE = (1920, 1080)
SHAPES = {'ellipse', 'rounded', 'rect'}


def checked_frame(raw, layer):
    if not isinstance(raw, dict) or not isinstance(raw.get('shape'), str) or raw['shape'] not in SHAPES:
        raise ValueError('出镜框形状须为圆形、圆角或方框')
    x, y, w, h = (layer[key] for key in ('x', 'y', 'w', 'h'))
    if min(x, y) < 0 or x+w > SIZE[0] or y+h > SIZE[1] or min(w,h) < 32:
        raise ValueError('出镜框须放在画布内，宽高至少为 32 像素')
    crop = raw.get('crop')
    if (not isinstance(crop, (list,tuple)) or len(crop)!=4 or
            any(type(value) not in (int,float) or not isfinite(value) for value in crop)):
        raise ValueError('出镜框须指定讲师近景的取景区域')
    cx,cy,cw,ch = (round(value) for value in crop)
    if min(cx,cy)<0 or min(cw,ch)<2 or cx+cw>SIZE[0] or cy+ch>SIZE[1]:
        raise ValueError('讲师近景取景区域超出画布')
    border = raw.get('stroke_width',6)
    if type(border) not in (int,float) or not isfinite(border) or not 0<=border<=min(w,h)/4:
        raise ValueError('出镜框边线太宽')
    auto_center=raw.get('auto_center',True)
    if type(auto_center) is not bool:
        raise ValueError('出镜框自动居中设置无效')
    result={'shape':raw['shape'],'crop':[cx,cy,cw,ch],'stroke_width':round(border,3),
            'auto_center':auto_center}
    for key,default in (('fill','#ffffff'),('stroke','#000000')):
        value=raw.get(key,default)
        if not isinstance(value,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',value):
            raise ValueError('出镜框底色和边线须为六位十六进制颜色')
        result[key]=value
        if key not in raw:
            result.setdefault('fallbacks',[]).append({'source':'fallback','field':key,'value':value,'reason':'出镜框缺少设计色','usage':'presenter_frame'})
    return result


def center_frame(frame, poster):
    """Use the upper subject silhouette to set one stable horizontal crop per scene."""
    if not frame.get('auto_center',True):
        return frame
    import numpy as np
    from PIL import Image

    x,y,w,h=frame['crop']
    with Image.open(poster) as image:
        if image.size!=SIZE or 'A' not in image.getbands():
            return frame
        left=max(0,x-w//2)
        right=min(image.width,x+w+w//2)
        top=max(0,y-h//3)
        bottom=min(image.height,y+h*2//3)
        mask=np.asarray(image.getchannel('A').crop((left,top,right,bottom)))>=160

    # Ignore isolated transparent-key residue above the first coherent part of the head.
    row_sizes=mask.sum(axis=1)
    enough=row_sizes>=max(8,min(24,w//12))
    if len(enough)<5:
        return frame
    starts=np.flatnonzero(np.convolve(enough.astype(int),np.ones(5,dtype=int),mode='valid')==5)
    if not len(starts):
        return frame
    head_top=int(starts[0])
    band=mask[head_top+max(2,h//16):head_top+max(7,h//3)]
    centers=[]
    for row in band:
        columns=np.flatnonzero(row)
        if len(columns)>=8:
            # Use central quantiles so a few opaque edge pixels do not shift the frame.
            centers.append((columns[len(columns)//10]+columns[-1-len(columns)//10]+1)/2)
    if len(centers)<5:
        return frame
    center=left+float(np.median(centers))
    centered_x=round(max(0,min(SIZE[0]-w,center-w/2)))
    return {**frame,'crop':[centered_x,y,w,h]}


def radius(shape,width,height):
    return min(width,height)*.2 if shape=='rounded' else 0


def native_frame_assets(layer,work):
    from PIL import Image, ImageDraw
    from decision_engine import digest

    frame=layer['frame']
    x,y,w,h=(round(layer[k]) for k in ('x','y','w','h'))
    border=round(frame['stroke_width'])
    shape=frame['shape']
    key=digest([x,y,w,h,shape,border,frame['fill'],frame['stroke']])[:16]

    def paint(image,inset,fill):
        bounds=(x+inset,y+inset,x+w-inset-1,y+h-inset-1)
        draw=ImageDraw.Draw(image)
        if shape=='ellipse':
            draw.ellipse(bounds,fill=fill)
        else:
            draw.rounded_rectangle(bounds,radius=radius(shape,w-2*inset,h-2*inset),fill=fill)

    backing=work/f'出镜框底色-{key}.png'
    matte=work/f'出镜框遮罩-{key}.png'
    if not backing.is_file():
        image=Image.new('RGBA',SIZE)
        paint(image,0,frame['stroke'])
        paint(image,border,frame['fill'])
        image.save(backing)
    if not matte.is_file():
        image=Image.new('RGBA',SIZE)
        paint(image,border,'white')
        image.save(matte)
    return backing,matte


def svg_frame(layer,url,clip_id):
    frame=layer['frame']
    x,y,w,h=(layer[k] for k in ('x','y','w','h'))
    border=frame['stroke_width']
    shape=frame['shape']

    def path(x,y,w,h,fill=''):
        props=f' fill="{fill}"' if fill else ''
        if shape=='ellipse':
            return f'<ellipse cx="{x+w/2}" cy="{y+h/2}" rx="{w/2}" ry="{h/2}"{props}/>'
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius(shape,w,h)}"{props}/>'

    x2,y2,w2,h2=x+border,y+border,w-2*border,h-2*border
    view=' '.join(map(str,frame['crop']))
    return (path(x,y,w,h,frame['stroke'] if border else frame['fill'])
            +f'<defs><clipPath id="{clip_id}">{path(x2,y2,w2,h2)}</clipPath></defs>'
            +f'<g clip-path="url(#{clip_id})">'+path(x2,y2,w2,h2,frame['fill'])
            +f'<svg x="{x2}" y="{y2}" width="{w2}" height="{h2}" viewBox="{view}" preserveAspectRatio="xMidYMid slice" overflow="hidden">'
            +f'<image href="{url}" width="1920" height="1080"/></svg></g>')


def render_video(source, source_at, frames, layer, settings, work, *, fps=30):
    from pathlib import Path

    from PIL import Image, ImageDraw

    from core import MEDIA_BIN
    from decision_engine import digest
    from production_background_variants import keying_filters
    from production_media import fingerprint, run

    frame=layer['frame']
    x,y,w,h=(round(layer[k]) for k in ('x','y','w','h'))
    border=round(frame['stroke_width'])
    opacity=layer.get('opacity',1)
    inner_w,inner_h=w-2*border,h-2*border
    key=digest([fingerprint(source),source_at,frames,x,y,w,h,frame,settings,opacity,fps])[:16]
    output=work/f'讲师出镜框-{key}.mov'
    if output.is_file() and output.stat().st_size:
        return output

    def paint(draw,shape,x,y,w,h,fill):
        box=(x,y,x+w-1,y+h-1)
        if shape=='ellipse':
            draw.ellipse(box,fill=fill)
        else:
            draw.rounded_rectangle(box,radius=radius(shape,w,h),fill=fill)

    shape=frame['shape']
    frame_mask=work/f'出镜框形状-{key}.png'
    portrait_mask=work/f'出镜框内沿-{key}.png'
    outer=Image.new('RGBA',(w,h))
    paint(ImageDraw.Draw(outer),shape,0,0,w,h,frame['stroke'] if border else frame['fill'])
    paint(ImageDraw.Draw(outer),shape,border,border,inner_w,inner_h,frame['fill'])
    outer.save(frame_mask)
    inner=Image.new('L',(inner_w,inner_h))
    paint(ImageDraw.Draw(inner),shape,0,0,inner_w,inner_h,255)
    inner.save(portrait_mask)

    cx,cy,cw,ch=frame['crop']
    filters=','.join(keying_filters(settings))
    graph=(f'color=black@0:s=1920x1080:r={fps},format=rgba[base];'
           f'[0:v]fps={fps},{filters},format=rgba[subject];'
           f'[base][subject]overlay=x={int(settings.get("x",0))}:y={int(settings.get("y",0))}:format=auto:shortest=1,'
           f'crop={cw}:{ch}:{cx}:{cy}:exact=1,scale={inner_w}:{inner_h}:force_original_aspect_ratio=increase,'
           f'crop={inner_w}:{inner_h}:exact=1,setsar=1,format=rgba,split[portrait][keyed];'
           f'[keyed]alphaextract[opacity];[2:v]format=gray[inside];'
           f'[opacity][inside]blend=all_mode=multiply:shortest=1[mask];'
           f'[portrait][mask]alphamerge[cutout];'
           f'[1:v][cutout]overlay={border}:{border}:format=auto:shortest=1,format=rgba,'
           f'colorchannelmixer=aa={opacity},pad=1920:1080:{x}:{y}:color=black@0,format=yuva444p10le[out]')
    pending=output.with_suffix('.pending.mov')
    run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-ss',source_at,'-i',Path(source),
         '-loop','1','-framerate',str(fps),'-i',frame_mask,'-loop','1','-framerate',str(fps),'-i',portrait_mask,
         '-filter_complex_threads','1','-filter_complex',graph,'-map','[out]','-an','-frames:v',frames,
         '-c:v','prores_ks','-profile:v','4','-pix_fmt','yuva444p10le',pending],max(90,frames/15))
    pending.replace(output)
    return output

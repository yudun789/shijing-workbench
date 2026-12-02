"""One geometry for review, video capture and editable HTML, at project font sizes."""
from html import escape

def asset_box(full_canvas, geometry=None):
    if geometry and all(key in geometry for key in ('x','y','w','h')):
        return tuple(geometry[key] for key in ('x','y','w','h'))
    return (0,0,1920,1080)


def boxes(bar):
    rows=[]
    for role,text in [('name',bar.get('name','')),('detail',' '.join(filter(None,[bar.get('unit'),bar.get('title')])))]:
        if not text:
            continue
        size=bar.get(role+'_font_size')
        if not size:
            continue
        spec=(bar.get('text_styles') or {}).get(role) or {}
        height=round(size*1.5)
        default_y=1080-height-(round((bar.get('detail_font_size') or 0)*1.5) if role=='name' else 0)
        rows.append(('namebar-'+role,text,spec.get('x',0),spec.get('y',default_y),spec.get('w',1920),
                     spec.get('h',height),size,spec.get('weight',400)))
    return rows


def content(text,size,weight):
    return f'<div style="font-family:Course,sans-serif;font-size:{size}px;font-weight:{weight}">{escape(text)}</div>'

def html(bar):
    return ''.join(f'<div id="{key}" style="position:absolute;left:{x}px;top:{y}px;width:{w}px;height:{h}px">{content(text,size,weight)}</div>' for key,text,x,y,w,h,size,weight in boxes(bar) if text)

def svg(bar):
    return ''.join(f'<foreignObject x="{x}" y="{y}" width="{w}" height="{h}"><div xmlns="http://www.w3.org/1999/xhtml" style="height:100%">{content(text,size,weight)}</div></foreignObject>' for key,text,x,y,w,h,size,weight in boxes(bar) if text)

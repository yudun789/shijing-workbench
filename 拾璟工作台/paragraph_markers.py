"""P12 markers share geometry across editable HTML, SVG previews and safety checks."""
from html import escape
import re

SHAPES={'dot','square','diamond','dash','number'}

def has_inline_marker(text):
    return bool(re.match(r'^\s*(?:[•●■◆▪·]|\d+[、.．）)]|[一二三四五六七八九十]+[、）)])',text))

def inset(node,kind=''):
    return 46 if node.get('marker')=='number' or kind=='sequence' else 32 if node.get('marker') else 0

def geometry(node,size):
    marker=node.get('marker')
    if marker not in SHAPES:return None
    offset=(node.get('parts') or [{}])[0].get('y',0)
    if marker=='number':return {'x':-44,'y':offset,'w':40,'h':size*1.3}
    return {'x':-29,'y':offset+size*.65-5,'w':14 if marker=='dash' else 10,'h':4 if marker=='dash' else 10}

def html(node,size):
    marker=node.get('marker');g=geometry(node,size)
    if not g:return ''
    style=f'position:absolute;left:{g["x"]}px;top:{g["y"]}px;width:{g["w"]}px;height:{g["h"]}px;color:currentColor;'
    if marker=='number':
        return f'<span data-marker="number" style="{style}font-size:{size}px;line-height:1.3">{node["id"]+1}</span>'
    if marker=='dot':style+='border-radius:50%;'
    if marker=='diamond':style+='clip-path:polygon(50% 0,100% 50%,50% 100%,0 50%);'
    return f'<span aria-hidden="true" data-marker="{marker}" style="{style}background:currentColor"></span>'

def svg(node,size):
    marker=node.get('marker');g=geometry(node,size)
    if not g:return ''
    x=node['x']+g['x'];y=node['y']+g['y'];w=g['w'];h=g['h'];attrs=f'data-marker="{escape(marker)}" fill="currentColor"'
    if marker=='number':return f'<text {attrs} x="{x}" y="{y+size}" font-family="Course,sans-serif" font-size="{size}">{node["id"]+1}</text>'
    if marker=='dot':return f'<circle {attrs} cx="{x+w/2}" cy="{y+h/2}" r="{w/2}"/>'
    if marker=='diamond':return f'<polygon {attrs} points="{x+w/2},{y} {x+w},{y+h/2} {x+w/2},{y+h} {x},{y+h/2}"/>'
    return f'<rect {attrs} x="{x}" y="{y}" width="{w}" height="{h}"/>'

def ensure(plan):
    """Reserve the gutter once; existing manual glyphs and numbered steps win."""
    layout=plan.get('layout')
    if not layout or not plan.get('paragraph_markers_enabled') or len(layout['nodes'])<2:return
    if layout['kind'] in {'image_caption','image_dominant_relation','ppt_editable_objects','native_ppt_layout'}:return
    for n in layout['nodes']:
        if n.get('marker'):continue
        # Do not duplicate a bullet or ordinal that is already part of supplied text.
        if has_inline_marker(n['text']):continue
        authored=plan.get('marker_style') or {}
        marker=authored.get('shape')
        if marker not in SHAPES:
            from production_visual_profile import record_fallback
            marker=record_fallback(plan,'paragraph.marker','number' if layout['kind']=='sequence' else 'dot','已启用段前标记，项目未指定形状')
        n['marker']=marker
        gutter=0 if layout['kind']=='sequence' and n['x']>=layout['box']['x']+46 else inset(n,layout['kind'])
        n['x']+=gutter;n['w']-=gutter
        for part in n.get('parts') or []:part['w']=min(part['w'],n['w']-part['x'])
        n.setdefault('text_align','left')
        n['marker_rule']='P12'

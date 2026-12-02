"""The same editable body styling for SVG previews and video pages."""
from html import escape
from course_fonts import emphasis_count,part_font_role

def line_offsets(node):
    source=node.get('text','');offset=0
    for line in node['lines']:
        yield line,offset
        offset+=len(line)
        if source[offset:offset+1]=='\n':offset+=1

def emphasized(line,node,offset,svg=False):
    count=emphasis_count(line,node.get('emphasis_prefix',''),offset)
    if count:
        text=escape(line[:count]);tail=escape(line[count:])
        if svg:return f'<tspan font-family="CourseEmphasis,Course,sans-serif" font-weight="750" fill="#0b5881">{text}</tspan>'+tail
        return f'<strong style="font-family:CourseEmphasis,Course,sans-serif;font-weight:750;color:#0b5881">{text}</strong>'+tail
    return escape(line)

def part_family(part):
    return 'CourseEmphasis,Course,sans-serif' if part_font_role(part)=='emphasis' else 'Course,sans-serif'

def node_html(node,layout):
    from paragraph_markers import html,has_inline_marker
    marker_node={**node,'marker':node.get('marker') or ('number' if layout.get('kind')=='sequence' and not has_inline_marker(node['text']) else None)}
    prefix=html(marker_node,node.get('font_size',layout['font_size']))
    if node.get('parts'):
        return prefix+''.join(f'<div data-body-part="{i}" style="position:absolute;left:{p["x"]}px;top:{p["y"]}px;width:{p["w"]}px;height:{p["h"]}px;font-family:{part_family(p)};font-size:{p["font_size"]}px;line-height:{node.get("line_height",layout["line_height"])};letter-spacing:{node.get("letter_spacing",0)}px;white-space:pre;font-weight:{p.get("weight",550)};color:{p.get("color","currentColor")}">'+ '<br>'.join(escape(s) for s in p['lines'])+'</div>' for i,p in enumerate(node['parts']))
    color=node.get('color','currentColor')
    return prefix+f'<span data-body-text style="letter-spacing:{node.get("letter_spacing",0)}px;white-space:pre;color:{color}">'+ '<br>'.join(emphasized(s,node,offset) for s,offset in line_offsets(node))+'</span>'

def node_svg(node,layout):
    out=[];x=node['x'];y=node['y'];size=node.get('font_size',layout['font_size']);leading=node.get('line_height',layout['line_height']);spacing=node.get('letter_spacing',0)
    from paragraph_markers import svg,has_inline_marker
    # White contrast bars were a workaround for underlay ghosting; never use on PPT object pages.
    if node.get('contrast_backdrop') and layout.get('kind') != 'ppt_editable_objects':
        out.append(f'<rect x="{x}" y="{y}" width="{node["w"]}" height="{node["h"]}" rx="4" fill="#f4f8f2" pointer-events="none"/>')
    out.append(svg({**node,'marker':node.get('marker') or ('number' if layout.get('kind')=='sequence' and not has_inline_marker(node['text']) else None)},size))
    if node.get('parts'):
        for part in node['parts']:
            for i,line in enumerate(part['lines']):
                tx=x+part['x'];anchor='middle' if node.get('text_align')=='center' else 'end' if node.get('text_align')=='right' else 'start'
                if anchor=='middle':tx+=part['w']/2
                elif anchor=='end':tx+=part['w']
                out.append(f'<text class="decision-body" data-point="{node["id"]}" x="{tx}" y="{y+part["y"]+part["font_size"]+i*part["font_size"]*leading}" text-anchor="{anchor}" letter-spacing="{spacing}" xml:space="preserve" font-size="{part["font_size"]}" font-weight="{part.get("weight",550)}" fill="{part.get("color","currentColor")}" font-family="{part_family(part)}">{escape(line)}</text>')
        return ''.join(out)
    anchor='middle' if node.get('text_align')=='center' else 'end' if node.get('text_align')=='right' else 'start';tx=x+node['w']/2 if anchor=='middle' else x+node['w'] if anchor=='end' else x
    for i,(line,offset) in enumerate(line_offsets(node)):
        content=emphasized(line,node,offset,svg=True)
        out.append(f'<text class="decision-body" data-point="{node["id"]}" x="{tx}" y="{y+size+i*size*leading}" text-anchor="{anchor}" letter-spacing="{spacing}" xml:space="preserve" font-size="{size}" font-family="Course,sans-serif" font-weight="550" fill="{escape(node.get("color","currentColor"))}">{content}</text>')
    return ''.join(out)

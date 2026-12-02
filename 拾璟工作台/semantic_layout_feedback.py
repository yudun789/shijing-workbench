"""Explicit project feedback, separate from model outputs and general rules."""
import copy
from PIL import ImageFont
from decision_engine import FONT,digest,wrap_text
from rule_execution import overlap
from course_fonts import active_font,emphasis_count,part_font_role
from text_editing import SpacedFont

def signature(scene):
    return digest({k:scene.get(k) for k in ('id','title','points','figure','start','end')})

def font_at(size,weight=750,role='body'):
    font=ImageFont.truetype(str(active_font(FONT,role)),size)
    try:font.set_variation_by_axes([weight])
    except (AttributeError,ValueError,OSError):pass
    return font

class ParagraphFont(SpacedFont):
    def __init__(self,node,size):
        super().__init__(font_at(size),node.get('letter_spacing',0))
        self.prefix=node.get('emphasis_prefix','')
        if self.prefix and node['text'].startswith(self.prefix) and active_font(FONT,'emphasis')!=active_font(FONT):
            self.emphasis=font_at(size,750,'emphasis')
        else:self.prefix=''

    def getlength_at(self,text,offset):
        count=emphasis_count(text,self.prefix,offset)
        if not count:return self.getlength(text)
        return self.emphasis.getlength(text[:count])+self.font.getlength(text[count:])+len(text)*self.spacing

def part_font(part,spacing):
    return SpacedFont(font_at(part['font_size'],part.get('weight',550),part_font_role(part)),spacing)

def node(old,x,y,w,size,leading=1.3,**extra):
    lines=wrap_text(old['text'],w,ParagraphFont({**old,**extra},size))
    return {**old,'x':x,'y':y,'w':w,'h':len(lines)*size*leading,'lines':lines,'page':0,**extra}

def content_bounds(n, layout):
    """Ink-tight box for node-node overlap. PPT shape boxes are often taller than glyphs."""
    if n.get('parts'):
        parts = n['parts']
        xs = [n['x'] + p['x'] for p in parts]
        ys = [n['y'] + p['y'] for p in parts]
        rights = [n['x'] + p['x'] + p['w'] for p in parts]
        bottoms = [n['y'] + p['y'] + p['h'] for p in parts]
        return {'x': min(xs), 'y': min(ys), 'w': max(rights) - min(xs), 'h': max(bottoms) - min(ys)}
    size = n.get('font_size', layout.get('font_size', 40))
    leading = n.get('line_height', layout.get('line_height', 1.3))
    lines = n.get('lines')
    if not lines:
        raw = n.get('text') or ''
        lines = raw.split('\n') or ['']
    content_h = max(len(lines) * size * leading, size * 0.8)
    content_h = min(float(content_h), float(n['h']))
    # Match SVG/HTML drawing: glyphs start at the top of the node box.
    return {'x': n['x'], 'y': n['y'], 'w': n['w'], 'h': content_h}


def validate_layout(layout,identify=False):
    issues=[];box=layout['box']
    def add(message,*nodes):
        if identify and nodes:
            excerpts=['「'+(n.get('text','').replace('\n',' ').strip()[:18] or '空文字框')+'」' for n in nodes]
            message+='（'+'、'.join(excerpts)+'）'
        issues.append(message)
    for n in layout['nodes']:
        if n['x']<box['x']-.1 or n['y']<box['y']-.1 or n['x']+n['w']>box['x']+box['w']+.1 or n['y']+n['h']>box['y']+box['h']+.1:add('正文超出安全框',n)
        if any(overlap(n,r) for r in layout.get('reserved_regions',[])):add('正文遮挡底板装饰',n)
        if layout.get('image') and overlap(n,layout['image']):add('正文与配图重叠',n)
        from paragraph_markers import geometry
        marker=geometry(n,n.get('font_size',layout['font_size']))
        if marker:
            glyph={'x':n['x']+marker['x'],'y':n['y']+marker['y'],'w':marker['w'],'h':marker['h']}
            if glyph['x']<box['x']-.1 or glyph['y']<box['y']-.1 or glyph['x']+glyph['w']>box['x']+box['w']+.1 or glyph['y']+glyph['h']>box['y']+box['h']+.1:issues.append('分点标识超出安全框')
            if any(overlap(glyph,r) for r in layout.get('reserved_regions',[])) or (layout.get('image') and overlap(glyph,layout['image'])):issues.append('分点标识遮挡图片或底板装饰')
        if n.get('parts'):
            for p in n['parts']:
                if p['x']<0 or p['y']<0 or p['x']+p['w']>n['w']+.1 or p['y']+p['h']>n['h']+.1:issues.append('正文层级区域越界')
                font=part_font(p,n.get('letter_spacing',0))
                if any(font.getlength(s)>p['w']+.1 for s in p['lines']):issues.append('分组正文行宽越界')
        else:
            from body_markup import line_offsets
            font=ParagraphFont(n,n.get('font_size',layout['font_size']))
            if any(font.getlength_at(s,offset)>n['w']+.1 for s,offset in line_offsets(n)):issues.append('正文行宽越界')
    for i,n in enumerate(layout['nodes']):
        for b in layout['nodes'][i+1:]:
            if n.get('page',0)==b.get('page',0) and overlap(content_bounds(n,layout),content_bounds(b,layout)):add('分点文字相互重叠',n,b)
    image=layout.get('image')
    if image and (image['x']<box['x']-.1 or image['y']<box['y']-.1 or image['x']+image['w']>box['x']+box['w']+.1 or image['y']+image['h']>box['y']+box['h']+.1):issues.append('配图超出正文安全框')
    return list(dict.fromkeys(issues))

def apply_feedback(plan,entry):
    result=copy.deepcopy(plan);layout=result['layout'];spec=entry['layout'];kind=spec['type']
    size=spec.get('font_size',layout['font_size']);layout.update(font_size=size,line_height=1.3)
    box=layout['box'];old=layout['nodes'];nodes=[];gap=spec.get('gap',30)
    if kind=='image_text_center':
        iw=spec.get('image_width',830);image={'x':box['x'],'y':box['y'],'w':iw,'h':box['h']}
        x=box['x']+iw+spec.get('column_gap',64);w=box['x']+box['w']-x-12;inset=38 if spec.get('bullets') else 0
        inset=max(inset,32 if plan.get('paragraph_markers_enabled') and len(old)>1 else 0)
        nodes=[node(n,x+inset,0,w-inset,size,marker='dot' if inset else None) for n in old]
        total=sum(n['h'] for n in nodes)+gap*(len(nodes)-1);y=box['y']+(box['h']-total)/2
        for n in nodes:n['y']=y;y+=n['h']+gap
        layout['image']=image
    elif kind=='image_caption':
        iw=spec['image_width'];ih=spec['image_height'];gap=spec.get('gap',42)
        nodes=[node(n,box['x']+80,0,box['w']-160,size,text_align='center') for n in old]
        total=ih+gap+sum(n['h'] for n in nodes)+20*(len(nodes)-1);y=box['y']+(box['h']-total)/2
        layout['image']={'x':box['x']+(box['w']-iw)/2,'y':y,'w':iw,'h':ih};y+=ih+gap
        for n in nodes:n['y']=y;y+=n['h']+20
    elif kind=='bullet_hierarchy':
        zones=[{'x':175,'y':420,'w':780,'h':140},{'x':175,'y':574,'w':605,'h':126}]
        zone_index=0;y=zones[0]['y']
        for n in old:
            while True:
                z=zones[zone_index];candidate=node(n,z['x']+38,y,z['w']-50,size,marker='dot',emphasis_prefix=n['text'].split('：',1)[0]+'：' if '：' in n['text'] else '')
                prefix,sep,detail=n['text'].partition('：')
                if len(candidate['lines'])>1 and sep:
                    if font_at(size).getlength(detail)<=candidate['w']:
                        candidate.update(lines=[prefix+'：',detail],h=2*size*1.3)
                    elif spec.get('secondary_font_size'):
                        ds=spec['secondary_font_size'];width=z['w']-38
                        detail_lines=wrap_text(detail,width,font_at(ds,550));lh=size*1.3;dh=len(detail_lines)*ds*1.3
                        candidate.update(w=width,h=lh+dh,parts=[{'x':0,'y':0,'w':width,'h':lh,'font_size':size,'weight':750,'color':'#0b5881','lines':[prefix+'：']},
                                          {'x':0,'y':lh,'w':width,'h':dh,'font_size':ds,'weight':550,'lines':detail_lines}])
                if y+candidate['h']<=z['y']+z['h']+.1:break
                zone_index+=1
                if zone_index>=len(zones):raise ValueError('分点正文无法完整放入侧板安全框')
                y=zones[zone_index]['y']
            nodes.append(candidate);y+=candidate['h']+20
        layout.update(box=copy.deepcopy(layout['box']),reserved_regions=copy.deepcopy(layout.get('reserved_regions',[])))
    elif kind=='comparison_rows':
        row_height=200;gap=44;y=box['y']+(box['h']-(len(old)*row_height+(len(old)-1)*gap))/2
        for n in old:
            label,sep,body=n['text'].partition('：')
            if not sep:raise ValueError('对照正文缺少标题与解释结构，不能静默拆写')
            label_lines=wrap_text(label,400,font_at(60,750,'emphasis'));body_lines=wrap_text(body,box['w']-470,font_at(52,550))
            lh=len(label_lines)*78;bh=len(body_lines)*67.6
            parts=[{'x':0,'y':(row_height-lh)/2,'w':400,'h':lh,'font_size':60,'weight':750,'color':'#0b5881','lines':label_lines},
                   {'x':470,'y':(row_height-bh)/2,'w':box['w']-470,'h':bh,'font_size':52,'weight':550,'lines':body_lines}]
            nodes.append({**n,'x':box['x'],'y':y,'w':box['w'],'h':row_height,'parts':parts,'page':0});y+=row_height+gap
        layout['decorations']=[{'x':box['x']+435,'y':box['y']+53,'w':3,'h':444,'fill':'#75a9ce'}]
    elif kind=='numbered_steps':
        nodes=[node(n,box['x']+90,0,box['w']-180,size,marker='number') for n in old]
        total=sum(n['h'] for n in nodes)+gap*(len(nodes)-1);y=box['y']+(box['h']-total)/2
        for n in nodes:n['y']=y;y+=n['h']+gap
    else:raise ValueError('未支持的人工正文布局')
    layout.update(nodes=nodes,pages=[[n['id'] for n in nodes]],kind=kind,split_review_required=False,
                  safety_profile='本项目人工反馈修订_2026-10-30',manual_feedback_layout=True)
    from production_visual_profile import layout_for_validation
    layout['issues']=validate_layout(layout_for_validation(result));result['blockers']+=layout['issues']
    result['title_style_locked']=True
    return result

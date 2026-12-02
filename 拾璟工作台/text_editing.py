"""Bounded, local paragraph editing without changing the confirmed font roles."""
import math,re

MIN_PARAGRAPH_GAP=0
MIN_LINE_HEIGHT=1.05

def number(value,low,high,label):
    if isinstance(value,bool):raise ValueError(label+'须为有效数值')
    try:value=float(value)
    except (ValueError,TypeError):raise ValueError(label+'须为有效数值')
    if not math.isfinite(value) or not low<=value<=high:raise ValueError(f'{label}范围为{low}至{high}')
    return value

def targets(plan,ids):
    if not isinstance(ids,list) or not ids or len(ids)>24 or any(type(i) is not int for i in ids) or len(set(ids))!=len(ids):raise ValueError('请选择一至二十四段不重复的正文')
    nodes={n['id']:n for n in (plan.get('layout') or {}).get('nodes',[])}
    if any(i not in nodes for i in ids):raise ValueError('选中文字已变化，请重新选择')
    return [nodes[i] for i in ids]

def _safe_box(plan):
    box=(plan.get('layout') or {}).get('box') or {}
    try:
        x,y,w,h=float(box['x']),float(box['y']),float(box['w']),float(box['h'])
    except (KeyError,TypeError,ValueError):
        return None
    if w<40 or h<40:return None
    return {'x':x,'y':y,'w':w,'h':h}

def group_edit(plan,value):
    nodes=targets(plan,value.get('ids'));op=value.get('operation')
    if len({n.get('page',0) for n in nodes})>1:raise ValueError('请在同一页内移动或对齐段落')
    if op=='move':
        dx=number(value.get('dx',0),-4000,4000,'水平位移');dy=number(value.get('dy',0),-4000,4000,'垂直位移')
        for n in nodes:n['x']+=dx;n['y']+=dy
        return
    safe=_safe_box(plan)
    if op in {'left','center','right','top','middle','bottom'}:
        # Prefer body safe box so horizontal/vertical center visibly moves into the frame.
        if safe:
            left,right=safe['x'],safe['x']+safe['w']
            top,bottom=safe['y'],safe['y']+safe['h']
        else:
            if len(nodes)<2:raise ValueError('对齐需要至少选择两段文字，或先确认正文安全框')
            left=min(n['x'] for n in nodes);right=max(n['x']+n['w'] for n in nodes)
            top=min(n['y'] for n in nodes);bottom=max(n['y']+n['h'] for n in nodes)
        for n in nodes:
            if op=='left':n['x']=left
            elif op=='right':n['x']=right-n['w']
            elif op=='center':n['x']=(left+right-n['w'])/2
            elif op=='top':n['y']=top
            elif op=='bottom':n['y']=bottom-n['h']
            else:n['y']=(top+bottom-n['h'])/2
        return
    if op in {'distribute','gap'}:
        if len(nodes)<2:raise ValueError('对齐或分布需要至少选择两段文字')
        top=min(n['y'] for n in nodes);bottom=max(n['y']+n['h'] for n in nodes)
        ordered=sorted(nodes,key=lambda n:(n['y'],n['x'],n['id']))
        current=(bottom-top-sum(n['h'] for n in nodes))/(len(nodes)-1)
        gap=current if op=='distribute' else number(value['value'],MIN_PARAGRAPH_GAP,300,'段间距') if 'value' in value else current+number(value.get('delta'),-300,300,'段间距改变量')
        if gap<MIN_PARAGRAPH_GAP:raise ValueError('段落高度超过当前分布范围，请先拉开首尾位置')
        y=top
        for n in ordered:n['y']=y;y+=n['h']+gap
        return
    raise ValueError('不支持的段落对齐方式')

def _rewrap_node(plan,n):
    """Refresh lines/height after font or tracking changes."""
    from decision_engine import wrap_text
    from semantic_layout_feedback import ParagraphFont,part_font
    leading=n.get('line_height',plan['layout']['line_height']);spacing=n.get('letter_spacing',0)
    if n.get('parts'):
        y=0
        for part in n['parts']:
            original=part.setdefault('text',''.join(part.get('lines') or []))
            size=part.get('font_size',n.get('font_size',plan['layout']['font_size']))
            part['lines']=wrap_text(original,part['w'],part_font(part,spacing))
            part['h']=len(part['lines'])*size*leading;part['y']=y;y+=part['h']
        n['h']=max(n.get('h',0),y)
        return
    size=n.get('font_size',plan['layout']['font_size'])
    n['lines']=wrap_text(n.get('text',''),n['w'],ParagraphFont(n,size))
    n['h']=len(n['lines'])*size*leading


def style_edit(plan,value):
    nodes=targets(plan,value.get('ids'))
    keys=('letter_spacing','letter_spacing_delta','line_height','line_height_delta','text_align','font_size','font_size_delta','color')
    if not any(k in value for k in keys):raise ValueError('请选择字号、字色、字间距、行距或文字对齐方式')
    for n in nodes:
        if 'letter_spacing' in value or 'letter_spacing_delta' in value:
            v=value['letter_spacing'] if 'letter_spacing' in value else n.get('letter_spacing',0)+number(value['letter_spacing_delta'],-20,20,'字间距改变量')
            n['letter_spacing']=number(v,-2,20,'字间距')
        if 'line_height' in value or 'line_height_delta' in value:
            v=value['line_height'] if 'line_height' in value else n.get('line_height',plan['layout']['line_height'])+number(value['line_height_delta'],-1,1,'行距改变量')
            n['line_height']=number(v,MIN_LINE_HEIGHT,2.2,'行距倍数')
        if 'text_align' in value:
            if value['text_align'] not in {'left','center','right'}:raise ValueError('文字只能左对齐、居中或右对齐')
            n['text_align']=value['text_align']
        if 'font_size' in value or 'font_size_delta' in value:
            base=n.get('font_size',plan['layout']['font_size'])
            v=value['font_size'] if 'font_size' in value else base+number(value['font_size_delta'],-80,80,'字号改变量')
            n['font_size']=int(round(number(v,18,120,'字号')))
            n['manual_font_size']=True
            if n.get('parts'):
                for part in n['parts']:
                    part['font_size']=n['font_size']
        if 'color' in value:
            color=str(value['color']).strip()
            if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
                raise ValueError('文字颜色请填写六位色值，如 #224319')
            n['color']=color
            n['manual_color']=True
            if n.get('parts'):
                for part in n['parts']:
                    part['color']=color
        if any(k in value for k in ('letter_spacing','letter_spacing_delta','line_height','line_height_delta','font_size','font_size_delta')):
            _rewrap_node(plan,n)

class SpacedFont:
    def __init__(self,font,spacing=0):self.font=font;self.spacing=spacing
    def getlength(self,text):return self.font.getlength(text)+len(text)*self.spacing

def pretty_wrap(text,width,font):
    """Soften a one-character automatic tail without crossing explicit newlines."""
    from decision_engine import wrap_text
    out=[];offset=0;measure=getattr(font,'getlength_at',None)
    for paragraph in str(text).split('\n'):
        lines=wrap_text(paragraph,width,font,offset)
        if len(lines)>1 and len(lines[-1])==1 and len(lines[-2])>=5:
            previous,last=lines[-2:];count=max(1,(len(previous)-1)//3)
            while count<len(previous)-2 and previous[-count] in '，。、；：！？）】》':count+=1
            tail=previous[-count:]+last
            tail_offset=offset+sum(map(len,lines))-len(tail)
            if (measure(tail,tail_offset) if measure else font.getlength(tail))<=width:
                lines[-2:]=[previous[:-count],previous[-count:]+last]
        out.extend(lines)
        offset+=len(paragraph)+1
    return out

def paragraph_instruction(text,scene,selected_ids=None):
    """Return a finite edit, never arbitrary executable model output."""
    text=str(text).strip()
    def chinese_number(value):
        digits={'零':0,'〇':0,'一':1,'二':2,'两':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9}
        integer,_,fraction=value.partition('点');total=0;current=0
        for c in integer:
            if c in digits:current=digits[c]
            else:total+=(current or 1)*{'十':10,'百':100}[c];current=0
        result=str(total+current)
        if fraction:result+='.'+''.join(str(digits[c]) for c in fraction)
        return result
    text=re.sub(r'[零〇一二两三四五六七八九十百]+(?:点[零〇一二三四五六七八九]+)?(?=\s*(?:像素|倍))',lambda m:chinese_number(m[0]),text)
    text=re.sub(r'(?<=第)[零〇一二两三四五六七八九十百]+(?=\s*(?:项|条|段))',lambda m:chinese_number(m[0]),text)
    plan=scene['plan'];nodes=(plan.get('layout') or {}).get('nodes',[])
    ids=selected_ids if selected_ids else [n['id'] for n in nodes if n.get('page',0)==0]
    match=re.search(r'第\s*([\d、，,和及\s]+)\s*(?:项|条|段)',text)
    if match:ids=[int(i)-1 for i in re.findall(r'\d+',match[1])]
    elif '第' in text:raise ValueError('未识别出段落序号，请写明“第2段”或先选择文字')
    if any(k in text for k in ('字号','字体大小','文字大小')):
        targets(plan,ids)
        amount=re.search(r'(-?\d+(?:\.\d+)?)\s*(?:像素|px|磅|号)?',text,re.I)
        absolute=bool(re.search(r'设为|设置为|改为|调整为',text)) or bool(amount and not re.search(r'增加|减少|加大|减小|调大|调小|大一点|小一点|放大|缩小',text))
        decrease=bool(re.search(r'减少|减小|调小|小一点|缩小',text))
        value=float(amount[1]) if amount else 4
        if absolute:return {'text_style':{'ids':ids,'font_size':value}}
        if decrease:value=-abs(value)
        return {'text_style':{'ids':ids,'font_size_delta':value}}
    if any(k in text for k in ('字间距','字距','行间距','行距','段落间距','段间距')):
        targets(plan,ids)
        field='letter_spacing' if '字间距' in text or '字距' in text else 'line_height' if '行距' in text or '行间距' in text else 'gap'
        default=1 if field=='letter_spacing' else .1 if field=='line_height' else 8
        amount=re.search(r'(-?\d+(?:\.\d+)?)\s*(?:像素|px|倍)',text,re.I)
        absolute=bool(re.search(r'设为|设置为|改为|调整为',text)) or bool(amount and not re.search(r'增加|减少|加大|减小|调大|调小|大一点|小一点|缩小|扩大|加宽',text))
        decrease=bool(re.search(r'减少|减小|调小|小一点|紧一点|缩小|变窄',text))
        if not absolute and not amount and not re.search(r'增加|加大|调大|大一点|宽一点|疏一点|拉开|减少|减小|调小|小一点|紧一点|缩小|变窄',text):raise ValueError('请说明间距要增大、减小，或设置为多少')
        value=float(amount[1]) if amount else default
        if not absolute and decrease:value=-abs(value)
        if field=='gap':return {'group':{'ids':ids,'operation':'gap','value' if absolute else 'delta':value}}
        return {'text_style':{'ids':ids,field if absolute else field+'_delta':value}}
    if '间距' in text:raise ValueError('请说明是“字间距”“行距”还是“段间距”')
    for phrase,operation in [('左对齐','left'),('右对齐','right'),('水平居中','center'),('顶部对齐','top'),('底部对齐','bottom'),('垂直居中','middle'),('等距分布','distribute'),('均匀分布','distribute')]:
        if phrase in text:return {'group':{'ids':ids,'operation':operation}}
    move=re.search(r'(上移|下移|左移|右移|向上(?:移动|移)?|向下(?:移动|移)?|向左(?:移动|移)?|向右(?:移动|移)?)\s*(\d+(?:\.\d+)?)?',text)
    if move:
        distance=float(move[2]) if move[2] else 10;direction=move[1]
        axis='dx' if '左' in direction or '右' in direction else 'dy';sign=-1 if '左' in direction or '上' in direction else 1
        return {'group':{'ids':ids,'operation':'move',axis:distance*sign}}
    return None

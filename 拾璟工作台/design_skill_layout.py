"""Editable candidates. Model selects topology; fonts, content and geometry stay owned."""
import copy,math
from PIL import Image
from decision_engine import wrap_text
from semantic_layout_feedback import ParagraphFont,part_font,validate_layout
from text_editing import pretty_wrap
from design_skill_contract import NAMES

def allowed(plan):
    if plan.get('figure_typography'):return []
    if plan.get('layout',{}).get('image'):return ['image_left','image_right','image_top']
    names=['stack']
    count=len(plan['layout']['nodes'])
    if count>=2:names+=['columns']
    if count>=3:names+=['focus']
    facts=plan.get('features',{})
    if facts.get('needs_comparison') or facts.get('relation')=='comparison':names+=['comparison']
    if facts.get('needs_process') or facts.get('relation')=='sequence':names+=['steps']
    return names

def size_node(node,width):
    n=copy.deepcopy(node);n['w']=width;n['line_height']=n.get('line_height',1.3);leading=n['line_height'];spacing=n.get('letter_spacing',0)
    if width<80:raise ValueError('正文栏宽不足')
    if n.get('parts'):
        y=0
        for part in n['parts']:
            original=part.setdefault('text',''.join(part['lines']));part.update(x=0,y=y,w=width)
            part['lines']=pretty_wrap(original,width,part_font(part,spacing));part['h']=len(part['lines'])*part['font_size']*leading;y+=part['h']
        n['h']=y
    else:
        n['lines']=pretty_wrap(n['text'],width,ParagraphFont(n,n['font_size']));n['h']=len(n['lines'])*n['font_size']*leading
    return n

def candidate(d,l,scene,name):
    if name not in allowed(scene['plan']):raise ValueError('该布局不适合本段内容')
    trial=copy.deepcopy(scene);p=trial['plan'];layout=p['layout'];box=layout['box'];source=layout['nodes'];layout['decorations']=[];layout['kind']='skill_'+name;layout['pages']=[[]];layout['split_review_required']=False
    layout['typography_polish']=True
    p['blockers']=[b for b in p.get('blockers',[]) if b!='正文需要分页或提炼，请调整后审核']
    gutter=lambda n:46 if n.get('marker')=='number' else 32 if n.get('marker') else 0
    pad=16 if p['mode']=='side' else 28;gap=24 if p['mode']=='side' else 40
    left=box['x']+pad;top=box['y']+12;width=box['w']-pad*2;height=box['h']-24;placed={}
    def build(index,x,w):
        old=source[index];n=size_node(old,w-gutter(old));n.update(x=x+gutter(old),y=top,page=0);return n
    def flow(indexes,x,w,y=top,space=gap):
        out=[]
        for index in indexes:
            n=build(index,x,w);n['y']=y;y+=n['h']+space;placed[index]=n;out.append(n)
        return y-space,out
    count=len(source)
    if name=='stack':
        _,nodes=flow(range(count),left,width,space=gap)
        # Hanging details in one visual group remain close; groups have room.
        if p['mode']=='side':
            for index,n in enumerate(nodes):
                if n['y']+n['h']>560 and n['x']+n['w']>780:
                    resized=build(index,left,min(width,590));resized['y']=max(n['y'],574)
                    if index:resized['y']=max(resized['y'],placed[index-1]['y']+placed[index-1]['h']+16)
                    placed[index]=resized
    elif name in {'columns','comparison'}:
        usew=min(width,590) if p['mode']=='side' else width;colw=(usew-gap)/2
        if name=='comparison':
            y=top
            for i in range(0,count,2):
                row=[]
                for j in range(i,min(count,i+2)):
                    n=build(j,left+(j-i)*(colw+gap),colw);n['y']=y;placed[j]=n;row.append(n)
                y+=max(n['h'] for n in row)+gap
        else:
            # Keep source reading order down the first column, then the second.
            candidates=[]
            for cut in range(1,count):
                heights=[sum(build(i,left,colw)['h'] for i in ids)+gap*max(0,len(ids)-1) for ids in (range(cut),range(cut,count))]
                candidates.append((max(heights)+abs(heights[0]-heights[1])*.2,cut))
            cut=min(candidates)[1];flow(range(cut),left,colw);flow(range(cut,count),left+colw+gap,colw)
        if p['mode']=='full':layout['decorations']=[{'x':left+colw+gap/2,'y':top,'w':1,'h':min(height,max(n['y']+n['h'] for n in placed.values())-top),'fill':'#b9d3e5'}]
    elif name=='focus':
        first=build(0,left,width);placed[0]=first;y=top+first['h']+gap*1.5
        usew=min(width,590) if p['mode']=='side' else width;colw=(usew-gap)/2;cut=1+math.ceil((count-1)/2)
        flow(range(1,cut),left,colw,y);flow(range(cut,count),left+colw+gap,colw,y)
        layout['decorations']=[{'x':left,'y':y-gap*.75,'w':usew,'h':1,'fill':'#b9d3e5'}]
    elif name=='steps':
        cols=2 if p['mode']=='side' else min(3,count);usew=min(width,590) if p['mode']=='side' else width;colw=(usew-gap*(cols-1))/cols;y=top
        for start in range(0,count,cols):
            row=[]
            for i in range(start,min(start+cols,count)):
                n=build(i,left+(i-start)*(colw+gap),colw);n['y']=y;placed[i]=n;row.append(n)
            y+=max(n['h'] for n in row)+gap
    else:
        aspect=1.6
        try:
            with Image.open(p.get('figure_path','')) as im:aspect=im.width/im.height
        except (OSError,ValueError,TypeError,AttributeError,ZeroDivisionError):
            old=layout['image'];aspect=old['w']/max(1,old['h'])
        def fit(x,y,w,h):
            ih=min(h,w/aspect);iw=ih*aspect;return {'x':x+(w-iw)/2,'y':y+(h-ih)/2,'w':iw,'h':ih}
        if name=='image_top':
            copyw=min(width,590) if p['mode']=='side' else width;measured=[build(i,left,copyw) for i in range(count)];textheight=sum(n['h'] for n in measured)+gap*max(0,count-1);imageheight=height-textheight-gap
            if imageheight<90:raise ValueError('图上文下的图片高度不足')
            layout['image']=fit(left,top,width,imageheight);flow(range(count),left,copyw,top+imageheight+gap)
        else:
            imagew=width*(.42 if p['mode']=='full' else .40);copyw=width-imagew-gap;imagex=left if name=='image_left' else left+copyw+gap;copyx=left+imagew+gap if name=='image_left' else left
            measured=[build(i,copyx,copyw) for i in range(count)];textheight=sum(n['h'] for n in measured)+gap*max(0,count-1)
            layout['image']=fit(imagex,top,imagew,height*.88);flow(range(count),copyx,copyw,top+max(0,(height-textheight)/2))
    layout['nodes']=[placed[i] for i in range(count)];layout['pages']=[[n['id'] for n in layout['nodes']]]
    # Prefix emphasis reuses supplied labels; no generated text is inserted.
    for n in layout['nodes']:
        if not n.get('parts') and not n.get('emphasis_prefix'):
            for mark in ('：',':'):
                at=n['text'].find(mark)
                if 0<at<=12:n['emphasis_prefix']=n['text'][:at+1];break
    from production_pipeline import typography_plan
    trial['plan']=typography_plan(p,d['typography'])
    from project_layout_rules import generation_rules
    generation_rules(d,l,trial)
    return trial

def hard_issues(d,before,trial):
    p=trial['plan'];old=before['plan'];errors=[]
    if p['scene']!=old['scene'] or p['mode']!=old['mode'] or p.get('title_font_size')!=old.get('title_font_size'):errors.append('标题、内容或模式发生变化')
    for a,b in zip(old['layout']['nodes'],p['layout']['nodes']):
        if a['id']!=b['id'] or a['text']!=b['text'] or a['font_size']!=b['font_size']:errors.append('正文或字号发生变化')
        if [(x['font_size'],x.get('text',''.join(x['lines']))) for x in a.get('parts') or []]!=[(x['font_size'],x.get('text',''.join(x['lines']))) for x in b.get('parts') or []]:errors.append('正文层级内容或字号发生变化')
    if len(old['layout']['nodes'])!=len(p['layout']['nodes']):errors.append('正文分点数量变化')
    if bool(old['layout'].get('image'))!=bool(p['layout'].get('image')):errors.append('配图丢失')
    from production_visual_profile import layout_for_validation
    errors+=validate_layout(layout_for_validation(p,d))
    from production_pipeline import validate_scene
    errors += [e for e in validate_scene(d,trial) if '标题区域重叠' in e or '字号' in e or '分页' in e]
    if len(p['layout'].get('pages',[]))!=1:errors.append('候选没有完整展示全部正文')
    return list(dict.fromkeys(errors))

def geometry_score(trial):
    layout=trial['plan']['layout'];nodes=layout['nodes'];box=layout['box']
    extent=(max(n['x']+n['w'] for n in nodes)-min(n['x'] for n in nodes))*(max(n['y']+n['h'] for n in nodes)-min(n['y'] for n in nodes))
    ratio=extent/max(1,box['w']*box['h']);score=90-max(0,.35-ratio)*35
    score-=sum(2 for n in nodes if len(n.get('lines',[]))>1 and len(n['lines'][-1])==1)
    return round(score,2)

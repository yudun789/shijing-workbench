"""Replace the interchange stills with original Premiere graphics and sample transitions."""
import base64
import copy
import gzip
import hashlib
import math
from collections import Counter
import struct
import uuid
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image, ImageFont

SECOND = 254016000000
SUPPORTED_FPS = (25, 30)
FRAME = SECOND // 30


def validate_fps(fps):
    if type(fps) is not int or fps not in SUPPORTED_FPS:
        raise ValueError('目标帧率仅支持 25 或 30 fps')
    return fps


def frame_ticks(fps=30):
    return SECOND // validate_fps(fps)


def resolve_project_fps(project, *, explicit_fps=None, require_confirmed=False, explicit_confirmed=None):
    if explicit_fps is not None:
        fps=validate_fps(explicit_fps)
        if require_confirmed and explicit_confirmed is not True:
            raise ValueError('生成 Premiere 工程前请明确确认本次目标帧率（25 或 30 fps）')
        return fps
    output=(project or {}).get('output') or {}
    fps=output.get('fps')
    if require_confirmed:
        if fps is None or output.get('fps_confirmed') is not True:
            raise ValueError('生成 Premiere 工程前请先确认本次目标帧率（25 或 30 fps）')
        return validate_fps(fps)
    return validate_fps(fps) if fps is not None else 30
CHAIN = 'ClipTrackItem/ComponentOwner/Components'
CLIP_ITEMS = 'ClipTrack/ClipItems/TrackItems/TrackItem'
TEMPLATE = Path(__file__).with_name('tools')/'premiere-mcp'/'native-graphics.xml.gz'
MOTION_TEMPLATE = TEMPLATE.with_name('native-transitions.xml.gz')
SHAPE_TEMPLATE = TEMPLATE.with_name('native-shape.xml.gz')
YELLOW_LABEL = 'BE.Prefs.LabelColors.15'


def read_project(path):
    return ET.fromstring(gzip.decompress(Path(path).read_bytes()))


def index(root):
    return {node.get(key):node for node in root for key in ('ObjectID','ObjectUID') if node.get(key)}


def ref(node):
    return node.get('ObjectRef') or node.get('ObjectURef')


def sample_motion(path, fps=30):
    frame_step=frame_ticks(fps)
    """Find editable one-sided video transitions attached to sample clips."""
    try:
        root=read_project(path)
    except (OSError,ET.ParseError) as exc:
        raise ValueError('无法读取样片 Premiere 工程，请上传 Premiere 保存的 .prproj') from exc
    objects=index(root)
    entries={}
    found=[]
    owners={}
    for sequence in root.findall('Sequence'):
        for link in sequence.findall('TrackGroups/TrackGroup/Second'):
            tracks=objects.get(ref(link))
            if tracks is None or tracks.tag!='VideoTrackGroup':
                continue
            ticks=int(tracks.findtext('TrackGroup/FrameRate','0'))
            for index_,track_link in enumerate(tracks.findall('TrackGroup/Tracks/Track')):
                track=objects.get(ref(track_link))
                if track is not None:
                    for item in track.findall(CLIP_ITEMS):
                        owners[ref(item)]=(sequence.get('ObjectUID') or sequence.get('ObjectID'),track_link.get('Index',str(index_)),ticks)
    for node in root.findall('VideoClipTrackItem'):
        clip=node.find('ClipTrackItem')
        if clip is None:
            continue
        clip_id=node.get('ObjectID')
        seq,track,step=owners.get(clip_id,(None,None,None))
        link=clip.find('SubClip')
        if link is None or ref(link) not in objects:
            continue
        name=objects[ref(link)].findtext('Name','')
        group=('namebar' if '人名条' in name else 'side' if '侧板' in name or '小标题' in name else
               'graphic' if name.startswith(('图形','文字')) else
               'picture' if Path(name).suffix.lower() in {'.png','.jpg','.jpeg','.webp','.bmp'} else None)
        for edge,tag in (('head','HeadTransition'),('tail','TailTransition')):
            node=clip.find(tag)
            if node is None or ref(node) not in objects:
                continue
            transition=objects[ref(node)]
            if transition.tag!='VideoTransitionTrackItem':
                continue
            item=transition.find('TransitionTrackItem')
            if item is None or item.findtext('HasIncomingClip')!=str(edge=='head').lower() or item.findtext('HasOutgoingClip')!=str(edge=='tail').lower():
                continue
            effect=transition.findtext('.//MatchName')
            if not effect:
                continue
            ticks=[item.findtext('TrackItem/'+key) for key in ('Start','End')]
            if None in ticks:
                continue
            duration=int(ticks[1])-int(ticks[0])
            if duration<=0:
                continue
            frames=round(duration/frame_step)
            key=(group or 'video',edge)
            selected=seq is not None and key not in entries and frames>0
            if selected:
                entries[key]=(transition,frames)
            found.append({'source':'pr_project','material':name,'edge':edge,'group':key[0],
                          'effect':effect,'ticks':duration,'frames':round(duration/step) if step else None,
                          'output_frames':frames,'selected':selected,'sequence':seq,'track_index':track,
                          'clip_id':clip_id,'transition_id':transition.get('ObjectID')})
    return objects,entries,found


def inspect_sample_motion(path, fps=30):
    _,_,observations=sample_motion(path, fps=fps)
    return observations


def inspect_sample_namebar(path, *, fps=30):
    """Locate a sample namebar and keep measured geometry distinct from fallback gaps."""
    from sample_pr_evidence import inspect_project
    from sample_pr_instances import flatten
    analysis=inspect_project(path,inventory={'status':'offline','catalogs':{}})
    components=analysis['components']
    root=read_project(path);objects=index(root)
    matches=[(sequence,layer) for sequence in analysis['sequences'] for layer in sequence['layers']
             if '人名条' in (layer.get('name') or '') or 'namebar' in (layer.get('name') or '').casefold()]
    empty={'schema':1,'source':'fallback','observed':False,'bar_box':None,'duration_seconds':None,
           'appearances':[],'entry_motion':{'kind':'cut','source':'fallback'},
           'exit_motion':{'kind':'cut','source':'fallback'},'text_slots':[]}
    if not matches:return empty
    sequence,layer=matches[0]
    span=layer['span'];duration=span[1]-span[0] if None not in span else None
    def linked(parent,path):
        node=parent.find(path) if parent is not None else None
        return objects.get(ref(node)) if node is not None else None
    clip=objects.get(layer['id'])
    sub=linked(clip,'ClipTrackItem/SubClip')
    source_clip=linked(sub,'Clip')
    media_source=linked(source_clip,'Clip/Source')
    media=linked(media_source,'MediaSource/Media')
    video=linked(media,'VideoStream')
    def rect(value):
        try:
            numbers=[float(v) for v in value.split(',')]
            return numbers if len(numbers)==4 else None
        except (AttributeError,ValueError):return None
    media_rect=rect(video.findtext('FrameRect')) if video is not None else None
    seq_rect=rect(sequence.get('frame_rect')) or [0,0,1920,1080]
    transforms=[components[key]['transform'] for key in flatten(layer['components'],components)
                if components[key]['match_name']=='AE.ADBE Motion' and components[key].get('transform')]
    transform=transforms[0] if transforms else {}
    values={key:row.get('initial') for key,row in transform.items()}
    box=None
    if media_rect and values.get('position') and values.get('scale') is not None:
        mw,mh=media_rect[2]-media_rect[0],media_rect[3]-media_rect[1]
        sw,sh=seq_rect[2]-seq_rect[0],seq_rect[3]-seq_rect[1]
        scale=values['scale']/100
        hscale=(values.get('horizontal_scale') or 100)/100
        anchor=values.get('anchor') or [.5,.5]
        w,h=mw*scale*hscale*1920/sw,mh*scale*1080/sh
        x,y=values['position'][0]*1920-anchor[0]*w,values['position'][1]*1080-anchor[1]*h
        box={'x':round(x,3),'y':round(y,3),'w':round(w,3),'h':round(h,3),'source':'pr_project'}
    transitions={(row['id'],row['phase']):row for row in analysis['instances']['transitions']}
    def edge(phase):
        key='head' if phase=='entry' else 'tail'
        ref_id=layer.get('transition_refs',{}).get(key)
        item=transitions.get((ref_id,phase))
        if item:
            ticks=round((item['span'][1]-item['span'][0])*SECOND)
            return {'kind':'track_transition','match_name':item['match_name'],'duration_ticks':ticks,
                    'frames':round(ticks/frame_ticks(fps)),'transition_id':ref_id,'source':'pr_project'}
        for component_id in flatten(layer['components'],components):
            part=components[component_id]
            if part['match_name'] not in {'AE.ADBE Motion','AE.ADBE Opacity'}:continue
            for param in part['parameters']:
                keys=[row for row in param.get('keyframes',[]) if 'ticks' in row]
                if len(keys)<2:continue
                keys.sort(key=lambda row:row['ticks'])
                local=[row['ticks']-round((layer.get('media_in_seconds') or 0)*SECOND) for row in keys]
                total=round(duration*SECOND) if duration else 0
                both=total>0 and local[0]<=frame_ticks(fps) and total-local[-1]<=frame_ticks(fps) and len(keys)>=4
                if phase=='entry' and local[0]<=frame_ticks(fps):
                    selected=keys[:2] if both else keys
                    return {'kind':'keyframes','match_name':part['match_name'],'component_id':component_id,
                            'parameter_id':param.get('parameter_id'),'keys':selected,'source':'pr_project'}
                if phase=='exit' and total>0 and total-local[-1]<=frame_ticks(fps):
                    selected=keys[-2:] if both else keys
                    return {'kind':'keyframes','match_name':part['match_name'],'component_id':component_id,
                            'parameter_id':param.get('parameter_id'),'keys':selected,'source':'pr_project'}
        if video is not None and (video.findtext('AlphaType') in {'1','2'} or (video.findtext('HasAlpha') or '').lower()=='true'):
            return {'kind':'video_alpha','source':'pr_project'}
        return {'kind':'cut','source':'pr_project'}
    appearances=['opening' if row[1]['span'][0]==min(x[1]['span'][0] for x in matches) else 'closing'
                 for row in matches if None not in row[1]['span']]
    text_slots=[]
    if box and duration:
        bar_track=int(layer['track'][1:])
        for candidate in sequence['layers']:
            if candidate is layer or None in candidate['span'] or not candidate['track'].startswith('V') or int(candidate['track'][1:])<=bar_track:
                continue
            if candidate['span'][1]<=span[0] or candidate['span'][0]>=span[1]:continue
            for key in flatten(candidate['components'],components):
                part=components[key]
                if part['match_name']!='AE.ADBE Text' or not part.get('text'):continue
                data=part['text'];run=next(iter(data['runs']),{})
                text_slots.append({'role':'name' if not text_slots else 'detail','text':run.get('text'),
                                   'size':run.get('size'),'color':run.get('color'),'font':run.get('font'),
                                   'observed':True,'source':'pr_project'})
    return {'schema':1,'source':'pr_project' if box else 'fallback','observed':bool(box),
            'sequence_id':sequence['id'],'clip_id':layer['id'],'track':layer['track'],
            'bar_box':box,'transform':values,'media_size':[media_rect[2]-media_rect[0],media_rect[3]-media_rect[1]] if media_rect else None,
            'duration_seconds':duration,'appearances':sorted(set(appearances)),
            'entry_motion':edge('entry'),'exit_motion':edge('exit'),'text_slots':text_slots}


def compatible_sample_edge(edges,group,edge):
    direct=edges.get((group,edge))
    if direct:
        return direct
    other_group={('graphic','tail'):'picture',('side','tail'):'namebar',('namebar','head'):'side'}.get((group,edge))
    donor=edges.get((other_group,edge)) if other_group else None
    opposite=edges.get((group,'tail' if edge=='head' else 'head'))
    if donor and opposite and donor[1]==opposite[1] and donor[0].findtext('.//MatchName')==opposite[0].findtext('.//MatchName'):
        return donor
    if group=='picture' and ('picture','head') not in edges and ('picture','tail') not in edges:
        return edges.get(('graphic',edge))
    return None


def reveal_offset_frames(cue,head):
    """Start an entrance early enough to finish when the spoken cue begins."""
    return max(0,cue-(head[1] if head else 0)) if cue>0 else 0


def sample_motion_group(layer):
    from production_layered_design import source_role

    source=source_role(layer.get('source'))
    if layer.get('namebar_role') in {'bar','text'} or source in {'namebar','teacher_namebar'}:
        return 'namebar'
    if source=='side':
        return source
    if layer['kind'] in {'text','rect'} or (layer.get('decoration') and layer.get('cue_with')):
        return 'graphic'
    if layer['kind']=='image' and source not in {'full','background','transition'}:
        return 'picture'
    return None


def write_namebar_keyframes(graphics,clip,motion,start,end,edge,reference_sources=None):
    """Copy measured first/last curve onto the matching native component in media time."""
    objects=index(graphics.root)
    chain=objects[ref(clip.find(CHAIN))]
    target=None;target_component=None
    source_id=motion.get('parameter_id')
    source_match=motion.get('match_name')
    allowed=({source_match,'AE.ADBE Graphic Group'} if source_match=='AE.ADBE Motion'
             else {source_match} if source_match
             else {'AE.ADBE Motion','AE.ADBE Graphic Group','AE.ADBE Opacity'})
    def find_target():
        for link in chain.findall('ComponentChain/Components/Component'):
            component=objects[ref(link)]
            match=component.findtext('MatchName')
            if match not in allowed:continue
            for param_link in component.findall('Component/Params/Param'):
                param=objects[ref(param_link)]
                if param.findtext('ParameterID')==source_id:
                    return param,component
        return None,None
    target,target_component=find_target()
    if target is None and reference_sources and motion.get('component_id') in reference_sources:
        donor=reference_sources[motion['component_id']]
        cloned=graphics.clone(donor,{},reference_sources)
        objects=index(graphics.root)
        for param_link in cloned.findall('Component/Params/Param'):
            param=objects[ref(param_link)]
            old_keys=param.find('Keyframes')
            if old_keys is not None:param.remove(old_keys)
            varying=param.find('IsTimeVarying')
            if varying is not None:varying.text='false'
        if cloned.findtext('MatchName')=='AE.ADBE Motion' and chain.find('DefaultMotion') is not None:
            chain.remove(chain.find('DefaultMotion'))
        if cloned.findtext('MatchName')=='AE.ADBE Opacity' and chain.find('DefaultOpacity') is not None:
            chain.remove(chain.find('DefaultOpacity'))
        items=chain.find('ComponentChain/Components')
        if items is None:items=ET.SubElement(chain.find('ComponentChain'),'Components',{'Version':'1'})
        ET.SubElement(items,'Component',{'Index':str(len(items)),'ObjectRef':cloned.get('ObjectID')})
        target,target_component=find_target()
    if target is None:raise ValueError('人名条目标片段缺少与样片关键帧匹配的原生参数')
    keys=motion.get('keys') or []
    if len(keys)<2:raise ValueError('样片人名条关键帧不足')
    first,last=keys[0]['ticks'],keys[-1]['ticks']
    span=last-first
    if span<=0 or span>end-start:raise ValueError('人名条关键帧超出目标片段')
    sub=objects[ref(clip.find('ClipTrackItem/SubClip'))]
    source_clip=objects[ref(sub.find('Clip'))]
    media_in=int(source_clip.findtext('Clip/InPoint','0'))
    first_out=media_in+(0 if edge=='head' else end-start-span)
    initial=(target.findtext('StartKeyframe') or '').split(',')
    original=keys[0]['value']
    base=initial[1] if len(initial)>1 else original
    records=[]
    for key in keys:
        value=key['value']
        if source_id=='1' and source_match!='AE.ADBE Opacity' and ':' in value and ':' in original and ':' in base:
            values=[float(v) for v in value.split(':')]
            origin=[float(v) for v in original.split(':')]
            baseline=[float(v) for v in base.split(':')]
            if len(values)==len(origin)==len(baseline):value=':'.join(format(a+b-c,'.17g') for a,b,c in zip(values,baseline,origin))
        tick=first_out+round((key['ticks']-first)/graphics.frame)*graphics.frame
        records.append(','.join([str(tick),value,key['interpolation_code'],*key.get('curve_fields',[])]))
    keyframes=target.find('Keyframes')
    if keyframes is None:keyframes=ET.SubElement(target,'Keyframes')
    merged={}
    for existing in (keyframes.text or '').strip(';').split(';'):
        if existing and ',' in existing:
            try:merged[int(existing.split(',',1)[0])]=existing
            except ValueError:pass
    for record in records:
        merged[int(record.split(',',1)[0])]=record
    keyframes.text=';'.join(merged[tick] for tick in sorted(merged))+';'
    varying=target.find('IsTimeVarying')
    if varying is None:varying=ET.SubElement(target,'IsTimeVarying')
    varying.text='true'
    return {'parameter_id':source_id,'match_name':target_component.findtext('MatchName'),
            'keyframes':records,'component_id':target_component.get('ObjectID')}


def write_project(path, root):
    path=Path(path)
    temporary=path.with_suffix('.pending')
    xml=ET.tostring(root,encoding='utf-8',xml_declaration=True).replace(b'\r',b'&#13;')
    temporary.write_bytes(gzip.compress(xml,mtime=0))
    temporary.replace(path)


def cue_layers(lesson, *, fps=30):
    """Per-layer offsets on the chosen frame grid, relative to the approved rough cut."""
    validate_fps(fps)
    from rule_execution import anchor_layout_nodes

    result={}
    for scene in lesson['scenes']:
        plan=scene['plan']
        interval=plan['scene']
        layers=plan['layers']
        text=[layer for layer in layers if layer['kind']=='text' and layer['role'] in {'body','label'}]
        words=lesson.get('words') or []
        timing=anchor_layout_nodes(interval,words,text,fps=fps) if text and words else {'items':[]}
        cues={row['point_id']:(round(row['reveal_at']*fps),row['status'])
              for row in timing['items'] if row['reveal_at'] is not None}
        for layer in layers:
            if 'reveal_at' in layer and not layer.get('cue_with'):
                cues[layer['id']]=(round(layer['reveal_at']*fps),'explicit')
            elif (layer['kind']=='image' and not layer.get('decoration') and
                  (layer['source'].startswith('ppt:') or layer['source']=='figure')):
                # An attached caption is evidence for the image cue. Background and decorative panels stay put.
                captions=[t for t in text if t['role']=='label' and
                          0<=t['y']-(layer['y']+layer['h'])<=100 and
                          abs(t['x']+t['w']/2-layer['x']-layer['w']/2)<=120]
                if captions:
                    row=cues.get(min(captions,key=lambda t:t['y'])['id'])
                    if row and row[0]:
                        cues[layer['id']]=(row[0],'caption')
        bind_shape_cues(layers,cues)
        result[scene['id']]=cues
    return result


def shape_text_layers(shape,text):
    """Find the text on a card or the content immediately following a separator."""
    if shape.get('cue_with'):
        return [t for t in text if t['id'] in shape['cue_with']],False
    x,y,w,h=(shape[key] for key in ('x','y','w','h'))
    if h<=12 and w>=8*h:
        along,cross,span,depth='x','y','w','h'
    elif w<=12 and h>=8*w:
        along,cross,span,depth='y','x','h','w'
    else:
        return [t for t in text if x<=t['x']+t['w']/2<=x+w and y<=t['y']+t['h']/2<=y+h],False
    edge=shape[cross]+shape[depth]

    def overlap(t):
        return min(shape[along]+shape[span],t[along]+t[span])-max(shape[along],t[along])

    nearby=[t for t in text if overlap(t)>=min(shape[span],t[span])*.45 and
            -8<=t[cross]-edge<=max(100,t.get('size',0)*2)]
    return sorted(nearby,key=lambda t:(max(0,t[cross]-edge),-overlap(t)))[:1],True


def bind_shape_cues(layers,cues):
    text=[t for t in layers if t['kind']=='text']
    shapes=sorted((layer for layer in layers if layer['kind']=='rect' or
                   (layer['kind']=='image' and layer.get('decoration') and layer.get('cue_with'))),
                  key=lambda layer:layer['w']*layer['h'])
    claimed=set()
    groups=[]
    separators=[]
    for shape in shapes:
        members,separator=shape_text_layers(shape,text)
        if separator:
            separators.append((shape,members))
            continue
        members={t['id'] for t in members}
        if not shape.get('cue_with'):
            members-=claimed
            claimed.update(members)
        if members:
            group={shape['id'],*members}
            overlapping=[existing for existing in groups if existing&group]
            for existing in overlapping:
                group.update(existing)
                groups.remove(existing)
            groups.append(group)
    for group in groups:
        anchor=min((cues[t][0] for t in group if t in cues),default=0)
        cues.update(dict.fromkeys(group,(anchor,'text_card')))
    for shape,members in separators:
        if members:
            offset=cues.get(members[0]['id'],(0,''))[0]
            cues[shape['id']]=(offset,'following_text')


def replace_payload(payload,blob):
    payload.text=base64.b64encode(blob).decode('ascii')
    h=hashlib.sha256(blob).hexdigest()
    payload.set('BinaryHash',f'{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:24]}{len(blob)+12:08x}')


def add_string(blob, pointer, value):
    offset=len(blob)
    blob.extend(struct.pack('<I',len(value))+value+bytes(4-len(value)%4))
    struct.pack_into('<I',blob,pointer,offset-pointer)


def style(param, layer, font_name=None):
    """Replace only text, font, fill and scale fields in an Adobe-authored text payload."""
    aligned=layer['align']!='left'
    payload=param.find('StartKeyframeValue')
    blob=bytearray(base64.b64decode(payload.text))
    size=len(blob)-44
    if len(blob)!=(376 if aligned else 400) or blob[8:12]!=b'\x44\x33\x22\x11' or blob[-3:]!=b'\x3b\x7c\xd8':
        raise ValueError('本机 Premiere 原生文字母版不适用')
    # The style-list vector and text string are separate relative pointers.
    text_mark='从理论到工程' if aligned else '用试验把理论知识\r落实到工程实践'
    font_mark=b'YouSheBiaoTiHei'
    def string_pointer(marker):
        at=blob.index(marker)-4
        return next(i for i in range(12,len(blob),4) if i+struct.unpack_from('<I',blob,i)[0]==at)
    text_pointer=string_pointer(text_mark.encode())
    font_pointer=string_pointer(font_mark)
    blob[-3:]=bytes.fromhex(layer['color'][1:])
    struct.pack_into('<f',blob,size,float(layer['size']))
    if layer['align']=='right':
        struct.pack_into('<I',blob,152,1)
    if not font_name:
        raise ValueError('原生文字缺少项目字体内部名称')
    font=font_name
    add_string(blob,font_pointer,font.encode('ascii'))
    add_string(blob,text_pointer,layer['text'].replace('\n','\r').encode())
    struct.pack_into('<I',blob,0,len(blob)-12)
    replace_payload(payload,blob)


def native_shape(layer):
    return layer['kind']=='rect'


def rectangle_path(width,height,radius):
    """Encode Premiere's closed shape path, using the sample's eight rounded vertices."""
    if not all(math.isfinite(v) for v in (width,height,radius)) or min(width,height)<=0 or radius<0:
        raise ValueError('Premiere 原生形状的尺寸或圆角无效')
    r=min(radius,width/2,height/2)
    if not r:
        points=[(0,0,0,0),(width,0,0,0),(width,height,0,0),(0,height,0,0)]
    else:
        # The real capsule shape uses the cubic tangent of a quarter circle.
        k=r*4*(math.sqrt(2)-1)/3
        points=[(0,r,0,-k),(r,0,k,0),(width-r,0,k,0),(width,r,0,k),
                (width,height-r,0,k),(width-r,height,-k,0),(r,height,-k,0),(0,height-r,0,-k)]
    data=bytearray(struct.pack('<II',2,len(points)))
    for x,y,dx,dy in points:
        data.extend(struct.pack('<I6f',int(bool(r)),x,y,x-dx,y-dy,x+dx,y+dy))
    data.append(1)
    return data


def ellipse_path(width,height):
    rx,ry=width/2,height/2
    k=4*(math.sqrt(2)-1)/3
    points=[(rx,0,k*rx,0),(width,ry,0,k*ry),(rx,height,-k*rx,0),(0,ry,0,-k*ry)]
    data=bytearray(struct.pack('<II',2,len(points)))
    for x,y,dx,dy in points:
        data.extend(struct.pack('<I6f',1,x,y,x-dx,y-dy,x+dx,y+dy))
    data.append(1)
    return data


def media_clip(objects,item):
    sub=objects[ref(item.find('ClipTrackItem/SubClip'))]
    return objects[ref(sub.find('Clip'))].find('Clip')


def label_image(clip):
    node=clip.find('Node')
    if node is None:
        node=ET.Element('Node',{'Version':'1'})
        clip.insert(0,node)
    props=node.find('Properties')
    if props is None:
        props=ET.SubElement(node,'Properties',{'Version':'1'})
    old_color=props.find('asl.clip.label.color')
    if old_color is not None:
        props.remove(old_color)
    label=props.find('asl.clip.label.name')
    if label is None:
        label=ET.SubElement(props,'asl.clip.label.name')
    label.text=YELLOW_LABEL


class Graphics:
    def __init__(self,root,*,fps=30,text_template=None,shape_template=None,mask_template=None):
        self.root=root
        self.fps=validate_fps(fps)
        self.frame=frame_ticks(self.fps)
        source=read_project(text_template or TEMPLATE)
        self.source=index(source)
        self.donor=self.source[source.get('clip')]
        self.chain=self.source[ref(self.donor.find(CHAIN))]
        self.sub=self.source[ref(self.donor.find('ClipTrackItem/SubClip'))]
        self.names=list(self.chain.findall('.//Component'))
        self.next_id=max((int(n.get('ObjectID')) for n in root if (n.get('ObjectID') or '').isdigit()),default=0)
        self.media={}
        self.shape_source=None
        self.shape_template=shape_template or SHAPE_TEMPLATE
        self.mask_template=mask_template

    def clone(self, element, memo, source=None):
        if source is None:
            source=self.source
        key=element.get('ObjectID') or element.get('ObjectUID')
        if key in memo:
            return memo[key]
        node=copy.deepcopy(element)
        memo[key]=node
        if node.get('ObjectID'):
            self.next_id+=1
            node.set('ObjectID',str(self.next_id))
        if node.get('ObjectUID'):
            node.set('ObjectUID',str(uuid.uuid4()))
        self.root.append(node)
        for child in node.iter():
            for field,identifier in [('ObjectRef','ObjectID'),('ObjectURef','ObjectUID')]:
                if child.get(field):
                    child.set(field,self.clone(source[child.get(field)],memo,source).get(identifier))
            if child.tag=='ClipID':
                child.text=str(uuid.uuid4())
        return node

    @staticmethod
    def set_param(component, params, number, value):
        node=params[ref(component.findall('Component/Params/Param')[number])].find('StartKeyframe')
        pieces=node.text.split(',')
        pieces[1]=value
        node.text=','.join(pieces)

    def text_chain(self,layer,png,font_file,font_name=None):
        memo={}
        chain=self.clone(self.chain,memo)
        refs=chain.find('ComponentChain/Components')
        idx=1 if layer['align']=='left' else 2
        refs.remove(refs[3-idx])
        refs[1].set('Index','1')
        group=memo[ref(self.names[0])]
        component=memo[ref(self.names[idx])]
        params={n.get('ObjectID'):n for n in memo.values() if n.get('ObjectID')}
        self.set_param(group,params,0,'0.5:0.5')
        source_text=params[ref(component.find('Component/Params/Param'))]
        from course_fonts import postscript_font
        if font_file is None and (not isinstance(font_name,str) or not font_name.isascii() or not font_name.isprintable()):
            raise ValueError('样片字体须提供合法 PostScript 名称')
        style(source_text,layer,font_name or postscript_font(font_file))
        component.find('Component/InstanceName').text=layer['text'].replace('\n','\r')
        if font_file is not None:
            font=ImageFont.truetype(str(font_file),round(layer['size']))
            try:font.set_variation_by_axes([layer['weight']])
            except (OSError,AttributeError):pass
        with Image.open(png) as still:
            box=still.getchannel('A').getbbox()
        if not box:
            raise ValueError('无法定位文字层 '+layer['text'][:24])
        y=box[1]-font.getbbox(layer['text'].split('\n')[0],anchor='ls')[1] if font_file is not None else box[1]+round(layer['size']*.85)
        align={'left':0,'center':.5,'right':1}[layer['align']]
        x=layer['x']+layer['w']*align
        self.set_param(component,params,2,f'{x/1920:.12f}:{y/1080:.12f}')
        self.set_param(component,params,7,str(layer['opacity']*100))
        return chain

    def text(self,clip,layer,png,font_file,start,end,font_name=None):
        chain=self.text_chain(layer,png,font_file,font_name)
        self.use_graphic(clip,chain,self.sub,self.source,layer['text'].splitlines()[0],start,end)
        return ref(chain.find('ComponentChain/Components')[1])

    def shape_chain(self,layer):
        from sample_pr_graphics import Payload,shape_path

        if self.shape_source is None:
            template=read_project(self.shape_template)
            self.shape_source=index(template)
            self.shape_donor=self.shape_source[template.get('clip')]
        source=self.shape_source
        memo={}
        original=source[ref(self.shape_donor.find(CHAIN))]
        chain=self.clone(original,memo,source)
        component=memo[ref(original.find('.//Component'))]
        params={n.get('ObjectID'):n for n in memo.values() if n.get('ObjectID')}
        attrs=component.findall('Component/Params/Param')
        path=params[ref(attrs[0])].find('StartKeyframeValue')
        appearance=params[ref(attrs[1])].find('StartKeyframeValue')
        original_path=shape_path(base64.b64decode(path.text))
        ellipse=layer.get('shape')=='ellipse'
        if ellipse:
            from production_premiere_masks import MASK_TEMPLATE
            fill=bytearray(base64.b64decode(read_project(self.mask_template or MASK_TEMPLATE).findtext('EllipseAppearance')))
        else:
            fill=bytearray(base64.b64decode(appearance.text))
        schema=Payload(fill)
        fields=schema.fields
        color=schema.table(schema.pointer(fields[0]))
        radii=[] if ellipse else schema.vector(fields[26])
        if len(original_path['vertices'])!=4 or not original_path['closed'] or len(radii)!=(0 if ellipse else 4) or set(color)!={0,1,2}:
            raise ValueError('本机 Premiere 原生形状母版不适用')
        w,h=layer['w'],layer['h']
        radius=layer.get('radius',0)
        points=ellipse_path(w,h) if ellipse else rectangle_path(w,h,radius)
        struct.pack_into('<f',fill,fields[24],w)
        struct.pack_into('<f',fill,fields[25],h)
        for offset in radii:
            struct.pack_into('<f',fill,offset,radius)
        for channel,value in enumerate(bytes.fromhex(layer['color'][1:])):
            fill[color[channel]]=value
        replace_payload(path,points)
        replace_payload(appearance,fill)
        self.set_param(component,params,3,f"{(layer['x']+w/2)/1920:.12f}:{(layer['y']+h/2)/1080:.12f}")
        self.set_param(component,params,8,str(layer['opacity']*100))
        self.set_param(component,params,9,f'{w/3840:.12f}:{h/2160:.12f}')
        name='形状 · 椭圆' if ellipse else '形状 · 圆角矩形' if radius else '形状 · 色块' if min(w,h)>12 else '形状 · 线条'
        component.find('Component/InstanceName').text=name
        return chain,name

    def shape(self,clip,layer,start,end):
        chain,name=self.shape_chain(layer)
        source=self.shape_source
        part=source[ref(self.shape_donor.find('ClipTrackItem/SubClip'))]
        self.use_graphic(clip,chain,part,source,name,start,end)
        return ref(chain.find('ComponentChain/Components')[0])

    def combined(self,clip,layers,files,font_for,start,end):
        # A native graphic owns one component chain; each shape/text is still a distinct editable component.
        components=[]
        chain=None
        first_text=next((layer for layer in layers if layer['kind']=='text'),None)
        for layer in layers:
            if layer['kind']=='text':
                path,name=font_for(layer)
                graphic=self.text_chain(layer,files[str(layer['id'])],path,name)
                component=graphic.find('ComponentChain/Components')[1]
                if chain is None:
                    chain=graphic
            else:
                graphic,_=self.shape_chain(layer)
                component=graphic.find('ComponentChain/Components')[0]
            components.append(copy.deepcopy(component))
        if first_text:
            part,source=self.sub,self.source
            name=first_text['text'].splitlines()[0]
            refs=chain.find('ComponentChain/Components')
            for component in list(refs)[1:]:
                refs.remove(component)
        else:
            chain=graphic
            source=self.shape_source
            part=source[ref(self.shape_donor.find('ClipTrackItem/SubClip'))]
            name='形状'
            refs=chain.find('ComponentChain/Components')
            for component in list(refs):
                refs.remove(component)
        # The component list is front to back, unlike the storyboard's drawing order.
        for component in reversed(components):
            component.set('Index',str(len(refs)))
            refs.append(component)
        self.use_graphic(clip,chain,part,source,name,start,end)
        return [ref(component) for component in components]

    def use_graphic(self,clip,chain,part,source,name,start,end):
        clip.find(CHAIN).set('ObjectRef',chain.get('ObjectID'))
        part_id=part.get('ObjectID')
        clip_id=ref(part.find('Clip'))
        cached=self.media.setdefault(source is self.source,{})
        media=dict(cached)
        sub=self.clone(part,media,source)
        cached.update({k:v for k,v in media.items() if k not in {part_id,clip_id}})
        for stream in cached.values():
            for field in ('FrameRate','MediaFrameRate'):
                if stream.find(field) is not None:
                    stream.find(field).text=str(self.frame)
        sub.find('Name').text=name
        inner=media[clip_id].find('Clip')
        inner.find('OutPoint').text=str(int(inner.findtext('InPoint'))+end-start)
        clip.find('ClipTrackItem/SubClip').set('ObjectRef',sub.get('ObjectID'))

    def transition(self,clip,edge,start,end,template,source,frames):
        length=min(frames*self.frame,((end-start)//(2*self.frame))*self.frame)
        if length<=0:
            return None
        keyed='HeadTransition' if edge=='head' else 'TailTransition'
        if clip.find('ClipTrackItem/'+keyed) is not None:
            return None
        trans=self.clone(template,{},source)
        item=trans.find('TransitionTrackItem')
        a,b=(start,start+length) if edge=='head' else (end-length,end)
        timing=item.find('TrackItem')
        node=timing.find('Start')
        if node is None and a:
            node=ET.Element('Start')
            timing.insert(0,node)
        if node is not None:
            node.text=str(a)
        timing.find('End').text=str(b)
        item.find('Alignment').text=str(0 if edge=='head' else length)
        ET.SubElement(clip.find('ClipTrackItem'),keyed,{'ObjectRef':trans.get('ObjectID')})
        return a,trans.get('ObjectID')


def main_video_tracks(root,objects,timeline):
    seq=next((item for item in root.findall('Sequence') if item.findtext('Name')==timeline.get('name')),None)
    if seq is not None:
        group=next((objects[ref(link)] for link in seq.findall('TrackGroups/TrackGroup/Second')
                    if objects[ref(link)].tag=='VideoTrackGroup'),None)
    elif not timeline.get('nestedSequences'):
        group=root.find('VideoTrackGroup')
    else:
        group=None
    if group is None:
        raise ValueError('Premiere 工程中找不到主合成的视频轨')
    return [objects[ref(link)] for link in group.findall('.//Track')]


def _timeline_effects(root, counts, step):
    """Translate native track ticks and media-relative parameter times to sequence frames."""
    from production_approved_timeline import transition_category

    objects = index(root)
    transitions, animations = [], []
    counts.update(timeline_transitions=transitions, timeline_animations=animations)

    def frame(ticks):
        value, remainder = divmod(int(ticks), step)
        if remainder:
            raise ValueError('Premiere 动画未对齐主序列帧')
        return value

    def transition(target, identifier):
        node = objects[identifier]
        track = node.find('TransitionTrackItem/TrackItem')
        start, end = frame(track.findtext('Start', '0')), frame(track.findtext('End'))
        name = (node.findtext('.//MatchName') or node.findtext('.//FilterMatchName') or '').strip()
        category = transition_category(name)
        direction = node.findtext('.//Direction')
        if direction not in ('left_to_right', 'right_to_left'):
            direction = None
        transitions.append(dict(target, transition_id=identifier, start_frame=start, end_frame=end,
                                frames=end-start, match_name=name, category=category,
                                direction=direction, easing='linear'))

    def curve(target, receipt):
        clip = objects[target['clip_id']]
        start = int(clip.findtext('ClipTrackItem/TrackItem/Start', '0'))
        sub = objects[ref(clip.find('ClipTrackItem/SubClip'))]
        media_in = int(objects[ref(sub.find('Clip'))].findtext('Clip/InPoint', '0'))
        component = objects[receipt['component_id']]
        param = next(objects[ref(link)] for link in component.findall('Component/Params/Param')
                     if objects[ref(link)].findtext('ParameterID') == receipt['parameter_id'])
        ticks = {int(k.split(',')[0] if isinstance(k, str) else k['ticks']) for k in receipt['keyframes']}
        keys = []
        for record in param.findtext('Keyframes').strip(';').split(';'):
            tick, value, code, *_ = record.split(',')
            if int(tick) in ticks:
                values = [float(x) for x in value.split(':')]
                keys.append(dict(frame=frame(start+int(tick)-media_in),
                                 value=values if len(values)>1 else values[0], interpolation_code=code))
        keys.sort(key=lambda k: k['frame'])
        first, last = keys[0]['frame'], keys[-1]['frame']
        animations.append(dict(target, match_name=component.findtext('MatchName'),
                               parameter_id=receipt['parameter_id'], start_frame=first, end_frame=last,
                               frames=last-first, keyframes=keys,
                               easing='linear' if all(k['interpolation_code']=='0' for k in keys) else 'custom'))

    for row in counts['transition_evidence']:
        target = dict(scene_id=row['scene'], layer_id=row['layer'], clip_id=row['clip_id'],
                      edge=row['edge'], source='sample_transition', source_type=row['source'], group=row['group'])
        if row['layer']=='board:side':
            target['board_role'] = 'side'
        transition(target, row['output_id'])
    for row in counts['namebar_evidence']:
        if row['motion_kind']=='keyframes':
            curve(dict(scene_id=row['scene'], layer_id=row['layer'], clip_id=row['clip'], edge=row['edge'],
                       group='namebar', source='sample_keyframes', source_type='pr_project'), row['written'])
    for row in counts.get('animation_entries', []):
        output = row.get('output')
        if not output:
            continue
        target = dict(scene_id=row['scene_id'], layer_id=row['layer_id'], clip_id=row['output_clip'],
                      edge='tail' if row['phase']=='exit' else 'head', phase=row['phase'],
                      source='animation_case', source_type='fallback' if row.get('source')=='fallback' else 'pr_project',
                      group=row.get('group', 'animation'), case_id=row['case_id'])
        if output.get('transition'):
            if output.get('previous_clip'):
                target['previous_clip'] = output['previous_clip']
            transition(target, output['transition'][1])
        for receipt in output.get('curves', []):
            curve(target, receipt)


def finish_graphics(project_path,project,lesson,timeline,*,animation=None,strict_native=False,fps=None):
    from course_fonts import resolved_design_fonts,require_sample_fonts_resolved,postscript_font
    from production_layered_design import source_role

    target_fps=validate_fps(fps if fps is not None else (timeline.get("rate") or {}).get("fps",30))
    FRAME=frame_ticks(target_fps)
    root=read_project(project_path)
    objects=index(root)
    graphics=Graphics(root,fps=target_fps)
    reference=project.get('shared',{}).get('sample_project')
    reference_sources,reference_edges,reference_report=({},{},[])
    if reference:
        from production_media import fingerprint

        path=Path(reference['path'])
        if not path.is_file() or fingerprint(path)!=reference.get('fingerprint'):
            raise ValueError('样片 Premiere 工程已发生变化，请重新导入')
        reference_sources,reference_edges,reference_report=sample_motion(path,fps=target_fps)
    asset={row['id']:row['path'] for row in timeline['files']}
    scenes={scene['id']:scene for scene in sorted(lesson['scenes'],key=lambda s:s['plan']['scene']['start'])}
    cues=cue_layers(lesson,fps=target_fps)
    tracks=main_video_tracks(root,objects,timeline)
    layers={sid:{l['id']:l for l in s['plan']['layers']} for sid,s in scenes.items()}
    from course_fonts import body_font
    require_sample_fonts_resolved(project)
    options=resolved_design_fonts(project,include_archived=True)
    typefaces={}
    counts={'text_layers':0,'shape_layers':0,'combined_graphics':0,'sample_transitions':0,'borrowed_transitions':0,'reveal_layers':[],'transition_evidence':[],'layers':[],'namebar_evidence':[]}
    counts['layer_windows']=[]
    frame_graphics=[]
    if animation:
        from production_animation_cases import apply_case,verify_application
        plan,cases=animation
        writes=[dict(row) for row in plan['entries']]
        planned={}
        for action in writes:
            if action.get('case_id'):
                planned.setdefault((action['scene_id'],action['layer_id']),[]).append(action)
        donors={}

    def font_for(layer):
        key=layer.get('font_id')
        if key and key not in typefaces:
            if key not in options:
                raise ValueError('Premiere 所需的设计稿字体已缺失，请恢复项目字体素材')
            path=options[key].get('path')
            name=postscript_font(path) if path else options[key]['postscript_name']
            typefaces[key]=(path,name)
        if key:
            return typefaces[key]
        if (project.get('shared') or {}).get('font'):
            path=body_font(project)
            return str(path),postscript_font(path)
        if options:
            wanted='title' if layer.get('role')=='title' else 'body'
            chosen=next((row for row in options.values() if row.get('role_hint')==wanted),next(iter(options.values())))
            path=chosen.get('path')
            return (path,postscript_font(path) if path else chosen['postscript_name'])
        path=body_font(project)
        return str(path),postscript_font(path)
    for track,expected in zip(tracks,timeline['video'],strict=True):
        transitions=[]
        links=track.findall(CLIP_ITEMS)
        for number,(link,row) in enumerate(zip(links,expected['clips'],strict=True)):
            if row.get('native_frame_backing'):
                if not strict_native:
                    raise ValueError('原生讲师框只能在离线工程中写入')
                from production_premiere_masks import frame_geometry
                sid,lid=row['frame_binding']
                shapes=frame_geometry(layers[sid][lid])['backing']
                ids=graphics.combined(objects[ref(link)],shapes,{},font_for,row['start']*FRAME,row['end']*FRAME)
                frame_graphics.append({'scene':sid,'layer':lid,'track':track.get('ObjectUID'),
                                       'clip':ref(link),'components':ids})
                continue
            if 'layer_id' not in row:
                if row.get('board_role')=='side':
                    item=objects[ref(link)]
                    timing=item.find('ClipTrackItem/TrackItem')
                    start,end=int(timing.findtext('Start','0')),int(timing.findtext('End'))
                    counts['layer_windows'].append(dict(scene_id=row.get('scene_id') or 'board',
                        layer_id='board:side', board_role='side', clip_id=ref(link),
                        start_frame=start//FRAME, end_frame=end//FRAME))
                    for edge in ('head','tail'):
                        donor=compatible_sample_edge(reference_edges,'side',edge)
                        if donor:
                            template,frames=donor
                            placed=graphics.transition(item,edge,start,end,template,reference_sources,frames)
                            if placed:
                                transitions.append(placed)
                                direct=('side',edge) in reference_edges
                                counts['sample_transitions' if direct else 'borrowed_transitions']+=1
                                counts['transition_evidence'].append({
                                    'scene':row.get('scene_id') or 'board','layer':row.get('layer_id','board:side'),
                                    'clip_id':item.get('ObjectID'),
                                    'edge':edge,'source':'pr_project' if direct else 'fallback',
                                    'reason':'侧板同端样片直接观测' if direct else '侧板对侧效果和时长一致，借用人名条同端样例',
                                    'group':'side','output_id':placed[1],'donor_id':template.get('ObjectID'),
                                    'match_name':template.findtext('.//MatchName'),
                                    'requested_output_frames':frames,'written_frames':min(frames,(end-start)//(2*FRAME))})
                continue
            sid=row['scene_id']
            layer=layers[sid][row['layer_id']]
            item=objects[ref(link)]
            part=objects[ref(item.find('ClipTrackItem/SubClip'))]
            if part.findtext('Name')!=row['name']:
                raise ValueError('Premiere 轨道与已确认设计稿不一致')
            timing=item.find('ClipTrackItem/TrackItem')
            start,end=int(timing.findtext('Start','0')),int(timing.findtext('End'))
            if (start,end)!=(row['start']*FRAME,row['end']*FRAME):
                raise ValueError('Premiere 入点与已确认设计稿不一致')
            eta,basis=cues[sid].get(layer['id'],(0,'visible_from_start'))
            group=sample_motion_group(layer) if reference else None
            head=compatible_sample_edge(reference_edges,group,'head') if group else None
            actions=planned.get((sid,layer['id']),[]) if animation else []
            entrance=next((a for a in actions if a['phase']=='entry'),None)
            if entrance:
                head=(None,entrance['frames'])
            if row.get('board_role') or row.get('presenter'):
                eta=0
            # Keep enough screen time to read late anchors. No empty/one-frame clips.
            delta=0 if row.get('visual_overlay') else min(reveal_offset_frames(eta,head)*FRAME,
                                                         max(0,end-start-SECOND))
            if delta:
                start+=delta
                timing.find('Start').text=str(start)
                if layer['kind']!='text':
                    media_clip=objects[ref(part.find('Clip'))].find('Clip')
                    point=media_clip.find('OutPoint')
                    if point is not None:
                        point.text=str(int(point.text)-delta)
                counts['reveal_layers'].append({'scene_id':sid,'layer_id':layer['id'],'frame':start//FRAME,'basis':basis})
            native_ids={}
            if row.get('layer_ids'):
                grouped=[layers[sid][key] for key in row['layer_ids']]
                written_ids=graphics.combined(item,grouped,row['graphic_files'],font_for,start,end)
                native_ids=dict(zip(row['layer_ids'],written_ids,strict=True))
                counts['text_layers']+=sum(member['kind']=='text' for member in grouped)
                counts['shape_layers']+=sum(member['kind']=='rect' for member in grouped)
                counts['combined_graphics']+=1
            elif layer['kind']=='text':
                font_path,font_name=font_for(layer)
                native_ids[layer['id']]=graphics.text(item,layer,asset[row['fileId']],font_path,start,end,font_name)
                counts['text_layers']+=1
            elif native_shape(layer):
                native_ids[layer['id']]=graphics.shape(item,layer,start,end)
                counts['shape_layers']+=1
            for key in row.get('layer_ids') or [layer['id']]:
                counts['layer_windows'].append(dict(scene_id=sid,layer_id=key,clip_id=item.get('ObjectID'),
                                                    start_frame=start//FRAME,end_frame=end//FRAME))
                member=layers[sid][key]
                kind=member['kind']
                written='native_text' if kind=='text' else 'native_shape' if native_shape(member) else 'native_media' if row.get('motion_asset') or kind=='person' else 'raster_asset'
                counts['layers'].append({'scene':sid,'layer':key,'kind':kind,'representation':written,
                                         'source':'fallback' if kind=='rect' and written=='raster_asset' else 'design',
                                          'reason':'形状超出当前原生写出器支持范围' if kind=='rect' and written=='raster_asset' else '按确认稿写出',
                                          'track':track.get('ObjectUID'),'clip':item.get('ObjectID'),
                                          'start_ticks':start,'end_ticks':end})
                if key in native_ids:
                    counts['layers'][-1].update(track=track.get('ObjectUID'),clip=item.get('ObjectID'),
                                                component=native_ids[key],start_ticks=start,end_ticks=end)
                    if kind=='text':
                        font_path,font_name=font_for(member)
                        counts['layers'][-1].update(font_name=font_name,
                            font_source='sample_project' if font_path is None else options.get(member.get('font_id'),{}).get('source','uploaded_font'),
                            baseline_source='fallback' if font_path is None else 'font_file')
            if actions:
                previous=objects[ref(links[number-1])] if number else None
                for action in actions:
                    if 'output' in action:
                        raise ValueError('动画绑定到了多于一个目标片段')
                    spec=dict(action)
                    if action['phase']=='mid':
                        spec['target_tick']=(row['animation_scene_start']+action['at_frame'])*FRAME
                    case=cases[action['case_id']]
                    written=apply_case(graphics,item,spec,case,start,end,donors,previous=previous,fps=target_fps)
                    action.update(output=written,output_clip=item.get('ObjectID'),
                                  case_source=case['source'],case_frames=case['source_frames'])
                    if written.get('transition'):
                        transitions.append(written['transition'])
            if reference and not actions:
                for edge in ('head','tail'):
                    specific=((reference.get('namebar_reference') or {}).get('entry_motion' if edge=='head' else 'exit_motion') or {}) if group=='namebar' else {}
                    donor=compatible_sample_edge(reference_edges,group,edge)
                    if specific.get('kind')=='track_transition' and specific.get('transition_id') in reference_sources:
                        donor=(reference_sources[specific['transition_id']],specific['frames'])
                    if donor:
                        template,frames=donor
                        link=graphics.transition(item,edge,start,end,template,reference_sources,frames)
                        if link:
                            transitions.append(link)
                            direct=(group,edge) in reference_edges or specific.get('transition_id')==template.get('ObjectID')
                            counts['sample_transitions' if direct else 'borrowed_transitions']+=1
                            observed=next((r for r in reference_report if r['selected'] and r['transition_id']==template.get('ObjectID')), {})
                            counts['transition_evidence'].append({
                                'scene':sid,'layer':layer['id'],'edge':edge,'source':'pr_project' if direct else 'fallback',
                                'clip_id':item.get('ObjectID'),
                                'reason':'本组同端样片直接观测' if direct else ('样片没有独立图片转场，回退复用同端图形转场' if group=='picture' else '对侧效果和时长一致，借用其他组同端样例'),
                                'group':group,'observation':observed,'output_id':link[1],
                                'donor_id':template.get('ObjectID'),'match_name':template.findtext('.//MatchName'),
                                'requested_output_frames':frames,'written_frames':min(frames,(end-start)//(2*FRAME))})
                    elif specific.get('kind')=='keyframes':
                        key_written=write_namebar_keyframes(graphics,item,specific,start,end,edge,reference_sources)
                        counts['namebar_evidence'].append({'scene':sid,'layer':layer['id'],'clip':item.get('ObjectID'),
                                                           'edge':edge,'motion_kind':'keyframes','written':key_written})
                    elif group=='namebar':
                        counts['namebar_evidence'].append({'scene':sid,'layer':layer['id'],'clip':item.get('ObjectID'),
                                                           'edge':edge,'motion_kind':specific.get('kind','cut'),
                                                           'source':specific.get('source','fallback')})
        if transitions:
            parent=track.find('ClipTrack/TransitionItems')
            if parent.find('TrackItems') is not None:
                raise ValueError('新 Premiere 工程已有其他转场')
            items=ET.Element('TrackItems',{'Version':'1'})
            for n,(_,identifier) in enumerate(sorted(transitions)):
                ET.SubElement(items,'TrackItem',{'Index':str(n),'ObjectRef':identifier})
            parent.insert(0,items)
    if counts['text_layers']!=sum(l['kind']=='text' for group in layers.values() for l in group.values()):
        raise ValueError('原生文字层数与已确认画面不一致')
    counts.update(complete_timeline(root,lesson,timeline,fps=target_fps))
    if reference:
        counts['sample_project']=Path(reference['path']).name
        counts['sample_motion_detected']=reference_report
    if animation:
        if any('output' not in row for row in writes if row.get('case_id')):
            raise ValueError('有已批准动画未定位到生成的原生片段')
        counts['animation_entries']=writes
    write_project(project_path,root)
    _timeline_effects(read_project(project_path),counts,FRAME)
    if strict_native:
        fonts_written=[]
        counts['native_readback']=verify_native_graphics(project_path,lesson,timeline,counts['layers'],frame_graphics,font_resolution=fonts_written)
        counts['font_resolution']=fonts_written
        counts['namebar_evidence']=verify_namebar_layers(project_path,project,lesson,timeline,counts['layers'],counts['namebar_evidence'],fps=target_fps)
        if frame_graphics:
            counts['presenter_frames']=verify_presenter_frames(project_path,lesson,timeline,frame_graphics,fps=target_fps)
        counts['unframed_presenters']=verify_unframed_presenters(project_path,lesson,timeline,fps=target_fps)
    if animation:
        counts['animation_readback']=verify_application(project_path,writes)
    from production_usage_report import write_records
    summary={'sample_project':reference.get('fingerprint') if reference else None,
             'observed_edges':len(reference_report),'source_edges_written':counts['sample_transitions'],
             'borrowed_edges_written':counts['borrowed_transitions'],
             'uncovered_policy':'没有可匹配样例时保留原剪切'}
    write_records(Path(project_path).parent,Path(project_path).stem+'-图层与转场依据',
                  [summary,*counts['layers'],*counts['transition_evidence'],*counts.get('animation_entries',[])])
    return counts


def verify_namebar_layers(path,project,lesson,timeline,rows,written=(),*,fps=30):
    from production_namebars import resolve_namebar_spec
    from sample_pr_evidence import read_parameter
    from sample_pr_graphics import text_style
    root=read_project(path);objects=index(root)
    tracks=main_video_tracks(root,objects,timeline)
    evidence=[]
    by_scene={}
    step=frame_ticks(fps)
    mapped={(r['scene'],r['layer']):r for r in rows}
    for track,expected in zip(tracks,timeline['video'],strict=True):
        links={ref(link) for link in track.findall(CLIP_ITEMS)}
        for row in expected['clips']:
            if row.get('namebar_role') not in {'bar','text'}:continue
            record=mapped.get((row['scene_id'],row['layer_id'])) or {}
            clip_id=record.get('clip')
            if clip_id not in links:raise ValueError('人名条回读缺少对应轨道片段')
            clip=objects[clip_id]
            if (int(clip.findtext('ClipTrackItem/TrackItem/Start','-1')),
                    int(clip.findtext('ClipTrackItem/TrackItem/End','-1')))!=(row['start']*step,row['end']*step):
                raise ValueError('人名条入出点回读与时间线不符')
            item={'scene':row['scene_id'],'layer':row['layer_id'],'role':row['namebar_role'],
                  'clip':clip_id,'track':track.get('ObjectUID'),'start':row['start'],'end':row['end'],
                  'head_transition':ref(clip.find('ClipTrackItem/HeadTransition')) if clip.find('ClipTrackItem/HeadTransition') is not None else None,
                  'tail_transition':ref(clip.find('ClipTrackItem/TailTransition')) if clip.find('ClipTrackItem/TailTransition') is not None else None}
            chain=objects[ref(clip.find(CHAIN))]
            text_nodes=[objects[ref(link)] for link in chain.findall('ComponentChain/Components/Component')
                        if objects[ref(link)].findtext('MatchName')=='AE.ADBE Text']
            if row['namebar_role']=='text':
                if len(text_nodes)!=1:raise ValueError('人名条文字层未写为独立 AE.ADBE Text')
                param=objects[ref(text_nodes[0].find('Component/Params/Param'))]
                item['text']=''.join(run['text'] for run in text_style(base64.b64decode(param.findtext('StartKeyframeValue')))['runs']).rstrip('\x00')
            else:
                if text_nodes:raise ValueError('人名条底板混入原生姓名文字')
            matching=[]
            for x in written:
                if x.get('scene')==row['scene_id'] and x.get('layer')==row['layer_id']:
                    if x.get('motion_kind')=='keyframes':matching.append(x)
                    elif isinstance(x.get('keyframe_curves'),list):matching.extend(x['keyframe_curves'])
            curves=[]
            for curve in matching:
                if curve.get('motion_kind')!='keyframes':continue
                receipt=curve['written'];component=objects[receipt['component_id']]
                parameter=next((objects[ref(link)] for link in component.findall('Component/Params/Param')
                                if objects[ref(link)].findtext('ParameterID')==receipt['parameter_id']),None)
                actual=read_parameter(parameter).get('keyframes',[]) if parameter is not None else []
                actual_pairs={(x['ticks'],x['value']) for x in actual if 'ticks' in x}
                expected_pairs={(int(r.split(',')[0]),r.split(',')[1]) for r in receipt['keyframes']}
                if not expected_pairs<=actual_pairs:raise ValueError('人名条关键帧回读与预期不符')
                item[curve['edge']+'_keyframes']=[int(r.split(',')[0]) for r in receipt['keyframes']]
                curves.append(curve)
            if curves:
                item['keyframe_curves']=curves
            evidence.append(item);by_scene.setdefault(row['scene_id'],[]).append(item)
    spec=resolve_namebar_spec(project,lesson)
    for scene in lesson['scenes']:
        if not any(layer['kind']=='person' for layer in scene['plan']['layers']):continue
        parts=by_scene.get(scene['id'],[])
        if spec['mode']=='blank_shared_with_text' and parts:
            bars=[r for r in parts if r['role']=='bar'];texts=[r for r in parts if r['role']=='text']
            if len(bars)!=1 or not texts or any((r['start'],r['end'])!=(bars[0]['start'],bars[0]['end']) for r in texts):
                raise ValueError('公共人名条底板与原生文字层未逐帧对齐')
            name=(spec.get('lecturer') or {}).get('name')
            if not any(name and name in r['text'] for r in texts):raise ValueError('公共人名条文字回读未命中讲师姓名')
        if spec['mode']=='teacher_asset' and any(r['role']=='text' for r in parts):
            raise ValueError('老师专属人名条多写了姓名文字层')
    return evidence


def verify_unframed_presenters(path,lesson,timeline,*,fps=None):
    from production_premiere_masks import OPACITY,components,parameters,value
    from production_premiere_offline import ULTRA_KEY,serialized_key_color,verify_references

    target_fps=fps if fps is not None else (timeline.get('rate') or {}).get('fps',30)
    frame=frame_ticks(target_fps)
    offset_sec=timeline.get('bodyOffset',0)/target_fps
    root=read_project(path)
    objects=verify_references(root)
    tracks=main_video_tracks(root,objects,timeline)
    expected={(scene['id'],layer['id']): (scene,layer) for scene in lesson['scenes']
              for layer in scene['plan']['layers']
              if layer['kind']=='person' and layer['opacity']>0 and not layer.get('frame')}
    covered={}
    result=[]
    sequences={row['id']:row['name'] for row in timeline.get('nestedSequences',[])}
    for track_index,(track,authored) in enumerate(zip(tracks,timeline['video'],strict=True)):
        for entry,row in zip(track.findall(CLIP_ITEMS),authored['clips'],strict=True):
            if not row.get('presenter') and not (row.get('sequenceId')=='lecturer-rough' and not row.get('enabled',True)):
                continue
            clip=objects[ref(entry)]
            timing=clip.find('ClipTrackItem/TrackItem')
            chain=objects[ref(clip.find(CHAIN))]
            native=components(chain,objects)
            by_name={node.findtext('MatchName'):node for node in native}
            if len(by_name)!=len(native):
                raise ValueError('讲师片段存在重复的原生效果组件')
            if not row.get('enabled',True):
                if clip.findtext('ClipTrackItem/IsMuted','false')!='true' or ULTRA_KEY in by_name:
                    raise ValueError('不出镜讲师片段的隐藏状态或超级键组件不符')
                continue
            if clip.findtext('ClipTrackItem/IsMuted','false')=='true':
                raise ValueError('出镜讲师片段被错误静音')
            segments=row.get('presenter_segments')
            if not segments:
                continue
            if (int(timing.findtext('Start','0')),int(timing.findtext('End','0')))!=(row['start']*frame,row['end']*frame):
                raise ValueError('无框讲师入出场时间或启用状态不符')
            part=media_clip(objects,clip)
            if (int(part.findtext('InPoint','-1')),int(part.findtext('OutPoint','-1')))!=(row['in']*frame,row['out']*frame):
                raise ValueError('无框讲师源素材入出点不符')
            source=objects[ref(part.find('Source'))]
            sequence_link=source.find('SequenceSource/Sequence')
            lecturer=sequences.get(row.get('sequenceId'))
            if (row.get('sequenceId')!='lecturer-rough' or sequence_link is None or lecturer is None or
                    objects[ref(sequence_link)].findtext('Name')!=lecturer):
                raise ValueError('无框讲师没有引用讲师粗剪嵌套序列')
            if chain.find('DefaultMotion') is not None or 'AE.ADBE Motion' not in by_name:
                raise ValueError('无框讲师缺少原生运动或保留了默认运动')
            motion=parameters(by_name['AE.ADBE Motion'],objects)
            if 1 not in motion or 2 not in motion:
                raise ValueError('无框讲师缺少可复核的原生位置或缩放参数')
            target=row['motion']
            center=tuple(map(float,value(motion[1]).split(':')))
            if (any(abs(actual-(.5+target['center'][axis]))>1e-10
                    for actual,axis in zip(center,('h','v'),strict=True)) or
                    abs(float(value(motion[2]))-target['scale'])>1e-7):
                raise ValueError('无框讲师的原生位置或缩放与设计稿不符')
            key=by_name.get(ULTRA_KEY)
            if (key is None or 3 not in parameters(key,objects) or 'offline_key_color' not in row or
                    int(value(parameters(key,objects)[3]))!=serialized_key_color(row['offline_key_color'])):
                raise ValueError('无框讲师超级键的主要颜色与设计稿不符')
            opacity=row.get('opacity',1)
            if opacity!=1:
                component=by_name.get(OPACITY)
                if (chain.find('DefaultOpacity') is not None or component is None or
                        1 not in parameters(component,objects) or
                        abs(float(value(parameters(component,objects)[1]))-opacity*100)>1e-7):
                    raise ValueError('无框讲师的原生不透明度与设计稿不符')
            cursor=row['start']
            for segment in segments:
                binding=(segment['scene'],segment['layer'])
                if binding not in expected or binding in covered:
                    raise ValueError('无框讲师分镜图层存在遗漏或重复绑定')
                scene,layer=expected[binding]
                interval=scene['plan']['scene']
                expected_start=round((offset_sec+interval['start'])*target_fps)
                expected_end=round((offset_sec+interval['end'])*target_fps)
                if (segment['start']!=cursor or segment['end']<=cursor or
                        segment['start']!=expected_start or segment['end']!=expected_end or
                        segment['opacity']!=layer['opacity'] or segment['color']!=row['offline_key_color'] or
                        segment['out']-segment['in']!=segment['end']-segment['start']):
                    raise ValueError('无框讲师分镜片段覆盖、取色或透明度不符')
                covered[binding]=segment
                cursor=segment['end']
            if cursor!=row['end']:
                raise ValueError('无框讲师合并片段没有完整覆盖分镜时段')
            result.append({'track':track_index,'clip':clip.get('ObjectID'),'sequence':lecturer,
                           'start_frame':row['start'],'end_frame':row['end'],
                           'in_frame':row['in'],'out_frame':row['out'],'segments':segments,
                           'motion':target,'opacity':opacity,
                           'key':{'match_name':ULTRA_KEY,'component':key.get('ObjectID'),
                                  'color':row['offline_key_color'],'source':'current_media'},
                           'host_review':'pending'})
    if set(covered)!=set(expected):
        raise ValueError('无框讲师工程片段未完整覆盖已确认设计稿')
    return result


def verify_native_graphics(path,lesson,timeline,rows,frame_graphics=(),font_resolution=None):
    """Independently bind every approved text/rect layer to its serialized component."""
    from sample_pr_graphics import shape_appearance,shape_path,text_style

    root=read_project(path)
    objects=index(root)
    tracks={track.get('ObjectUID'):list(track.findall(CLIP_ITEMS))
            for track in main_video_tracks(root,objects,timeline)}
    expected={(scene['id'],layer['id']):layer for scene in lesson['scenes'] for layer in scene['plan']['layers']
              if layer['kind'] in {'text','rect'}}
    actual={}
    used=set()
    issues=[]
    font_resolution=[] if font_resolution is None else font_resolution
    for row in rows:
        key=(row['scene'],row['layer'])
        if key not in expected:
            continue
        layer=expected[key]
        id_=row.get('component')
        try:
            if key in actual or id_ in used:
                raise ValueError('原生组件重复映射')
            clip=objects[row['clip']]
            if row['clip'] not in {ref(link) for link in tracks[row['track']]}:
                raise ValueError('片段与主合成轨道引用不符')
            timing=clip.find('ClipTrackItem/TrackItem')
            if (int(timing.findtext('Start','0')),int(timing.findtext('End')))!=(row['start_ticks'],row['end_ticks']):
                raise ValueError('片段时段与对应表不符')
            chain=objects[ref(clip.find(CHAIN))]
            if id_ not in {ref(link) for link in chain.findall('ComponentChain/Components/Component')}:
                raise ValueError('片段缺对应原生组件')
            component=objects[id_]
            kind=layer['kind']
            match='AE.ADBE Text' if kind=='text' else 'AE.ADBE Shape'
            if component.findtext('MatchName')!=match:
                raise ValueError('组件类型与批准图层不符')
            params=component.findall('Component/Params/Param')
            def binary(i):
                return base64.b64decode(objects[ref(params[i])].findtext('StartKeyframeValue'),validate=False)
            if kind=='text':
                data=text_style(binary(0))
                text=''.join(run['text'] for run in data['runs']).rstrip('\x00').replace('\r','\n')
                if text!=layer['text'].replace('\r\n','\n').replace('\r','\n'):
                    raise ValueError('原生文字与设计稿不同')
                expected_font=row.get('font_name')
                if expected_font and expected_font not in data['font_table']:
                    raise ValueError('原生文字字体与预期 PostScript 名不符')
                font_resolution.append({'scene':key[0],'layer':key[1],'font_name':expected_font,
                                        'font_table':data['font_table'],'font_source':row.get('font_source'),
                                        'baseline_source':row.get('baseline_source')})
            else:
                drawing=shape_path(binary(0))
                appearance=shape_appearance(binary(1))
                radius=layer.get('radius',0)
                if (not drawing['closed'] or len(drawing['vertices'])!=(8 if radius else 4)
                        or any(abs(value-radius)>1e-4 for value in appearance.get('corner_radii',[]))
                        or len(appearance.get('corner_radii',[]))!=4
                        or abs(appearance['width']-layer['w'])>1e-4 or abs(appearance['height']-layer['h'])>1e-4
                        or appearance['fill_color'].lower()!=layer['color'].lower()):
                    raise ValueError('原生形状几何、圆角或颜色与设计稿不同')
            used.add(id_)
            actual[key]=layer
        except (ValueError, KeyError, TypeError, AttributeError, struct.error, IndexError) as error:
            issues.append(f'{key[0]}/{key[1]}：{error}')
    issues.extend(f'{sid}/{lid}：缺原生组件' for sid,lid in sorted(expected.keys()-actual.keys(),key=str))
    actual_components=set()
    for clips in tracks.values():
        for item in clips:
            clip=objects[ref(item)]
            chain=objects[ref(clip.find(CHAIN))]
            for link in chain.findall('ComponentChain/Components/Component'):
                component=ref(link)
                if objects[component].findtext('MatchName') in {'AE.ADBE Text','AE.ADBE Shape'}:
                    actual_components.add(component)
    frame_components={c for row in frame_graphics for c in row['components']}
    issues.extend(f'组件 {component}：多写了无对应设计图层的文字或形状'
                  for component in sorted(actual_components-used-frame_components))
    if issues:
        raise ValueError('原生图层回读失败\n'+'\n'.join(issues))
    return {'text':sum(x['kind']=='text' for x in actual.values()),'rect':sum(x['kind']=='rect' for x in actual.values())}


def verify_presenter_source(root,objects,clip,row,timeline):
    from production_premiere_masks import components,parameters,value
    from production_premiere_offline import ULTRA_KEY,serialized_key_color

    expected=next(sequence for sequence in timeline['nestedSequences'] if sequence['id']==row['sequenceId'])
    part=media_clip(objects,clip)
    source=objects[ref(part.find('Source'))]
    video_sequence=objects[ref(source.find('SequenceSource/Sequence'))]
    if video_sequence.findtext('Name')!=expected['name']:
        raise ValueError('蒙版所在片段没有引用本分镜的讲师取景序列')
    take_track,=main_video_tracks(root,objects,expected)
    take_entry,=take_track.findall(CLIP_ITEMS)
    take_clip=objects[ref(take_entry)]
    take_chain=objects[ref(take_clip.find(CHAIN))]
    native_effects=components(take_chain,objects)
    effects={node.findtext('MatchName'):node for node in native_effects}
    if len(native_effects)!=2 or effects.keys()!={'AE.ADBE Motion',ULTRA_KEY}:
        raise ValueError('讲师取景须使用独立的原生运动和超级键')
    motion=parameters(effects['AE.ADBE Motion'],objects)
    target=expected['video'][0]['clips'][0]['motion']
    center=tuple(map(float,value(motion[1]).split(':')))
    if (take_chain.find('DefaultMotion') is not None or
            any(abs(a-(0.5+target['center'][axis]))>1e-10 for a,axis in zip(center,('h','v'),strict=True)) or
            abs(float(value(motion[2]))-target['scale'])>1e-7):
        raise ValueError('讲师取景序列的原生位置或缩放不同')
    key=effects[ULTRA_KEY]
    color=row['frame_keying']['color']
    if int(value(parameters(key,objects)[3]))!=serialized_key_color(color):
        raise ValueError('超级键的主要颜色与本课取色不符')
    return {'match_name':ULTRA_KEY,'component':key.get('ObjectID'),'color':color,'source':'current_media',
            'sequence':expected['name'],'clip':take_clip.get('ObjectID'),'motion':target}


def verify_presenter_frames(path,lesson,timeline,frame_graphics,*,fps=None):
    FRAME=frame_ticks(fps if fps is not None else (timeline.get("rate") or {}).get("fps",30))
    from production_premiere_masks import components,frame_geometry,parameters,value,verify_mask
    from sample_pr_graphics import shape_appearance,shape_path

    root=read_project(path)
    objects=index(root)
    tracks=main_video_tracks(root,objects,timeline)
    expected={(scene['id'],layer['id']):layer for scene in lesson['scenes'] for layer in scene['plan']['layers']
              if layer['kind']=='person' and layer.get('frame') and layer['opacity']>0}
    bindings={}
    for number,(track,authored) in enumerate(zip(tracks,timeline['video'],strict=True)):
        for entry,row in zip(track.findall(CLIP_ITEMS),authored['clips'],strict=True):
            if 'frame_binding' not in row:
                continue
            key=tuple(row['frame_binding'])
            role='backing' if row.get('native_frame_backing') else 'presenter'
            pair=bindings.setdefault(key,{})
            if role in pair:
                raise ValueError('出镜框重复绑定到同一分镜与讲师')
            pair[role]=(number,track,objects[ref(entry)],row)
    graphics={(row['scene'],row['layer']):row for row in frame_graphics}
    if set(bindings)!=set(expected) or set(graphics)!=set(expected) or len(graphics)!=len(frame_graphics):
        raise ValueError('讲师框的回读清单与已确认设计稿不符')
    result=[]
    for key,layer in expected.items():
        pair=bindings[key]
        if pair.keys()!={'presenter','backing'}:
            raise ValueError('讲师视频和原生底框必须各有一条对应记录')
        v,track,clip,row=pair['presenter']
        b,base_track,base,_=pair['backing']
        if b+1!=v or base_track.get('ObjectUID')!=graphics[key]['track']:
            raise ValueError('原生出镜底框须紧邻讲师轨道下方')
        if base.get('ObjectID')!=graphics[key]['clip']:
            raise ValueError('原生底框轨道片段与登记不同')
        for item in (clip,base):
            timing=item.find('ClipTrackItem/TrackItem')
            if ((int(timing.findtext('Start','0')),int(timing.findtext('End')))!=(row['start']*FRAME,row['end']*FRAME)
                    or timing.findtext('Enabled','true')=='false'):
                raise ValueError('原生出镜底框与实际蒙版的时段不同')
        geometry=frame_geometry(layer)
        chain=objects[ref(clip.find(CHAIN))]
        mask=verify_mask(chain,objects,geometry['mask'],layer['opacity'])
        key_record=verify_presenter_source(root,objects,clip,row,timeline)
        base_components=components(objects[ref(base.find(CHAIN))],objects)
        actual_ids=[node.get('ObjectID') for node in reversed(base_components)]
        if actual_ids!=graphics[key]['components']:
            raise ValueError('出镜底框的原生形状组件或前后绘制顺序不符')
        for component,shape in zip(reversed(base_components),geometry['backing'],strict=True):
            if component.findtext('MatchName')!='AE.ADBE Shape':
                raise ValueError('出镜底框元件必须为可编辑的原生形状')
            fields=parameters(component,objects)
            drawing=shape_path(base64.b64decode(fields[1].findtext('StartKeyframeValue')))
            appearance=shape_appearance(base64.b64decode(fields[2].findtext('StartKeyframeValue')))
            ellipse=shape['shape']=='ellipse'
            radii=appearance.get('corner_radii',[])
            if (not drawing['closed'] or len(drawing['vertices'])!=(8 if shape['radius'] else 4)
                    or appearance.get('fill_color','').casefold()!=shape['color'].casefold()
                    or any(abs(appearance[k]-shape[dim])>1e-4 for k,dim in (('width','w'),('height','h')))
                    or len(radii)!=(0 if ellipse else 4) or any(abs(r-shape['radius'])>1e-4 for r in radii)):
                raise ValueError('出镜底框颜色、形状或圆角与已确认图层不符')
            center=tuple(map(float,value(fields[4]).split(':')))
            target=((shape['x']+shape['w']/2)/1920,(shape['y']+shape['h']/2)/1080)
            if any(abs(a-b)>1e-10 for a,b in zip(center,target,strict=True)):
                raise ValueError('出镜底框在实际轨道中的图层位置不符')
        result.append({**graphics[key],'geometry':geometry,'backing_track_no':b+1,'presenter_track_no':v+1,
                       'presenter_track':track.get('ObjectUID'),'presenter_clip':clip.get('ObjectID'),
                       'start_frame':row['start'],'end_frame':row['end'],'mask':mask,'key':key_record,
                       'separate_matte_track':False,'host_review':'pending'})
    trackers={row['mask']['tracker_uuid'] for row in result}
    if len(trackers)!=len(result):
        raise ValueError('不同讲师片段的钢笔蒙版重复使用跟踪器 UUID')
    return result


def object_keys(root):
    return {node.get('ObjectID') or node.get('ObjectUID'):node for node in root}


def remove_unused_text_stills(root, objects, text_paths):
    if not text_paths:
        return 0

    def is_text_still(item):
        master=objects[ref(item.find('MasterClip'))]
        for entry in master.findall('Clips/Clip'):
            source_ref=objects[ref(entry)].find('Clip/Source')
            if source_ref is None:
                continue
            source=objects[ref(source_ref)]
            media_ref=source.find('.//Media')
            if media_ref is None:
                continue
            media=objects[ref(media_ref)]
            name=media.findtext('ActualMediaFilePath') or media.findtext('FilePath')
            if name and str(Path(name)).casefold() in text_paths:
                return True
        return False

    removed={item.get('ObjectUID') for item in root.findall('ClipProjectItem') if is_text_still(item)}
    for container in root.findall('.//ProjectItemContainer/Items'):
        for entry in list(container):
            if ref(entry) in removed:
                container.remove(entry)
        for n,entry in enumerate(container):
            entry.set('Index',str(n))

    def dependencies(keys, allowed=None):
        seen=set()
        pending=list(keys)
        while pending:
            key=pending.pop()
            if key in seen or key not in objects or allowed is not None and key not in allowed:
                continue
            seen.add(key)
            pending.extend(ref(node) for node in objects[key].iter() if ref(node))
        return seen

    candidates=dependencies(removed)
    surviving={ref(element) for key,node in object_keys(root).items() if key not in candidates
               for element in node.iter() if ref(element) in candidates}
    purge=candidates-dependencies(surviving,candidates)
    payload={n.get('BinaryHash'):n.text for key in purge for n in objects[key].iter()
             if n.get('BinaryHash') and (n.text or '').strip()}
    for key in purge:
        root.remove(objects[key])
    if payload:
        for node in root.iter():
            key=node.get('BinaryHash')
            if key in payload and not (node.text or '').strip():
                node.text=payload.pop(key)
    return len(removed)


def motion_edges(before, row, after, layer, packaging):
    """Keep a repeated baseplate or presenter continuous across adjoining cuts."""
    if packaging:
        return {'head':'program' if row['start']==0 else 'surface',
                'tail':'surface' if row['start']==0 else 'program'}
    if layer is None or layer.get('source') in {'background','full'}:
        kind='overlay' if layer is None else 'surface'
        edges={}
        if not before or before['end']!=row['start'] or before['fileId']!=row['fileId']:
            edges['head']=kind
        if not after or row['end']!=after['start'] or after['fileId']!=row['fileId']:
            edges['tail']=kind
        return edges
    return {'head':'overlay','tail':'overlay'}


def keep_background_during_transitions(graphics, objects, track, donor, start, end, frame_step=FRAME):
    """Use the course background as the visual floor between the two video bumpers."""
    part=objects[ref(donor.find('ClipTrackItem/SubClip'))]
    media_key=ref(part.find('Clip'))
    part_key=part.get('ObjectID')
    item=copy.deepcopy(donor)
    node=item.find('ClipTrackItem')
    for tag in ('HeadTransition','TailTransition'):
        ref_node=node.find(tag)
        if ref_node is not None:
            node.remove(ref_node)
    memo={k:v for k,v in objects.items() if k not in {part_key,media_key,item.get('ObjectID')}}
    new=graphics.clone(item,memo,objects)
    timing=new.find('ClipTrackItem/TrackItem')
    timing.find('Start').text=str(start*frame_step)
    timing.find('End').text=str(end*frame_step)
    media=memo[media_key].find('Clip')
    in_point=int(media.findtext('InPoint','0'))
    media.find('OutPoint').text=str(in_point+(end-start)*frame_step)
    memo[part_key].find('Name').text='转场底景'
    label_image(media)
    entries=track.find('ClipTrack/ClipItems/TrackItems')
    entries.insert(1,ET.Element('TrackItem',{'ObjectRef':new.get('ObjectID')}))
    for number,entry in enumerate(entries):
        entry.set('Index',str(number))


def complete_timeline(root,lesson,timeline,*,fps=None):
    FRAME=frame_ticks(fps if fps is not None else (timeline.get("rate") or {}).get("fps",30))
    """Add motion to other authored layers and remove the imported text placeholders."""
    from production_layered_design import source_role

    objects=index(root)
    graphics=Graphics(root,fps=fps if fps is not None else (timeline.get("rate") or {}).get("fps",30))
    layers={s['id']:{l['id']:l for l in s['plan']['layers']} for s in lesson['scenes']}
    assets={x['id']:str(Path(x['path'])).casefold() for x in timeline['files']}
    replaced_files=set()
    retained=set()
    image_labels=0
    motion_counts=Counter()
    tracks=main_video_tracks(root,objects,timeline)
    background=None
    full_board=None
    for track_data,track in zip(timeline['video'],tracks,strict=True):
        rows=track_data['clips']
        clips=track.findall(CLIP_ITEMS)
        for i,(row,link) in enumerate(zip(rows,clips,strict=True)):
            clip=objects[ref(link)]
            item=clip.find('ClipTrackItem')
            start=int(item.findtext('TrackItem/Start','0'))
            end=int(item.findtext('TrackItem/End'))
            if end!=row['end']*FRAME or start<row['start']*FRAME:
                raise ValueError('Premiere 进出场与已确认时间线不一致')
            layer=layers[row['scene_id']][row['layer_id']] if 'layer_id' in row else None
            if row.get('board_role'):
                layer={'kind':'image','source':row['board_role']}
            if layer and source_role(layer.get('source'))=='background' and background is None and not row.get('motion_asset'):
                background=clip
            if layer and source_role(layer.get('source'))=='full' and full_board is None and not row.get('motion_asset'):
                full_board=clip
            if layer and (layer['kind']=='text' or native_shape(layer)):
                replaced_files.add(assets[row['fileId']])
                if layer['kind']=='text':
                    name=objects[ref(item.find('SubClip'))].find('Name')
                    name.text='文字 · '+layer['text'].splitlines()[0]
            else:
                if row['fileId'] in assets:
                    retained.add(assets[row['fileId']])
                if (row.get('production_transition') or layer and layer['kind'] in {'image','rect'}) and not row.get('motion_asset'):
                    label_image(media_clip(objects,clip))
                    image_labels+=1
    bumpers=timeline['video'][0]['clips']
    if not timeline.get('nestedSequences') and len(bumpers)==2 and [row['name'] for row in bumpers]==['intro','outro']:
        base=background if background is not None else full_board
        if base is not None and bumpers[0]['end']<bumpers[1]['start']:
            keep_background_during_transitions(graphics,objects,tracks[0],base,bumpers[0]['end'],bumpers[1]['start'],frame_step=FRAME)
            image_labels+=1
    removed=remove_unused_text_stills(root,objects,replaced_files-retained)
    return {'uncovered_transition_policy':'保留剪切，未覆盖的边缘不添加转场','motion_transitions':dict(motion_counts),'removed_graphic_stills':removed,
            'production_transition_clips':sum(bool(row.get('production_transition')) for t in timeline['video'] for row in t['clips']),
            'yellow_image_labels':image_labels}

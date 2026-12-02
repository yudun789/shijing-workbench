"""Translate an approved presenter window into a native Premiere opacity mask."""
import base64
import hashlib
import math
import struct
import uuid
from xml.etree import ElementTree as ET

from production_premiere_layers import TEMPLATE, ellipse_path, index, read_project, rectangle_path, ref, replace_payload
from production_presenter_frame import radius


MASK_TEMPLATE = TEMPLATE.with_name('native-presenter-mask.xml.gz')
OPACITY = 'AE.ADBE Opacity'
MASK = 'AE.ADBE AEMask2'
# Premiere stores a length-prefixed vector inside its versioned mask-path envelope.
PATH_ENVELOPE = bytes.fromhex('020000000100000056')
PATH_VERSION = 2
PEN_MASK_TYPE = 3
PATH_LENGTH = struct.Struct('<I')
PATH_FIELDS = struct.Struct('<II')
PATH_VERTEX = struct.Struct('<I6f')
CANVAS = (1920,1080)


def frame_geometry(layer):
    shot=layer['frame']
    border=shot['stroke_width']
    x,y,w,h=(layer[k] for k in ('x','y','w','h'))
    shape=shot['shape']
    outer={'kind':'rect','x':x,'y':y,'w':w,'h':h,'opacity':1,'color':shot['stroke'],
           'radius':radius(shape,w,h),'shape':shape}
    inner={**outer,'x':x+border,'y':y+border,'w':w-2*border,'h':h-2*border,'color':shot['fill']}
    inner['radius']=max(0,outer['radius']-border)
    return {'mask':inner,'backing':[outer,inner] if border else [inner]}


def components(chain,objects):
    return [objects[ref(node)] for node in chain.findall('ComponentChain/Components/Component')]


def parameters(component,objects):
    return {int(node.findtext('ParameterID')):node
            for node in (objects[ref(entry)] for entry in component.findall('Component/Params/Param'))}


def active_mask(opacity,objects):
    entry=opacity.find('SubComponents/SubComponent')
    if entry is None or len(opacity.findall('SubComponents/SubComponent'))!=1:
        raise ValueError('讲师视频缺少挂载在不透明度下的唯一蒙版')
    mask=objects[ref(entry)]
    if mask.findtext('MatchName')!=MASK:
        raise ValueError('不透明度下的组件不是 Premiere 原生蒙版')
    return mask


def value(param):
    return param.findtext('StartKeyframe').split(',')[1]


def write_value(param,target):
    node=param.find('StartKeyframe')
    fields=node.text.split(',')
    fields[1]=str(target)
    node.text=','.join(fields)


def projected_vertices(box):
    x,y,w,h=(box[k] for k in ('x','y','w','h'))
    shape=ellipse_path(w,h) if box['shape']=='ellipse' else rectangle_path(w,h,box['radius'])
    return [(kind,*((point+(x,y)[k%2])/CANVAS[k%2] for k,point in enumerate(points)))
            for kind,*points in PATH_VERTEX.iter_unpack(shape[8:-1])]


def mask_payload(box):
    vertices=projected_vertices(box)
    vector=PATH_FIELDS.pack(PATH_VERSION,len(vertices))+b''.join(PATH_VERTEX.pack(*v) for v in vertices)+b'\x01'
    return PATH_ENVELOPE+PATH_LENGTH.pack(len(vector))+vector


def binary(parameter):
    element=parameter.find('StartKeyframeValue')
    if element is None or element.get('Encoding')!='base64' or not (element.text or '').strip():
        raise ValueError('原生蒙版参数没有内嵌的 base64 字节')
    return base64.b64decode(''.join(element.text.split()),validate=True)


def decode_pen_path(blob):
    vector_start=len(PATH_ENVELOPE)+PATH_LENGTH.size
    start=vector_start+PATH_FIELDS.size
    if len(blob)<=start or not blob.startswith(PATH_ENVELOPE):
        raise ValueError('蒙版路径不是 Premiere 原生钢笔路径格式')
    declared,=PATH_LENGTH.unpack_from(blob,len(PATH_ENVELOPE))
    version,count=PATH_FIELDS.unpack_from(blob,vector_start)
    if (declared!=len(blob)-vector_start or version!=PATH_VERSION or count<3
            or len(blob)!=start+count*PATH_VERTEX.size+1 or blob[-1]!=1):
        raise ValueError('蒙版路径声明长度、实际字节长度、顶点数或闭合标记不符')
    vertices=list(PATH_VERTEX.iter_unpack(blob[start:-1]))
    for kind,x,y,ix,iy,ox,oy in vertices:
        if kind not in (0,1) or not all(map(math.isfinite,(x,y,ix,iy,ox,oy))):
            raise ValueError('蒙版路径含无效控制点')
        if kind==0 and (ix,iy,ox,oy)!=(x,y,x,y):
            raise ValueError('无曲柄顶点的控制点不等于顶点坐标')
    if len({v[1:3] for v in vertices})<3:
        raise ValueError('蒙版路径的有效顶点不足')
    return vertices


def tracker_field(blob):
    # Locate the single existing 36-character UUID in the authored tracker FlatBuffer.
    import re
    matches=list(re.finditer(rb'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',blob))
    if len(matches)!=1 or blob[matches[0].start()-4:matches[0].start()]!=b'\x24\0\0\0':
        raise ValueError('Premiere 蒙版跟踪器缺少原生 UUID 字段')
    return matches[0]


def mask_values(box):
    center=f"{(box['x']+box['w']/2)/1920:.15f}:{(box['y']+box['h']/2)/1080:.15f}"
    return {9:center,10:center,22:PEN_MASK_TYPE}


def add_mask(writer,chain,box,opacity_value):
    template=read_project(MASK_TEMPLATE)
    source=index(template)
    source_node=source[template.get('opacity')]
    memo={}
    opacity=writer.clone(source_node,memo,source)
    objects={node.get('ObjectID'):node for node in memo.values() if node.get('ObjectID')}
    mask=active_mask(opacity,objects)
    params=parameters(mask,objects)
    decode_pen_path(binary(params[7]))
    if int(value(params[22]))!=PEN_MASK_TYPE:
        raise ValueError('讲师蒙版母版不是 Premiere 原生钢笔蒙版')
    replace_payload(params[7].find('StartKeyframeValue'),mask_payload(box))
    mask.find('Component/InstanceName').text='01'
    tracker=binary(params[24])
    uid=tracker_field(tracker)
    replace_payload(params[24].find('StartKeyframeValue'),tracker[:uid.start()]+str(uuid.uuid4()).encode('ascii')+tracker[uid.end():])
    for number,target in mask_values(box).items():
        write_value(params[number],target)
    write_value(parameters(opacity,objects)[1],opacity_value*100)
    for name in ('DefaultOpacity','DefaultOpacityComponentID'):
        default=chain.find(name)
        if default is not None:
            chain.remove(default)
    parent=chain.find('ComponentChain')
    links=parent.find('Components')
    if links is None:
        links=ET.SubElement(parent,'Components',{'Version':'1'})
    ET.SubElement(links,'Component',{'Index':str(len(links)),'ObjectRef':opacity.get('ObjectID')})


def verify_mask(chain,objects,box,opacity_value):
    opacities=[node for node in components(chain,objects) if node.findtext('MatchName')==OPACITY]
    if len(opacities)!=1 or any(chain.find(name) is not None for name in ('DefaultOpacity','DefaultOpacityComponentID')):
        raise ValueError('讲师视频没有且仅有一个原生不透明度组件')
    opacity=opacities[0]
    if opacity.findtext('Component/Intrinsic')!='true':
        raise ValueError('讲师蒙版必须挂在视频片段的内置不透明度组件')
    if float(value(parameters(opacity,objects)[1]))!=opacity_value*100:
        raise ValueError('讲师图层不透明度与设计稿不同')
    mask=active_mask(opacity,objects)
    params=parameters(mask,objects)
    donor=read_project(MASK_TEMPLATE)
    source=index(donor)
    original=parameters(active_mask(source[donor.get('opacity')],source),source)
    path=binary(params[7])
    written=decode_pen_path(path)
    planned=projected_vertices(box)
    if len(written)!=len(planned) or any(a[0]!=b[0] or any(abs(x-y)>2e-7 for x,y in zip(a[1:],b[1:],strict=True))
                                       for a,b in zip(written,planned,strict=True)):
        raise ValueError('原生蒙版路径与设计稿内框几何不同')
    expected={**{n:value(original[n]) for n in (8,11,12,14,15,16,21)},**mask_values(box)}
    if any(value(params[n])!=str(target) for n,target in expected.items()):
        raise ValueError('原生蒙版的定位、变形或羽化参数回读不符')
    return {'opacity_component':opacity.get('ObjectID'),'mask_component':mask.get('ObjectID'),
            'mask_match_name':MASK,'path_parameter':params[7].get('ObjectID'),
            'closed':bool(path[-1]),'vertices':len(written),'path_bytes':len(path),
            'path_sha256':hashlib.sha256(path).hexdigest(),
            'path_header':path[:len(PATH_ENVELOPE)+PATH_LENGTH.size+4].hex(),
            'declared_vector_bytes':PATH_LENGTH.unpack_from(path,len(PATH_ENVELOPE))[0],
            'decoded_vertices':[{'kind':kind,'point':[x,y],'incoming':[ix,iy],'outgoing':[ox,oy]}
                                for kind,x,y,ix,iy,ox,oy in written],
            'tracker_uuid':tracker_field(binary(params[24])).group().decode('ascii'),
            'feather':float(value(params[14])),
            'position':value(params[9]),'anchor':value(params[10]),'type':int(value(params[22])),
            'donor_sha256':donor.get('pen_source_sha256')}

"""Read-only preflight for the donor formats used by the offline Premiere writer."""

import base64
import copy
import struct
from xml.etree import ElementTree as ET
from zlib import error as ZlibError

import production_premiere_layers as graphics
import production_premiere_masks as masks
from production_media import sha


CONTRACT_VERSION=1
READ_ERRORS=(OSError,ValueError,TypeError,KeyError,AttributeError,IndexError,StopIteration,EOFError,
             ET.ParseError,ZlibError,struct.error)


def text_payloads(writer):
    result=[]
    for alignment,link in zip(('left','center'),writer.names[1:],strict=True):
        component=writer.source[graphics.ref(link)]
        param=copy.deepcopy(writer.source[graphics.ref(component.find('Component/Params/Param'))])
        original=base64.b64decode(param.findtext('StartKeyframeValue'))
        graphics.style(param,{'align':alignment,'color':'#123456','size':36,'text':'Compatibility probe'},'ProbeFont')
        blob=base64.b64decode(param.findtext('StartKeyframeValue'),validate=True)
        if struct.unpack_from('<I',blob)[0]!=len(blob)-12 or b'Compatibility probe' not in blob or b'ProbeFont' not in blob:
            raise ValueError('原生文字模板试写后无法读回字节')
        result.append({'alignment':alignment,'object_id':param.get('ObjectID'),
                       'donor_bytes':len(original),'probe_bytes':len(blob)})
    return result


def shape_paths(writer):
    from sample_pr_graphics import shape_path

    result=[]
    for shape,radius,expected in (('rect',0,4),('rect',12,8),('ellipse',0,4)):
        chain,_=writer.shape_chain({'shape':shape,'radius':radius,'x':0,'y':0,'w':100,'h':60,
                                    'opacity':1,'color':'#123456'})
        objects=graphics.index(writer.root)
        component=objects[graphics.ref(chain.find('.//Component'))]
        param=objects[graphics.ref(component.find('Component/Params/Param'))]
        path=shape_path(base64.b64decode(param.findtext('StartKeyframeValue'),validate=True))
        if not path['closed'] or len(path['vertices'])!=expected:
            raise ValueError('原生形状模板试写后的闭合路径或顶点数不符')
        result.append({'shape':shape,'radius':radius,'vertices':len(path['vertices'])})
    return result


def mask_path(root):
    objects=graphics.index(root)
    opacity=objects[root.get('opacity')]
    mask=masks.active_mask(opacity,objects)
    params=masks.parameters(mask,objects)
    blob=masks.binary(params[7])
    vertices=masks.decode_pen_path(blob)
    masks.tracker_field(masks.binary(params[24]))
    if (int(masks.value(params[22]))!=masks.PEN_MASK_TYPE or root.get('active_mask')!=mask.get('ObjectID')
            or root.get('pen_path')!=params[7].get('ObjectID') or masks.OPACITY!=opacity.findtext('MatchName')):
        raise ValueError('原生讲师蒙版的组件、路径或钢笔类型标识不符')
    return {'component':mask.get('ObjectID'),'path_parameter':params[7].get('ObjectID'),
            'bytes':len(blob),'vertices':len(vertices),'pen_format_version':masks.PATH_VERSION}


def project_structure(path,root):
    from production_premiere_offline import NativeTimeline

    template=NativeTimeline(path)
    if template.sequence_donor is None or any(node is None for node in template.track_types.values()):
        raise ValueError('所登记的样品工程缺少可克隆的音视频序列或轨道')
    return {'sequence_donor':template.sequence_donor[-1].findtext('Name'),
            'tracks':sorted(template.track_types),
            'created_build':root.findtext('.//MZ.BuildVersion.Created'),
            'modified_build':root.findtext('.//MZ.BuildVersion.Modified'),
            'transition_instances_in_source':len(root.findall('VideoTransitionTrackItem'))}


def inspect(donor,*,text_template=None,shape_template=None,mask_template=None):
    """Verify local writing contracts. Premiere rendering still needs a manual check."""
    text_template=text_template or graphics.TEMPLATE
    shape_template=shape_template or graphics.SHAPE_TEMPLATE
    mask_template=mask_template or masks.MASK_TEMPLATE

    def writer():
        return graphics.Graphics(ET.Element('PremiereData'),text_template=text_template,
                                 shape_template=shape_template,mask_template=mask_template)

    checks=(('native_text',text_template,'GraphicsTemplate',None,lambda _:text_payloads(writer())),
            ('native_shape',shape_template,'PremiereData','3',lambda _:shape_paths(writer())),
            ('presenter_mask',mask_template,'PremiereData',None,mask_path),
            ('project_donor',donor,'PremiereData','3',lambda root:project_structure(donor,root)))
    rows={}
    for name,path,tag,schema,check in checks:
        row=rows[name]={'path':str(path),'status':'blocked','sha256':None}
        try:
            row['sha256']=sha(path)
            root=graphics.read_project(path)
            row.update(xml_root=root.tag,xml_schema_version=root.get('Version'),root_attributes=dict(root.attrib))
            if root.tag!=tag or root.get('Version')!=schema:
                raise ValueError(f'不支持的 XML 母版格式：{root.tag} / {root.get("Version")}')
            row['proof']=check(root)
            row['status']='verified_offline'
        except READ_ERRORS as exc:
            row['error']=f'{type(exc).__name__}: {exc}'
    return {'contract_version':CONTRACT_VERSION,'templates':rows,
            'status':'blocked' if any(row['status']=='blocked' for row in rows.values()) else 'verified_offline',
            'host_status':'pending_manual','transition_source':'approved_sample_cases',
            'legacy_transition_template':'not_used_by_offline_writer'}

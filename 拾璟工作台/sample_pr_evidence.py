"""Read attached sequence objects only. All times in each sequence are local to it."""
import json
import subprocess
import hashlib
from datetime import datetime, timezone
import base64
import binascii
import struct
from collections import defaultdict
from pathlib import Path

from production_premiere_layers import CHAIN, CLIP_ITEMS, SECOND, index, read_project, ref
from sample_pr_graphics import shape_appearance, shape_path, text_style
from sample_pr_instances import instances, transform


def origin(match, intrinsic=False):
    if intrinsic or match.startswith(('AE.ADBE ', 'PR.ADBE ', 'ADBE ', 'Internal ')):
        return 'adobe'
    if match.startswith('AE.AE_Impact_'):
        return 'external'
    return 'unverified'


def environment_inventory():
    home=Path(__file__).parent/'tools/premiere-mcp'
    result={'checked_at':datetime.now(timezone.utc).isoformat(),'catalogs':{}}
    try:
        process=subprocess.run([str(home/'setup/payload/node/node.exe'),str(home/'check-connection.mjs'),'--inventory'],
                               capture_output=True,timeout=60,encoding='utf-8',errors='replace',
                               creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        report=json.loads(process.stdout.strip())
        result.update(status=report['status'], catalogs=report.get('catalogs',{}),
                      checked_at=report.get('checked_at'), bridge_version=report.get('server_version'))
    except (OSError,subprocess.TimeoutExpired,ValueError,KeyError):
        result['status']='Premiere 主机目录查询不可用'
    return result


def installation(name, locations, inventory, intrinsic=False):
    statuses={}
    for kind in locations:
        catalog=inventory.get('catalogs',{}).get(kind,{})
        if name and name in catalog.get('names',[]):
            state='installed'
        elif name and catalog.get('complete') and not intrinsic:
            state='missing'
        else:
            state='unknown'
        statuses[kind]=state
    states=set(statuses.values())
    return ('missing' if 'missing' in states else 'unknown' if 'unknown' in states else 'installed'),statuses


def timing(node, path):
    values=[node.findtext(path+'/'+key) for key in ('Start','End')]
    return [int(value)/SECOND if value is not None else None for value in values]


def read_parameter(node):
    row = {'id': node.get('ObjectID'), 'name': node.findtext('Name') or '',
           'parameter_id': node.findtext('ParameterID')}
    initial = node.findtext('StartKeyframe')
    if initial and ',' in initial:
        row['initial_value'] = initial.split(',')[1]
        row['initial_record'] = initial
    if node.find('StartKeyframeValue') is not None:
        row['binary_hash'] = node.find('StartKeyframeValue').get('BinaryHash')
    frames = []
    for record in (node.findtext('Keyframes') or '').strip(';').split(';'):
        if not record:
            continue
        parts = record.split(',')
        if len(parts) < 3:
            frames.append({'unparsed': record})
            continue
        try:
            tick = int(parts[0])
        except ValueError:
            frames.append({'unparsed': record})
            continue
        frames.append({'ticks': tick, 'media_seconds': tick / SECOND, 'value': parts[1],
                       'interpolation_code': parts[2], 'curve_fields': parts[3:]})
    if frames:
        row['keyframes'] = frames
    return row


def inspect_project(path, inventory=None):
    from production_media import fingerprint
    file_state = fingerprint(path)
    root = read_project(path)
    objects = index(root)
    binaries = {n.get('BinaryHash'): n.text for n in root.iter('StartKeyframeValue')
                if n.get('BinaryHash') and (n.text or '').strip()}
    warnings = []
    components = {}
    uses = defaultdict(set)

    def resolve(link):
        if link is None:
            return None
        identifier = ref(link)
        node = objects.get(identifier)
        if node is None:
            warnings.append('缺少工程对象 ' + str(identifier))
        return node

    def component(node):
        key = node.get('ObjectID')
        if key in components:
            return key
        descriptor = node.find('Component')
        if descriptor is None:
            descriptor = node.find('AudioComponent/Component')
        match = node.findtext('MatchName') or node.findtext('FilterMatchName') or ''
        intrinsic = descriptor is not None and descriptor.findtext('Intrinsic') == 'true'
        item = {'match_name': match, 'display_name': descriptor.findtext('DisplayName') if descriptor is not None else None,
                'instance_name': descriptor.findtext('InstanceName') if descriptor is not None else None,
                'intrinsic': intrinsic,
                'origin': origin(match,intrinsic), 'xml_tag':node.tag,
                'parameters': [], 'subcomponents': []}
        components[key] = item
        decoders = {'AE.ADBE Text': {'1': ('text', text_style)},
                    'AE.ADBE Shape': {'1': ('path', shape_path), '2': ('appearance', shape_appearance)}}
        for link in descriptor.findall('Params/Param') if descriptor is not None else []:
            param = resolve(link)
            if param is None:
                continue
            fields = read_parameter(param)
            item['parameters'].append(fields)
            decoder = decoders.get(match, {}).get(fields['parameter_id'])
            if decoder:
                label, decode = decoder
                value = param.find('StartKeyframeValue')
                try:
                    if value is None:
                        raise ValueError('缺少载荷')
                    data = (value.text or '').strip() or binaries.get(value.get('BinaryHash'), '')
                    if not data:
                        raise ValueError('缺少载荷')
                    item[label] = decode(base64.b64decode(data))
                except (ValueError, KeyError, IndexError, struct.error, binascii.Error):
                    warnings.append(f'组件 {key} 参数 {fields["id"]} 的 {label} 载荷未解码')
        for link in node.findall('SubComponents/SubComponent'):
            sub = resolve(link)
            if sub is not None:
                item['subcomponents'].append(component(sub))
        decoded = transform(item)
        if decoded:
            item['transform'] = decoded
        return key

    def note_use(key, location, visited):
        if key in visited:
            return
        visited.add(key)
        item = components[key]
        uses[item['match_name']].add(location)
        for child in item['subcomponents']:
            note_use(child, location, visited)

    sequences = []
    for seq in root.findall('Sequence'):
        sequence = {'id': seq.get('ObjectUID') or seq.get('ObjectID'), 'name': seq.findtext('Name'),
                    'layers': [], 'transitions': [], 'video_tracks': 0, 'fps': None,
                    'audio_layers':[], 'audio_transitions':[], 'audio_tracks':0}
        sequences.append(sequence)
        for link in seq.findall('TrackGroups/TrackGroup/Second'):
            group = resolve(link)
            if group is None or group.tag not in {'VideoTrackGroup','AudioTrackGroup'}:
                continue
            is_video = group.tag == 'VideoTrackGroup'
            layer_kind, transition_kind = ('layer','transition') if is_video else ('audio_layer','audio_transition')
            layers, transitions = ('layers','transitions') if is_video else ('audio_layers','audio_transitions')
            track_count = 'video_tracks' if is_video else 'audio_tracks'
            step = int(group.findtext('TrackGroup/FrameRate', '0'))
            if is_video:
                sequence.update(frame_rect=group.findtext('FrameRect'), fps=SECOND / step if step else None)
            for order, track_link in enumerate(group.findall('TrackGroup/Tracks/Track')):
                track = resolve(track_link)
                if track is None:
                    continue
                sequence[track_count] += 1
                track_id = ('V' if is_video else 'A') + str(int(track_link.get('Index', order)) + 1)
                for item_link in track.findall(CLIP_ITEMS):
                    clip = resolve(item_link)
                    if clip is None:
                        continue
                    sub = resolve(clip.find('ClipTrackItem/SubClip'))
                    source_clip = resolve(sub.find('Clip')) if sub is not None else None
                    source = resolve(source_clip.find('Clip/Source')) if source_clip is not None else None
                    nested = source.find('SequenceSource/Sequence') if source is not None else None
                    layer = {'id': clip.get('ObjectID'), 'track': track_id,
                             'name': sub.findtext('Name') if sub is not None else None,
                             'span': timing(clip, 'ClipTrackItem/TrackItem'), 'components': []}
                    layer['source_ref'] = {'sequence_id': sequence['id'], 'track': track_id, 'object_id': clip.get('ObjectID')}
                    layer['transition_refs'] = {edge: ref(node) for edge in ('head','tail')
                                                if (node := clip.find('ClipTrackItem/'+edge.title()+'Transition')) is not None}
                    if source_clip is not None:
                        value=source_clip.findtext('Clip/InPoint')
                        layer['media_in_seconds'] = int(value)/SECOND if value is not None else None
                    if nested is not None:
                        layer['nested_sequence_id'] = ref(nested)
                    chain = resolve(clip.find(CHAIN))
                    if chain is not None:
                        for effect in chain.findall('ComponentChain/Components/Component'):
                            target = resolve(effect)
                            if target is not None:
                                key = component(target)
                                layer['components'].append(key)
                                note_use(key, layer_kind, set())
                    sequence[layers].append(layer)
                for item_link in track.findall('ClipTrack/TransitionItems/TrackItems/TrackItem'):
                    node = resolve(item_link)
                    if node is None:
                        continue
                    tr = node.find('TransitionTrackItem')
                    if tr is None:
                        continue
                    match = tr.findtext('MatchName') or tr.findtext('FilterMatchName') or ''
                    uses[match].add(transition_kind)
                    event = {'id': node.get('ObjectID'), 'track': track_id, 'match_name': match,
                             'name': tr.findtext('DisplayName'), 'incoming': tr.findtext('HasIncomingClip'),
                             'outgoing': tr.findtext('HasOutgoingClip'), 'span': timing(tr, 'TrackItem')}
                    target = resolve(node.find('VideoFilterComponent' if is_video else 'AudioFilterComponent'))
                    event['source_ref'] = {'sequence_id': sequence['id'], 'track': track_id, 'object_id': node.get('ObjectID')}
                    if target is not None:
                        event['component'] = component(target)
                    sequence[transitions].append(event)
        items=sequence['layers']+sequence['transitions']
        for row in items:
            if None in row['span']:
                warnings.append(f"片段或转场 {row['id']} 缺少时间字段")
        ends=[row['span'][1] for row in items]
        sequence['duration']=max(ends) if ends and None not in ends else None
    if fingerprint(path) != file_state:
        raise ValueError('解析期间样品工程已变化')
    if not any(seq['layers'] for seq in sequences):
        warnings.append('未找到序列的视频片段')
    env=environment_inventory() if inventory is None else inventory
    dependencies=[]
    for name,kinds in sorted(uses.items()):
        intrinsic=any(item['intrinsic'] for item in components.values() if item['match_name']==name)
        status,details=installation(name,kinds,env,intrinsic)
        dependencies.append({'match_name':name,'origin':origin(name,intrinsic),'used_as':sorted(kinds),
                             'installation':status,'by_usage':details})
        if status!='installed':
            warnings.append(('缺少效果：' if status=='missing' else '无法确认安装：')+
                            (name or '空标识')+'（'+str(env.get('status') or '目录覆盖受限')+'）')
    checked={k:v for k,v in env.items() if k!='catalogs'}
    checked['catalogs']={}
    for kind, catalog in env.get('catalogs',{}).items():
        names=sorted(catalog.get('names') or [])
        checked['catalogs'][kind]={**{k:v for k,v in catalog.items() if k!='names'},
                                   'count':len(names),'sha256':hashlib.sha256(json.dumps(names,ensure_ascii=False).encode()).hexdigest()}
    return {'source': 'pr_project', 'file': Path(path).name, 'fingerprint': file_state,
            'sequences': sequences, 'components': components, 'dependencies': dependencies,'environment':checked,
            'warnings': sorted(set(warnings)), 'instances':instances(sequences,components)}

"""Decode attached transforms and retain the locations of animation evidence."""
from collections import defaultdict
import math


TRANSFORM_FIELDS = {
    'AE.ADBE Motion': ('1', '2', '3', '6'),
    'AE.ADBE Graphic Group': ('1', '2', '3', '6'),
    'AE.ADBE Text': ('3', '4', '5', '9'),
    'AE.ADBE Shape': ('4', '5', '6', '10'),
    '图形剪辑变换': ('1', '2', '3', '7'),
}


def _values(raw, point):
    if not isinstance(raw, str):
        return None
    try:
        values = [float(value) for value in raw.split(':')]
    except ValueError:
        return None
    if len(values) != (2 if point else 1) or not all(map(math.isfinite, values)):
        return None
    return values if point else values[0]


def transform(component):
    match = component['match_name']
    if not match and component['display_name'] == '剪辑':
        match = '图形剪辑变换'
    ids = TRANSFORM_FIELDS.get(match)
    if not ids:
        return {}
    names = ('position', 'scale', 'horizontal_scale', 'anchor')
    keys = dict(zip(ids, names))
    result = {}
    for param in component['parameters']:
        field = keys.get(param['parameter_id'])
        if not field:
            continue
        point = field in {'position', 'anchor'}
        value = _values(param.get('initial_value'), point)
        keys_in_time = [{**frame, 'decoded_value': _values(frame.get('value'), point)}
                        for frame in param.get('keyframes', []) if 'ticks' in frame]
        result[field] = {'parameter_object_id': param['id'], 'parameter_id': param['parameter_id'],
                         'initial': value, 'raw_initial': param.get('initial_value'),
                         'unit': 'normalized_pair' if point else 'percent',
                         'static_decode': 'decoded' if value is not None else 'missing_or_unsupported',
                         'dynamic_keys': keys_in_time}
    return result


def flatten(keys, components):
    seen = set()

    def walk(ids):
        for key in ids:
            if key in seen:
                continue
            seen.add(key)
            yield key
            yield from walk(components[key].get('subcomponents', []))

    return list(walk(keys))


def instances(sequences, components):
    transitions, keys, combinations = [], [], []
    for seq in sequences:
        layers = seq['layers'] + seq.get('audio_layers', [])
        owners = defaultdict(list)
        for layer in layers:
            for edge, match in layer.get('transition_refs', {}).items():
                owners[match].append({'edge': edge, 'object_id': layer['id'], 'track': layer['track'],
                                      'name': layer['name'], 'span': layer['span']})
        for row in seq['transitions'] + seq.get('audio_transitions', []):
            links = owners[row['id']]
            edges = {owner['edge'] for owner in links}
            direction = {'head': 'entry', 'tail': 'exit'}
            phase = direction[next(iter(edges))] if len(edges) == 1 else (
                'cross_clip' if edges == {'head','tail'} else 'unresolved')
            lo, hi = row['span']
            length = round((hi-lo)*seq['fps'], 6) if lo is not None and hi is not None and seq['fps'] else None
            transitions.append({**row, 'sequence':seq['name'], 'phase':phase, 'owners':links,
                                'sequence_frames':length,
                                'trigger':{'source':'explicit_clip_edge' if links else 'unresolved',
                                           'description':'由工程片段头尾引用定位' if links else '工程片段头尾未回指'}})
        for layer in layers:
            component_ids = flatten(layer['components'], components)
            dynamic = []
            attached_effects = []
            for key in component_ids:
                item = components[key]
                curves = [p for p in item['parameters'] if any('ticks' in f for f in p.get('keyframes', []))]
                if curves:
                    entry = {'sequence': seq['name'], 'location': layer['source_ref'], 'layer':layer['name'],
                             'span':layer['span'], 'media_in_seconds':layer.get('media_in_seconds'),
                             'component_id':key, 'match_name':item['match_name'], 'parameters':curves,
                             'trigger':{'source':'keyframe_parameter_time','semantic_cause':'unverified'}}
                    keys.append(entry)
                    dynamic.append(entry)
                if item['match_name'] and not item['intrinsic'] and not item['match_name'].startswith(
                        ('AE.ADBE Graphic Group','AE.ADBE Shape','AE.ADBE Text','AE.ADBE AEMask')):
                    attached_effects.append(key)
            if dynamic and (attached_effects or layer.get('transition_refs')):
                combinations.append({'sequence':seq['name'],'location':layer['source_ref'],'span':layer['span'],
                                     'attached_effects':attached_effects,'transition_refs':layer.get('transition_refs',{}),
                                     'keyed_components':dynamic,'trigger':{'source':'same_layer_attachment',
                                         'semantic_cause':'unverified','temporal_overlap':'unverified'}})
    return {'transitions':transitions,'keyframed_components':keys,'effect_with_keys_candidates':combinations}

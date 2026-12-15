"""Project skins, reviewed public skeletons and their compact provenance."""
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
import re

from atomic_json import read, write
from decision_engine import digest
from production_store import now, project_status, require_active_project

VERSION = 1
VARIANT_DISTANCE = .10
ROLES = ('title', 'body', 'presenter', 'side_board', 'images')
ROLE_COLORS = {'title':'dimgray', 'body':'darkgray', 'presenter':'gray',
               'side_board':'gainsboro', 'images':'silver'}


def project_file(store, pid):
    return store.folder(pid)/'_工作台库'/'library.json'


def public_file(store):
    return store.directory/'global_library'/'skeletons.json'


def project_library(store, pid):
    path = project_file(store, pid)
    library = read(path) if path.is_file() else {'schema': VERSION, 'samples': {}, 'reviews': [],
                                             'corrections': {}, 'patterns_used': {}, 'closure': None,
                                             'approved_skin': None}
    library.setdefault('manual_promotions', [])
    library.setdefault('allow_novel', True)
    library.setdefault('approved_patterns', {})
    used = library.setdefault('patterns_used', {})
    prefs = library.setdefault('skeleton_preferences', {})
    for key in list(used):
        if prefs.setdefault(key, 'preferred') != 'preferred':
            used.pop(key)
    for key, status in prefs.items():
        if status == 'preferred' and key not in used:
            item = library['approved_patterns'].get(key) or public_library(store)['skeletons'].get(key)
            if item:
                used[key] = item['version']
    return library


def public_library(store):
    path = public_file(store)
    return read(path) if path.is_file() else {'schema': VERSION, 'skeletons': {}, 'reviews': [], 'corrections': {}}


def evidence_folder(store, pid, sample_id):
    from core import within
    parent = store.folder(pid)/'_工作台库'/'evidence'
    return within(parent/sample_id, parent)


def _summary(values):
    return {'median': round(median(values), 5), 'range': [round(min(values), 5), round(max(values), 5)]}


def _boxes(layout, role):
    value = layout.get(role)
    return value if role == 'images' else [value]


def _shape(row):
    return (row['mode'], row['content_type'], tuple((r, len(_boxes(row['layout'],r))) for r in ROLES if r in row['layout']))


def _distance(left, right):
    values = [abs(a-b) for role in left for x,y in zip(_boxes(left,role),_boxes(right,role)) for a,b in zip(x,y)]
    return sum(values)/len(values)


def _geometry(rows):
    layout = rows[0]['layout']
    groups = {}
    for role in ROLES:
        if role not in layout:
            continue
        values = []
        for slot in range(len(_boxes(layout, role))):
            values.append([_summary([_boxes(row['layout'],role)[slot][axis] for row in rows]) for axis in range(4)])
        groups[role] = values
    return groups


def _representative(stats):
    groups = {role:[[axis['median'] for axis in values] for values in boxes] for role,boxes in stats.items()}
    return {role:(boxes if role=='images' else boxes[0]) for role,boxes in groups.items()}


def _preview(layout):
    rectangles = []
    for role in ('side_board','presenter','images','body','title'):
        if role not in layout:
            continue
        for x,y,w,h in _boxes(layout,role):
            rectangles.append(f'<rect x="{x*160:.1f}" y="{y*90:.1f}" width="{w*160:.1f}" height="{h*90:.1f}" fill="{ROLE_COLORS[role]}"/>')
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 90">'
            '<rect width="160" height="90" fill="whitesmoke"/>' + ''.join(rectangles) + '</svg>')


def _source(row):
    return {key:row[key] for key in ('project_id','sample_id','video_sha256','project_sha256',
                                    'sequence_uid','second','frame_index','frame_sha256','objects')}


def _candidate(signature, rows):
    # Each course contributes one geometric representative, regardless of how often it repeats on screen.
    by_sample = defaultdict(list)
    for row in rows:
        by_sample[row['sample_id']].append(row)
    representatives = [{'layout': _representative(_geometry(group))} for group in by_sample.values()]
    geometry = _geometry(representatives)
    layout = _representative(geometry)
    evidence = sorted((_source(row) for row in rows), key=lambda r: (r['sample_id'], r['second'], r['frame_sha256']))
    projects = sorted({row['project_id'] for row in rows})
    count = sorted(Counter(row['align'] for row in rows if row['align'] != 'unknown').items(),
                   key=lambda item:(-item[1],item[0]))
    ratios = {}
    for key in ('title_body_scale','image_to_text_area','image_aspect'):
        by_lesson = [median(values) for items in by_sample.values()
                     if (values := [row['metrics'][key] for row in items if key in row['metrics']])]
        if by_lesson:
            ratios[key] = {**_summary(by_lesson), 'sample_count':len(by_lesson)}
    return {'id': digest([signature, [(r['sample_id'],r['frame_sha256']) for r in evidence]])[:24],
            'mode': signature[0], 'content_type': signature[1], 'slots': dict(signature[2]), 'geometry':geometry,
            'layout':layout, 'relationships':ratios, 'align':count[0][0] if count else None,
            'projects':projects, 'sample_count':len(by_sample), 'frame_count':len(evidence),
            'observed_roles':sorted(layout), 'thumbnail':_preview(layout), 'source_refs':evidence,
            'applies':'与本骨架的内容结构及组件槽位相符',
            'exceptions':'不同组织结构或缺少必需槽位时另选骨架'}


def _relation(item, approved, variant=False):
    same = [row for row in approved.values() if _shape(row)==_shape(item)]
    matching = min(same,key=lambda r:_distance(r['layout'],item['layout']),default=None)
    if matching and _distance(matching['layout'],item['layout'])<=VARIANT_DISTANCE:
        return {**item,'relation':'duplicate','target':matching['id']}
    if matching or variant:
        return {**item,'relation':'variant','target':matching['id'] if matching else None}
    return {**item,'relation':'new','target':None}


def candidates(samples, approved):
    by_structure = defaultdict(list)
    seen = set()
    for sample in sorted(samples, key=lambda s:s['sample_id']):
        for row in sample['observations']:
            key = (row['sample_id'], row['frame_sha256'])
            if key in seen or not row['layout'] or row['content_type'] == 'other':
                continue
            seen.add(key)
            by_structure[_shape(row)].append(row)
    result = []
    for signature, observations in by_structure.items():
        groups = []
        for row in observations:
            group = next((g for g in groups if _distance(row['layout'],g[0]['layout'])<=VARIANT_DISTANCE),None)
            if group is None:
                groups.append([row])
            else:
                group.append(row)
        for group in groups:
            result.append(_relation(_candidate(signature,group),approved,variant=len(groups)>1))
    return sorted(result,key=lambda row:(-len(row['projects']),-row['sample_count'],-row['frame_count'],row['id']))


def sample_index(analysis):
    sample = analysis['sample']
    sequence = analysis['sequence']
    display = {key:sample[key] for key in ('sample_id','project_id','label','video_sha256','project_sha256')}
    display.update(sequence_uid=sequence['id'], sequence_name=sequence['name'],
                   frame_count=len(analysis['frames']), media=analysis.get('media_index', []))
    rows, style = [], []
    from sample_video_evidence import measurements
    from pathlib import Path
    for item in analysis['frames']:
        fr, raw = item['frame'], item['observation']
        metrics = dict(measurements(raw))
        if metrics.get('title_size') and metrics.get('body_size'):
            metrics['title_body_scale'] = metrics['title_size']/metrics['body_size']
        measured = {key:metrics[key] for key in ('title_body_scale','image_to_text_area','image_aspect') if key in metrics}
        rows.append({**{k:display[k] for k in ('sample_id','project_id','video_sha256','project_sha256','sequence_uid')},
                     'mode':raw['mode'], 'content_type':raw['content_type'], 'align':raw['align'],
                     'second':fr['second'], 'frame_index':fr['frame_index'], 'frame_sha256':fr['sha256'],
                     'layout':item['layout'], 'metrics':measured,
                     'objects':[{**match['source_ref'], 'component_id':match['component_id']}
                                for match in item['project_matches']]})
        title = raw.get('title') or {}
        origins = title.get('field_sources', {})
        observed = {key:title[key] for key in ('weight','background','color','radius','marker')
                    if key in title and origins.get(key)=='sample_estimate'}
        visual = {key:metrics[key] for key in ('body_color','title_background_state','title_marker_state')
                  if key in metrics}
        native = [{key:match[key] for key in ('font','color','size','source_ref','component_id')}
                  for match in item['project_matches']]
        if native or observed or visual:
            style.append({'second':fr['second'], 'frame_sha256':fr['sha256'], 'frame':Path(fr['path']).name,
                          'title_estimate':observed, 'other_estimates':visual, 'native_title':native})
    return {**display, 'observations':rows, 'style_evidence':style}


def install(store, pid, indices):
    with store.lock:
        project = store.load(pid)
        if project_status(project) != 'active':
            raise ValueError('项目已经归档，不能改变样品库')
        library = project_library(store,pid)
        assigned = {(sample['video_sha256'],sample['project_sha256']) for sample in _all_samples(store)
                    if sample['project_id']!=pid}
        for sample in indices:
            if sample['project_id'] != pid:
                raise ValueError('样品证据必须属于当前项目')
            if (sample['video_sha256'],sample['project_sha256']) in assigned:
                raise ValueError('同一对成片和工程已经登记在其他项目')
            library['samples'][sample['sample_id']] = sample
        write(project_file(store,pid),library)


def _reviewed(rows, corrections, reviews):
    current = {}
    for row in rows:
        core = {**row, **corrections.get(row['id'],{})}
        core['token'] = digest({k:v for k,v in core.items() if k not in ('relation','target')})
        decision = next((x for x in reversed(reviews) if x['token']==core['token']
                         and x['decision'] in ('approve','reject')),None)
        core['status'] = decision['decision'] if decision else 'pending'
        current[row['id']] = core
    return current


def _all_samples(store):
    return [sample for project in store.list(include_inactive=True)
            if project['status'] != 'deleted'
            for sample in project_library(store,project['id'])['samples'].values()]


def _skin(samples):
    title = defaultdict(Counter)
    body = Counter()
    assets = {}
    markers = []
    for sample in samples:
        for row in sample['style_evidence']:
            for key,value in row['title_estimate'].items():
                if key=='marker':
                    markers.append({'estimate':value,'sample_id':sample['sample_id'],
                                    'second':row['second'],'frame_sha256':row['frame_sha256']})
                elif type(value) in (str,int,float):
                    title[key][value] += 1
            for native in row['native_title']:
                if native['font']:
                    title['font'][native['font']] += 1
            if (color := row['other_estimates'].get('body_color')):
                body[color] += 1
        for asset in sample['media']:
            assets[(sample['sample_id'],asset['media_uid'])] = {'sample_id':sample['sample_id'],**asset}
    if not samples:
        return None
    result = {'title_roles':{k:v.most_common() for k,v in sorted(title.items())},
              'body_colors':body.most_common(),
              'marker_observations':markers,'media_index':list(assets.values()), 'image_style':'待项目审核',
              'sample_ids':sorted(s['sample_id'] for s in samples)}
    result['token'] = digest(result)
    return result


def imported_sample_pair(store, pid, project=None):
    project = project if project is not None else store.load(pid)
    shared = project.get('shared') or {}
    paths = {}
    for role, suffixes in (('sample', {'.mp4', '.mov', '.mxf', '.mkv'}),
                           ('sample_project', {'.prproj'})):
        asset = shared.get(role) or {}
        value = asset.get('path')
        if not value:
            continue
        try:
            path = store.owned_path(pid, value)
        except (ValueError, OSError):
            continue
        if path.is_file() and path.suffix.lower() in suffixes:
            paths[role] = path
    result = {'ready': len(paths) == 2, 'has_video': 'sample' in paths,
              'has_project_file': 'sample_project' in paths}
    if result['ready']:
        video, project_file = paths['sample'], paths['sample_project']
        label = Path((shared.get('sample') or {}).get('display_name') or video.name).stem.strip()[:120]
        label = label or str(project.get('name') or '').strip()[:120] or video.stem[:120]
        result.update(label=label, video=str(video), video_name=video.name,
                      project_file=str(project_file), project_name=project_file.name)
    return result


_TIERS = {'preferred':'本项目主动加入优先', 'project_approved':'本项目已批准版式',
          'public_approved':'公共骨架库匹配候选'}


def skeleton_candidates(library, public, *, mode=None, content_type=None):
    local = library.get('approved_patterns', {})
    prefs = {**dict.fromkeys(library.get('patterns_used', {}), 'preferred'),
             **library.get('skeleton_preferences', {})}
    candidates = []
    for key, row in {**public['skeletons'], **local}.items():
        if prefs.get(key) == 'excluded' or mode and row.get('mode') != mode:
            continue
        if content_type and row.get('content_type') != content_type:
            continue
        tier = ('preferred' if prefs.get(key)=='preferred' else
                'project_approved' if key in local else 'public_approved')
        candidates.append(dict(row, id=key, priority_tier=tier, recommend_reason=_TIERS[tier]))
    candidates.sort(key=lambda r: (list(_TIERS).index(r['priority_tier']), -r.get('sample_count',0),
                                   -r.get('frame_count',0), r['id']))
    return dict(candidates=candidates, preferred_ids=[r['id'] for r in candidates if r['priority_tier']=='preferred'],
                excluded_ids=sorted(k for k,v in prefs.items() if v=='excluded'),
                allow_novel=library.get('allow_novel', True))


def select_skeleton_candidates(store, project, *, mode=None, content_type=None):
    with store.lock:
        return skeleton_candidates(project_library(store, project['id']), public_library(store),
                                   mode=mode, content_type=content_type)


def set_skeleton_policy(store, pid, *, skeleton_id=None, status=None, version=None, allow_novel=None):
    with store.lock:
        require_active_project(store.load(pid))
        library = project_library(store,pid)
        if allow_novel is not None:
            if type(allow_novel) is not bool:
                raise ValueError('允许新创须为布尔值')
            library['allow_novel'] = allow_novel
        if skeleton_id is not None or status is not None or allow_novel is None:
            if status not in ('preferred','default','excluded'):
                raise ValueError('骨架策略无效')
            row = library['approved_patterns'].get(skeleton_id) or public_library(store)['skeletons'].get(skeleton_id)
            if not row or version is not None and version != row['version']:
                raise ValueError('骨架版本已变化，请刷新后选择')
            preferences = library['skeleton_preferences']
            if status == 'default':
                preferences.pop(skeleton_id, None)
            else:
                preferences[skeleton_id] = status
            if status == 'preferred':
                library['patterns_used'][skeleton_id] = row['version']
            else:
                library['patterns_used'].pop(skeleton_id, None)
        write(project_file(store,pid),library)
        return {k:library[k] for k in ('patterns_used','skeleton_preferences','allow_novel')}


def promote_manual_rule(store, pid, *, lesson_id, scene_id, scope, category='', summary='', note='',
                        preview=False, confirmed=False, expected_revision=None):
    from production_store import scene_signature, uid
    if scope not in ('scene','lesson','project','public_proposal','ignore'):
        raise ValueError('推广范围无效')
    with store.lock:
        project = store.load(pid)
        require_active_project(project)
        if expected_revision is not None and expected_revision != project['revision']:
            raise ValueError('项目已有新修改，请重新预览')
        lesson = store.lesson(project, lesson_id)
        source = next((s for s in lesson['scenes'] if s['id']==scene_id), None)
        if not source:
            raise ValueError('来源画面不存在')
        lessons = (project['lessons'] if scope=='project' else
                   [lesson] if scope in ('lesson','scene') else [])
        targets = [dict(lesson_id=l['id'], scene_id=s['id']) for l in lessons for s in l['scenes']
                   if scope!='scene' or s['id']==scene_id]
        result = dict(scope=scope, affected_lessons=[dict(lesson_id=l['id'], name=l['name']) for l in lessons],
                      affected_scenes=targets, summary=summary, requires_confirmation=scope in ('lesson','project','public_proposal'),
                      revision=project['revision'])
        if preview is True:
            return result
        if result['requires_confirmation'] and confirmed is not True:
            raise ValueError('请先确认推广范围')
        if type(expected_revision) is not int:
            raise ValueError('请核对来源项目版本')
        library = project_library(store,pid)
        record = dict(result, id=uid(), project_id=pid, lesson_id=lesson_id, scene_id=scene_id,
                      source_signature=scene_signature(source), source_revision=project['revision'],
                      input_version=lesson['input_version'],
                      style_version=project['style_version'], category=category, note=note, at=now(),
                      status='pending_review' if scope=='public_proposal' else 'ignored' if scope=='ignore' else 'recorded')
        library['manual_promotions'].append(record)
        write(project_file(store,pid), library)
        return record


def actual_usage(project):
    counts = Counter()
    total = novel = 0
    for lesson in project['lessons']:
        for scene in lesson.get('scenes', []):
            total += 1
            plan = scene['plan']
            audit = plan.get('storyboard_p1') or {}
            row = audit.get('planning') or audit
            decision = plan.get('skeleton_decision') or row.get('skeleton_decision') or {}
            key = decision.get('selected_id') or row.get('skeleton_id') or plan.get('skeleton_id')
            if key:
                counts[key] += 1
            elif decision.get('selected_source') == 'novel' or row.get('is_new_pattern') or plan.get('is_new_pattern'):
                novel += 1
    return dict(approved_scene_count=sum(counts.values()), novel_scene_count=novel,
                total_scenes=total, by_skeleton=dict(counts))


def overview(store, pid, project_data=None):
    with store.lock:
        project = project_library(store,pid)
        public = public_library(store)
        approved = public['skeletons']
        project_rows = candidates(project['samples'].values(),approved)
        all_rows = candidates(_all_samples(store),approved)
        shared = [row for row in all_rows if len(row['projects'])>=2 and pid in row['projects']]
        closure = project.get('closure')
        if closure:
            shared += [_relation(row,approved) for row in closure['candidates']]
        skin = _skin(list(project['samples'].values()))
        prefs = project['skeleton_preferences']
        usage = actual_usage(project_data or store.load(pid))
        output = {
            'approved_patterns': list(project['approved_patterns'].values()),
            'skeleton_preferences':prefs, 'allow_novel':project['allow_novel'],
            'preferred_count':list(prefs.values()).count('preferred'),
            'excluded_count':list(prefs.values()).count('excluded'),
            'actual_usage':usage, 'used_count':len(usage['by_skeleton']),
            'manual_promotions':project['manual_promotions'],
            'samples':[{k:v for k,v in sample.items() if k not in ('observations','style_evidence')}
                       for sample in project['samples'].values()],
            'project_candidates': list(_reviewed(project_rows,project['corrections'],project['reviews']).values()),
            'public_candidates': list(_reviewed(shared,public['corrections'],public['reviews']).values()),
            'approved':list(approved.values()), 'patterns_used':project['patterns_used'],
            'skin_candidate':skin, 'approved_skin':project.get('approved_skin'),
            'imported_sample_pair':imported_sample_pair(store, pid),
            'closure':closure.get('delivery_refs') if closure else None,
        }
        return output


def _correction(payload):
    result = {}
    for key in ('applies','exceptions'):
        value = payload.get(key)
        if not isinstance(value,str) or not 1 <= len(value.strip()) <= 280:
            raise ValueError('修正时请填写适用条件与例外')
        result[key] = value.strip()
    return result


def approve_skin(store, pid, token, image_style, *, image_style_spec=None, image_style_description=None):
    spec = description = None
    if image_style == '统一插画':
        from production_storyboard_p1 import normalize_illustration_style
        spec, description = normalize_illustration_style(image_style_spec, image_style_description)
    with store.lock:
        require_active_project(store.load(pid))
        project = project_library(store,pid)
        candidate = _skin(list(project['samples'].values()))
        if not candidate or candidate['token']!=token:
            raise ValueError('项目皮肤已变化，请刷新后审核')
        if image_style not in {'写实为主','统一插画','以现有课件或实拍为主','待后续确认'}:
            raise ValueError('请选择项目配图风格')
        current = project.get('approved_skin')
        if current and (current['token'], current['image_style'], current.get('image_style_spec'),
                        current.get('image_style_description')) == (token, image_style, spec, description):
            return current
        approved = {**candidate, 'image_style':image_style, 'version':(current or {}).get('version',0)+1,
                    'roles':{'title':{k:values[0][0] for k,values in candidate['title_roles'].items()},
                             'body':{'color':candidate['body_colors'][0][0]} if candidate['body_colors'] else {}}}
        if image_style == '统一插画':
            approved.update(image_style_spec=spec, image_style_description=description)
        project['approved_skin'] = approved
        project['reviews'].append({'token':token,'decision':'approve_skin','version':approved['version'],'at':now()})
        write(project_file(store,pid),project)
        return approved


def _merge(approved, row):
    refs = {(r['sample_id'],r['frame_sha256']):r for r in approved['source_refs']}
    refs.update({(r['sample_id'],r['frame_sha256']):r for r in row['source_refs']})
    return {**approved, 'source_refs':list(refs.values()), 'frame_count':len(refs),
            'sample_count':len({r['sample_id'] for r in refs.values()}),
            'projects':sorted({r['project_id'] for r in refs.values()})}


def review(store, pid, payload):
    with store.lock:
        require_active_project(store.load(pid))
        scope, decision = payload.get('scope'), payload.get('decision')
        if scope not in {'project','public'} or decision not in {'approve','reject','correct'}:
            raise ValueError('审核操作无效')
        row = next((x for x in overview(store,pid)[scope+'_candidates'] if x['id']==payload.get('candidate_id')),None)
        if not row or row['token'] != payload.get('token') or row['status']!='pending':
            raise ValueError('候选已变更或已处理，请刷新后再审核')
        note = str(payload.get('note') or '').strip()
        if len(note)>500 or (decision=='reject' and not note):
            raise ValueError('否决时须填写简短理由')
        if scope=='public':
            library, file = public_library(store), public_file(store)
            local_closure = project_library(store,pid).get('closure')
            if local_closure and any(c['id']==row['id'] for c in local_closure['candidates']):
                from production_knowledge import template_deliveries
                current = template_deliveries(store,store.load(pid))
                if any(ref not in current.values() for ref in local_closure['delivery_refs']):
                    raise ValueError('已批准交付发生变化，请重新提炼结项候选')
        else:
            library, file = project_library(store,pid), project_file(store,pid)
        target = None
        if decision=='correct':
            correction = _correction(payload)
            if scope=='public':
                fonts = {style.get('font') for item in _all_samples(store) for evidence in item['style_evidence']
                         for style in evidence['native_title']} - {None, ''}
                text = ' '.join(correction.values())
                if re.search(r'#[0-9a-fA-F]{3,8}\b|[A-Za-z]:[\\/]|\.prproj\b',text) or any(font in text for font in fonts):
                    raise ValueError('公共条件请使用角色名，具体字体、色值与工程路径留在项目侧')
            library['corrections'][row['id']] = correction
        elif decision=='approve':
            publication = {k:v for k,v in row.items() if k not in ('status','token','relation','target')}
            if scope=='public':
                target = row['target'] if row['relation']=='duplicate' else row['id']
                original = library['skeletons'].get(target)
                publication['version'] = 1
                if original:
                    publication = _merge(original,row)
                library['skeletons'][target] = publication
            else:
                library.setdefault('approved_patterns',{})[row['id']] = {**publication,'version':1}
        library['reviews'].append({'candidate_id':row['id'], 'token':row['token'], 'decision':decision,
                                   'source_project_id':pid, 'note':note, 'published_id':target, 'at':now()})
        write(file,library)
        return {'decision':decision, 'published_id':target}


def use(store, pid, key, version):
    with store.lock:
        require_active_project(store.load(pid))
        public = public_library(store)['skeletons'].get(key)
        if not public or public['version']!=version:
            raise ValueError('公共骨架版本已变化，请刷新后选择')
        set_skeleton_policy(store, pid, skeleton_id=key, status='preferred', version=version)
        return {'skeleton':public}


def prepare_closure(store, pid):
    from production_knowledge import template_deliveries
    with store.lock:
        project = store.load(pid)
        require_active_project(project)
        missing = {}
        verified = template_deliveries(store,project,missing=missing)
        if not verified:
            details = [' · '.join([lesson['name'], *missing[lesson['id']]]) for lesson in project['lessons']]
            raise ValueError('；'.join(['当前项目没有已审核且已交付的有效课节', *details]))
        library = project_library(store,pid)
        matching = [sample for sample in library['samples'].values()
                    if (sample['video_sha256'], sample['project_sha256']) in verified]
        if not matching:
            raise ValueError('请先提炼已交付成片及对应工程的样品')
        public = public_library(store)
        rows = candidates(matching,public['skeletons'])
        if not rows:
            raise ValueError('已交付样品暂无可复用的骨架证据')
        for row in rows:
            row['id'] = digest(['closure', row['id']])[:24]
        library['closure'] = {'delivery_refs':[verified[(s['video_sha256'],s['project_sha256'])] for s in matching],
                              'candidates':rows}
        write(project_file(store,pid),library)
        return {'candidates': len(rows), 'missing_reasons': missing}

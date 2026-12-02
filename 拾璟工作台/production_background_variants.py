"""Reusable plate candidates and per-scene choices. Explicit choices always win."""
import copy,re
from pathlib import Path
from decision_engine import digest
from core import within
from production_media import fingerprint,run,probe
from production_store import now
from production_backgrounds import STILLS

ROLES={'side','full','person_background'}
CANDIDATE_ROLES=ROLES|{'transition'}

def option(asset,role):
    row=copy.deepcopy(asset);row.setdefault('id','plate-'+digest([role,asset['path'],asset.get('fingerprint')])[:16]);row.setdefault('display_name',Path(asset['path']).name)
    if Path(asset['path']).suffix.lower() in STILLS:row.setdefault('preview',{'path':asset['path']})
    return row

def options(d,role):
    rows=[];paths=set()
    for asset in ([d['shared'][role]] if d.get('shared',{}).get(role) else [])+d.get('background_variants',{}).get(role,[]):
        if asset['path'] in paths:continue
        paths.add(asset['path']);row=option(asset,role);row['display_name']=d.get('asset_labels',{}).get(row['id'],row['display_name']);rows.append(row)
    return rows

def catalog(d):return {r:options(d,r) for r in sorted(ROLES)}

def catalog_signature(d):return digest(d.get('background_variants',{}))

def registered(d,role,token):
    from production_asset_management import archive_rows
    return any(a.get('import_id')==token for a in options(d,role)+archive_rows(d,role))

def add(d,role,paths,token):
    if role not in CANDIDATE_ROLES:raise ValueError('此素材栏不支持多款素材')
    from production_asset_imports import EXTENSIONS
    if registered(d,role,token):return
    rows=options(d,role)
    if len(rows)+len(paths)>50:raise ValueError('每类底板最多保留五十款，请分项目管理')
    for value in paths:
        path=within(value)
        if not path.is_file() or path.suffix.lower() not in EXTENSIONS[role]:raise ValueError('底板文件不存在或类型不支持')
        rows.append(option({'path':str(path),'fingerprint':fingerprint(path),'display_name':path.name,'import_id':token,'imported_locally':True,'created':now()},role))
    d.setdefault('background_variants',{})[role]=rows
    # Adding candidates never changes an existing default or a reviewed scene.
    if role in ROLES and not d['shared'].get(role):d['shared'][role]=copy.deepcopy(rows[0])

def asset(d,plan,role):
    choice=plan.get('background_choices',{}).get(role);rows=options(d,role)
    if choice:
        from production_asset_management import archive_rows
        rows+=archive_rows(d,role)
        found=next((a for a in rows if a['id']==choice['asset_id']),None)
        if not found:raise ValueError('本段所选底板已不可用，请重新选择')
        if found.get('fingerprint')!=choice.get('identity'):raise ValueError('本段底板内容已有变化，请重新核对选择')
        if found.get('fingerprint') and (not Path(found['path']).is_file() or fingerprint(found['path'])!=found['fingerprint']):raise ValueError('所选底板文件变化或缺失，请重新导入并审核')
        return found
    if not rows:raise ValueError('缺少 '+role+' 底板')
    return rows[0]

def choose(d,plan,previous=None):
    previous=previous or {};choices=copy.deepcopy(plan.get('background_choices',{}));old=previous.get('background_choices',{})
    text=plan['scene']['title']+''.join(str(p.get('text','')) if isinstance(p,dict) else str(p) for p in plan['scene']['points']);features=plan.get('features',{})
    hints=[]
    for key,words in [('needs_comparison',['对比','比较']),('needs_process',['步骤','流程']),('needs_relationship',['关系','结构']),('needs_detail',['细节','图示'])]:
        if features.get(key):hints+=words
    if (plan.get('layout') or {}).get('image'):hints+=['图文','图片']
    else:hints+=['文字','列表']
    for role in ROLES:
        rows=options(d,role)
        if not rows:continue
        prior=old.get(role) or choices.get(role)
        if prior and prior.get('source')=='manual' and any(a['id']==prior['asset_id'] for a in rows):choices[role]=copy.deepcopy(prior);continue
        def score(a):
            name=Path(a['path']).stem
            return sum(4 for word in hints if word in name)+sum(1 for token in re.findall('[\u4e00-\u9fff]{2,8}',name) if token in text)
        best=max(rows,key=score);top=score(best)
        if not top and prior:best=next((a for a in rows if a['id']==prior.get('asset_id')),rows[0])
        choices[role]={'asset_id':best['id'],'identity':best.get('fingerprint'),'name':best['display_name'],'source':'automatic','reason':'文件名用途与本段内容匹配' if top else '用途标签不足，延续项目默认款式以保持风格一致'}
    plan['background_choices']=choices

def manually_choose(d,plan,role,asset_id):
    row=next((a for a in options(d,role) if a['id']==asset_id),None)
    if not row:raise ValueError('底板候选不存在，请刷新后选择')
    plan.setdefault('background_choices',{})[role]={'asset_id':row['id'],'identity':row.get('fingerprint'),'name':row['display_name'],'source':'manual','reason':'用户审核时明确选择'}

def keying_settings(d,l):
    main=(l.get('assets') or {}).get('main_video') or {}
    current=main.get('fingerprint') or main.get('path')
    if 'keying' in l:
        if l.get('keying_source') and l['keying_source']!=current:
            return {}
        return l['keying']
    return d.get('keying',{}) if current and d.get('keying_source')==current else {}

def keying_identity(d,l):
    return digest(keying_settings(d,l))

def keying_filters(cfg):
    if not cfg.get('color'):
        raise ValueError('请先从当前讲师原片取色并确认抠像参数')
    filters=[];crop=cfg.get('crop')
    if crop:filters.append(f'crop={int(crop[2])}:{int(crop[3])}:{int(crop[0])}:{int(crop[1])}')
    else:filters.append('scale=1920:1080:force_original_aspect_ratio=decrease')
    if cfg.get('scale',1)!=1:filters.append('scale=iw*'+str(cfg['scale'])+':ih*'+str(cfg['scale']))
    method='chromakey' if cfg.get('method')=='chromakey' else 'colorkey'
    filters.append(f'{method}={cfg["color"]}:{float(cfg["similarity"])}:{float(cfg["blend"])}')
    if cfg.get('despill'):filters.append('despill=type=green:mix='+str(float(cfg['despill'])))
    return filters

def keying_graph(d,l):
    cfg=keying_settings(d,l)
    return ('[0:v]scale=1920:1080,setsar=1,setpts=PTS-STARTPTS[bg];[1:v]'
            +','.join(keying_filters(cfg))+',setpts=PTS-STARTPTS[fg];[bg][fg]overlay='
            +str(int(cfg.get('x',0)))+':'+str(int(cfg.get('y',0)))+':shortest=1[v]')

def same_person_background(d,l,plan):
    selected=asset(d,plan,'person_background')
    composition=l.get('composition') or {}
    if keying_settings(d,l).get('method')=='chromakey' and composition.get('keying_identity')!=keying_identity(d,l):return False
    original=composition.get('background_identity') or d['shared']['person_background'].get('fingerprint')
    return selected.get('fingerprint')==original

def frame_preview(d,l,plan,out):
    from production_render import MEDIA_BIN
    if not l.get('assets',{}).get('main_video'):raise ValueError('切换人物背景需要原始绿幕视频，请先关联正机位素材')
    output=plan['scene']['start']+min(1,(plan['scene']['end']-plan['scene']['start'])/2)
    spans=l.get('kept_spans') or [{'source_start':0,'source_end':l.get('duration',plan['scene']['end']),'output_start':0,'output_end':l.get('duration',plan['scene']['end'])}]
    span=next((s for s in spans if s['output_start']<=output<s['output_end']),None)
    if not span:raise ValueError('没有找到当前画面的原始视频时间，请先更新人物合成')
    at=span['source_start']+output-span['output_start'];background=asset(d,plan,'person_background')['path'];loop=['-loop','1'] if Path(background).suffix.lower() in STILLS else ['-stream_loop','-1']
    run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y',*loop,'-i',background,'-ss',at,'-i',l['assets']['main_video']['path'],'-filter_complex',keying_graph(d,l),'-map','[v]','-frames:v','1',out],120)
    return out

def person_clip(service,d,l,scene,work,progress):
    from production_render import compose
    from production_media import kept_spans
    from production_timing import output_source_spans
    plan=scene['plan']
    if same_person_background(d,l,plan):return l['composition']['path'],plan['scene']['start']
    mapping=l.get('kept_spans') or [{'source_start':0,'source_end':l['duration'],'output_start':0,'output_end':l['duration']}]
    spans=output_source_spans(plan['scene']['start'],plan['scene']['end'],mapping)
    source_duration=probe(l['assets']['main_video']['path'])['duration'];cuts=[];cursor=0
    for span in spans:
        if span['source_start']>cursor:cuts.append({'start':cursor,'end':span['source_start'],'enabled':True})
        cursor=span['source_end']
    if cursor<source_duration:cuts.append({'start':cursor,'end':source_duration,'enabled':True})
    candidate=copy.deepcopy(l);candidate.update(cuts=cuts,scenes=[],scene_templates={},words=[],source_words=[],cut_reviewed=True)
    project=copy.deepcopy(d);project['shared']['person_background']=asset(d,plan,'person_background');work.mkdir(exist_ok=True)
    result=compose(service,project,candidate,work,progress)
    return result['composition']['path'],0

"""Local asset catalog. Removing a link never removes project or source files."""
import copy
from pathlib import Path
from core import within
from decision_engine import digest
from production_media import fingerprint
from production_libraries import LIBRARY_ROLES,batches,lesson_images,set_batches
from production_store import now
from production_workflow import reset_sample,reset_transcript
from course_fonts import ROLE_NAMES,assigned_fonts,font_details,using_project_font

def identity(role,a):return a.get('id') or 'asset-'+digest([role,a['path'],a.get('fingerprint')])[:16]

def archive_rows(d,role,lid=None):return d.get('asset_archive',{}).get(lid or 'shared',{}).get(role,[])

def archive(d,role,a,lid=None):
    if not a:return
    rows=d.setdefault('asset_archive',{}).setdefault(lid or 'shared',{}).setdefault(role,[])
    if not any(x['path']==a['path'] for x in rows):rows.append(copy.deepcopy(a))

def unarchive(d,role,path,lid=None):
    scope=d.get('asset_archive',{}).get(lid or 'shared',{})
    if role in scope:scope[role]=[a for a in scope[role] if a['path']!=path]

def font_options(d):
    rows=[];seen=set()
    for a in [*assigned_fonts(d).values(),*d.get('font_variants',[])]:
        if a and a['path'] not in seen:rows.append(a);seen.add(a['path'])
    return rows

def apply_fonts(d,selected,invalidate):
    if not selected['body']:raise ValueError('请选择正文字体')
    previous=assigned_fonts(d)
    if all((a or {}).get('path')==(previous[role] or {}).get('path') and
           (a or {}).get('fingerprint')==(previous[role] or {}).get('fingerprint') for role,a in selected.items()):return
    for role,a in selected.items():
        if not a:continue
        path=within(a['path'])
        if not path.is_file() or (a.get('fingerprint') and fingerprint(path)!=a['fingerprint']):
            raise ValueError(ROLE_NAMES[role]+'字体文件缺失或有变化，请重新导入')
    invalidate(d['lessons'],style=True)
    d['font_variants']=font_options(d)
    d['shared']['font']=copy.deepcopy(selected['body'])
    d['font_roles']={role:copy.deepcopy(a) for role,a in selected.items() if role!='body' and a}
    d['style_version']+=1
    from production_pipeline import typography_plan
    with using_project_font(d):
        for lesson in d['lessons']:
            for scene in lesson['scenes']:
                scene['plan']=typography_plan(scene['plan'],d['typography'])

def set_font_roles(d,assignments,invalidate):
    if not isinstance(assignments,dict) or set(assignments)!=set(ROLE_NAMES):
        raise ValueError('请分别确认正文、标题和重点内容的字体设置')
    pool={identity('font',a):a for a in font_options(d)}
    selected={}
    for role,key in assignments.items():
        if key is None and role!='body':selected[role]=None
        elif isinstance(key,str) and key in pool:selected[role]=pool[key]
        else:raise ValueError(ROLE_NAMES[role]+'字体已变化，请刷新后选择')
    apply_fonts(d,selected,invalidate)

def font_registered(d,token):return any(a.get('import_id')==token for a in font_options(d)+archive_rows(d,'font'))

def add_fonts(d,paths,token):
    if font_registered(d,token):return
    rows=font_options(d)
    if not paths or len(rows)+len(paths)>50:raise ValueError('项目最多保留五十款候选字体')
    for name in paths:
        path=within(name)
        if not path.is_file() or path.suffix.lower() not in {'.ttf','.otf'} or path.stat().st_size>100*1024**2:raise ValueError('请选择不超过一百MB的 TTF 或 OTF 字体')
        details=font_details(path)
        rows.append({'path':str(path),'display_name':path.name,'fingerprint':fingerprint(path),'import_id':token,'imported_locally':True,'created':now(),**details})
    d['font_variants']=rows
    if not d['shared'].get('font'):d['shared']['font']=copy.deepcopy(rows[0])

def active_references(d,role,asset_id):
    modes={'side':{'side'},'full':{'full'},'person_background':{'side','presenter'}}.get(role,())
    suffix=('background' if role=='person_background' else role)+':'+asset_id
    return sum((s['plan']['mode'] in modes and s['plan'].get('background_choices',{}).get(role,{}).get('asset_id')==asset_id)
               or any(layer.get('source')==suffix for layer in s['plan'].get('layers',[]))
               for l in d['lessons'] for s in l['scenes'])

def catalog(d,lid=None):
    from production_asset_imports import EXTENSIONS,LESSON_ROLES
    from production_background_variants import CANDIDATE_ROLES,ROLES,options
    l=next((l for l in d['lessons'] if l['id']==lid),None)
    result={};fonts=assigned_fonts(d)
    for role in EXTENSIONS:
        if (role in LESSON_ROLES)!=(l is not None):continue
        target=l.get('assets',{}) if l else d['shared'];current=target.get(role)
        pool=batches(current) if role in LIBRARY_ROLES else options(d,role) if role in CANDIDATE_ROLES else font_options(d) if role=='font' else ([current] if current else [])
        seen=set();rows=[]
        for a in [*pool,*archive_rows(d,role,lid)]:
            if a['path'] in seen:continue
            seen.add(a['path']);key=identity(role,a);row=copy.deepcopy(a);status='active' if current and current['path']==a['path'] else 'candidate' if a in pool else 'archived'
            if role in LIBRARY_ROLES and a in pool:status='active'
            if role=='font':
                row['font_uses']=[r for r,font in fonts.items() if font and font['path']==a['path']]
                if row['font_uses']:status='active'
            row.update(id=key,status=status,display_name=d.get('asset_labels',{}).get(key,a.get('display_name') or Path(a['path']).name),uses=active_references(d,role,key) if role in CANDIDATE_ROLES else 0)
            rows.append(row)
        result[role]=rows
    return result

def update_library(d,l,role,asset,remove=False):
    lesson=l if role=='library' else None
    target=lesson['assets'] if lesson else d['shared']
    rows=[row for row in batches(target.get(role)) if row['path']!=asset['path']]
    lid=lesson['id'] if lesson else None
    if remove:
        archive(d,role,asset,lid)
    else:
        rows.append(copy.deepcopy(asset))
        unarchive(d,role,asset['path'],lid)
    set_batches(target,role,rows)
    if lesson:
        other=[row for row in lesson.get('media_library',[]) if row.get('origin')!='provided_library']
        lesson['media_library']=[*other,*lesson_images(lesson)]

def change_link(d,l,role,new,invalidate,media_work=None):
    from production_asset_imports import EXTENSIONS,LESSON_ROLES
    lesson_role=role in LESSON_ROLES
    if lesson_role and l is None:raise ValueError('先选择课节')
    target=l['assets'] if lesson_role else d['shared'];old=target.get(role)
    if old and new and old['path']==new['path'] and old.get('fingerprint')==new.get('fingerprint'):return
    if new:
        path=within(new['path'])
        if not (path.is_dir() if new.get('is_directory') else path.is_file()):raise ValueError('素材文件已不存在，请重新导入')
        if new.get('fingerprint') and fingerprint(path)!=new['fingerprint']:raise ValueError('素材内容已变化，请重新导入')
        if role=='sample_project':
            from production_premiere_layers import inspect_sample_motion,inspect_sample_namebar
            from course_fonts import inspect_sample_fonts
            new={**new,'motion_reference':inspect_sample_motion(path),
                 'font_reference':inspect_sample_fonts(path),'namebar_reference':inspect_sample_namebar(path)}
        if role in {'namebar','teacher_namebar'}:
            from production_backgrounds import motion
            from production_namebars import prepare_preview
            if path.suffix.lower() not in EXTENSIONS[role]:raise ValueError('人名条请选择图片或视频')
            new=copy.deepcopy(new)
            if role=='namebar':
                new.pop('contains_name_verified',None)
                if d.get('workflow_version')==2:new.update(namebar_mode='blank_shared',has_embedded_name=False,contains_name_verified=False)
            if motion(path) and (not new.get('motion') or not Path(new['motion']['poster']['path']).is_file()):
                new['motion']=prepare_preview(path,media_work)
    if role in LIBRARY_ROLES:
        if new:update_library(d,l,role,new)
        return
    old_path=(old or {}).get('path');affected=[l] if lesson_role else d['lessons']
    changes_audio=bool(lesson_role and role in {'main_video','side_video','audio'} and ((l.get('selected_audio') or {}).get('path')==old_path or role in {'main_video','audio'}))
    if role=='sample_project':
        archive(d,role,old)
        if new:target[role]=copy.deepcopy(new);unarchive(d,role,new['path'])
        else:target.pop(role,None)
        return
    if role in {'intro','outro','music'}:
        for lesson in affected:reset_sample(lesson)
    else:
        invalidate(affected,composition=role in {'main_video','audio','person_background'} or changes_audio,style=not lesson_role)
        if not lesson_role:d['style_version']+=1
    if role in {'side','full'}:
        for lesson in affected:
            if lesson['scenes']:lesson['workflow_design_dirty']='项目底板已更新'
    if role=='sample':d['typography'].update(confirmed=False,status='needs_reference_measurement')
    if role not in {'font','side','full','person_background'}:archive(d,role,old,l['id'] if lesson_role else None)
    if new:target[role]=copy.deepcopy(new);unarchive(d,role,new['path'],l['id'] if lesson_role else None)
    else:target.pop(role,None)
    if role=='namebar':
        from production_render import _namebar
        for lesson in affected:
            for scene in lesson['scenes']:_namebar(d,scene['plan'])
    if lesson_role:
        l['input_version']+=1
        if role in {'main_video','side_video','audio'}:l.update(auditions=[],auditions_checked=False)
        if changes_audio:
            reset_transcript(l);l.update(sync_confirmed=False,selected_audio=None,sync_candidate=None)
        if role=='main_video':l.update(cuts=[],kept_spans=[])
        if role in {'script','ppt'}:
            l.update(documents={},media_library=[],script_differences=[],documents_ready=False)
            if l['scenes']:l.update(workflow_design_dirty='文稿、PPT 或素材库已更新',workflow_refresh_content=True)

def manage(d,l,p,invalidate,media_work=None):
    from production_asset_imports import EXTENSIONS,LESSON_ROLES
    from production_background_variants import CANDIDATE_ROLES,ROLES,options
    role=p.get('role');op=p.get('operation');lid=l['id'] if role in LESSON_ROLES and l else None
    if role not in EXTENSIONS or (role in LESSON_ROLES and not lid):raise ValueError('素材栏无效或未选择课节')
    row=next((a for a in catalog(d,lid)[role] if a['id']==p.get('asset_id')),None)
    if row is None:raise ValueError('素材已变化，请刷新后操作')
    key=row['id'];status=row['status'];stored={k:v for k,v in row.items() if k not in {'status','uses','font_uses'}}
    if op=='rename':
        name=str(p.get('name','')).strip()
        if not name or len(name)>120 or any(ord(c)<32 for c in name):raise ValueError('显示名称须为一至一百二十个字')
        d.setdefault('asset_labels',{})[key]=name;return
    if op=='remove':
        if status=='archived':return
        if role=='font' and status=='active':
            raise ValueError('此字体用于'+ '、'.join(ROLE_NAMES[r] for r in row['font_uses'])+'，请先修改对应字体设置')
        if role in ROLES and status=='active':raise ValueError('请先选用另一款，再移出当前使用的素材')
        if role in CANDIDATE_ROLES and row['uses']:raise ValueError('仍有画面使用这款素材，请先在设计稿中更换')
        if role in CANDIDATE_ROLES:
            d.setdefault('background_variants',{})[role]=[a for a in options(d,role) if a['path']!=row['path']];archive(d,role,stored)
        elif role=='font':d['font_variants']=[a for a in font_options(d) if a['path']!=row['path']];archive(d,role,stored)
        elif role in LIBRARY_ROLES:update_library(d,l,role,stored,remove=True)
        else:change_link(d,l,role,None,invalidate,media_work)
        return
    if op!='use' or status=='active':raise ValueError('请选用其他素材')
    path=within(row['path'])
    if not (path.is_dir() if row.get('is_directory') else path.is_file()) or (row.get('fingerprint') and fingerprint(path)!=row['fingerprint']):raise ValueError('文件缺失或有变化，请重新导入')
    if status=='archived' and role in CANDIDATE_ROLES|{'font'}:
        pool=options(d,role) if role in CANDIDATE_ROLES else font_options(d)
        if len(pool)>=50:raise ValueError('候选已满，请先移出不用的素材')
        if role in CANDIDATE_ROLES:d.setdefault('background_variants',{})[role]=[*pool,stored]
        else:d['font_variants']=[*pool,stored]
        unarchive(d,role,row['path']);return
    if role=='transition':
        raise ValueError('转场由 Codex 按分镜选择')
    if role in ROLES:
        relevant={'side':{'side'},'full':{'full'},'person_background':{'side','presenter'}}[role]
        if any(s['plan']['mode'] in relevant and role not in s['plan'].get('background_choices',{}) for x in d['lessons'] for s in x['scenes']):raise ValueError('有画面仍沿用当前默认底板。先为这些画面明确选款，再更换项目默认款。')
        # All existing users are pinned to a specific candidate. New default only affects new plans.
        old=d['shared'].get(role);d.setdefault('background_variants',{})[role]=options(d,role)
        if role=='person_background' and old:
            for x in d['lessons']:
                if x.get('composition'):x['composition'].setdefault('background_identity',old.get('fingerprint'))
        d['shared'][role]=stored;return
    if role=='font':
        stored.update(font_details(path))
        apply_fonts(d,{**assigned_fonts(d),'body':stored},invalidate)
        return
    change_link(d,l,role,stored,invalidate,media_work)

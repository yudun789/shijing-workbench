"""Explicit, reversible reset of derived production state; never touches AI credentials."""
import copy
import hashlib
import json
import shutil
from pathlib import Path
from atomic_json import write

PROJECT_INPUTS={'format','id','name','created','shared','instructor','font_roles','font_variants','background_variants','output','budget','purpose'}
LESSON_INPUTS={'id','name','assets','recordings','selected_audio','av_offset','sync_confirmed','audio_confirmation','budget'}


def without_credentials(value):
    if isinstance(value,dict):return {k:without_credentials(v) for k,v in value.items() if k not in {'secret','api_key','access_token','authorization'}}
    if isinstance(value,list):return [without_credentials(v) for v in value]
    return value


def reset_project(original):
    project={k:copy.deepcopy(v) for k,v in original.items() if k in PROJECT_INPUTS}
    project.update(revision=original['revision']+1,updated=__import__('time').time(),workflow_version=2,
                   typography={'status':'needs_reference_measurement','roles':{},'confirmed':False},
                   regions={},style_version=original.get('style_version',0)+1,rule_bundle=None,
                   calls=[],artifacts=[],events=[],providers={},lessons=[])
    for previous in original['lessons']:
        lesson={k:copy.deepcopy(v) for k,v in previous.items() if k in LESSON_INPUTS}
        if lesson.get('selected_audio'):lesson['selected_audio'].pop('preview',None)
        lesson.setdefault('assets',{});lesson.setdefault('recordings',[])
        lesson.setdefault('selected_audio',None);lesson.setdefault('av_offset',0);lesson.setdefault('sync_confirmed',False)
        lesson.update(transcript=None,words=[],source_words=[],cuts=[],cut_reviewed=False,scenes=[],
                      sample_approval=None,design_approval=None,issues=[],artifacts=[],stage='materials',
                      workflow_started=False,input_version=previous.get('input_version',0)+1)
        project['lessons'].append(lesson)
    project['events']=[{'id':'workflow-v2-reset','at':project['updated'],'event':'archive_and_reset_for_agent_workflow','revision':project['revision']}]
    return project


def asset_paths(project):
    paths=set()
    def visit(value):
        if isinstance(value,dict):
            for key,item in value.items():
                if key in {'path','main','side','audio','license'} and isinstance(item,str):paths.add(Path(item).resolve())
                else:visit(item)
        elif isinstance(value,list):
            for item in value:visit(item)
    for key in PROJECT_INPUTS:visit(project.get(key))
    for lesson in project['lessons']:
        for key in LESSON_INPUTS:visit(lesson.get(key))
    return paths


def reset_workspace(directory,archive):
    directory=Path(directory).resolve();archive=Path(archive).resolve()
    if directory==archive or archive.is_relative_to(directory):raise ValueError('归档必须独立于制作数据目录')
    if archive.exists():raise ValueError('归档目录已存在，禁止重复清零')
    jobdir=directory/'jobs'
    def idle():
        for path in jobdir.glob('*.json'):
            job=json.loads(path.read_text(encoding='utf-8'))
            if job.get('status') in {'queued','running'}:raise ValueError('制作队列仍在运行，未清零')
    idle()
    originals={p:p.read_bytes() for p in directory.glob('*/project.json')}
    projects={p:json.loads(raw.decode('utf-8')) for p,raw in originals.items()}
    replacements={p:reset_project(project) for p,project in projects.items()}
    archive.mkdir(parents=True)
    manifest={'version':2,'created':__import__('time').time(),'projects':[],'retained_source_directories':[],
              'online_ai_untouched':True,'service_restarted':False}
    # Store reviewable rollback metadata before the first live mutation.
    for path,project in projects.items():
        target=archive/project['id'];target.mkdir()
        write(target/'project.json',without_credentials(project))
        manifest['projects'].append({'id':project['id'],'name':project['name'],
                                    'old_sha256':hashlib.sha256(originals[path]).hexdigest(),
                                    'scenes':sum(len(l.get('scenes',[])) for l in project['lessons']),
                                    'lessons':len(project['lessons'])})
    write(archive/'manifest.json',manifest)
    idle()
    for path,raw in originals.items():
        if path.read_bytes()!=raw:raise ValueError('归档期间项目有变化，尚未清零，请重新核对')
    for path,new in replacements.items():write(path,new)
    for path,project in projects.items():
        protected=asset_paths(project)
        for child in path.parent.iterdir():
            if child.name=='project.json':continue
            resolved=child.resolve()
            if not resolved.is_relative_to(directory) or child.is_symlink():raise ValueError('派生目录越界，未移动该项')
            if any(p==resolved or p.is_relative_to(resolved) for p in protected):
                manifest['retained_source_directories'].append(str(child));continue
            target=archive/project['id']/child.name
            if child.name=='versions':
                target.mkdir()
                for version in child.glob('*.json'):
                    write(target/version.name,without_credentials(json.loads(version.read_text(encoding='utf-8'))))
                    version.unlink()
                if not any(child.iterdir()):child.rmdir()
            else:shutil.move(str(child),str(target))
    # The central credential file is neither enumerated for content nor copied.
    if jobdir.is_dir():
        idle();shutil.move(str(jobdir),str(archive/'jobs'));jobdir.mkdir()
    common=directory/'common_rules_v2.json'
    if common.is_file():shutil.move(str(common),str(archive/common.name))
    manifest['status']='reset_complete';write(archive/'manifest.json',manifest)
    return manifest

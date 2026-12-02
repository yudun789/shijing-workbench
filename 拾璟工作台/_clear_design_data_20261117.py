"""One-time, backed-up removal of generated design state in every project."""
from pathlib import Path
import json
from production_store import ProjectStore

root=Path(__file__).resolve().parent
store=ProjectStore(root.parent/'拾璟数据/制作项目_v1')
backup=root/'_bak_local_agent_20261117/project_data'
projects=list(store.directory.glob('*/project.json'))
assert len(projects)==len(list(backup.glob('*/project.json')))
total=0
for path in projects:
    original=path.read_bytes()
    assert original==(backup/path.parent.name/'project.json').read_bytes(), path.parent.name
    d=store.load(path.parent.name)
    count=sum(len(l.get('scenes',[])) for l in d['lessons'])
    if not count:continue
    for lesson in d['lessons']:
        lesson['scenes']=[]
        for key in ('design_generation','design_approval','scene_templates','visual_repair_preview',
                    'design_preflight','ai_previews','sample_approval','sample_rules_signature',
                    'visual_profile_signature'):
            lesson.pop(key,None)
        lesson['stage']='design_pending'
    store.save(d,'clear_generated_design_after_backup',expected=d['revision'])
    total+=count
print('cleared_projects',len(projects),'cleared_scenes',total)

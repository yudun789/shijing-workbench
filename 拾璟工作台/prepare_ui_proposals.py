"""Prepare local, read-only content for the four interface proposals."""
import json,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
target=ROOT/'拾璟工作台/web/ui-pro-max-v1';assets=target/'assets';assets.mkdir(parents=True,exist_ok=True)
d=json.loads((ROOT/'拾璟数据/制作项目_v1/cbf44d5b36d3453c/project.json').read_text(encoding='utf-8'))
rows=[]
for scene in d['lessons'][0]['scenes'][:6]:
    sid=scene['id'];src=ROOT/'素材核验/2026-10-29/画面设计_v2/预览图'/(sid+'.jpg')
    shutil.copy2(src,assets/src.name);rows.append({'id':sid,'title':scene['plan']['scene']['title'],'image':src.name})
for name in ['X-S08.jpg']:
    shutil.copy2(ROOT/'素材核验/2026-10-29/画面设计_v2/预览图'/name,assets/name)
for role,name in [('full','plate-full.png'),('person_background','plate-person.png')]:shutil.copy2(Path(d['shared'][role]['path']),assets/name)
(target/'data.js').write_text('window.PROPOSAL_DATA='+json.dumps({'scenes':rows},ensure_ascii=False)+';',encoding='utf-8')
audit=ROOT/'拾璟工作台/核验记录/UI UX Pro Max页面提案';audit.mkdir(exist_ok=True)
import hashlib
hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'拾璟数据/制作项目_v1').glob('*/project.json')}
(audit/'正式项目只读基线.json').write_text(json.dumps(hashes,indent=2),encoding='utf-8')
print('Prepared six scene previews and local plates; production projects unchanged.')

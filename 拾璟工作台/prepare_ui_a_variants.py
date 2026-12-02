"""Create a separate review-only round; leave the original proposals intact."""
from pathlib import Path
import json,hashlib
base=Path(__file__).resolve().parent;old=base/'web/ui-pro-max-v1';new=base/'web/ui-pro-max-a-v2';new.mkdir(exist_ok=True)
html=(old/'mockup.html').read_text(encoding='utf-8').replace('href="mockup.css"','href="../ui-pro-max-v1/mockup.css"><link rel="stylesheet" href="variants.css"').replace('src="data.js"','src="../ui-pro-max-v1/data.js"').replace('拾璟 · 页面风格设计稿','拾璟 · A方向细化设计稿')
html=html.replace('<script src="mockup.js">','<script src="mockup.js">')
(new/'mockup.html').write_text(html,encoding='utf-8')
js=(old/'mockup.js').read_text(encoding='utf-8')
start=js.index('const styles=');end=js.index('\nconst query=',start)
js=js[:start]+"const styles={a1:{name:'经典三栏',label:'流程工作台'},a2:{name:'宽屏画布',label:'画面优先'},a3:{name:'上下对照',label:'内容核对'},a4:{name:'批量总览',label:'整课审核'}};"+js[end:]
js=js.replace("query.get('style'):'a'","query.get('style'):'a1'")
js=js.replace("theme==='a'?workflow()","theme.startsWith('a')?workflow()")
js=js.replace('src="assets/','src="../ui-pro-max-v1/assets/').replace('四款总览','A方向总览')
js=js.replace('function designPage(){return `','function designPage(){if(theme===\'a4\')return bulkPage();return `')
js=js.replace("function wire(){","function wire(){document.querySelectorAll('[data-open-scene]').forEach(b=>b.onclick=()=>{selectedScene=Number(b.dataset.openScene);render();document.getElementById('detail-scene').showModal()});")
js=js.replace("\nrender();","\n"+r'''
function bulkPage(){return `<div class="bulk-workspace"><section class="bulk-list"><div class="bulk-head"><div><h2>把这一课放在一起看</h2><p>先比较整课风格，再点开画面核对细节。</p></div><span class="state-tag">示意 6 / 37 幅</span></div><div class="bulk-grid">${scenes.map((s,i)=>`<button class="bulk-card ${i===selectedScene?'selected':''}" data-open-scene="${i}" aria-label="打开${esc(s.title)}细审"><img src="../ui-pro-max-v1/assets/${s.image}" width="1920" height="1080" alt="${esc(s.title)}"><span><strong>${esc(s.title)}</strong><small>${esc(s.id)}　${i<2?'已通过':'待审核'}</small></span><em>打开细审</em></button>`).join('')}</div></section>${inspector()}</div><dialog id="detail-scene"><form method="dialog"><div class="section-title"><h2>${esc(scenes[selectedScene].title)}</h2><button value="close">关闭细审</button></div><img src="../ui-pro-max-v1/assets/${scenes[selectedScene].image}" width="1920" height="1080" alt="所选画面放大预览"><p>可在总览右侧体验选款和描述修改。此处为既有课程预览，不提交真实制作。</p></form></dialog>`}
render();
''')
(new/'mockup.js').write_text(js,encoding='utf-8')
audit=base/'核验记录/A方向页面细化';audit.mkdir(exist_ok=True)
hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (base.parent/'拾璟数据/制作项目_v1').glob('*/project.json')}
(audit/'只读项目基线.json').write_text(json.dumps(hashes,indent=2),encoding='utf-8')
print('Four A-direction proposals prepared separately.')

import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import './openfilm_browser.mjs';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
process.env.PATH = join(root, '工具/ffmpeg-portable/ffmpeg-9.0.2-essentials_build/bin') + ';' + process.env.PATH;
const plan = JSON.parse(readFileSync(join(root, '拾璟数据/规则执行_v1/执行方案.json'), 'utf8'));
const { open } = await import(pathToFileURL(join(root, '工具/openfilm-0.2.6/node_modules/openfilm/src/shared.mjs')));
const selected = process.argv[2];
if (selected && !plan.plans.some(p => p.scene.id === selected)) throw Error('unknown scene');
const host = await open(plan.project, { offline: true });
const checks = [];
const intersects = (a, b) => Math.min(a.x+a.w,b.x+b.w)>Math.max(a.x,b.x)+1 && Math.min(a.y+a.h,b.y+b.h)>Math.max(a.y,b.y)+1;
try {
  for (const p of plan.plans.filter(p => !selected || p.scene.id === selected)) {
    const t = p.scene.end - plan.plans[0].scene.start - 1 / 30;
    await host.film.seek(t);
    const frame = host.film.page.frames().find(f => f.url().includes(`/scenes/${p.scene.id}.html`));
    if (!frame) throw Error('scene frame is missing');
    const geometry = await frame.evaluate(() => {
      const rect = e => { const r=e.getBoundingClientRect(),s=getComputedStyle(e);return {id:e.id||e.parentElement.id,x:r.x,y:r.y,w:r.width,h:r.height,overflow:(s.overflowX!=='visible'&&e.scrollWidth>e.clientWidth+2)||(s.overflowY!=='visible'&&e.scrollHeight>e.clientHeight+2)}; };
      const title=document.getElementById('title');const style=getComputedStyle(title);
      return { title:{...rect(title),fontSize:style.fontSize,weight:style.fontWeight,color:style.color,background:style.backgroundColor},
        text:[...document.querySelectorAll('[id^="point-"]')].map(rect),
        image:document.querySelector('#figure img')?rect(document.querySelector('#figure img')):null };
    });
    const issues=[];const box=p.layout.box;
    for (const node of geometry.text) {
      if (node.x<box.x-1||node.y<box.y-1||node.x+node.w>box.x+box.w+1||node.y+node.h>box.y+box.h+1) issues.push(`${node.id}超出正文区域`);
      if(node.overflow) issues.push(`${node.id}文字容器裁切`);
      if((p.layout.reserved_regions||[]).some(r=>intersects(node,r)))issues.push(`${node.id}与底板装饰重叠`);
      if(geometry.image&&intersects(node,geometry.image))issues.push(`${node.id}与配图重叠`);
    }
    for(let i=0;i<geometry.text.length;i++)for(let j=i+1;j<geometry.text.length;j++)if(intersects(geometry.text[i],geometry.text[j]))issues.push(`${geometry.text[i].id}与${geometry.text[j].id}重叠`);
    if(geometry.title.fontSize!==(p.mode==='full'?'52px':'48px')||geometry.title.weight!==(p.mode==='full'?'800':'850'))issues.push('固定标题样式发生变化');
    if(Math.abs(geometry.title.x-(p.mode==='full'?188:175))>1||Math.abs(geometry.title.y-(p.mode==='full'?155:330))>1||geometry.title.color!==(p.mode==='full'?'rgb(255, 255, 255)':'rgb(21, 62, 122)'))issues.push('固定标题位置或颜色发生变化');
    const folder=join(root,'拾璟数据/规则执行_v1');
    writeFileSync(join(folder,`${p.scene.id}-实际画面.png`),await host.film.capture({format:'png'}));
    checks.push({scene_id:p.scene.id,status:issues.length?'needs_correction':'passed',issues,geometry});
  }
} finally { await host.close(); }
process.stdout.write(JSON.stringify({checks,status:checks.every(c=>c.status==='passed')?'passed':'needs_correction'}));

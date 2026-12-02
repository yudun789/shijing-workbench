import {createRequire} from 'node:module';
import {writeFileSync,mkdirSync} from 'node:fs';
import {dirname,join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
const root=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const require=createRequire('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');
const {chromium}=require('playwright');
const folder=join(root,'拾璟工作台/核验记录/排版反馈修订');mkdirSync(folder,{recursive:true});
const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const errors=[],failures=[],checks=[];
try{
 const page=await browser.newPage({viewport:{width:1600,height:1100}});
 page.on('pageerror',e=>errors.push(e.message));page.on('response',r=>{if(r.status()>=400)failures.push({path:new URL(r.url()).pathname,status:r.status()})});
 await page.goto('http://127.0.0.1:18744/semantics.html?rev=2');
 await page.waitForFunction(()=>document.querySelectorAll('[data-scene]').length===12);
 const data=await (await page.request.get('http://127.0.0.1:18744/api/semantic-results')).json();
 for(const row of data.rows){
  await page.locator(`[data-scene="${row.scene_id}"]`).click();await page.evaluate(()=>document.fonts.ready);
  if(!row.proposal){checks.push({id:row.scene_id,remains_blocked:await page.locator('#semantic-canvas svg').count()===0});continue}
  await page.waitForFunction(()=>Array.from(document.querySelectorAll('#semantic-canvas svg image')).every(i=>!!i.href.baseVal));
  const geometry=await page.locator('#semantic-canvas svg').evaluate(svg=>({
   text:[...svg.querySelectorAll('.decision-body')].map(e=>{const c=document.createElement('canvas').getContext('2d'),s=getComputedStyle(e);c.font=`${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;const m=c.measureText(e.textContent);let x=e.x.baseVal.getItem(0).value,y=e.y.baseVal.getItem(0).value;if(s.textAnchor==='middle')x-=m.width/2;return {text:e.textContent,x:x-m.actualBoundingBoxLeft,y:y-m.actualBoundingBoxAscent,w:m.actualBoundingBoxLeft+m.actualBoundingBoxRight,h:m.actualBoundingBoxAscent+m.actualBoundingBoxDescent}}),
   title:[...svg.querySelectorAll('h1')].map(e=>{let s=getComputedStyle(e);return {size:s.fontSize,weight:s.fontWeight,color:s.color,background:s.backgroundColor,padding:s.padding,borderRadius:s.borderRadius}}),
   markers:svg.querySelectorAll('[data-marker]').length
  }));
  const b=row.proposal.layout.box;const issues=[];
  for(const n of geometry.text){
   if(n.x<b.x-2||n.y<b.y-2||n.x+n.w>b.x+b.w+2||n.y+n.h>b.y+b.h+2)issues.push('actual_text_outside_safe_box');
   for(const r of row.proposal.layout.reserved_regions||[])if(Math.min(n.x+n.w,r.x+r.w)>Math.max(n.x,r.x)&&Math.min(n.y+n.h,r.y+r.h)>Math.max(n.y,r.y))issues.push('actual_text_over_reserved');
  }
  const title=geometry.title[0];if(title.size!==(row.proposal.mode==='full'?'52px':'48px')||title.weight!==(row.proposal.mode==='full'?'800':'850')||title.color!==(row.proposal.mode==='full'?'rgb(255, 255, 255)':'rgb(21, 62, 122)'))issues.push('title_style_changed');
  if(row.proposal.blockers.length)issues.push(...row.proposal.blockers);
  await page.locator('#semantic-canvas').screenshot({path:join(folder,row.scene_id+'.png')});
  await page.locator('#compare-feedback').click();const before=await page.locator('#feedback-preview-label').innerText();
  await page.locator('#compare-feedback').click();const after=await page.locator('#feedback-preview-label').innerText();
  checks.push({id:row.scene_id,mode:row.proposal.mode,manual_applied:row.manual_feedback?.applied,issues,geometry,before_after_toggle:before.includes('调整前')&&after.includes('调整后')});
 }
 await page.setViewportSize({width:390,height:844});
 const mobile=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));
 await page.screenshot({path:join(folder,'手机.png'),fullPage:true});
 await page.waitForFunction(()=>document.getElementById('semantic-demo').readyState>=1);
 const video=await page.locator('#semantic-demo').evaluate(v=>({duration:v.duration,width:v.videoWidth,height:v.videoHeight,updated:v.currentSrc.includes('v2_1080p30')}));
 const href=await page.locator('#semantic-demo-editor').getAttribute('href'),editor=await browser.newPage();
 await editor.goto(href);await editor.waitForURL(/\/projects\/e0cqr6RyrldU(?:\?|$)/);await editor.close();
 const result={checks,errors,failed_responses:failures,mobile,video,new_editor_opened:true};writeFileSync(join(folder,'界面与实际文字框检查.json'),JSON.stringify(result,null,2));
 console.log(JSON.stringify({checks:checks.map(({geometry,...r})=>r),errors,failures,mobile,video,new_editor_opened:true}));
 if(errors.length||failures.length||mobile.scroll>mobile.width||checks.some(x=>x.issues?.length||x.before_after_toggle===false))process.exitCode=1;
}finally{await browser.close()}

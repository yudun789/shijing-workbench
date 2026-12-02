import {createRequire} from 'node:module';
import {readFileSync,writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import assert from 'node:assert/strict';
const require=createRequire('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');const {chromium}=require('playwright');
const out=resolve('核验记录/设计技能接入'),fixture=JSON.parse(readFileSync(resolve(out,'fixture.json'),'utf8')),base='http://127.0.0.1:18744';
const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe'});
async function readyImages(page){await page.evaluate(async()=>{await document.fonts.ready;await Promise.all([...document.querySelectorAll('#design-canvas image')].map(svg=>new Promise((ok,no)=>{const im=new Image();im.onload=ok;im.onerror=()=>no(Error('画面素材未加载：'+svg.getAttribute('href')));im.src=svg.getAttribute('href')})))});await page.waitForLoadState('networkidle')}
try{
 const page=await browser.newPage({viewport:{width:1536,height:1100}}),errors=[],bad=[];page.on('pageerror',e=>errors.push(e.message));page.on('response',r=>{if(r.status()>=400)bad.push({url:r.url(),status:r.status()})});
 const state=()=>fetch(`${base}/api/production-state?project=${fixture.pid}`).then(r=>r.json());
 await page.goto(`${base}/production.html?project=${fixture.pid}&lesson=${fixture.lid}&tab=design`);await page.locator('#design-canvas').waitFor();const before=await state();assert(before.design_skills.available);assert(await page.getByText('生成设计稿已接入 Frontend Slides ＋ Impeccable',{exact:true}).isVisible());
 const waiting=page.waitForResponse(r=>r.url().endsWith('/api/production')&&r.request().method()==='POST'&&r.request().postDataJSON().kind==='design');await page.locator('[data-task="design"]').click();const response=await waiting;assert(response.ok());const job=await response.json();fixture.job_id=job.id;writeFileSync(resolve(out,'fixture.json'),JSON.stringify(fixture,null,2));console.log('技能生成任务 '+job.id);
 let live,previous='';const deadline=Date.now()+15*60*1000;
 while(Date.now()<deadline){const data=await state();live=data.jobs.find(j=>j.id===job.id);const text=live.status+' '+live.message;if(text!==previous){console.log(text);previous=text}if(['done','failed','blocked','budget_paused'].includes(live.status))break;await new Promise(r=>setTimeout(r,4000))}
 assert.equal(live?.status,'done',JSON.stringify(live));const result=await state();
 const lesson=result.project.lessons[0];assert.equal(lesson.scenes.length,3);let planned=0,reviewed=0;
 for(const s of lesson.scenes){const old=before.project.lessons[0].scenes.find(x=>x.id===s.id);assert.equal(s.plan.scene.title,old.plan.scene.title);assert.deepEqual(s.plan.scene.points,old.plan.scene.points);assert.equal(s.plan.title_font_size,result.project.typography.roles[s.plan.mode+'.title']);assert.equal(s.approval,null);const a=s.plan.design_skills;assert(a);assert.deepEqual(a.skills.map(r=>r.name).sort(),['frontend-slides','impeccable']);if(a.planning_task)planned++;if(a.review_task)reviewed++;for(const n of s.plan.layout.nodes)assert.equal(n.font_size,result.project.typography.roles[s.plan.mode+'.'+n.text_role])}
 assert.equal(planned,3);assert(reviewed>=2);assert.equal(result.project.calls.length,0);
 await page.reload();await page.locator('#design-canvas').waitFor();await readyImages(page);await page.locator('.design-skills-review').waitFor();await page.locator('.design-skills-review summary').click();
 for(const img of await page.locator('.skill-candidate-grid img').all()){await img.scrollIntoViewIfNeeded();await img.evaluate(im=>im.complete&&im.naturalWidth>0?true:new Promise((ok,no)=>{im.onload=ok;im.onerror=no}))}
 await page.screenshot({path:resolve(out,'技能记录_桌面.png'),fullPage:true});
 for(const s of lesson.scenes){await page.locator(`[data-scene="${s.id}"]`).click();await readyImages(page);await page.locator('#design-canvas').screenshot({path:resolve(out,s.id+'_生成后.png')});}
 await page.setViewportSize({width:390,height:844});await page.screenshot({path:resolve(out,'技能记录_手机.png'),fullPage:true});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
 await page.setViewportSize({width:1536,height:1100});await page.goto(`${base}/production.html?project=cbf44d5b36d3453c&lesson=272a6af54b444e7c&tab=design&rev=2.3-skills`);await page.locator('#design-canvas').waitFor();await page.screenshot({path:resolve(out,'真实项目_生成入口只读.png'),fullPage:true});
 assert.deepEqual(errors,[]);assert.deepEqual(bad,[]);const report={status:'passed',test_project:fixture.pid,job_id:job.id,planned,reviewed,errors,bad,real_project_read_only:true,results:lesson.scenes.map(s=>({id:s.id,status:s.plan.design_skills.status,layout:s.plan.design_skills.chosen_layout,reason:s.plan.design_skills.reason,blockers:s.plan.blockers}))};writeFileSync(resolve(out,'实际界面与本地模型检查.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
}finally{await browser.close()}

import {createRequire} from 'node:module';
import {readFileSync,writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import assert from 'node:assert/strict';
const require=createRequire('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');
const {chromium}=require('playwright');
const out=resolve('核验记录/绪论通用规则重生成');
const root=resolve('..');
const pid='cbf44d5b36d3453c',lid='272a6af54b444e7c';
const url=`http://127.0.0.1:18744/production.html?project=${pid}&lesson=${lid}&tab=design`;
const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
try{
 const page=await browser.newPage({viewport:{width:1536,height:1100}});const errors=[],badResponses=[];
 page.on('pageerror',e=>errors.push(e.message));
 page.on('response',r=>{if(r.status()>=400)badResponses.push({url:r.url(),status:r.status()})});
 async function imagesReady(){
  const statuses=await page.locator('#design-canvas svg image').evaluateAll(async nodes=>Promise.all(nodes.map(node=>new Promise(resolve=>{const im=new Image();im.onload=()=>resolve({url:im.src,loaded:true});im.onerror=()=>resolve({url:im.src,loaded:false});im.src=node.getAttribute('href')}))));
  assert(statuses.every(s=>s.loaded),JSON.stringify(statuses));
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
 }
 await page.goto(url);await page.locator('[data-task="design"]').waitFor();
 let job;
 if(process.argv[2])job={id:process.argv[2]};
 else{
  const response=page.waitForResponse(r=>r.url().endsWith('/api/production')&&r.request().method()==='POST');
  await page.locator('[data-task="design"]').click();const result=await response;assert(result.ok(),await result.text());job=await result.json();
 }
 console.log(JSON.stringify({job_id:job.id,status:'started_from_actual_workbench_button'}));
 for(let attempt=0;attempt<90;attempt++){
  const snapshot=await fetch('http://127.0.0.1:18744/api/production-state').then(r=>r.json());
  const current=snapshot.jobs.find(j=>j.id===job.id);
  if(current&&!['queued','running'].includes(current.status))break;
  await new Promise(resolve=>setTimeout(resolve,2000));
 }
 const state=await page.evaluate(async pid=>fetch('/api/production-state?project='+pid).then(r=>r.json()),pid);
 const final=state.jobs.find(j=>j.id===job.id);assert.equal(final.status,'done',final.error);
 const course=state.project.lessons.find(l=>l.id===lid);assert.equal(course.scenes.length,37);assert.equal(course.design_generation.refreshed_scenes.length,37);
 await page.reload();await page.locator('[data-scene="X-S05"]').click();await page.locator('#design-canvas [data-marker]').first().waitFor();
 await imagesReady();
 await page.screenshot({path:resolve(out,'工作台_规则重新生成.png'),fullPage:true});
 const count=await page.locator('#design-canvas [data-marker]').count();assert(count>0);
 await page.locator('[data-scene="X-S22"]').click();await imagesReady();await page.screenshot({path:resolve(out,'工作台_X-S22分点.png'),fullPage:true});
 await page.setViewportSize({width:390,height:844});await page.screenshot({path:resolve(out,'工作台_手机.png'),fullPage:true});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),390);
 assert.deepEqual(errors,[]);
 assert.deepEqual(badResponses,[]);
 const before=JSON.parse(readFileSync(resolve(out,'修改前项目快照.json'),'utf8'));
 assert.deepEqual(state.project.lessons[1].scenes.map(s=>s.plan.scene),before.lessons[1].scenes.map(s=>s.plan.scene));
 const report={status:'passed',job_id:job.id,trigger:'actual_workbench_design_button',generation:course.design_generation,scene_count:37,visible_marker_count_in_X_S05:count,errors,badResponses,url};
 writeFileSync(resolve(out,'工作台实际操作检查.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
}finally{await browser.close()}

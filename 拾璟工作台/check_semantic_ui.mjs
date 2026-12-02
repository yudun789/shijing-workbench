import {createRequire} from 'node:module';
import {readFileSync,writeFileSync} from 'node:fs';
import {dirname,join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
const root=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const require=createRequire('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');
const {chromium}=require('playwright');
const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
const errors=[],failures=[],checks=[];
try{
 const page=await browser.newPage({viewport:{width:1440,height:1100}});
 page.on('pageerror',e=>errors.push(e.message));
 page.on('response',r=>{if(r.status()>=400)failures.push({url:new URL(r.url()).pathname,status:r.status()})});
 await page.goto('http://127.0.0.1:18744/semantics.html');
 await page.waitForFunction(()=>document.querySelectorAll('[data-scene]').length===12);
 await page.evaluate(()=>document.fonts.ready);
 const data=await (await page.request.get('http://127.0.0.1:18744/api/semantic-results')).json();
 for(const row of data.rows){
  await page.locator(`[data-scene="${row.scene_id}"]`).click();
  await page.waitForFunction(id=>document.querySelector('.semantic-row.selected')?.dataset.scene===id,row.scene_id);
  const valid=await page.locator('#semantic-canvas svg').count();
  checks.push({scene_id:row.scene_id,status:row.status,preview_matches_validity:!!valid===!!row.proposal});
 }
 await page.locator('[data-scene="X-S17"]').click();
 const blocked=await page.locator('#semantic-mode').innerText()==='保留待核'&&await page.locator('#semantic-canvas svg').count()===0;
 await page.locator('[data-scene="J-S27"]').click();
 await page.locator('.semantic-input summary').first().click();
 await page.waitForFunction(()=>document.getElementById('semantic-demo').readyState>=1);
 const media=await page.locator('#semantic-demo').evaluate(v=>({duration:v.duration,width:v.videoWidth,height:v.videoHeight}));
 await page.locator('#semantic-demo').evaluate(v=>{v.currentTime=8});
 await page.waitForFunction(()=>{let v=document.getElementById('semantic-demo');return !v.seeking&&v.readyState>=2});
 await page.screenshot({path:join(root,'拾璟工作台/核验记录/本地语义判定_桌面.png'),fullPage:true});
 const editorHref=await page.locator('#semantic-demo-editor').getAttribute('href');
 const editor=await browser.newPage({viewport:{width:1440,height:1000}});
 await editor.goto(editorHref);await editor.waitForURL(/\/projects\/F2Al2N4F0xbG(?:\?|$)/);
 await editor.close();
 await page.setViewportSize({width:390,height:844});
 const mobile=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth,overflow:document.documentElement.scrollWidth>innerWidth+1}));
 await page.screenshot({path:join(root,'拾璟工作台/核验记录/本地语义判定_手机.png'),fullPage:true});
 const result={checks,invalid_output_not_defaulted:blocked,media,independent_editor_opened:true,mobile,errors,failed_responses:failures};
 writeFileSync(join(root,'拾璟工作台/核验记录/本地语义判定_界面检查.json'),JSON.stringify(result,null,2));
 console.log(JSON.stringify(result));
 if(errors.length||failures.length||mobile.overflow||!blocked||checks.some(x=>!x.preview_matches_validity))process.exitCode=1;
}finally{await browser.close()}

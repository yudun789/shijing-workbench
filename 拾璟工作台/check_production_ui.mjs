import {createRequire} from 'node:module';import {writeFileSync} from 'node:fs';import {resolve,join} from 'node:path';
const require=createRequire('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');const {chromium}=require('playwright');
const root=resolve(import.meta.dirname,'..'),browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true,args:['--disable-gpu']});const errors=[],failures=[];const result={};
try{
 const page=await browser.newPage({viewport:{width:1500,height:1000}});page.on('pageerror',e=>errors.push(e.message));page.on('response',r=>{if(r.status()>=400)failures.push({path:new URL(r.url()).pathname,status:r.status()})});
 await page.goto('http://127.0.0.1:18744/production.html?project=cbf44d5b36d3453c');await page.waitForFunction(()=>document.querySelectorAll('.lesson').length===2);
 result.tabs=[];
 for(const name of ['materials','cuts','design','output','style','queue']){await page.locator(`[data-tab="${name}"]`).click();result.tabs.push({name,content:!!(await page.locator('#tab-content').innerText()).trim()});if(name==='design')result.scene_count=await page.locator('[data-scene]').count()}
 await page.locator('[data-tab="design"]').click();await page.screenshot({path:join(root,'拾璟工作台/核验记录/完整制作_工作台桌面.png'),fullPage:true});
 await page.setViewportSize({width:390,height:844});result.mobile=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));await page.screenshot({path:join(root,'拾璟工作台/核验记录/完整制作_工作台手机.png'),fullPage:true});
 await page.setViewportSize({width:1360,height:1000});await page.goto('http://127.0.0.1:18744/sample/项目字号基准/汽车实验学_候选测量/字号基准审阅.html');await page.waitForFunction(()=>document.images.length===8&&[...document.images].every(i=>i.complete&&i.naturalWidth>0),null,{polling:250});result.typography={rows:await page.locator('[data-role]').count(),images:await page.locator('img').count(),confirmed_checkbox_checked:await page.locator('#confirm-fallback').isChecked()};
 await page.screenshot({path:join(root,'拾璟工作台/核验记录/样片字号_审阅页.png'),fullPage:true});await page.setViewportSize({width:390,height:844});result.typography.mobile=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));
 result.errors=errors;result.failed_responses=failures;writeFileSync(join(root,'拾璟工作台/核验记录/完整制作_界面检查.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));if(errors.length||failures.length||result.mobile.scroll>390||result.typography.mobile.scroll>390)process.exitCode=1;
}finally{await browser.close()}

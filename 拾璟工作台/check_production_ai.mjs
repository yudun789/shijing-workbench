import {createRequire} from 'node:module';import {writeFileSync} from 'node:fs';import {join} from 'node:path';
const require=createRequire('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');const {chromium}=require('playwright');
const provider=process.argv[2]||'bailian';const base='http://127.0.0.1:18747',audit=join(import.meta.dirname,provider==='deepseek'?'核验记录/DeepSeek接入':'核验记录/在线AI制作接入');const errors=[],failed=[];
const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true,args:['--disable-gpu']});
try{
 const page=await browser.newPage({viewport:{width:1440,height:1000}});page.on('pageerror',e=>errors.push(e.message));page.on('response',r=>{if(r.status()>=400)failed.push([r.status(),r.url()])});
 const post=async body=>{const r=await page.request.post(base+'/api/production',{data:{project_id:'abc',lesson_id:'lesson',...body}});if(!r.ok())throw Error(await r.text());return r.json()};
 const state=async()=>{const r=await page.request.get(base+'/api/production-state?project=abc');return r.json()};
 const waitJob=async kind=>{await page.waitForFunction(async k=>{const s=await(await fetch('/api/production-state?project=abc')).json();return s.jobs.some(j=>j.kind===k&&j.status==='done')},kind,{timeout:20000})};
 await page.goto(base+'/production.html?project=abc&lesson=lesson&tab=design');await page.locator('#ai-instruction-preview').waitFor();
 const before=(await state()).project.lessons[0].scenes;
 await page.locator('#instruction').fill('第一段下移一点，同时把字间距拉大一点');await page.locator('#ai-instruction-preview').click();await waitJob('ai_instruction');
 await page.locator('#load-ai-preview').waitFor({timeout:10000});await page.locator('#load-ai-preview').click();await page.locator('#adopt-ai-preview').waitFor();
 if(JSON.stringify((await state()).project.lessons[0].scenes)!==JSON.stringify(before))throw Error('预览改动了原稿');
 await page.screenshot({path:join(audit,'描述修改前后对比.png'),fullPage:true});await page.locator('#adopt-ai-preview').click();
 await page.waitForFunction(async()=>{const s=await(await fetch('/api/production-state?project=abc')).json();return s.project.lessons[0].scenes[0].plan.layout.nodes[0].letter_spacing===1});
 const adopted=(await state()).project.lessons[0].scenes;if(JSON.stringify(adopted.slice(1))!==JSON.stringify(before.slice(1)))throw Error('修改了未选择的画面');
 await page.locator('#undo-scene').click();await page.waitForFunction(async()=>{const s=await(await fetch('/api/production-state?project=abc')).json();return !s.project.lessons[0].scenes[0].plan.online_ai});
 if(JSON.stringify((await state()).project.lessons[0].scenes[0].plan)!==JSON.stringify(before[0].plan))throw Error('撤销未恢复');
 await page.locator('[data-scene="T02"]').click();await page.locator('#ai-content-current').click();await waitJob('ai_content');
 const contentJob=(await state()).jobs.find(j=>j.kind==='ai_content');await page.waitForFunction(id=>!!document.querySelector(`#ai-preview-select option[value="${id}"]`),contentJob.id);await page.locator('#ai-preview-select').selectOption(contentJob.id);await page.locator('#load-ai-preview').click();
 await page.waitForFunction(()=>document.querySelector('#ai-review-panel')?.textContent.includes('校准与标准比较'));await page.screenshot({path:join(audit,'内容提炼与引用.png'),fullPage:true});
 const preview=await post({action:'ai_preview',job_id:contentJob.id});if(!preview.rows[0].ai.result.points.every(p=>p.quote))throw Error('缺少引用');
 await page.locator('[data-tab="queue"]').click();await page.locator('#ai-bailian-preset').click();
 if(await page.locator('#provider-model').inputValue()!=='qwen3.7-plus'||await page.locator('#price-in').inputValue()!=='2')throw Error('千问预设错误');
 let deepseekSwitch=false,probePassed=false;
 if(provider==='deepseek'){
  await page.locator('#provider-key').fill('fake-bailian-key-for-isolated-test');await page.locator('#save-provider').click();await page.waitForFunction(()=>project()?.providers?.text?.api_style==='bailian');
  await page.locator('#ai-deepseek-preset').click();if(await page.locator('#provider-key').inputValue()!==''||await page.locator('#provider-format').inputValue()!=='deepseek'||await page.locator('#price-cached').inputValue()!=='0.04')throw Error('切换DeepSeek未清除旧密钥或预设错误');
  await page.locator('#provider-key').fill('fake-deepseek-key-for-isolated-test');await page.locator('#save-provider').click();await page.waitForFunction(()=>project()?.providers?.text?.api_style==='deepseek');deepseekSwitch=true;
  await page.locator('#ai-probe').click();await waitJob('ai_probe');await page.waitForFunction(()=>document.querySelector('#tab-content')?.textContent.includes('最近连接验证：已完成'));probePassed=true;
 }
 await page.screenshot({path:join(audit,'服务配置与环节选择.png'),fullPage:true});
 await page.setViewportSize({width:390,height:844});const mobile=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));await page.screenshot({path:join(audit,'移动页面.png'),fullPage:true});if(mobile.scroll>mobile.width)throw Error('移动端横向溢出');
 await page.setViewportSize({width:1440,height:1000});const latest=await state();await post({action:'settings',budget:0,lesson_budget:0,expected_revision:latest.project.revision});
 await post({action:'task',kind:'ai_instruction',options:{scene_id:'T03',instruction:'第一段下移十像素'}});
 await page.waitForFunction(async()=>{const s=await(await fetch('/api/production-state?project=abc')).json();return s.jobs.some(j=>j.status==='budget_paused')});
 const final=await state();if(final.project.calls.length!==(provider==='deepseek'?3:2))throw Error('预算暂停仍发送调用');
 const result={preview_non_mutating:true,selected_only:true,undo:true,content_quote_preview:true,bailian_preset:true,deepseek_switch:deepseekSwitch,connection_probe:probePassed,budget_paused:true,mobile,errors,failed};writeFileSync(join(audit,'页面检查.json'),JSON.stringify(result,null,2));if(errors.length||failed.length)throw Error(JSON.stringify({errors,failed}));console.log(JSON.stringify(result));
}finally{await browser.close()}

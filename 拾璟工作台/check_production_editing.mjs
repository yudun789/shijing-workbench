import {createRequire} from 'node:module';import {writeFileSync} from 'node:fs';import {join,resolve} from 'node:path';
const require=createRequire('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');const {chromium}=require('playwright');
const root=resolve(import.meta.dirname,'..'),pid='324379183b164845',base='http://127.0.0.1:18744';
const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true,args:['--disable-gpu']});const record={scope:'editing_only_on_independent_developer_fixture',checks:[],errors:[]};
const assert=(ok,msg)=>{if(!ok)throw Error(msg)};
try{
 const page=await browser.newPage({viewport:{width:1600,height:1100}});page.on('pageerror',e=>record.errors.push(e.message));
 const data=async()=>{const r=await page.request.get(base+'/api/production-state?project='+pid);return (await r.json()).project};
 const node=d=>d.lessons[0].scenes[0].plan.layout.nodes[0];
 await page.goto(base+'/production.html?project='+pid);await page.locator('[data-tab="design"]').click();await page.locator('[data-body-id="0"]').waitFor();const before=await data();
 let b=await page.locator('[data-body-id="0"]').boundingBox();await page.mouse.move(b.x+b.width/2,b.y+b.height/2);await page.mouse.down();await page.mouse.move(b.x+b.width/2+5,b.y+b.height/2+4,{steps:5});await page.mouse.up();
 await page.waitForFunction(rev=>document.getElementById('save-state').textContent!==`已本地保存 · 版本 ${rev}`,before.revision,{polling:200});let moved=await data();assert(node(moved).x!==node(before).x||node(moved).y!==node(before).y,'拖动画面未保存');record.checks.push('body_drag_persists');
 await page.locator('[data-body-id="0"]').dblclick();await page.locator('.inline-text').waitFor({timeout:6000});await page.locator('.inline-text').fill('独立功能核验文字');await page.locator('.inline-text').press('Control+Enter');await page.waitForFunction(()=>!document.querySelector('.inline-text'));
 await page.waitForFunction(()=>document.querySelector('[data-body-id="0"]').textContent.includes('独立功能核验文字'),null,{polling:200});let edited=await data();assert(node(edited).font_size===40,'文字字号偏离确认基准');record.checks.push('double_click_text_edit_persists_at_role_size');
 await page.locator('#undo-scene').click();await page.waitForFunction(()=>!document.querySelector('[data-body-id="0"]').textContent.includes('独立功能核验文字'),null,{polling:200});await page.locator('#undo-scene').click();
 await page.waitForFunction(()=>document.getElementById('toast').hidden||!document.getElementById('toast').textContent.includes('操作未完成'),null,{polling:200});await page.waitForTimeout(500);let restored=await data();assert(JSON.stringify(node(restored))===JSON.stringify(node(before)),'撤销未恢复原文字与位置');record.checks.push('undo_restores_original_content_and_position');
 await page.locator('#approve-scene').click();await page.waitForFunction(()=>document.querySelector('.scene-row').textContent.includes('当前版本通过'),null,{polling:200});await page.locator('#lock-scene').click();await page.waitForFunction(()=>document.getElementById('lock-scene').textContent==='解锁',null,{polling:200});
 const locked=await data();await page.locator('[data-body-id="0"]').click();assert((await data()).revision===locked.revision,'锁定画面仍被改写');record.checks.push('lock_blocks_canvas_edits');await page.locator('#lock-scene').click();
 await page.screenshot({path:join(root,'拾璟工作台/核验记录/完整制作_实际编辑操作.png'),fullPage:true});record.status='passed';assert(record.errors.length===0,'页面脚本报错');
}finally{writeFileSync(join(root,'拾璟工作台/核验记录/完整制作_画面编辑检查.json'),JSON.stringify(record,null,2));await browser.close()}
console.log(JSON.stringify(record));

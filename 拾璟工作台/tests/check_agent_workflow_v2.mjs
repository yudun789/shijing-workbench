import {createRequire} from 'node:module';
import {readFileSync,mkdirSync,writeFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const require=createRequire('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');
const {chromium}=require('playwright');
const folder=path.dirname(fileURLToPath(import.meta.url)),web=path.join(folder,'../web');
const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
let checks=0;
function check(value,message){if(!value)throw Error(message);checks++}
try{
 const page=await browser.newPage({viewport:{width:1280,height:1000}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.setContent('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>body{font-family:"Microsoft YaHei",sans-serif;color:#23354b;background:#f0f4fa;margin:24px}main{max-width:1120px;margin:auto;background:white;padding:24px}button{font:inherit;padding:7px 12px;border:1px solid #a8b9d0;border-radius:7px;background:white;color:#23354b}h2{font-size:22px}.muted{color:#52657a}.panel{margin-bottom:24px}</style><main id="tab-content"></main></html>');
 await page.addStyleTag({content:readFileSync(path.join(web,'production_agent_workflow.css'),'utf8')});
 await page.evaluate(()=>{
  window.kinds={};window.fixture={workflow_version:2,lessons:[]};
  window.l={source_duration:100,assets:{main_video:{}},cuts:[{id:'a',start:20,end:25,enabled:true,reason:'重复重录'},{id:'b',start:23,end:28,enabled:true,reason:'重叠候选合并'},{id:'c',start:60,end:63,enabled:true,reason:'放弃重说'}],cut_candidates:[{id:'d',start:80,end:82,reason:'待试听'}]};
  window.cutSuggestions=l=>l.cut_candidates||[];window.project=()=>fixture;window.lesson=()=>l;window.$=id=>document.getElementById(id);
  window.esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  window.state={version:'2.2-agent-layers',common_rules:{status:'ready',sources:[{}],active_rules:[{instruction:'只在需要细节时切全屏',condition:'图表需要展开',exception:'讲师口播占主导时保留人物',evidence:[{video:'参考视频.mp4',second:25}]}],pending_rules:[],method:'测试规则，仅用于界面校验'}};
  window.cuts=()=>'';window.projectRules=()=>'';window.queue=()=>'<section id="queue-jobs-panel">测试制作队列</section>';window.productionAINotice=()=>'';window.designSkillsNotice=()=>'';window.productionAIReviewPanel=()=>'';window.wire=()=>{};window.act=(...a)=>{window.lastAction=a};
 });
 await page.addScriptTag({content:readFileSync(path.join(web,'production_agent_workflow.js'),'utf8')});
 const mapping=await page.evaluate(()=>cutTimelineData(l));
 check(mapping.removed===11,'Overlapping cuts double counted');check(mapping.joins.length===2,'Cut intervals not merged');check(mapping.joins[1].output===52,'Incorrect output time mapping');check(mapping.outputDuration===89,'Incorrect output duration');
 await page.evaluate(()=>{$('tab-content').innerHTML=commonRulesMarkup()+cutTimelineMarkup(l,'source')+cutTimelineMarkup(l,'output')+'<video id="cut-source-video" controls></video><audio id="rough-audio-player" controls></audio>';wire()});
 await page.getByRole('button',{name:'由 Codex 重新分析公共视频'}).click();
 check((await page.evaluate(()=>window.lastAction))[1].kind==='common_rules','Common rules action not wired');
 await page.locator('[data-cut-source]').first().click();check((await page.locator('[data-cut-timeline-status=source]').innerText()).includes('回看原片'),'Source seek feedback missing');
 await page.locator('[data-cut-output]').last().click();check((await page.locator('[data-cut-timeline-status=output]').innerText()).includes('0:52.0'),'Output marker feedback missing');
 await page.evaluate(()=>{$('cut-source-video').style.display='none';$('rough-audio-player').style.display='none'});
 mkdirSync(path.join(folder,'_artifacts'),{recursive:true});await page.screenshot({path:path.join(folder,'_artifacts/agent-workflow-v2-desktop.png'),fullPage:true});
 await page.setViewportSize({width:390,height:844});
 check(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Mobile horizontal overflow');
 await page.screenshot({path:path.join(folder,'_artifacts/agent-workflow-v2-mobile.png'),fullPage:true});
 await page.evaluate(()=>{state.version='1.0-foundation';wire()});check(await page.locator('button:enabled').count()===0,'Old backend must not run new workflow');
 check(errors.length===0,errors.join('\n'));
 console.log(`${checks} checks passed, 0 failed`);
}finally{await browser.close()}

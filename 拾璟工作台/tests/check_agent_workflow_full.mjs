import {createRequire} from 'node:module';
import {readFileSync,existsSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const require=createRequire('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');
const {chromium}=require('playwright');
const folder=path.dirname(fileURLToPath(import.meta.url)),web=path.resolve(folder,'../web');
const state=JSON.parse(readFileSync(path.join(folder,'_artifacts/agent-workflow-fixture.json'),'utf8'));
state.version='2.2-agent-layers';
const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
try{
 const page=await browser.newPage({viewport:{width:1440,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 const postActions=[],workflow=state.project.lessons[0].workflow;
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url());
  if(url.pathname==='/api/production-state')return route.fulfill({json:state});
  if(url.pathname==='/api/production-rough-waveform')return route.fulfill({json:{rate:100,peaks:Buffer.alloc(5900,128).toString('base64')}});
  if(url.pathname==='/api/production'){
   const action=route.request().postDataJSON();
   postActions.push(action);
   if(action.action==='instructor'){
    state.project.instructor={name:action.name,unit:action.unit,title:action.title,verified:action.verified};
    workflow.checklist.namebar=action.verified||action.namebar_verified;
   }else if(action.action==='add_manual_cut'){
    state.project.lessons[0].manual_cut_suggestions=[{id:'manual-1',start:action.start,end:action.end,source:'manual',reason:'手动标记'}];
   }else if(action.action==='workflow_start'){
    workflow.steps.cuts={open:true,status:'待处理',hint:'试听主收音',action:{kind:'task',value:'auditions',label:'提取音轨试听'}};
    workflow.steps.materials.action={kind:'goto',value:'cuts',label:'进入剪辑与文稿'};
   }
   state.project.revision++;
   return route.fulfill({json:{ok:true}});
  }
  if(url.pathname.startsWith('/api/'))return route.fulfill({status:404,json:{error:'isolated test'}});
  const file=path.resolve(web,'.'+decodeURIComponent(url.pathname));
  if(!file.startsWith(web+path.sep)||!existsSync(file))return route.fulfill({status:404,body:''});
  return route.fulfill({path:file,contentType:file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html'});
 });
 for(const tab of ['materials','project_rules','queue']){
  await page.goto(`http://workbench.test/production.html?project=${state.project.id}&lesson=${state.project.lessons[0].id}&tab=${tab}`);
  await page.waitForFunction(()=>document.querySelector('#project-work')&&!document.querySelector('#project-work').hidden);
  await page.screenshot({path:path.join(folder,`_artifacts/agent-workflow-full-${tab}.png`),fullPage:true});
  if(errors.length)throw Error(errors.join('\n'));
  if(tab==='project_rules'&&await page.getByRole('button',{name:'由 Codex 重新分析公共视频'}).count()!==1)throw Error('Common rules entry missing');
  if(tab==='queue'&&await page.locator('#provider-endpoint').count())throw Error('Legacy provider controls leaked into v2 queue');
 }
 workflow.checklist={missing_shared:[],main:true,namebar:false};
 workflow.steps.materials.action={kind:'start',label:'下一步 · 开始剪辑准备'};
 await page.goto(`http://workbench.test/production.html?project=${state.project.id}&lesson=${state.project.lessons[0].id}&tab=materials`);
 await page.locator('#save-teacher').click();
 if(postActions.length||await page.locator('#namebar-verified').isEnabled())throw Error('Empty instructor must not submit or verify a missing asset');
 if(!(await page.locator('#toast').innerText()).includes('先进入剪辑'))throw Error('Missing instructor guidance');
 await page.locator('#workflow-materials-next').click();
 await page.waitForURL(url=>url.searchParams.get('tab')==='cuts');
 if(postActions.at(-1).action!=='workflow_start')throw Error('Expected workflow start request');
 await page.locator('[data-workbench-step="materials"]').click();
 await page.locator('#teacher-name').fill('  测试讲师  ');
 await page.locator('#save-teacher').click();
 await page.waitForFunction(()=>document.querySelector('#toast')?.textContent.includes('资料已保存'));
 if(postActions.at(-1).action!=='instructor'||postActions.at(-1).name!=='测试讲师'||!postActions.at(-1).verified)throw Error('Instructor save payload incorrect');
 for(const tab of ['project_rules','queue']){
  await page.locator(`#tabs [data-tab="${tab}"]`).click();
  await page.waitForURL(url=>url.searchParams.get('tab')===tab);
 }
 if(errors.length)throw Error(errors.join('\n'));
 const editLesson=state.project.lessons[0];
 editLesson.main_audio_ready=true;
 editLesson.selected_audio={path:'a.wav',stream_index:0,channel:'stereo'};
 editLesson.auditions=[{source:'a.wav',role:'main_video',stream_index:0,channel:'stereo',path_url:'/a.wav'},
                       {source:'b.wav',role:'side_video',stream_index:0,channel:'stereo',path_url:'/b.wav'}];
 workflow.steps.cuts.action={kind:'task',value:'prepare_editing',label:'一键处理口播、文稿与删剪'};
 await page.goto('http://workbench.test/production.html?project='+state.project.id+'&lesson='+editLesson.id+'&tab=cuts');
 const otherTracks=page.locator('#workflow-audio details');
 if(await otherTracks.getAttribute('open')!==null)throw Error('Other tracks must start collapsed');
 await otherTracks.locator('summary').click();
 if(await otherTracks.getAttribute('open')===null)throw Error('Other tracks cannot be opened');
 await page.locator('#prepare-editing').click();
 await page.waitForFunction(()=>!document.querySelector('[data-flow-action]')?.disabled);
 if(postActions.at(-1).kind!=='prepare_editing'||postActions.at(-1).action!=='workflow_task')throw Error('Combined editing action was not submitted');
 editLesson.cut_candidates=[{id:'suggest-1',start:4,end:5,reason:'test 1'},{id:'suggest-2',start:8,end:10,reason:'test 2'}];
 workflow.steps.cuts.action={kind:'focus',value:'workflow-cuts',label:'核对删剪'};
 await page.reload();
 const checks=page.locator('table input[data-cut-suggestion]');
 if(await page.locator('#workflow-rough-audio .cut-timeline').count()!==1||await page.locator('.cut-timeline-records').count())throw Error('Timeline must be alongside rough audio without duplicate records');
 await checks.first().waitFor();
 if(await checks.count()!==2||!await checks.first().isChecked()||!await checks.last().isChecked())throw Error('Suggestions must be numbered and selected by default');
 await checks.first().uncheck();
 await page.locator('#confirm-cuts').click();
 await page.waitForFunction(()=>document.querySelector('#confirm-cuts'));
 if(JSON.stringify(postActions.at(-1).selected_suggestions)!=='["suggest-2"]')throw Error('Confirmation must submit only selected suggestions');
 if(errors.length)throw Error(errors.join('\\n'));
 editLesson.assets.main_video={path:'source.mp4',path_url:'/source.mp4',probe:{duration:60}};
 editLesson.cuts=[{id:'a',start:2,end:3,enabled:true,reason:'same'},{id:'b',start:2,end:3,enabled:true,reason:'same'}];
 editLesson.rough_audio={path_url:'/rough.mp3',duration:59,signature:'current-preview'};
 await page.reload();
 const groups=page.locator('input[data-cut-group]');
 await groups.first().waitFor();
 if(await groups.count()!==1||JSON.parse(await groups.getAttribute('data-cut-group')).length!==2)throw Error('Identical saved intervals must be combined');
 if(await page.locator('#workflow-rough-audio #cut-source-video').count()||await page.locator('#workflow-rough-audio .source-track').count())throw Error('Original player and track belong in the review panel');
 const list=page.locator('#cut-review-list');
 await list.locator('summary').click();
 if(await list.getAttribute('open')!==null)throw Error('Review list cannot be collapsed');
 const output=page.locator('.output-track'), playhead=output.getByRole('slider');
 const seek=page.locator('[data-cut-seek="output"]');
 const player=page.locator('#rough-audio-player');
 await player.evaluate(audio=>Object.defineProperty(audio,'currentTime',{configurable:true,value:0,writable:true}));
 await seek.locator('input').fill('0:12.345');
 await seek.getByRole('button',{name:'定位'}).click();
 if(await player.evaluate(audio=>audio.currentTime)!==12.345)throw Error('Precise time did not seek the rough audio');
 const markerBox=await playhead.boundingBox(), trackBox=await output.boundingBox();
 await page.mouse.move(markerBox.x+markerBox.width/2,markerBox.y+markerBox.height/2);
 await page.mouse.down();
 await page.mouse.move(trackBox.x+trackBox.width*.5,trackBox.y+trackBox.height/2,{steps:6});
 await page.mouse.up();
 if(Math.abs(await player.evaluate(audio=>audio.currentTime)-29.5)>.15)throw Error('Dragging the playhead did not seek');
 await page.waitForFunction(()=>{
  const canvas=document.querySelector('.rough-waveform');
  return canvas.getContext('2d').getImageData(Math.floor(canvas.width/2),Math.floor(canvas.height/2),1,1).data[3]>0;
 });
 await page.getByRole('button',{name:'放大时间轴'}).click();
 const zoom=await output.evaluate(track=>{
  const panel=track.parentElement;
  return {ratio:track.offsetWidth/panel.clientWidth,center:(panel.scrollLeft+panel.clientWidth/2)/track.offsetWidth};
 });
 if(Math.abs(zoom.ratio-2)>.01||Math.abs(zoom.center-.5)>.02)throw Error('Zoom must center on the current playhead');
 await page.getByRole('button',{name:'全览'}).click();
 if(await output.evaluate(track=>Math.abs(track.offsetWidth-track.parentElement.clientWidth)>1))throw Error('Reset did not restore full timeline');
 const correctlyPlaced=await page.locator('#mark-cut-start').evaluate(el=>el.previousElementSibling?.textContent==='定位'&&el.parentElement.matches('[data-cut-seek="output"]'));
 if(!correctlyPlaced)throw Error('Marking controls must follow seek');
 const mark=async(button,time)=>{
  await page.locator('#rough-audio-player').evaluate((video,t)=>{
   for(const [key,value] of Object.entries({readyState:4,duration:60,currentTime:t}))
    Object.defineProperty(video,key,{configurable:true,value});
  },time);
  await page.locator(button).click();
 };
 await mark('#mark-cut-start',12);
 await mark('#mark-cut-end',11);
 if(await page.locator('#add-manual-cut').isEnabled())throw Error('End must follow start');
 await mark('#mark-cut-end',18);
 const range=page.locator('[data-cut-selection]');
 if(!await range.isVisible()||!await page.locator('[data-cut-mark-start]').isVisible()||!await page.locator('[data-cut-mark-end]').isVisible())throw Error('Marked range is not displayed');
 const percent=await range.evaluate(el=>parseFloat(el.style.width));
 if(Math.abs(percent-600/59)>.01)throw Error('Range width does not match selected time');
 await page.locator('#add-manual-cut').click();
 const manual=page.locator('input[data-cut-suggestion="manual-1"]');
 await manual.waitFor();
 if(await manual.isChecked()||postActions.at(-1).start!==12||postActions.at(-1).end!==18||postActions.at(-1).timebase!=='rough'||postActions.at(-1).preview_signature!=='current-preview')throw Error('Manual interval must use confirmed rough audio coordinates and start unchecked');
 await manual.check();
 await page.locator('#confirm-cuts').click();
 await page.waitForFunction(()=>document.querySelector('#confirm-cuts'));
 if(!postActions.at(-1).selected_suggestions.includes('manual-1'))throw Error('Selected manual interval was not submitted');
 if(errors.length)throw Error(errors.join('\\n'));
 state.project.sample_rules_review={required:true,ready:false};
 state.project.shared.sample={path:'sample.mp4'};
 const projectURL='http://workbench.test/production.html?project='+state.project.id+'&lesson='+editLesson.id;
 await page.goto(projectURL+'&tab=project_rules');
 await page.locator('#sample-rule-review').waitFor();
 if((await page.locator('#tab-content').innerText()).includes('预检')||await page.locator('#confirm-sample-rules').count())throw Error('Agent flow should not require rule signoff or preflight');
 workflow.steps.cuts.action={kind:'focus',value:'workflow-rough-audio',label:'去试听并确认粗剪'};
 editLesson.rough_audio.signature='rough-current';
 editLesson.review_signature='design-current';
 editLesson.design_generation_issue=null;
 await page.goto(projectURL+'&tab=cuts');
 await page.getByRole('button',{name:'确认粗剪并准备 Codex 会话'}).click();
 const confirmed=postActions.at(-1);
 if(confirmed.action!=='confirm_rough_and_design'||confirmed.expected_rough_signature!=='rough-current'||confirmed.expected_design_signature!=='design-current')throw Error('Rough cut should directly queue the current design');
 if((await page.locator('#tab-content').innerText()).includes('抠像')||await page.locator('[data-task="agent_keying"],[data-task="compose"]').count())throw Error('Keying belongs in Premiere');
 for(const [width,height] of [[1440,1000],[430,900]]){
  await page.setViewportSize({width,height});
  await page.locator('#workflow-rough-audio').screenshot({path:path.join(folder,`_artifacts/agent-premiere-rough-${width}.png`)});
 }
 workflow.steps.output={open:true,status:'可导出 Premiere 时间线',hint:'在 Premiere 完成抠像与构图',action:{kind:'task',value:'export_nle',label:'导出 Premiere 时间线'}};
 await page.goto(projectURL+'&tab=output');
 await page.getByRole('button',{name:'导出 Premiere 时间线',exact:true}).click();
 if(postActions.at(-1).kind!=='export_nle'||postActions.at(-1).step!=='output')throw Error('Output step should queue Premiere export');
 if(errors.length)throw Error(errors.join('\n'));
 console.log('22 full-page integration checks passed, 0 failed');
}finally{await browser.close()}

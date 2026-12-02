import {createRequire} from 'node:module';
import {readFileSync,writeFileSync} from 'node:fs';
import {readFile,writeFile,rename,unlink} from 'node:fs/promises';
import {randomUUID} from 'node:crypto';
import {setTimeout as wait} from 'node:timers/promises';
import {pathToFileURL} from 'node:url';
const require=createRequire('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');
const {chromium}=require('playwright');
const task=JSON.parse(readFileSync(process.argv[2],'utf8'));
const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true,args:['--allow-file-access-from-files']});
const busy=error=>['EBUSY','EPERM','EACCES'].includes(error?.code);
async function saveScreenshot(page,target){
 const image=await page.screenshot({omitBackground:true});
 const temporary=target+'.partial-'+randomUUID();
 await writeFile(temporary,image);
 try{
  for(let attempt=0;attempt<10;attempt++){
   try{if((await readFile(target)).equals(image))return}
   catch(error){if(error.code!=='ENOENT'&&!busy(error))throw error}
   try{await rename(temporary,target);return}
   catch(error){if(!busy(error))throw error}
   await wait(250*(attempt+1));
  }
  throw Error('图层截图目标仍被占用且内容不同：'+target);
 }finally{await unlink(temporary).catch(error=>{if(error.code!=='ENOENT')throw error})}
}
try{
 const page=await browser.newPage({viewport:task.viewport||{width:1920,height:1080},deviceScaleFactor:1});
 await page.route('**/*',r=>{const u=new URL(r.request().url());if(['file:','data:','blob:'].includes(u.protocol)||['127.0.0.1','localhost'].includes(u.hostname))return r.continue();return r.abort()});
 for(const scene of task.scenes){
  if(task.progress_path)writeFileSync(task.progress_path,JSON.stringify({status:'running',current_scene:scene.scene_id||null,completed:task.scenes.indexOf(scene),total:task.scenes.length}));
  await page.goto(pathToFileURL(scene.page).href);
  if(scene.static)await page.evaluate(()=>document.fonts.ready);else{await page.waitForFunction(()=>!!window.film);await page.evaluate(()=>window.film.ready)}
  for(const state of scene.states){
   if(!scene.static)await page.evaluate(t=>window.film.frame(t),state.time);await saveScreenshot(page,state.path);
  }
 }
 if(task.progress_path)writeFileSync(task.progress_path,JSON.stringify({status:'done',current_scene:null,completed:task.scenes.length,total:task.scenes.length}));
 writeFileSync(task.result,JSON.stringify({ok:true,states:task.scenes.reduce((n,s)=>n+s.states.length,0),remote_media_uploaded:false}));
}finally{await browser.close()}

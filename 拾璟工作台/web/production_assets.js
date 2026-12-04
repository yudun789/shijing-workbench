'use strict';
const assetExtensions={video:['mp4','mov','mkv','avi','webm','m4v'],camera_video:['mp4','mov','mkv','avi','webm','m4v','mxf'],image:['png','jpg','jpeg','webp','bmp'],audio:['wav','mp3','m4a','aac','flac','ogg','wma']};
const assetFileTypes={main_video:'camera_video',side_video:'camera_video',intro:'video',outro:'video',sample:'video',sample_project:['prproj'],transition:[...assetExtensions.image,...assetExtensions.video],audio:'audio',music:'audio',person_background:[...assetExtensions.image,...assetExtensions.video],full:[...assetExtensions.image,...assetExtensions.video],namebar:[...assetExtensions.image,...assetExtensions.video],teacher_namebar:[...assetExtensions.image,...assetExtensions.video],side:[...assetExtensions.image,...assetExtensions.video],font:['ttf','otf'],script:['docx','txt','md','srt'],ppt:['pptx']};
let assetImport=null;
function isAssetCandidate(role){return role==='font'||role==='transition'||backgroundRoles.includes(role)}
function isAssetLibrary(role){return role==='library'||role==='shared_library'}
function extensionsFor(role){const v=assetFileTypes[role];return typeof v==='string'?assetExtensions[v]:v||[]}
function assetAccept(role){return extensionsFor(role).map(s=>'.'+s).join(',')}
function assetImportBusy(){return !!assetImport&&!assetImport.finished}
function assetImportLabel(){const x=assetImport;if(!x||x.projectId!==pid)return '';return `${x.projectName} ／ ${x.lessonName} · ${roles[x.role]}：${x.message}`}
function assetImportProgress(){return `<div id="asset-import-progress" class="asset-import-progress" ${assetImport?.projectId===pid?'':'hidden'} role="status" aria-live="polite"><p id="asset-import-message">${esc(assetImportLabel())}</p><progress id="asset-import-meter" max="100" value="${assetImport?.percent||0}"></progress><button id="cancel-asset-import" ${!assetImportBusy()||assetImport?.committing?'hidden':''}>取消导入</button></div>`}
function updateAssetImport(){
 if(!$('asset-import-progress')||assetImport?.projectId!==pid)return;$('asset-import-progress').hidden=false;$('asset-import-message').textContent=assetImportLabel();$('asset-import-meter').value=assetImport.percent||0;$('cancel-asset-import').hidden=!assetImportBusy()||assetImport.committing;
}
class AssetConnectionError extends Error{}
async function assetRequest(action,payload,transfer,chunk=null){
 const url='/api/production-upload/'+action+(chunk?'?'+new URLSearchParams(payload):'');
 const options={method:'POST',headers:{'Content-Type':chunk?'application/octet-stream':'application/json'},
  body:chunk||JSON.stringify(payload),signal:chunk?transfer.controller.signal:undefined};
 for(let attempt=0; ;attempt++){
  try{
   const response=await fetch(url,options);
   if([408,502,503,504].includes(response.status))throw new AssetConnectionError();
   const value=await response.json();
   if(!response.ok)throw Error(value.error||'本机导入未完成');
   return value;
  }catch(error){
   if(!(error instanceof TypeError||error instanceof SyntaxError||error instanceof AssetConnectionError))throw error;
   if(attempt===4||transfer.cancelled)throw new AssetConnectionError();
   transfer.message='连接中断，正在自动重试，已复制的部分保留…';updateAssetImport();
   await new Promise(resolve=>setTimeout(resolve,500*2**attempt));
  }
 }
}
async function assetResumeKey(scope,files){
 const hash=async value=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',value)),byte=>byte.toString(16).padStart(2,'0')).join('');
 const identities=[];
 for(const {name,file} of files){
  const edge=64*1024;
  const sample=new Blob([file.slice(0,edge),file.slice(Math.max(edge,file.size-edge))]);
  identities.push([name,file.size,file.lastModified,await hash(await sample.arrayBuffer())]);
 }
 return 'shijing-upload:'+await hash(new TextEncoder().encode(JSON.stringify([scope,identities])));
}
async function importAssetFiles(role,items){
 if(assetImportBusy())return toast('已有素材正在导入，请等待完成或取消当前导入');
 if(!items.length)return;
 const library=isAssetLibrary(role),allowed=extensionsFor(role);
 const files=library?items:items.filter(v=>allowed.includes(v.file.name.split('.').at(-1).toLowerCase()));
 if(!library&&!isAssetCandidate(role)&&(items.length!==1||files.length!==1))return toast('请为'+roles[role]+'选择一个支持的文件：'+assetAccept(role));
 if(!files.length)return toast('没有适合当前素材栏的文件：'+assetAccept(role));
 if(isAssetCandidate(role)&&(items.length!==files.length||files.length>50))return toast(role==='font'?'请选择支持的 TTF / OTF 字体，最多五十款':'底板请多选支持的图片或视频，每类最多五十款');
 if(files.length>2000)return toast('素材库一次最多导入两千个文件');
 const currentPid=pid,currentLid=role==='shared_library'?null:lid,projectName=project().name,lessonName=role==='shared_library'?'公共素材':(lesson()?.name||'公共素材');
 const x={projectId:currentPid,lessonId:currentLid,projectName,lessonName,role,percent:0,message:'准备本机导入…',finished:false,cancelled:false,controller:null};assetImport=x;updateAssetImport();
 try{
  try{x.resumeKey=await assetResumeKey([currentPid,currentLid,role],files);}
  catch{throw Error('浏览器无法读取所选文件，请重新选择未移动的原文件');}
  const start={project_id:currentPid,lesson_id:currentLid,role,files:files.map(v=>({name:library?v.name:v.file.name,size:v.file.size}))};
  const begin=async()=>{
   x.id=sessionStorage.getItem(x.resumeKey)||crypto.randomUUID().replaceAll('-','');
   sessionStorage.setItem(x.resumeKey,x.id);
   return assetRequest('start',{...start,upload_id:x.id},x);
  };
  if(x.cancelled)throw Error('已取消导入');
  let created=await begin();
  if(created.status==='cancelled'&&!x.cancelled){sessionStorage.removeItem(x.resumeKey);created=await begin();}
  const offsets=created.offsets;
  if(!Array.isArray(offsets)||offsets.length!==files.length||offsets.some((offset,i)=>!Number.isSafeInteger(offset)||offset<0||offset>files[i].file.size))throw Error('无法确认已复制的位置');
  let completed=offsets.reduce((sum,offset)=>sum+offset,0);
  const total=created.total;
  for(let i=0;i<files.length;i++){
   const item=files[i];let offset=offsets[i];
   while(offset<item.file.size){
    if(x.cancelled)throw Error('已取消导入，原素材保持');
    x.controller=new AbortController();const end=Math.min(offset+created.chunk_size,item.file.size);
    let bytes;
    try{bytes=await item.file.slice(offset,end).arrayBuffer();}
    catch{throw Error('浏览器读取文件时中断，已复制的部分保留。请重新选择同一个原文件续传');}
    const result=await assetRequest('chunk',{upload_id:x.id,index:i,offset},x,bytes);
    if(result.offset!==end)throw Error('导入进度已变化，请重新选择同一个原文件续传');
    completed+=end-offset;offset=end;x.percent=Math.min(99,completed/total*100);x.message=`本机复制 ${i+1}/${files.length} · ${item.file.name} · ${Math.floor(completed/total*100)}%`;updateAssetImport();
   }
  }
  if(x.cancelled)throw Error('已取消导入，原素材保持');x.committing=true;x.message='文件已复制，正在关联素材…';updateAssetImport();
  const result=await assetRequest('finish',{upload_id:x.id},x);
  if(!result.associated)throw Error('该素材栏已有更新，本次文件未覆盖当前关联');
  sessionStorage.removeItem(x.resumeKey);
  x.finished=true;x.percent=100;x.message=`已导入并${library?'加入素材库':isAssetCandidate(role)?'加入候选库':'关联'} ${files.length} 个文件${items.length>files.length?'，已跳过不支持的文件':''}`;
  if(pid===currentPid){await refresh().catch(()=>{});updateAssetImport();toast(assetImportLabel())}
 }catch(e){
  if(x.cancelled){
   x.message='已取消导入，原素材保持';
   if(x.id)try{await assetRequest('cancel',{upload_id:x.id},x);sessionStorage.removeItem(x.resumeKey);}
   catch{x.message='已停止导入，暂未清除已复制的部分';}
  }else x.message=e instanceof AssetConnectionError?'与本机工作台的连接中断。已复制的部分保留，重新选择同一个原文件可续传。':e.message;
  x.finished=true;
  if(pid===currentPid){updateAssetImport();toast(x.message)}
 }
}
async function droppedAssetFiles(data){
 const result=[];
 async function walk(entry,prefix=''){
  if(entry.isFile){const file=await new Promise((resolve,reject)=>entry.file(resolve,reject));result.push({file,name:prefix+file.name});return}
  if(entry.isDirectory){const reader=entry.createReader();let rows;do{rows=await new Promise((resolve,reject)=>reader.readEntries(resolve,reject));for(const child of rows)await walk(child,prefix+entry.name+'/')}while(rows.length)}
 }
 const entries=[...data.items].filter(i=>i.kind==='file').map(i=>i.webkitGetAsEntry?.());
 if(entries.length&&entries.every(Boolean)){for(const entry of entries)await walk(entry)}else for(const file of data.files)result.push({file,name:file.name});
 return result;
}
function wireAssetImport(){
 if(!document.querySelector('[data-asset]'))return;
 document.querySelectorAll('[data-asset]').forEach(button=>button.onclick=()=>document.querySelector(`[data-asset-input="${button.dataset.asset}"]`).click());
 document.querySelectorAll('[data-asset-folder]').forEach(button=>button.onclick=()=>document.querySelector(`[data-asset-directory="${button.dataset.assetFolder}"]`).click());
 document.querySelectorAll('[data-asset-input],[data-asset-directory]').forEach(input=>input.onchange=()=>{const role=input.dataset.assetInput||input.dataset.assetDirectory;const files=[...input.files].map(file=>({file,name:file.webkitRelativePath||file.name}));input.value='';importAssetFiles(role,files)});
 document.querySelectorAll('[data-asset-drop]').forEach(row=>{
  row.ondragover=event=>{event.preventDefault();event.dataTransfer.dropEffect='copy';row.classList.add('asset-dragging')};
  row.ondragleave=event=>{if(!row.contains(event.relatedTarget))row.classList.remove('asset-dragging')};
  row.ondrop=async event=>{event.preventDefault();event.stopPropagation();row.classList.remove('asset-dragging');try{await importAssetFiles(row.dataset.assetDrop,await droppedAssetFiles(event.dataTransfer))}catch(e){toast('读取拖入文件失败：'+e.message)}};
 });
 document.ondragover=event=>{if([...event.dataTransfer.types].includes('Files'))event.preventDefault()};document.ondrop=event=>{if([...event.dataTransfer.types].includes('Files')){event.preventDefault();toast('请将文件拖到对应的素材栏')}};
 if($('cancel-asset-import'))$('cancel-asset-import').onclick=()=>{if(!assetImportBusy()||assetImport.committing)return;assetImport.cancelled=true;assetImport.controller?.abort()};
 if(assetImport)updateAssetImport();
}
window.addEventListener('beforeunload',event=>{if(assetImportBusy()){event.preventDefault();event.returnValue=''}});

'use strict';
let assetManagerRole='',assetManagerShowArchive=false,assetManagerScope='',assetManagerBusy=false;
function managedRows(role){const m=project()?.asset_management;return m?.shared?.[role]||m?.lessons?.[lid]?.[role]||[]}
const courseFontRoles={body:'正文',title:'标题',emphasis:'重点内容'};
function assetManagerBar(){return `<div class="asset-management-bar"><div><strong>已导入的素材</strong><p class="muted">管理文件、候选底板和字体。移出后仍可恢复。</p></div><button type="button" data-open-asset-manager="">管理素材</button></div>`}
function applyCourseFont(){
 const fonts={Course:project()?.shared?.font,CourseTitle:project()?.font_roles?.title,CourseEmphasis:project()?.font_roles?.emphasis};
 let style=$('course-font-current');
 if(!style){style=document.createElement('style');style.id='course-font-current';document.head.append(style)}
 const next=Object.entries(fonts).map(([family,font])=>{
  const url=font?.path_url;
  return /^\/api\/production-media\/[a-f0-9]+\/[a-f0-9]+$/.test(url||'')?`@font-face{font-family:${family};src:url("${url}");font-display:swap}`:'';
 }).join('')+
  (project()?.sample_font_status?.fonts||[]).map(font=>{
   if(!/^[a-zA-Z0-9_-]+$/.test(font.id)||!/^[\x21-\x7e]+$/.test(font.postscript_name||''))return '';
   const replacement=project()?.sample_font_status?.replacements?.[font.postscript_name];
   const url=replacement?.path_url;
   const src=/^\/api\/production-media\/[a-f0-9]+\/[a-f0-9]+$/.test(url||'')?`url("${url}")`:`local(${JSON.stringify(font.postscript_name)})`;
   return `@font-face{font-family:DesignFont${font.id};src:${src};font-display:swap}`;
  }).join('')+managedRows('font').map(font=>{
   const url=font.path_url;
   if(!/^[a-zA-Z0-9_-]+$/.test(font.id)||!/^\/api\/production-media\/[a-f0-9]+\/[a-f0-9]+$/.test(url||''))return '';
   return `@font-face{font-family:DesignFont${font.id};src:url("${url}");${font.variable_weight?'font-weight:100 900;':''}font-display:swap}`;
  }).join('');
 if(style.textContent!==next)style.textContent=next;
}
function fontAssignmentForm(){
 if(project()?.workflow_version===2)return '';
 const rows=managedRows('font').filter(a=>a.status!=='archived');
 if(!rows.length)return '';
 const fields=Object.entries(courseFontRoles).map(([role,label])=>{
  const selected=rows.find(a=>a.font_uses?.includes(role))?.id||'';
  const first=role==='body'?'':'<option value="">'+(role==='title'?'跟随正文字体':'不单独设置')+'</option>';
  const options=rows.map(a=>`<option value="${esc(a.id)}" ${a.id===selected?'selected':''}>${esc(a.display_name)}</option>`).join('');
  return `<label>${label}<select name="${role}" data-saved-font="${esc(selected)}" ${role==='body'?'required':''}>${first}${options}</select></label>`;
 }).join('');
 return `<form id="font-assignments"><h3>项目字体用途</h3><div class="font-assignment-fields">${fields}</div><p class="muted">三个用途可选同款。重点内容未单独设置时用正文字体。保存后按原字号重新排版，已有设计稿和样片需重新审核。</p><div class="font-assignment-actions"><button type="submit" class="primary" disabled>保存字体用途</button><span id="font-assignment-result" role="status"></span></div></form>`;
}
function fontMaterialSummary(rows){
 if(project()?.workflow_version===2)return '样片工程字体默认直接使用；仅提示缺字体时补提供';
 const name=role=>rows.find(a=>a.font_uses?.includes(role))?.display_name;
 return ['标题 '+(name('title')||'跟随正文'),'重点 '+(name('emphasis')||'未单独设置')].join(' · ');
}
function wireFontAssignments(dialog){
 const form=$('font-assignments');if(!form)return;
 const fields=[...form.querySelectorAll('select')],save=form.querySelector('button'),status=$('font-assignment-result');
 const revision=project().revision;
 form.oninput=()=>{save.disabled=!fields.some(field=>field.value!==field.dataset.savedFont);status.textContent=''};
 form.onsubmit=async event=>{
  event.preventDefault();
  if(assetManagerBusy||assetImportBusy()){status.textContent='请等待当前素材操作完成。';return}
  const assignments=Object.fromEntries(fields.map(field=>[field.name,field.value||null]));
  const controls=[...dialog.querySelectorAll('button,select,input')].filter(e=>!e.disabled);
  assetManagerBusy=true;controls.forEach(e=>e.disabled=true);status.textContent='正在保存…';
  const result=await act('set_font_roles',{assignments,expected_revision:revision});
  assetManagerBusy=false;controls.forEach(e=>e.disabled=false);
  if(!result){status.textContent=$('toast').textContent;save.focus();return}
  if(dialog.open){drawAssetManager();$('font-assignment-result').textContent='已保存项目字体用途';$('font-assignments').querySelector('select').focus()}
  toast('已保存项目字体用途');
 };
}
function assetManagerDialog(){
 let dialog=$('asset-manager-dialog');if(dialog)return dialog;
 dialog=document.createElement('dialog');dialog.id='asset-manager-dialog';dialog.setAttribute('aria-labelledby','asset-manager-title');document.body.append(dialog);
 dialog.onclose=()=>{assetManagerScope=''};return dialog;
}
function assetManagerPreview(row,role,out){
 const url=row.path_url;if(!url||row.is_directory){out.textContent='此素材为文件夹，按批次关联和管理。';return}
 if(!/^\/api\/production-media\/[a-f0-9]+\/[a-f0-9]+$/.test(url)){out.textContent='该素材暂不支持预览';return}
 const ext=row.path.split('.').at(-1).toLowerCase();let el;
 if(role==='font'){
  const label=document.createElement('p');label.textContent='汽车实验学　课程标题　ABC 123';label.className='asset-font-example';out.replaceChildren(label);
  const face=new FontFace('AssetPreview'+row.id.replace(/[^a-z0-9]/gi,''),`url("${url}")`);
  face.load().then(font=>{if(!label.isConnected)return;document.fonts.add(font);label.style.fontFamily=`${font.family}, sans-serif`}).catch(()=>{label.textContent='浏览器无法预览此字体，请核对文件格式'});return;
 }
 if(assetExtensions.image.includes(ext)){el=document.createElement('img');el.alt=row.display_name}
 else if(ext==='mxf'){out.textContent='MXF 机位文件无法在浏览器中直接播放，仍可用于制作和音轨提取。';return}
 else if(assetExtensions.camera_video.includes(ext)||assetExtensions.audio.includes(ext)){el=document.createElement(assetExtensions.camera_video.includes(ext)?'video':'audio');el.controls=true;el.preload='metadata';el.onerror=()=>{out.textContent='此文件的编码无法在浏览器中播放，仍可用于制作。'}}
 else{out.textContent='此文件已关联，可通过「读取文稿与 PPT」查看提取结果。';return}
 if((role==='namebar'||role==='teacher_namebar')&&el.tagName==='VIDEO'){
  el.muted=true;
  const poster=row.motion?.poster?.path_url;
  if(/^\/api\/production-media\/[a-f0-9]+\/[a-f0-9]+$/.test(poster||'')){
   el.poster=poster;
   el.onerror=()=>{
    const frame=document.createElement('img');frame.src=poster;frame.alt='视频人名条代表帧';
    const hint=document.createElement('p');hint.textContent='当前浏览器显示代表帧。可在生成的样片中查看动画。';
    out.replaceChildren(frame,hint);
   };
  }
 }
 el.src=url;out.replaceChildren(el);
}
function drawAssetManager(){
 const d=assetManagerDialog();if(assetManagerScope!==[pid,lid].join(':'))return;
 const available=Object.keys(roles).filter(r=>managedRows(r).length||r===assetManagerRole);
 const choices=assetManagerRole?[assetManagerRole]:available;
 const rows=choices.flatMap(role=>managedRows(role).filter(a=>assetManagerShowArchive||a.status!=='archived').map(a=>({...a,role})));
 const preserved=d.querySelector('.asset-manager-list')?.scrollTop||0;
  d.innerHTML=`<div class="asset-manager-head"><div><h2 id="asset-manager-title">${assetManagerRole?esc(roles[assetManagerRole])+'管理':'管理素材'}</h2><p class="muted">${esc(project()?.name)}${lesson()?' / '+esc(lesson().name):''}</p></div><button type="button" id="asset-manager-close">关闭</button></div><div class="asset-manager-tools"><label>素材类型<select id="asset-manager-role"><option value="">全部类型</option>${available.map(r=>`<option value="${r}" ${r===assetManagerRole?'selected':''}>${esc(roles[r])}</option>`).join('')}</select></label><label class="checkline"><input id="asset-manager-archives" type="checkbox" ${assetManagerShowArchive?'checked':''}>显示已移出</label>${assetManagerRole?`<button id="asset-manager-browse">${isAssetCandidate(assetManagerRole)?'添加候选':'浏览本地文件'}</button>`:''}</div><p class="muted">${assetManagerRole==='font'?(project()?.workflow_version===2?'样片工程字体默认无需上传；仅在提示缺失时添加替代字体。':'可继续添加候选字体。使用中的字体需先调整对应设置，才可移出。'):'改名只改显示名称。移出保留文件，可在「显示已移出」中恢复。'}</p>${assetManagerRole==='font'?fontAssignmentForm():''}<div class="asset-manager-list">${rows.length?rows.map((a,i)=>`<article class="managed-asset"><div><strong>${esc(a.display_name)}</strong><span class="managed-asset-tag ${a.status==='active'?'in-use':''}">${a.status==='active'?(a.role==='font'?a.font_uses.map(role=>courseFontRoles[role]).join(' · '):'当前使用'):a.status==='candidate'?'候选':'已移出'}</span><p class="muted">${esc(roles[a.role])}${a.font_family?' · '+esc(a.font_family+' '+a.font_style):''}${a.is_directory&&a.file_count?' · '+a.file_count+' 个文件':''}${a.uses?' · '+a.uses+' 个画面已选':''}</p></div><div class="actions"><button data-managed-preview="${i}">预览</button><button data-managed-rename="${i}">改名</button>${a.status!=='active'&&!(['font','transition'].includes(a.role)&&a.status==='candidate')?`<button data-managed-use="${i}">${a.status==='archived'?(isAssetCandidate(a.role)?'恢复候选':'重新关联'):'设为默认'}</button>`:''}${a.status!=='archived'?`<button data-managed-remove="${i}" ${a.uses||isAssetCandidate(a.role)&&a.status==='active'?'disabled':''} title="${a.uses?'先为引用画面更换底板':isAssetCandidate(a.role)&&a.status==='active'?(a.role==='font'?'先修改对应的字体用途':'先选用另一款'):''}">${a.status==='active'&&a.role!=='font'?'解除关联':'移出候选'}</button>`:''}</div><div class="managed-asset-preview" data-managed-preview-target="${i}" hidden></div></article>`).join(''):'<p class="empty">暂无此类素材，可浏览本地文件添加。</p>'}</div><div id="asset-manager-confirm" hidden></div>`;
 d.querySelector('.asset-manager-list').scrollTop=preserved;
 wireFontAssignments(d);
 $('asset-manager-close').onclick=()=>d.close();$('asset-manager-role').onchange=e=>{assetManagerRole=e.target.value;drawAssetManager();$('asset-manager-role').focus()};$('asset-manager-archives').onchange=e=>{assetManagerShowArchive=e.target.checked;drawAssetManager();$('asset-manager-archives').focus()};
 if($('asset-manager-browse'))$('asset-manager-browse').onclick=()=>{const input=document.querySelector(`[data-asset-input="${assetManagerRole}"]`);d.close();input?.click()};
 const execute=async(a,operation,name)=>{
  if(assetManagerBusy||assetImportBusy()){const area=$('asset-manager-confirm');area.hidden=false;area.textContent='请等待当前操作完成，再管理素材。';return}assetManagerBusy=true;
  const controls=[...d.querySelectorAll('.asset-manager-tools button,.asset-manager-tools select,.asset-manager-tools input,.managed-asset button')].filter(e=>!e.disabled);controls.forEach(e=>e.disabled=true);
  const result=await act('manage_asset',{role:a.role,asset_id:a.id,operation,name,expected_revision:project().revision});assetManagerBusy=false;
  controls.forEach(e=>e.disabled=false);
  if(result){drawAssetManager();const message=operation==='rename'?'显示名称已保存':operation==='remove'?'已移出，文件保留，可恢复':'素材设置已保存';const area=$('asset-manager-confirm');if(area){area.hidden=false;area.setAttribute('role','status');area.textContent=message}$('asset-manager-close')?.focus();toast(message)}
  else if($('asset-manager-confirm')&&!$('asset-manager-confirm').hidden){$('asset-manager-confirm').querySelector('.managed-result').textContent=$('toast').textContent;const confirm=$('confirm-manage-asset');if(confirm)confirm.disabled=false}
 };
 const request=(a,operation)=>{const area=$('asset-manager-confirm');area.hidden=false;const label=operation==='remove'?'移出素材':a.status==='archived'?'恢复素材':'设为默认底板';const msg=operation==='remove'?(a.status==='active'?'解除关联后，相关课节可能需要重新处理或审核；原件与已导出的成片保留。':'移出后不再作为候选，文件保留。'):a.role==='font'?'恢复后可重新设置字体用途。':a.status==='archived'&&!isAssetCandidate(a.role)?'重新关联会替换此栏当前素材，影响相关课节的制作状态。':'已有明确选款的画面继续使用原款。';area.innerHTML=`<strong>${label}：${esc(a.display_name)}</strong><p class="muted">${msg}</p><p class="issues managed-result" role="status"></p><div class="actions"><button id="cancel-manage-asset">取消</button><button id="confirm-manage-asset" class="primary">确认${label}</button></div>`;$('cancel-manage-asset').onclick=()=>{area.hidden=true};$('confirm-manage-asset').onclick=()=>{$('confirm-manage-asset').disabled=true;execute(a,operation)};area.scrollIntoView({block:'nearest'});$('cancel-manage-asset').focus()};
 d.querySelectorAll('[data-managed-preview]').forEach(b=>b.onclick=()=>{const i=+b.dataset.managedPreview,out=d.querySelector(`[data-managed-preview-target="${i}"]`);out.hidden=!out.hidden;if(!out.hidden)assetManagerPreview(rows[i],rows[i].role,out);else out.replaceChildren()});
 d.querySelectorAll('[data-managed-rename]').forEach(b=>b.onclick=async()=>{const a=rows[+b.dataset.managedRename];const name=await ask('修改显示名称',a.display_name);if(name!==null&&name!==a.display_name){await execute(a,'rename',name);if($('toast')?.textContent&&!$('toast').hidden&&d.open){const area=$('asset-manager-confirm');area.hidden=false;area.textContent=$('toast').textContent}}});
 d.querySelectorAll('[data-managed-remove]').forEach(b=>b.onclick=()=>request(rows[+b.dataset.managedRemove],'remove'));
 d.querySelectorAll('[data-managed-use]').forEach(b=>b.onclick=()=>request(rows[+b.dataset.managedUse],'use'));
}
function wireAssetManager(){
 applyCourseFont();
 document.querySelectorAll('[data-open-asset-manager]').forEach(b=>b.onclick=()=>{assetManagerScope=[pid,lid].join(':');assetManagerRole=b.dataset.openAssetManager;assetManagerShowArchive=false;drawAssetManager();assetManagerDialog().showModal()});
 const d=$('asset-manager-dialog');if(d?.open&&assetManagerScope!==[pid,lid].join(':'))d.close();
}

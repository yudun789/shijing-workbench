'use strict';

const knowledgeSections=[
 ['summary','项目总结'],['decisions','决策与版本'],['design_review','设计复盘'],['rules','已确认规则']
];

function projectKnowledge(){
 return `<div class="project-knowledge" id="project-knowledge">
  <section class="panel"><h2>项目总结</h2><p id="knowledge-summary-state" class="muted" role="status">正在读取项目资料…</p>
   <div class="actions">
    <button type="button" id="knowledge-archive-build" hidden>生成归档总结</button>
    <button type="button" id="knowledge-summary-download" disabled>下载项目总结</button>
   </div><pre class="knowledge-document" id="knowledge-summary" hidden></pre>
  </section>
  <section class="panel"><h2>资料空间交接</h2><p class="muted">选定范围，预览脱敏内容，再保存并下载 Markdown。</p>
   <form id="knowledge-preview-form">
    <fieldset><legend>交接内容</legend>${knowledgeSections.map(([key,label])=>
     `<label><input type="checkbox" name="knowledge-section" value="${key}" checked>${label}</label>`).join('')}</fieldset>
    <div class="actions"><button type="submit">预览导出</button><button type="button" id="knowledge-save" disabled>保存并下载</button></div>
   </form><p id="knowledge-message" role="status" hidden></p>
   <pre class="knowledge-document" id="knowledge-preview" hidden></pre>
   <div id="knowledge-exports"></div><div id="knowledge-candidates"></div>
  </section></div>`;
}

function downloadKnowledge(markdown,name){
 const url=URL.createObjectURL(new Blob([markdown],{type:'text/markdown;charset=utf-8'}));
 const link=document.createElement('a');
 link.href=url;link.download=name;link.click();
 setTimeout(()=>URL.revokeObjectURL(url),1000);
}

function wireProjectKnowledge(){
 const view=$('project-knowledge');
 if(!view)return;
 const projectId=pid,d=project();
 const form=$('knowledge-preview-form'),previewNode=$('knowledge-preview'),message=$('knowledge-message');
 const save=$('knowledge-save'),summary=$('knowledge-summary'),build=$('knowledge-archive-build');
 let preview=null;
 const query=(action,payload={})=>api('/api/production',{action,project_id:projectId,...payload});
 const say=(value,error=false)=>{
  message.textContent=value;
  message.hidden=!value;
  message.className=error?'issues':'muted';
 };
 async function run(button,task){
  if(button)button.disabled=true;
  try{await task()}catch(error){say(error.message,true)}finally{if(button)button.disabled=false}
 }
 function show(text){
  previewNode.textContent=text;
  previewNode.hidden=false;
 }
 function clear(){
  preview=null;save.disabled=true;previewNode.hidden=true;say('');
 }
 function candidateMarkup(status){
  if(!status.snapshots.length)return '';
  return `<details><summary>导入资料空间的修改意见</summary>
   <p class="muted">粘贴已核对的页面变更。保存后可查阅或标记采纳意向。</p>
   <form id="knowledge-candidate-form">
    <label>对应的交接版本<select name="snapshot_digest">${status.snapshots.map(row=>
     `<option value="${esc(row.digest)}">项目版本 ${row.revision} · ${esc(row.digest.slice(0,8))}</option>`).join('')}</select></label>
    <label>Page ID<input name="page_id" maxlength="128" required></label>
    <label>变更序号<input name="sequence" type="number" min="1" step="1" required></label>
    <label>页面变更<textarea name="markdown" rows="4" required></textarea></label>
    <button type="submit">保存为待复核意见</button>
   </form>${status.candidates.length?`<ul class="knowledge-log">${status.candidates.map(row=>
    `<li>序号 ${row.sequence} · ${esc(({pending:'待复核',kept:'已留作参考',dismissed:'已驳回'})[row.status]||row.status)}
    ${row.stale?' · 本地版本已更新':''}<button type="button" data-knowledge-candidate="${esc(row.id)}">查看</button>
    ${row.status==='pending'?`<button type="button" data-knowledge-review="keep" data-candidate-id="${esc(row.id)}">留作参考</button>
    <button type="button" data-knowledge-review="dismiss" data-candidate-id="${esc(row.id)}">驳回</button>`:''}</li>`).join('')}</ul>`:''}</details>`;
 }
 async function load(){
  const status=await query('knowledge_status');
  if(!view.isConnected)return;
  const archived=d.status==='archived'&&Boolean(status.archive);
  const doc=archived?status.archive:status.summary;
  summary.textContent=doc?.markdown||'';summary.hidden=!doc?.markdown;
  $('knowledge-summary-state').textContent=archived?`已归档 · 项目版本 ${doc.revision}`:
   d.status==='archived'?'等待生成归档总结':`当前项目 · 版本 ${doc?.revision??d.revision}`;
  build.hidden=d.status!=='archived'||archived;
  const download=$('knowledge-summary-download');
  download.disabled=!doc?.markdown;
  download.onclick=()=>downloadKnowledge(doc.markdown,'拾璟-项目总结.md');
  $('knowledge-exports').innerHTML=status.snapshots.length?
   '<details><summary>已保存交接版本</summary><ul class="knowledge-log">'+status.snapshots.map(row=>
    `<li>项目版本 ${row.revision} · ${esc(row.digest.slice(0,8))}<button type="button" data-knowledge-download="${esc(row.digest)}">下载</button></li>`).join('')+'</ul></details>':'';
  $('knowledge-candidates').innerHTML=candidateMarkup(status);
 }
 form.onchange=clear;
 form.onsubmit=event=>{
  event.preventDefault();
  clear();
  const sections=new FormData(form).getAll('knowledge-section');
  if(!sections.length)return say('请选择要导出的内容。',true);
  run(event.submitter,async()=>{
   const result=await query('knowledge_preview',{sections});
   if(!view.isConnected||sections.join(',')!==new FormData(form).getAll('knowledge-section').join(','))return;
   preview=result;save.disabled=false;show(result.markdown);
  });
 };
 save.onclick=()=>run(save,async()=>{
  if(!preview)return;
  const row=await query('knowledge_save',{sections:preview.sections,expected_digest:preview.digest});
  downloadKnowledge(row.markdown,'拾璟-资料空间交接-'+row.digest.slice(0,8)+'.md');
  say('交接版本已保存到本机。');
  await load();
 });
 build.onclick=()=>run(build,async()=>{await query('knowledge_archive_summary');await load()});
 view.onclick=event=>{
  const button=event.target.closest('button');
  if(!button)return;
  const {knowledgeDownload,knowledgeCandidate,knowledgeReview,candidateId}=button.dataset;
  if(knowledgeDownload)run(button,async()=>{
   const doc=await query('knowledge_download',{digest:knowledgeDownload});
   downloadKnowledge(doc.markdown,'拾璟-资料空间交接-'+knowledgeDownload.slice(0,8)+'.md');
  });
  if(knowledgeCandidate)run(button,async()=>{
   const row=await query('knowledge_candidate',{candidate_id:knowledgeCandidate});
   clear();show(row.markdown);previewNode.scrollIntoView({block:'nearest'});
  });
  if(knowledgeReview)run(button,async()=>{
   await query('knowledge_review_candidate',{candidate_id:candidateId,decision:knowledgeReview});await load();
  });
 };
 view.onsubmit=event=>{
  if(event.target.id!=='knowledge-candidate-form')return;
  event.preventDefault();
  const payload=Object.fromEntries(new FormData(event.target));
  payload.sequence=Number(payload.sequence);
  run(event.submitter,async()=>{await query('knowledge_import_candidate',payload);say('已保存待复核意见。');await load()});
 };
 load().catch(error=>say(error.message,true));
}

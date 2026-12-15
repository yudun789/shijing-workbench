'use strict';

const previousLayeredDesign=design;
design=function(){
 if(workbenchCurrent().view==='detail'&&scene()?.plan.storyboard_p1)return storyboardWorkspace(scene());
 if(workbenchCurrent().view==='detail'&&scene()?.plan.mode==='layered')return layerWorkspace(scene());
 return '<div class="actions"><button type="button" id="download-design-history">下载设计返工记录</button></div>'+designRuleRecord(lesson())+previousLayeredDesign();
};

function storyboardRunning(){
 return state.jobs.some(job=>job.kind==='storyboard'&&job.project_id===pid&&job.lesson_id===lid&&
  ['queued','running','waiting_resource'].includes(job.status));
}
function storyboardCourseTools(l){
 const report=l.layered_design.storyboard_review,visual=report.visual;
 const job=state.jobs.find(row=>row.id===l.storyboard_rework?.job_id);
 const disabled=storyboardRunning()||l.scenes.some(s=>s.locked);
 return `<section class="storyboard-course" aria-label="整课配图审核与退改">
 <div><strong>${visual.bindings?.some(b=>b.status==='stale')?'配图差异待核对':visual.status==='no_images'?'本课无配图':`同课配图审核通过 · ${visual.items.length} 张`}</strong>
 <p>${esc(visual.note)}</p></div><div class="actions">
 <button type="button" data-storyboard-rework="" ${disabled?'disabled':''}>整课退改重算</button>
  ${job?'<button type="button" data-storyboard-queue>查看重算任务</button>':''}
  ${l.storyboard_rework?'<button type="button" data-cancel-storyboard-rework>取消本次退改</button>':''}</div>
 ${job?`<p role="status">${esc(job.error||job.message||'等待重算')}</p>`:''}</section>`;
}
function storyboardProofImage(record,label){
 if(!record?.path_url)return '';
 const url=esc(record.path_url);
 return `<figure><a href="${url}" target="_blank" rel="noopener" aria-label="查看${esc(label)}原图"><img src="${url}" alt="${esc(label)}" loading="lazy"></a><figcaption>${esc(label)}</figcaption></figure>`;
}
function visualChanges(s){
 return (lesson().layered_design?.storyboard_review?.visual?.bindings||[])
  .filter(row=>row.scene_id===s.id&&row.status==='stale');
}
function visualChangePanel(s){
 return visualChanges(s).map((row,i)=>{
  const old=row.manual_override,sha=old?.accepted_sha256||row.approved_sha256;
  const path=old?.accepted_path||row.approved_path,url=old?.accepted_path_url||row.approved_path_url;
  const image=(src,hash,label)=>src&&hash?storyboardProofImage({path_url:src+'?sha='+hash},label+' · '+hash.slice(0,12)):'<p>'+label+'不可用</p>';
  const canRestore=path&&path!==row.current_path&&lesson().layered_image_choices?.some(item=>item.path===path);
  const disabled=s.locked||lesson().storyboard_rework;
  return `<section class="notice" role="alert"><strong>配图与视觉审核回执不一致</strong>
   <p>图层 ${esc(row.layer_id)} · ${esc(row.stale_reason)}。请先核对差异，再通过本幕。</p>
   <div class="storyboard-pair">${path===row.current_path&&sha!==row.current_sha256?'<p>旧图文件已变化 · '+esc(sha?.slice(0,12))+'</p>':image(url,sha,'已审旧图')}
   ${image(row.current_path_url,row.current_sha256,'当前实际图')}</div>
   <label>核对意见<textarea id="visual-note-${i}" required></textarea></label>
   <button type="button" data-confirm-visual="${i}" ${disabled||!row.current_sha256?'disabled':''}>确认采用当前图片（留存核对意见）</button>
   ${canRestore?`<button type="button" data-restore-visual="${i}" ${disabled?'disabled':''}>恢复已审图片</button>`:''}</section>`;
 }).join('');
}
function storyboardWorkspace(s){
 const plan=s.plan,proof=plan.storyboard_p1,row=proof.planning,lessonState=lesson(),review=lessonState.layered_design.storyboard_review;
 const canRework=!!review&&!storyboardRunning()&&!lessonState.scenes.some(item=>item.locked);
 const canApprove=!visualChanges(s).length&&!s.review_current&&!reviewIssues(s)&&!lessonState.storyboard_rework&&!s.locked;
 const inside=(review?.jump_cut_coverage||[]).filter(j=>j.frame>=row.start_frame&&j.frame<row.end_frame);
 const method={scene_switch:'全屏切换同帧',full_screen_cover:'全屏覆盖',rendered_mid_change:'幕内变化同帧',reasoned_exception:'理由已登记'};
 const reviewed=(review?.visual.items||[]).filter(item=>item.scene_ids?.includes(s.id));
 const mode={full_screen:'全屏展示',lecturer_sequential:'讲师同屏顺序展示',split_scenes:'拆幕展示'};
 const decisions=(review?.multi_image_decisions||[]).filter(item=>item.scene_starts.includes(row.start_frame));
 return `<div class="review-editor-heading">
 <div><button type="button" id="review-back">返回整课总览</button><span>${esc(reviewTime(s))} · ${esc(reviewState(s))}</span></div>
 <h2>${esc(plan.scene.title)} ${proof.is_new_pattern?'<span class="storyboard-new-badge">新创版式</span>':''}</h2>
 <div class="review-skip"><button id="review-prev" type="button">上一画面</button><button id="review-next" type="button">下一画面</button></div></div>
 <div class="storyboard-workspace">
 <section class="storyboard-view" aria-label="当前分镜">
  <div id="layered-canvas" class="canvas" aria-label="可编辑分镜画布">${s.preview_svg}</div>
  <p class="muted storyboard-edit-help">点击图层选中；拖动画面中的图层可调整位置。</p>
 ${reviewTranscriptPanel(s)}
 ${proof.mid_changes.map(change=>`<article class="panel storyboard-event"><h3>幕内变化 · 第 ${change.frame} 帧</h3>
 <p>${esc(change.description)} · ${esc(change.trigger)}</p>
 <div class="storyboard-pair">${storyboardProofImage(change.state_images.before,'变化前')}${storyboardProofImage(change.state_images.after,'变化后')}</div></article>`).join('')}
 </section>
 <aside class="panel storyboard-inspector" aria-label="分镜审核与依据">
  <section class="storyboard-manual-editor" aria-label="手动微调"><h3>手动微调</h3>
  <label>选择图层<select id="layer-picker" ${s.locked||lessonState.storyboard_rework?'disabled':''}>${plan.layers.map(layer=>`<option value="${layer.id}">${esc(layerName(layer))}</option>`).reverse().join('')}</select></label>
   ${layerSelectionTools()}<div id="layer-fields"></div><ul id="layer-validation-issues" class="issues" role="alert" hidden></ul><button type="button" id="layer-undo" ${s.locked||lessonState.storyboard_rework||!s.history?.length?'disabled':''}>撤销上一步</button></section>
 ${visualChangePanel(s)}
 <h3>审核当前画面</h3>
 <div class="actions">
 <button type="button" class="primary" data-approve-storyboard ${canApprove?'':'disabled'}>${s.review_current?'画面已通过':'通过当前画面'}</button>
  ${review?`<button type="button" data-storyboard-rework="${esc(s.id)}" ${canRework?'':'disabled'}>退改这张画面</button>`:''}
  ${lessonState.storyboard_rework?'<button type="button" data-cancel-storyboard-rework>取消本次退改</button>':''}</div>
 ${lessonState.storyboard_rework?'<p role="status">新版正在重算，当前稿保留作对照。</p>':''}
 ${reviewIssues(s)?`<ul class="issues">${reviewBlockers(s).map(reason=>`<li>${esc(reason)}</li>`).join('')}</ul>`:''}
 <details open><summary>版式和配图依据</summary>
 ${proof.is_new_pattern?`<p>${esc(row.new_pattern_reason)}</p><p class="muted">${esc(row.new_pattern_evidence)}</p>`:
 `<p>已批准骨架 v${row.skeleton_version} <code>${esc(proof.skeleton_id)}</code></p>`}
 <p>${esc(row.reason)}</p>
 ${decisions.map(item=>`<p><strong>${esc(mode[item.mode]||item.mode)}</strong> · ${esc(item.reason)}</p>`).join('')}
 ${row.images.map(image=>`<p><strong>口播锚点 · 第 ${image.anchor_frame} 帧</strong><br>${esc(image.anchor)}<br>
 ${esc(image.content)} · ${image.slot[2]}×${image.slot[3]} 槽位</p>`).join('')}
 ${proof.states.map(value=>`<p>第 ${value.frame} 帧 · ${value.image_count} 张图${value.image_to_body===null?'':` · 图文比 ${value.image_to_body.toFixed(3)}${value.ratio_target?`（样片 ${value.ratio_target.range.map(x=>x.toFixed(3)).join('–')}）`:''}`}
 ${value.images.map(img=>`<br>图层 ${img.layer_id} 可见 ${Math.round(img.visible_box[2])}×${Math.round(img.visible_box[3])} px`).join('')}</p>`).join('')}
 </details>
 ${reviewed.length?`<details open><summary>配图视觉复核</summary>${reviewed.map(item=>`<p><strong>${esc(item.image_id)}</strong> · ${esc(item.note)}</p>${storyboardProofImage(item,'审核用配图 '+item.image_id)}`).join('')}</details>`:''}
 <details ${inside.length?'open':''}><summary>粗剪跳帧核对${inside.length?' · '+inside.length+' 处':''}</summary>
 ${inside.length?inside.map(j=>`<p><strong>第 ${j.frame} 帧（${j.at.toFixed(3)} 秒）</strong> · ${esc(method[j.method]||(j.status==='continuous'?'相邻画面连续':'待核'))}</p>
 <p>${esc(j.exception||j.observation||'')}</p><div class="storyboard-pair">${storyboardProofImage(j.source_frames.before,'原片接点前')}${storyboardProofImage(j.source_frames.after,'原片接点后')}</div>`).join(''):'<p class="muted">本幕无已登记删剪接点。</p>'}</details>
  </aside></div>${reviewHistoryPanel(s)}${reviewSceneStrip()}`;
}

function designRuleRecord(l){
 const report=l?.layered_design?.rule_application,prepared=l?.layered_session?.rule_summary;
 if(!report&&!prepared)return '';
 const stale=report&&report.design_signature!==l.review_signature;
 const common=new Map((report?.snapshot?.common||[]).map(rule=>[rule.id,rule.instruction]));
 const projectRules=new Map((report?.snapshot?.project||[]).map(rule=>[rule.id,rule.label]));
 const checks=[...(report?.common||[]).map(row=>[common.get(row.rule_id)||row.rule_id,row.status,row.note]),
  ...(report?.project||[]).map(row=>[projectRules.get(row.rule_id)||row.rule_id,row.status,row.reason])];
 const labels={adopted:'已采纳',exception:'有例外',not_applicable:'不适用',compliant:'符合',
  superseded:'被更具体规则覆盖',unsupported:'当前流程不支持',needs_adjustment:'待调整'};
 return `<details class="panel"><summary>本课采用的制作规则</summary>
  ${prepared?`<p>当前会话快照 · 通用 ${prepared.common} 条 · 项目 ${prepared.project} 条</p>`:''}
  ${stale?'<p class="muted">以下是回传时的记录，后续精修改动已另存版本。</p>':''}
  ${checks.length?`<ul>${checks.map(([rule,status,note])=>`<li><strong>${esc(labels[status]||status)}</strong> · ${esc(rule)}${note?' · '+esc(note):''}</li>`).join('')}</ul>`
  :'<p class="muted">设计回传后显示规则核对结果。</p>'}</details>`;
}

function isPackagingSource(source){
 return ['background','full','side','namebar','teacher_namebar'].includes(String(source||'').split(':')[0]);
}
function layerName(layer){
 if(layer.kind==='person')return layer.frame?'讲师出镜框':'讲师原片';
 if(layer.kind==='text')return ({title:'标题',body:'正文',label:'小标题',package:'包装文字'}[layer.role]||'文字')+' · '+layer.text.split('\n')[0].slice(0,21);
  if(layer.kind==='image'){
   const source=String(layer.source||''),role=source.split(':')[0];
   if(isPackagingSource(source))return ({background:'人物背景',full:'全屏底板',side:'侧板装饰',namebar:'公共人名条',teacher_namebar:'老师专属人名条'}[role]||'包装图')+(source.includes(':')?' · '+source.split(':').slice(1).join(':'):'');
   if(role==='illustration')return '分镜配图 · '+(source.split(':').slice(1).join(':').split(/[\\/]/).pop()||'插画');
   return '配图 · '+(source||'内容图片');
  }
 return '装饰';
}

const layerAlignPaths={
 left:'M2 2h2v14H2zM6 4h10v2H6zm0 5h7v2H6zm0 5h10v2H6z',
 center:'M8.5 1h1v16h-1zM4 4h10v2H4zm2 5h6v2H6zm-2 5h10v2H4z',
 right:'M14 2h2v14h-2zM2 4h10v2H2zm3 5h7v2H5zm-3 5h10v2H2z',
 top:'M2 2h14v2H2zM4 6h4v10H4zm6 0h4v7h-4z',
 middle:'M1 8.5h16v1H1zM4 3h4v5H4zm6 2h4v3h-4zM4 11h4v4H4zm6 0h4v2h-4z',
 bottom:'M2 14h14v2H2zM4 2h4v10H4zm6 3h4v7h-4z',
 distribute_h:'M2 2h2v14H2zm12 0h2v14h-2zM6 5h2v8H6zm4 0h2v8h-2z',
 distribute_v:'M2 2h14v2H2zm0 12h14v2H2zM6 6h6v2H6zm0 4h6v2H6z'
};
function layerAlignButton(group,key,label,enabled,pressed=false){
 return `<button type="button" class="align-icon-btn" data-layer-${group}="${key}" title="${label}" aria-label="${label}" aria-pressed="${pressed}" ${enabled?'':'disabled'}><svg viewBox="0 0 18 18" aria-hidden="true"><path d="${layerAlignPaths[key]}" fill="currentColor"/></svg></button>`;
}
function layerSelectionTools(){return `<section class="layer-selection-tools" aria-label="多选图层工具"><div class="layer-selection-heading"><strong id="layer-selected-count">已选 1 个图层</strong><button type="button" id="layer-select-text">全选文字</button><button type="button" id="layer-clear-multi">取消多选</button></div><details><summary>多选图层</summary><div id="layer-multi-list" class="layer-multi-list"></div></details><div class="layer-align-tools"><span>文字对齐</span><div id="layer-text-align-tools" class="align-icon-row" role="group" aria-label="文字对齐"></div><label class="layer-align-ref">对齐参照<select id="layer-align-ref"><option value="selection">选区边界</option><option value="key">关键对象（主选图层）</option><option value="canvas">画板 1920×1080</option></select></label><span>图层对齐与分布</span><div id="layer-box-align-tools" class="align-icon-row" role="group" aria-label="图层对齐与分布"></div></div></section>`}

function layerWorkspace(s){
 return '<div class="review-editor-heading"><div><button id="review-back">返回整课总览</button><span>'+esc(s.id+' · '+reviewState(s))+'</span></div><h2>'+esc(s.plan.scene.title)+'</h2><div class="review-skip"><button id="review-prev">上一画面</button><button id="review-next">下一画面</button></div></div>'+
 '<div class="review-editor-grid"><section class="review-stage"><div id="layered-canvas" class="canvas" aria-label="可编辑分镜画布">'+s.preview_svg+'</div>'+reviewTranscriptPanel(s)+'</section>'+
  '<aside class="review-inspector panel" aria-label="图层属性"><h3>图层与属性</h3><label>选择图层<select id="layer-picker">'+s.plan.layers.map(layer=>'<option value="'+layer.id+'">'+esc(layerName(layer))+'</option>').reverse().join('')+'</select></label>'+layerSelectionTools()+'<div id="layer-fields"></div><ul id="layer-validation-issues" class="issues" role="alert" hidden></ul>'+
 '<div class="actions"><button id="layer-undo" '+(s.locked||!s.history?.length?'disabled':'')+'>撤销上一步</button><button id="layer-approve" class="primary" '+(s.review_current||reviewIssues(s)?'disabled':'')+'>'+(s.review_current?'画面已通过':'通过当前画面')+'</button></div>'+
 (s.review_blockers?.length?'<ul class="issues">'+s.review_blockers.map(issue=>'<li>'+esc(issue)+'</li>').join('')+'</ul>':'')+
 '</aside><aside class="review-agent" aria-label="当前画面修改意见">'+reviewLayoutPanel(s)+
 '<details class="panel"><summary>查看生成记录</summary><p>'+esc(lesson().layered_design?.review_note||'本课合成画面已审核。')+'</p><button type="button" id="layer-copy-session">复制课节会话路径</button></details></aside></div>'+reviewHistoryPanel(s)+reviewSceneStrip();
}

const previousLayerWire=wire;
wire=function(){
 previousLayerWire();
 wireLayers();
 document.querySelectorAll('[data-confirm-visual],[data-restore-visual]').forEach(button=>{
  button.onclick=async()=>{
   const i=button.dataset.confirmVisual??button.dataset.restoreVisual,s=scene(),row=visualChanges(s)[i];
   const params={scene_id:s.id,layer_id:row.layer_id,expected_revision:project().revision,expected_signature:s.review_signature};
   if(button.hasAttribute('data-restore-visual')){
    await act('edit_layer',{...params,patch:{image_path:row.manual_override?.accepted_path||row.approved_path}});
    return;
   }
   const note=$('visual-note-'+i);
   if(!note.value.trim()){note.value='';note.reportValidity();return;}
   await act('confirm_visual_change',{...params,current_sha256:row.current_sha256,note:note.value.trim()});
  };
 });
 wirePremiereFeedback();
 const history=$('download-design-history');
 if(history)history.onclick=()=>downloadDesignHistory(history);
};

const layerValidation=new Map();
const layerDrafts=new Map();
// A lesson can reuse scene and layer IDs from another lesson.
const otherLessonDrafts=new Map();
let layerDraftScope=null;
function useLayerScope(){
 const scope=workbenchKey();
 if(scope===layerDraftScope)return;
 if(layerDrafts.size)otherLessonDrafts.set(layerDraftScope,new Map(layerDrafts));
 layerDrafts.clear();
 for(const [key,draft] of otherLessonDrafts.get(scope)||[])layerDrafts.set(key,draft);
 otherLessonDrafts.delete(scope);
 layerDraftScope=scope;
}
function hasUnsavedLayerDrafts(sceneId){
 return [...layerDrafts.keys()].some(key=>key.startsWith(sceneId+':'));
}
function isEditingLayerFields(){
 const canvas=$('layered-canvas');
 return !!(canvas?.layerBusy||canvas?.layerSaving||document.activeElement?.matches('#layer-fields input,#layer-fields textarea,#layer-fields select'));
}

function computeAlignOperations(picked,key,alignRef='selection',selectedLayer=null){
 if(picked.length<(alignRef==='canvas'?1:2))return [];
 const vertical=['top','middle','bottom'].includes(key);
 const pos=vertical?'y':'x',size=vertical?'h':'w';
 const anchor=alignRef==='key'?picked.find(l=>l.id===(selectedLayer?.id??selectedLayer)):null;
 if(alignRef==='key'&&!anchor)return [];
 const bounds=anchor?[anchor]:picked;
 const start=alignRef==='canvas'?0:Math.min(...bounds.map(l=>l[pos]));
 const end=alignRef==='canvas'?(vertical?1080:1920):Math.max(...bounds.map(l=>l[pos]+l[size]));
 return picked.filter(l=>l!==anchor).map(l=>{
  const target=['left','top'].includes(key)?start:['center','middle'].includes(key)?(start+end-l[size])/2:end-l[size];
  return {id:l.id,patch:{[pos]:Math.round(target)}};
 });
}
function computeDistributeOperations(picked,axis){
 if(picked.length<3)return {operations:[],gap:0,hasOverlap:false};
 const horizontal=axis==='x'||axis==='horizontal'||axis==='distribute_h';
 const pos=horizontal?'x':'y',size=horizontal?'w':'h';
 const sorted=picked.slice().sort((a,b)=>a[pos]-b[pos]||a.id-b.id);
 const inner=sorted.slice(1,-1);
 let cursor=sorted[0][pos]+sorted[0][size];
 const gap=(sorted.at(-1)[pos]-cursor-inner.reduce((sum,l)=>sum+l[size],0))/(sorted.length-1);
 const operations=inner.map(l=>{
  cursor+=gap;
  const patch={[pos]:Math.round(cursor)};
  cursor+=l[size];
  return {id:l.id,patch};
 });
 return {operations,gap,hasOverlap:gap<0};
}

const layerArrowSteps={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]};
document.addEventListener('keydown',event=>{
 const direction=layerArrowSteps[event.key],active=document.activeElement;
 if(!direction||event.defaultPrevented||event.isComposing||event.altKey||event.ctrlKey||event.metaKey||
    tab!=='design'||!sid||!scene()||scene().locked||lesson().storyboard_rework||
    active?.matches('input,textarea,select')||active?.isContentEditable||document.querySelector('dialog[open]'))return;
 const step=event.shiftKey?10:1;
 if($('layered-canvas')?.nudge?.(direction[0]*step,direction[1]*step))event.preventDefault();
});

function wireLayers(){
 const canvas=$('layered-canvas'),picker=$('layer-picker'),fields=$('layer-fields');
 if(!canvas||!picker)return;
 const s=scene(),layers=s.plan.layers,svg=canvas.querySelector('svg');
 useLayerScope();
 const scopeKey=workbenchKey()+':'+s.id;
 const draftKey=layerId=>`${s.id}:${layerId}`;
 const alignRef=$('layer-align-ref');
 alignRef.value=layerAlignRefs.get(scopeKey)||'selection';
 alignRef.onchange=()=>{layerAlignRefs.set(scopeKey,alignRef.value);updateTools()};
 let selectedLayer=null;
 let selectedIds=(layerMultiPicks.get(scopeKey)||[]).filter(id=>layers.some(layer=>layer.id===id));
 let moving=null;
 const frame=(x,y)=>new DOMPoint(x,y).matrixTransform(svg.getScreenCTM().inverse());
 const readNumbers=['x','y','w','h'];
  const locked=s.locked||!!lesson().storyboard_rework;
  const disabled=locked?'disabled':'';
  picker.disabled=locked;
  if($('layer-undo'))$('layer-undo').disabled=locked||!s.history?.length;

 function updateTools(){
  const picked=layers.filter(layer=>selectedIds.includes(layer.id));
  alignRef.disabled=locked;
  svg.querySelectorAll('g[data-layer-id]').forEach(node=>{
   node.classList.toggle('layer-key-object',alignRef.value==='key'&&Number(node.dataset.layerId)===selectedLayer.id);
  });
  $('layer-selected-count').textContent=`已选 ${picked.length} 个图层`;
  $('layer-select-text').disabled=locked||!layers.some(layer=>layer.kind==='text');
  $('layer-clear-multi').disabled=locked||picked.length<=1;
  $('layer-select-text').onclick=()=>choose(layers.filter(layer=>layer.kind==='text').map(layer=>layer.id),'set');
  $('layer-clear-multi').onclick=()=>choose(selectedLayer?.id??picked[0]?.id,'single');
  $('layer-multi-list').innerHTML=layers.slice().reverse().map(layer=>`<label class="checkline"><input type="checkbox" data-multi-layer="${layer.id}" ${selectedIds.includes(layer.id)?'checked':''} ${disabled}>${esc(layerName(layer))}</label>`).join('');
  $('layer-multi-list').querySelectorAll('[data-multi-layer]').forEach(input=>input.onchange=()=>choose(Number(input.dataset.multiLayer),'toggle'));
  const texts=picked.filter(layer=>layer.kind==='text');
  $('layer-text-align-tools').innerHTML=[['left','文字左对齐'],['center','文字居中'],['right','文字右对齐']].map(([key,label])=>layerAlignButton('text-align',key,label,!locked&&texts.length>0,texts.length>0&&texts.every(layer=>layer.align===key))).join('');
  $('layer-box-align-tools').innerHTML=[['left','左对齐'],['center','水平居中'],['right','右对齐'],['top','顶对齐'],['middle','垂直居中'],['bottom','底对齐'],['distribute_h','水平等距分布'],['distribute_v','垂直等距分布']].map(([key,label])=>layerAlignButton('box-align',key,label,!locked&&picked.length>=(key.startsWith('distribute')?3:alignRef.value==='canvas'?1:2))).join('');
  $('layer-text-align-tools').querySelectorAll('button').forEach(button=>button.onclick=async()=>{
   if(!allowDiscard())return;
   const align=button.dataset.layerTextAlign;
   await saveInteractiveOperations(texts.map(layer=>({id:layer.id,patch:{align}})),'批量文字对齐');
  });
  $('layer-box-align-tools').querySelectorAll('button').forEach(button=>button.onclick=()=>alignLayers(button.dataset.layerBoxAlign,picked));
 }
 function allowDiscard(){
  if(canvas.layerBusy)return false;
  if(!selectedLayer)return true;
  const key=draftKey(selectedLayer.id);
  if(!layerDrafts.has(key))return true;
  if(!confirm('当前图层有未保存改动。点「取消」返回保存，或点「确定」放弃改动并继续。'))return false;
  layerDrafts.delete(key);
  restoreFields();
  setTimeout(applyPendingLayerState,0);
  return true;
 }
 function restoreFields(){
  const draft=layerDrafts.get(draftKey(selectedLayer.id));
  for(const control of controls){
   const value=draft?.[control.id]??original[control.id];
   if(control.type==='checkbox')control.checked=value;
   else control.value=value;
  }
  $('layer-frame-center')?.onchange?.();
  $('layer-draft').hidden=!draft;
 }
 function snapshot(){
  return Object.fromEntries(controls.map(c=>[c.id,c.type==='checkbox'?c.checked:c.value]));
 }
 function trackDraft(){
  const values=snapshot(),key=draftKey(selectedLayer.id);
  const dirty=controls.some(c=>values[c.id]!==original[c.id]);
  if(dirty)layerDrafts.set(key,values);
  else layerDrafts.delete(key);
  $('layer-draft').hidden=!dirty;
 }
 let controls=[],original={};
 fields.oninput=fields.onchange=trackDraft;
 fields.onfocusout=()=>setTimeout(applyPendingLayerState,0);
 document.querySelectorAll('#review-prev,#review-next,#review-back,[data-review-scene],#layer-undo,#layer-approve,[data-approve-storyboard]').forEach(button=>{
  button.addEventListener('click',event=>{
   if(canvas.layerSaving){
    event.preventDefault();event.stopImmediatePropagation();
    flushInteractive().then(ok=>{if(ok&&button.isConnected)button.click()});
    return;
   }
   if(!allowDiscard()){event.preventDefault();event.stopImmediatePropagation()}
  },true);
 });

 async function alignLayers(key,picked){
  if(!allowDiscard())return;
  let operations;
  if(key.startsWith('distribute')){
   const result=computeDistributeOperations(picked,key);
   if(result.hasOverlap&&!confirm(`当前选区空间不足，等距分布将产生约 ${Math.abs(Math.round(result.gap))} px 重叠（负间距）。是否仍要执行？`))return;
   operations=result.operations;
  }else operations=computeAlignOperations(picked,key,alignRef.value,selectedLayer);
  await saveInteractiveOperations(operations,{'left':'图层左对齐','center':'图层水平居中','right':'图层右对齐','top':'图层顶对齐','middle':'图层垂直居中','bottom':'图层底对齐','distribute_h':'图层水平等距分布','distribute_v':'图层垂直等距分布'}[key]);
 }
 function choose(id,mode='single',primary=null){
  const ids=mode==='set'?id:mode==='toggle'?
   (selectedIds.includes(id)?selectedIds.filter(value=>value!==id):[...selectedIds,id]):[id];
  if(!ids.length&&selectedLayer)ids.push(selectedLayer.id);
  const next=layers.find(layer=>layer.id===(ids.includes(primary)?primary:mode==='set'?ids[0]:ids.includes(id)?id:ids.at(-1)));
  if(!next)return false;
  if(selectedLayer&&next!==selectedLayer&&!allowDiscard()){
   picker.value=selectedLayer.id;
   updateTools();
   return false;
  }
  selectedLayer=next;
  selectedIds=ids;
  layerMultiPicks.set(scopeKey,ids.slice());
  layerPicks.set(scopeKey,next.id);
  const l=selectedLayer;
  picker.value=l.id;
  svg.querySelectorAll('g[data-layer-id]').forEach(node=>node.classList.toggle('layer-selected',selectedIds.includes(Number(node.dataset.layerId))));
  updateTools();
  const number=(key,name,step=1)=>'<label>'+name+'<input id="layer-'+key+'" type="number" step="'+step+'" '+disabled+' value="'+l[key]+'"></label>';
  const geometry='<div class="fields">'+number('x','横向')+number('y','纵向')+number('w','宽')+number('h','高')+'</div>';
  const text=l.kind==='text'?'<label>文字<textarea id="layer-text" rows="3" '+disabled+'>'+esc(l.text)+'</textarea></label><div class="fields">'+number('size','字号')+
   '<label>文字对齐<select id="layer-align" '+disabled+'>'+[['left','左齐'],['center','居中'],['right','右齐']].map(([key,name])=>'<option value="'+key+'" '+(l.align===key?'selected':'')+'>'+name+'</option>').join('')+'</select></label></div>':'';
  const color=l.kind==='text'||l.kind==='rect'?'<label>颜色<input id="layer-color" type="color" '+disabled+' value="'+l.color+'"></label>':'';
   const contentImage=l.kind==='image'&&!isPackagingSource(l.source);
   const choices=contentImage?lesson().layered_image_choices||[]:[];
  const image=choices.length?'<label>替换配图<select id="layer-image" '+disabled+'><option value="">保持当前配图</option>'+choices.map(option=>'<option value="'+esc(option.path)+'">'+esc(option.label)+'</option>').join('')+'</select></label>':'';
   const upload=contentImage?'<div class="layer-image-upload"><button type="button" id="layer-image-upload" '+disabled+'>上传本地配图替换</button><input type="file" id="layer-image-file" accept=".png,.jpg,.jpeg,.webp,.bmp" hidden></div>':'';
  const cue=['text','image'].includes(l.kind)?'<label>本幕出场时间（秒）<input id="layer-reveal" type="number" min="0" step="any" '+disabled+' value="'+(l.reveal_at??'')+'" placeholder="自动"></label>':'';
  const frame=l.frame;
  const portrait=frame?'<label>出镜框形状<select id="layer-frame-shape" '+disabled+'>'+[['ellipse','圆形或椭圆'],['rounded','圆角框'],['rect','方框']].map(([key,label])=>'<option value="'+key+'" '+(frame.shape===key?'selected':'')+'>'+label+'</option>').join('')+'</select></label>'+ 
   '<div class="fields"><label>底色<input id="layer-frame-fill" type="color" '+disabled+' value="'+esc(frame.fill)+'"></label><label>描边<input id="layer-frame-stroke" type="color" '+disabled+' value="'+esc(frame.stroke)+'"></label><label>边线宽度<input id="layer-frame-width" type="number" min="0" '+disabled+' value="'+frame.stroke_width+'"></label></div>'+ 
   '<details><summary>调整讲师取景</summary><label><input id="layer-frame-center" type="checkbox" '+disabled+' '+(frame.auto_center!==false?'checked':'')+'>讲师自动水平居中</label><div class="fields">'+['取景横向','取景纵向','取景宽','取景高'].map((label,i)=>'<label>'+label+'<input id="layer-frame-crop-'+i+'" type="number" min="0" '+disabled+' value="'+frame.crop[i]+'"></label>').join('')+'</div></details>':'';
   fields.innerHTML='<div id="layer-draft" class="layer-draft-badge" role="status" hidden>有未保存改动<button type="button" id="layer-discard">放弃改动</button></div>'+text+color+image+upload+geometry+portrait+cue+'<div class="actions"><button id="layer-save" '+disabled+'>保存图层</button></div>';
   controls=[...fields.querySelectorAll('input:not([type=file]),textarea,select')];
   original=snapshot();
   $('layer-discard').onclick=()=>{
    layerDrafts.delete(draftKey(l.id));
    restoreFields();
    $('layer-discard').blur();
    applyPendingLayerState();
   };
   if($('layer-image-upload')){
    const uploadButton=$('layer-image-upload'),fileInput=$('layer-image-file');
    uploadButton.onclick=()=>{if(allowDiscard())fileInput.click()};
    fileInput.onchange=async()=>{
     const file=fileInput.files?.[0];if(!file)return;
     try{
      if(file.size<1||file.size>20*1024*1024)return toast('配图大小须为 1 至 20 MB');
      uploadButton.disabled=true;
      const query=new URLSearchParams({project_id:pid,lesson_id:lid,scene_id:s.id,layer_id:String(l.id),name:file.name,
       expected_revision:String(project().revision),expected_signature:s.review_signature});
      const response=await fetch('/api/production-layer-image?'+query,{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file});
      const result=await response.json();
      if(!response.ok)throw Error(result.error||'配图上传失败');
      layerPicks.set(scopeKey,l.id);
      await refresh();toast('本地配图已替换');
     }catch(error){toast(error.message);uploadButton.disabled=false}
     finally{fileInput.value=''}
    };
   }
  const centerControl=$('layer-frame-center');
  if(centerControl){
    const syncCenter=()=>{$('layer-frame-crop-0').disabled=locked||centerControl.checked};
   centerControl.onchange=syncCenter;
   syncCenter();
  }
  restoreFields();
  $('layer-save').onclick=async()=>{
   if(canvas.layerBusy)return;
   if(canvas.layerSaving&&!await flushInteractive())return;
   const patch=Object.fromEntries(readNumbers.map(key=>[key,$('layer-'+key).valueAsNumber]));
   if(Object.values(patch).some(value=>!Number.isFinite(value)))return toast('请填写有效的图层坐标');
   if(l.kind==='text')Object.assign(patch,{text:$('layer-text').value,size:$('layer-size').valueAsNumber,align:$('layer-align').value});
   if($('layer-color'))patch.color=$('layer-color').value;
   if($('layer-image')?.value)patch.image_path=$('layer-image').value;
   if(frame){
    const crop=frame.crop.map((_,i)=>$('layer-frame-crop-'+i).valueAsNumber);
    const stroke_width=$('layer-frame-width').valueAsNumber;
    if([...crop,stroke_width].some(value=>!Number.isFinite(value)))return toast('请填写有效的出镜框和取景尺寸');
    patch.frame={shape:$('layer-frame-shape').value,fill:$('layer-frame-fill').value,
     stroke:$('layer-frame-stroke').value,stroke_width,crop,auto_center:centerControl.checked};
   }
   const cueInput=$('layer-reveal');
   if(cueInput&&!cueInput.validity.valid)return toast('请填写有效的本幕出场时间');
   if(cueInput)patch.reveal_at=cueInput.value===''?null:cueInput.valueAsNumber;
   const key=draftKey(l.id),draft=layerDrafts.get(key);
   canvas.layerBusy=true;
   try{
    await save(patch,()=>{
     if(layerDrafts.get(key)===draft)layerDrafts.delete(key);
    });
   }finally{canvas.layerBusy=false}
  };
  return true;
 }
 function editRevision(){
  // A background update to a different scene need not invalidate these edits.
  const latest=pendingState?.project;
  const current=latest?.lessons.find(item=>item.id===lid)?.scenes.find(item=>item.id===s.id);
  return latest?.id===pid&&current&&!current.locked&&current.review_signature===s.review_signature
   ?latest.revision:project().revision;
 }
 async function save(patch,onCommitted){
  return act('edit_layer',{scene_id:s.id,layer_id:selectedLayer.id,expected_revision:editRevision(),
   expected_signature:s.review_signature,patch},validationError,()=>{
    layerValidation.delete(scopeKey);
    onCommitted();
   });
 }
 const approve=$('layer-approve')||document.querySelector('[data-approve-storyboard]');
 const issues=$('layer-validation-issues');
 function showIssues(message){
  if(!issues)return;
  issues.hidden=!message;
  issues.innerHTML=(message||'').split(/[；;\n]+/).filter(Boolean).map(item=>'<li>'+esc(item)+'</li>').join('');
 }
 const savedIssue=layerValidation.get(scopeKey);
 if(savedIssue?.signature===s.review_signature)showIssues(savedIssue?.message);
 const conflict=(message,status)=>status===409||/已有新修改|发生更新|已有变化|签名变化/.test(message);
 async function validationError(message,status){
  if(conflict(message,status))return refresh();
  layerValidation.set(scopeKey,{signature:s.review_signature,message});
  showIssues(message);
  issues?.scrollIntoView?.({block:'nearest'});
  // A failed review may itself append an audit event and advance the revision.
  try{
   const fresh=await projectState(pid);
   if(scene()===s&&fresh.project?.revision>project().revision)pendingState=fresh;
  }catch{/* The regular poll can recover the audit revision. */}
 }

 const groups=new Map([...svg.querySelectorAll('g[data-layer-id]')].map(g=>[Number(g.dataset.layerId),g]));
 const origins=new Map(layers.map(l=>{
  const group=groups.get(l.id);
  if(group){
   group.dataset.originX??=String(l.x);
   group.dataset.originY??=String(l.y);
  }
  return [l.id,{x:Number(group?.dataset.originX),y:Number(group?.dataset.originY)}];
 }));
 function positionGroup(group,dx=0,dy=0){
  const id=Number(group.dataset.layerId),layer=layers.find(l=>l.id===id),origin=origins.get(id);
  group.setAttribute('transform',`translate(${layer.x-origin.x+dx} ${layer.y-origin.y+dy})`);
 }
 function applyLocal(operations){
  for(const {id,patch} of operations){
   const layer=layers.find(l=>l.id===id),group=groups.get(id);
   Object.assign(layer,patch);
   if(group){
    positionGroup(group);
    if(patch.align){
     const textBox=group.querySelector?.('div');
     if(textBox)textBox.style.textAlign=patch.align;
    }
   }
   if(layer===selectedLayer){
    for(const key of ['x','y','align']){
     if(!(key in patch))continue;
     const control=$('layer-'+key);
     if(control){
      if(!layerDrafts.has(draftKey(id)))control.value=String(layer[key]);
      original[control.id]=String(layer[key]);
     }
    }
   }
  }
  if(operations.some(op=>op.patch.align))updateTools();
 }
 function reflectCommit(result){
  project().revision=result.revision;
  if(pendingState?.project?.revision<=result.revision)pendingState=null;
  s.review_signature=result.scene_signature;
  s.approval=lesson().design_approval=null;
  s.review_current=false;
  s.history=result.history||s.history||[];
  if(result.history_count!=null)s.history.length=result.history_count;
  s.edit_log=result.edit_log;
  layerValidation.delete(scopeKey);
  showIssues('');
  for(const id of ['layer-undo','undo-scene-history']){
   if($(id))$(id).disabled=locked||!s.history.length;
  }
  if(approve){
   approve.disabled=locked||!!visualChanges(s).length;
   approve.textContent='通过当前画面';
  }
  const heading=document.querySelector('.review-editor-heading span');
  if(heading)heading.textContent=heading.textContent.split(' · ')[0]+' · 待审核';
 }

 // Keep absolute positions in each batch. Acknowledgements must never rewind newer local moves.
 let pendingNudge=null,nudgeInFlight=null,nudgeTimer=null;
 const queue=[];
 let confirmed=layers.map(l=>({...l}));
 function enqueueNudge(){
  clearTimeout(nudgeTimer);
  if(!pendingNudge)return;
  queue.push({operations:[...pendingNudge.values()],label:'键盘微移'});
  pendingNudge=null;
 }
 async function drain(){
  while(queue.length){
   const {operations,label}=queue.shift();
   let error='',status;
   const result=await act('edit_layer',{scene_id:s.id,operations,label,interactive:true,
    expected_revision:editRevision(),expected_signature:s.review_signature},
    (message,code)=>{error=message;status=code});
   if(scene()!==s)return false;
   if(!result||result.scene_id!==s.id||!result.scene_signature){
    queue.length=0;
    pendingNudge=null;
    applyLocal(confirmed.map(({id,x,y,align})=>({id,patch:{x,y,...(align?{align}:{})}})));
    renderSaveState(error||'位置保存失败，请刷新核对');
    if(!result&&!conflict(error,status))await validationError(error||'位置保存失败',status);
    else await refresh();
    return false;
   }
   confirmed=result.layers;
   reflectCommit(result);
   enqueueNudge();
   if(!queue.length){
    if(!moving)s.preview_svg=svg.outerHTML;
    renderSaveState(label==='键盘微移'?'微移已保存':`已执行${label}（${operations.length} 个图层）`);
   }
  }
  return true;
 }
 function flushInteractive(){
  enqueueNudge();
  if(!nudgeInFlight){
   nudgeInFlight=drain().finally(()=>{
    nudgeInFlight=null;
    canvas.layerSaving=false;
   });
  }
  return nudgeInFlight;
 }
 function saveInteractiveOperations(operations,label){
  if(!operations.length)return false;
  enqueueNudge();
  applyLocal(operations);
  canvas.layerSaving=true;
  queue.push({operations,label});
  return flushInteractive();
 }
 canvas.nudge=(dx,dy)=>{
  if(locked||moving||canvas.layerBusy||!selectedIds.length||hasUnsavedLayerDrafts(s.id))return false;
  const operations=layers.filter(l=>selectedIds.includes(l.id)).map(l=>({id:l.id,patch:{x:l.x+dx,y:l.y+dy}}));
  applyLocal(operations);
  canvas.layerSaving=true;
  pendingNudge??=new Map();
  for(const op of operations)pendingNudge.set(op.id,op);
  clearTimeout(nudgeTimer);
  nudgeTimer=setTimeout(async()=>{
   if(!nudgeInFlight&&pendingNudge)await flushInteractive();
  },250);
  return true;
 };
 picker.onchange=()=>choose(Number(picker.value));
 svg.addEventListener('pointerdown',event=>{
  const group=event.target.closest('g[data-layer-id]');
  if(!group||canvas.layerBusy)return;
  const id=Number(group.dataset.layerId);
  if(event.shiftKey||event.ctrlKey||event.metaKey){choose(id,'toggle');return}
  const multiDrag=selectedIds.length>1&&selectedIds.includes(id);
  if(!choose(multiDrag?selectedIds:id,multiDrag?'set':'single',id))return;
   if(locked||event.button!==0)return;
  const ids=multiDrag?selectedIds.slice():[id];
  const groups=ids.map(value=>svg.querySelector(`g[data-layer-id="${value}"]`)).filter(Boolean);
  canvas.layerBusy=true;
  moving={id,ids,groups,origin:frame(event.clientX,event.clientY),dx:0,dy:0};
  svg.setPointerCapture(event.pointerId);
 });
 svg.addEventListener('pointermove',event=>{
  if(!moving)return;
  const point=frame(event.clientX,event.clientY);
  moving.dx=Math.round(point.x-moving.origin.x);
  moving.dy=Math.round(point.y-moving.origin.y);
  moving.groups.forEach(group=>positionGroup(group,moving.dx,moving.dy));
 });
 const stop=async event=>{
  if(!moving)return;
  const {ids,groups,dx,dy}=moving;
  moving=null;
  canvas.layerBusy=false;
  groups.forEach(group=>positionGroup(group));
  if(event.type==='pointerup'&&(Math.abs(dx)>3||Math.abs(dy)>3)){
   if(!allowDiscard())return;
   await saveInteractiveOperations(ids.map(value=>{const layer=layers.find(item=>item.id===value);return {id:value,patch:{x:layer.x+dx,y:layer.y+dy}}}),ids.length>1?'整体移动图层':'移动图层');
  }
 };
 svg.addEventListener('pointerup',stop);
 svg.addEventListener('pointercancel',stop);
  if($('layer-undo'))$('layer-undo').onclick=()=>act('undo',{scene_id:s.id,expected_revision:project().revision});
  if(approve)approve.onclick=async()=>{
   approve.disabled=canvas.layerBusy=true;
   try{
    await act('approve_scene',{scene_id:s.id,expected_revision:editRevision(),expected_signature:s.review_signature},
     validationError,()=>layerValidation.delete(scopeKey));
   }finally{approve.disabled=canvas.layerBusy=false}
  };
  if($('layer-copy-session'))$('layer-copy-session').onclick=async()=>{
  const data=lesson().layered_design;
  if(!data?.folder)return;
  await navigator.clipboard.writeText(data.folder);
  toast('课节会话路径已复制');
 };
 const id=layerPicks.get(scopeKey)??[...layers].reverse().find(layer=>layer.kind==='text')?.id??layers.at(-1).id;
 choose(selectedIds.length?selectedIds:[id],'set',id);
}
const layerPicks=new Map();
const layerMultiPicks=new Map();
const layerAlignRefs=new Map();


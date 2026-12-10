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
 <div><strong>${visual.status==='no_images'?'本课无配图':`同课配图审核通过 · ${visual.items.length} 张`}</strong>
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
function storyboardWorkspace(s){
 const plan=s.plan,proof=plan.storyboard_p1,row=proof.planning,lessonState=lesson(),review=lessonState.layered_design.storyboard_review;
 const canRework=!!review&&!storyboardRunning()&&!lessonState.scenes.some(item=>item.locked);
 const canApprove=!s.review_current&&!reviewIssues(s)&&!lessonState.storyboard_rework&&!s.locked;
 const inside=(review?.jump_cut_coverage||[]).filter(j=>j.frame>=row.start_frame&&j.frame<row.end_frame);
 const method={scene_switch:'全屏切换同帧',full_screen_cover:'全屏覆盖',rendered_mid_change:'幕内变化同帧',reasoned_exception:'理由已登记'};
 const reviewed=(review?.visual.items||[]).filter(item=>item.scene_ids.includes(s.id));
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
  <div id="layer-fields"></div><button type="button" id="layer-undo" ${s.locked||lessonState.storyboard_rework||!s.history?.length?'disabled':''}>撤销上一步</button></section>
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

function layerWorkspace(s){
 return '<div class="review-editor-heading"><div><button id="review-back">返回整课总览</button><span>'+esc(s.id+' · '+reviewState(s))+'</span></div><h2>'+esc(s.plan.scene.title)+'</h2><div class="review-skip"><button id="review-prev">上一画面</button><button id="review-next">下一画面</button></div></div>'+
 '<div class="review-editor-grid"><section class="review-stage"><div id="layered-canvas" class="canvas" aria-label="可编辑分镜画布">'+s.preview_svg+'</div>'+reviewTranscriptPanel(s)+'</section>'+
 '<aside class="review-inspector panel" aria-label="图层属性"><h3>图层与属性</h3><label>选择图层<select id="layer-picker">'+s.plan.layers.map(layer=>'<option value="'+layer.id+'">'+esc(layerName(layer))+'</option>').reverse().join('')+'</select></label><div id="layer-fields"></div>'+
 '<div class="actions"><button id="layer-undo" '+(s.locked||!s.history?.length?'disabled':'')+'>撤销上一步</button><button id="layer-approve" class="primary" '+(s.review_current||reviewIssues(s)?'disabled':'')+'>'+(s.review_current?'画面已通过':'通过当前画面')+'</button></div>'+
 (s.review_blockers?.length?'<ul class="issues">'+s.review_blockers.map(issue=>'<li>'+esc(issue)+'</li>').join('')+'</ul>':'')+
 '</aside><aside class="review-agent" aria-label="当前画面修改意见">'+reviewLayoutPanel(s)+
 '<details class="panel"><summary>查看生成记录</summary><p>'+esc(lesson().layered_design?.review_note||'本课合成画面已审核。')+'</p><button type="button" id="layer-copy-session">复制课节会话路径</button></details></aside></div>'+reviewHistoryPanel(s)+reviewSceneStrip();
}

const previousLayerWire=wire;
wire=function(){
 previousLayerWire();
 wireLayers();
 const approve=document.querySelector('[data-approve-storyboard]');
 if(approve)approve.onclick=async()=>{
  const s=scene();approve.disabled=true;
  if(!await act('approve_scene',{scene_id:s.id,expected_revision:project().revision,expected_signature:s.review_signature}))approve.disabled=false;
 };
 wirePremiereFeedback();
 const history=$('download-design-history');
 if(history)history.onclick=()=>downloadDesignHistory(history);
};

function wireLayers(){
 const canvas=$('layered-canvas'),picker=$('layer-picker'),fields=$('layer-fields');
 if(!canvas||!picker)return;
 const s=scene(),layers=s.plan.layers,svg=canvas.querySelector('svg');
 let selectedLayer=null;
 let moving=null;
 const frame=(x,y)=>new DOMPoint(x,y).matrixTransform(svg.getScreenCTM().inverse());
 const readNumbers=['x','y','w','h'];
  const locked=s.locked||!!lesson().storyboard_rework;
  const disabled=locked?'disabled':'';
  picker.disabled=locked;
  if($('layer-undo'))$('layer-undo').disabled=locked||!s.history?.length;

 function choose(id){
  selectedLayer=layers.find(layer=>layer.id===id);
  if(!selectedLayer)return;
  picker.value=id;
  const l=selectedLayer;
  svg.querySelectorAll('g[data-layer-id]').forEach(node=>node.classList.toggle('layer-selected',Number(node.dataset.layerId)===id));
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
   fields.innerHTML=text+color+image+upload+geometry+portrait+cue+'<div class="actions"><button id="layer-save" '+disabled+'>保存图层</button></div>';
   if($('layer-image-upload')){
    const uploadButton=$('layer-image-upload'),fileInput=$('layer-image-file');
    uploadButton.onclick=()=>fileInput.click();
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
      layerPicks.set(s.id,l.id);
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
  $('layer-save').onclick=async()=>{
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
   await save(patch);
  };
 }
 async function save(patch){
  layerPicks.set(s.id,selectedLayer.id);
  return act('edit_layer',{scene_id:s.id,layer_id:selectedLayer.id,expected_revision:project().revision,expected_signature:s.review_signature,patch});
 }
 picker.onchange=()=>choose(Number(picker.value));
 svg.addEventListener('pointerdown',event=>{
  const group=event.target.closest('g[data-layer-id]');
  if(!group)return;
  choose(Number(group.dataset.layerId));
   if(locked||event.button!==0)return;
  moving={group,origin:frame(event.clientX,event.clientY),dx:0,dy:0};
  svg.setPointerCapture(event.pointerId);
 });
 svg.addEventListener('pointermove',event=>{
  if(!moving)return;
  const point=frame(event.clientX,event.clientY);
  moving.dx=Math.round(point.x-moving.origin.x);
  moving.dy=Math.round(point.y-moving.origin.y);
  moving.group.setAttribute('transform','translate('+moving.dx+' '+moving.dy+')');
 });
 const stop=async event=>{
  if(!moving)return;
  const {group,dx,dy}=moving;
  moving=null;
  group.removeAttribute('transform');
  if(event.type==='pointerup'&&(Math.abs(dx)>3||Math.abs(dy)>3))await save({x:selectedLayer.x+dx,y:selectedLayer.y+dy});
 };
 svg.addEventListener('pointerup',stop);
 svg.addEventListener('pointercancel',stop);
  if($('layer-undo'))$('layer-undo').onclick=()=>act('undo',{scene_id:s.id,expected_revision:project().revision});
  if($('layer-approve'))$('layer-approve').onclick=()=>act('approve_scene',{scene_id:s.id,expected_revision:project().revision,expected_signature:s.review_signature});
  if($('layer-copy-session'))$('layer-copy-session').onclick=async()=>{
  const data=lesson().layered_design;
  if(!data?.folder)return;
  await navigator.clipboard.writeText(data.folder);
  toast('课节会话路径已复制');
 };
 const id=layerPicks.get(s.id)??[...layers].reverse().find(layer=>layer.kind==='text')?.id??layers.at(-1).id;
 choose(id);
}
const layerPicks=new Map();


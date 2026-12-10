'use strict';
// A4 overview + A2 editor. Navigation data stays in this browser session only.
const workbenchViews=new Map();
const instructionPreviews=new Map();
const oldWorkbenchDesign=design,oldWorkbenchRender=render;
let workbenchScope=null,workbenchView=null,workbenchRestoreScroll=false;
function workbenchKey(){return [pid,lid].join(':')}
function normalizeWorkbenchView(value){const v=value&&typeof value==='object'?value:{};return {view:v.view==='detail'?'detail':'overview',filter:['pending','approved','locked','issues','new'].includes(v.filter)?v.filter:'all',search:typeof v.search==='string'?v.search.slice(0,200):'',scene:typeof v.scene==='string'?v.scene:null,scroll:Number.isFinite(v.scroll)?Math.max(0,v.scroll):0,instruction:{}}}
function workbenchReadURL(){const q=new URL(location.href).searchParams;return normalizeWorkbenchView({view:q.get('view'),filter:q.get('filter'),search:q.get('q'),scene:q.get('scene')})}
function workbenchCurrent(){
 const key=workbenchKey();if(workbenchScope!==key){workbenchScope=key;let saved=workbenchViews.get(key);if(!saved){try{saved=JSON.parse(sessionStorage.getItem('shijing-review:'+key)||'null')}catch{}const q=new URL(location.href).searchParams;if(q.has('view')&&q.get('project')===pid&&q.get('lesson')===lid)saved=workbenchReadURL();saved=normalizeWorkbenchView(saved);workbenchViews.set(key,saved)}workbenchView=saved}
 if(workbenchView.scene&&lesson()?.scenes.some(s=>s.id===workbenchView.scene))sid=workbenchView.scene;
 else if(lesson()&&!lesson().scenes.some(s=>s.id===sid))sid=lesson().scenes[0]?.id;
 return workbenchView;
}
function workbenchRemember(){if(!workbenchView)return;workbenchView.scene=sid;try{sessionStorage.setItem('shijing-review:'+workbenchKey(),JSON.stringify({...workbenchView,instruction:{}}))}catch{}}
function workbenchURL(push=false){const url=new URL(location.href);url.searchParams.set('project',pid);if(lid)url.searchParams.set('lesson',lid);else url.searchParams.delete('lesson');url.searchParams.set('tab',tab);if(tab==='design'){url.searchParams.set('view',workbenchView.view);if(sid)url.searchParams.set('scene',sid);if(workbenchView.filter!=='all')url.searchParams.set('filter',workbenchView.filter);else url.searchParams.delete('filter');if(workbenchView.search)url.searchParams.set('q',workbenchView.search);else url.searchParams.delete('q')}else for(const key of ['view','scene','filter','q'])url.searchParams.delete(key);history[push?'pushState':'replaceState'](null,'',url);workbenchRemember()}
function workbenchOpen(id){const v=workbenchCurrent();if(v.view==='overview')v.scroll=window.scrollY;v.view='detail';v.scene=id;sid=id;selected=null;workbenchURL(true);render();window.scrollTo(0,0);$('review-back')?.focus({preventScroll:true})}
function workbenchOverview(){const v=workbenchCurrent();v.view='overview';workbenchURL(true);workbenchRestoreScroll=true;render()}
function reviewBlockers(s){return s.review_blockers||s.plan.blockers||[]}
function reviewIssues(s){return reviewBlockers(s).length}
function reviewState(s){return reviewIssues(s)?(s.locked?'已锁定 · 需处理':'需处理'):s.locked?'已锁定':s.review_current?'当前版本通过':'待审核'}
function reviewGroupState(group){
 const scenes=group.scenes;
 if(scenes.length===1)return reviewState(scenes[0]);
 const approved=scenes.filter(s=>s.review_current).length,blocked=scenes.filter(s=>reviewIssues(s)).length;
 return `${approved}/${scenes.length} 个时段已通过${blocked?` · ${blocked} 个时段需处理`:''}`;
}
function reviewMatches(s,v){const search=(v.search||'').trim().toLowerCase();return (!search||[s.id,s.plan.scene.title].join(' ').toLowerCase().includes(search))&&(v.filter==='all'||v.filter==='pending'&&!s.review_current||v.filter==='approved'&&s.review_current||v.filter==='locked'&&s.locked||v.filter==='issues'&&reviewIssues(s)>0||v.filter==='new'&&s.plan.storyboard_p1?.is_new_pattern)}
function reviewThumbnail(s,prefix){let svg=s.preview_svg||'';const ids=[...svg.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]);for(const id of new Set(ids)){const next=prefix+'-'+id;svg=svg.split('id="'+id+'"').join('id="'+next+'"').split('url(#'+id+')').join('url(#'+next+')').split('href="#'+id+'"').join('href="#'+next+'"')}return svg}
function reviewDrawing(s){return s.preview_svg?.replace(/\sdata-(?:body-id|point)="[^"]*"/g,'')||s.id}
function reviewPriority(a,b){return a.reuse_priority.reduce((order,value,i)=>order||Number(b.reuse_priority[i])-Number(value),0)}
function reviewGroups(scenes){
 const groups=new Map();
 for(const s of scenes){
  const key=s.plan.storyboard_p1?'storyboard:'+s.id:s.reuse_key?'ppt:'+JSON.stringify(s.reuse_key):'visual:'+reviewDrawing(s);
  if(!groups.has(key))groups.set(key,{id:s.id,scenes:[]});
  groups.get(key).scenes.push(s);
 }
 return [...groups.values()].map(group=>{
  group.source=group.scenes[0].reuse_key?[...group.scenes].sort(reviewPriority)[0]:group.scenes[0];
  group.variants=!!group.source.reuse_key&&new Set(group.scenes.map(reviewDrawing)).size>1;
  return group;
 });
}
function reviewMember(group,view){
 const matches=group.scenes.filter(s=>reviewMatches(s,view));
 return matches.find(s=>s===group.source)||matches[0];
}
function reviewTime(s){return `${s.plan.scene.start.toFixed(1)}—${s.plan.scene.end.toFixed(1)} 秒`}
function reviewCardTime(group,s){return (group.scenes.length>1?(s===group.source?'代表时段 · ':'当前时段 · '):'')+reviewTime(s)}
function reviewCount(visible,total,segments){return `显示 ${visible} / ${total} 张设计稿 · ${segments} 个时段`}
function reviewPassButton(s){return `<button type="button" data-approve-scene="${esc(s.id)}" ${s.review_current||s.locked||reviewIssues(s)||lesson().storyboard_rework?'disabled':''}>${reviewIssues(s)?'需处理':s.review_current?'已通过':s.plan.storyboard_p1?'通过当前画面':'本段通过'}</button>`}
function reviewSkillLabel(s){
 const kind=s.plan.layout?.kind,skill=s.plan.design_skills?.status,ppt=s.plan.ppt_layout||{};
 if(kind==='ppt_editable_objects'||ppt.object_split)return 'PPT 可编辑对象';
 if(kind==='native_ppt_layout'||(ppt.source==='provided_ppt'&&!ppt.object_split))return '整页贴图 · 不可分块';
 if(kind==='sample_text_stack'&&(!skill||skill==='not_applicable'))return '侧板样片文字';
 if(skill==='not_applicable')return '本项目样片版式';
 if(skill==='needs_visual_review')return '需人工核版式';
 if(skill==='manual_after_skills')return '技能后已人工改';
 return '';
}
function reviewNeedsSampleRebuild(s){
 if(s.locked)return false;
 const kind=s.plan.layout?.kind,ppt=s.plan.ppt_layout||{};
 return kind==='native_ppt_layout'||(ppt.source==='provided_ppt'&&!ppt.object_split)||kind==='sample_text_stack'||kind==='ppt_editable_objects';
}
function reviewNeedsSkillRebuild(s){
 if(s.locked)return false;
 const kind=s.plan.layout?.kind,skill=s.plan.design_skills?.status;
 return kind==='native_ppt_layout'||!!s.plan.ppt_layout||kind==='sample_text_stack'||kind==='ppt_editable_objects'||skill==='not_applicable'||skill==='needs_visual_review';
}
function reviewConfirmDisableReason(l,step,pending,blocked,approved,ready){
 if(approved)return '整课已通过';
 if(l.design_generation_issue)return l.design_generation_issue;
 if(blocked.length)return `有 ${blocked.length} 个时段需先处理问题`;
 if(step?.action?.kind==='goto')return step.hint||'请先完成预检或项目规则确认';
 if(step?.action?.kind==='task')return step.hint||'请先按规则更新设计稿';
 if(ready)return '';
 if(step?.action?.kind==='review'&&pending&&!blocked.length)return '';
 if(pending)return `还有 ${pending} 个时段待审核`;
 return step?.hint||'请先完成设计稿审核';
}
function reviewCard(group,view){
 const match=reviewMember(group,view),s=match||group.scenes[0],many=group.scenes.length>1;
 const blocked=group.scenes.find(item=>reviewIssues(item));
 return `<article class="review-card ${group.scenes.some(item=>item.id===sid)?'last-opened':''}" data-review-group="${esc(group.id)}" ${match?'':'hidden'}>
 <button type="button" class="review-card-button" data-review-scene="${esc(s.id)}" aria-label="精修 ${esc(s.plan.scene.title)}">
 <span class="review-card-preview" aria-hidden="true">${reviewThumbnail(s,'card-'+group.id)}</span>
 <span class="review-card-info"><strong>${esc(s.plan.scene.title)}</strong>
 <span data-review-primary-time>${reviewCardTime(group,s)}</span>
 ${s.plan.storyboard_p1?.is_new_pattern?'<span class="storyboard-new-badge">新创版式</span>':''}
 <span class="review-card-status ${group.scenes.every(item=>item.review_current)?'approved':blocked?'blocked':''}">${esc(reviewGroupState(group))}</span>
 ${reviewSkillLabel(s)?`<span class="review-card-badge">${esc(reviewSkillLabel(s))}</span>`:''}
 <span class="review-card-open">${s.plan.storyboard_p1?'查看分镜':'打开精修'}</span></span></button>
 <div class="review-card-actions"><span data-review-primary-pass>${reviewPassButton(s)}</span>${reviewNeedsSampleRebuild(s)?`<button type="button" data-sample-rebuild="${esc(s.id)}" ${lesson().design_rebuild_issue?'disabled title="'+esc(lesson().design_rebuild_issue)+'"':''}>${(s.plan.layout?.kind==='native_ppt_layout'&&!(s.plan.ppt_layout||{}).object_split)?'拆成可编辑文字':'按样片重做'}</button>`:''}${reviewNeedsSkillRebuild(s)?`<button type="button" class="review-experimental" data-skill-rebuild="${esc(s.id)}" ${lesson().design_rebuild_issue?'disabled title="'+esc(lesson().design_rebuild_issue)+'"':''}>实验：技能重排</button>`:''}${group.variants?`<button type="button" data-merge-design="${esc(group.id)}">合并画面</button>`:''}${blocked?`<button type="button" data-review-scene="${esc(blocked.id)}">查看问题 · ${reviewTime(blocked)}</button>`:''}</div>
 ${many?`<details class="review-card-times"><summary>查看 ${group.scenes.length} 个复用时段${group.variants?' · 有不同版本':''}</summary><ul>${group.scenes.map(item=>`<li><button type="button" data-review-scene="${esc(item.id)}" title="${esc(item.id)}"><span>${reviewTime(item)}</span><small>${esc([reviewState(item),...reviewBlockers(item)].join(' · '))}</small></button>${reviewPassButton(item)}</li>`).join('')}</ul></details>`:''}
 </article>`;
}
function openInstructionZoom(row,trigger){
 const dialog=$('instruction-preview-dialog'),view=$('instruction-zoom-view'),art=$('instruction-zoom-art');
 const before=$('instruction-zoom-before'),after=$('instruction-zoom-after'),scale=$('instruction-zoom-level');
 function show(which){
  before.setAttribute('aria-pressed',String(which==='before'));after.setAttribute('aria-pressed',String(which==='after'));
  art.innerHTML=reviewThumbnail({preview_svg:which==='before'?row.before_svg:row.after_svg},'instruction-zoom');
 }
 scale.value='fit';view.dataset.zoom='fit';before.disabled=!row.before_svg;
 before.onclick=()=>show('before');after.onclick=()=>show('after');
 scale.onchange=()=>{view.dataset.zoom=scale.value;view.scrollTo(0,0)};
 $('instruction-zoom-close').onclick=()=>dialog.close();
 $('instruction-zoom-title').textContent=scene()?.plan.scene.title||'修改预览';
 dialog.onclose=()=>{art.replaceChildren();const button=trigger.isConnected?trigger:$('open-instruction-zoom');button?.focus({preventScroll:true})};
 show('after');dialog.showModal();
}
function reviewSceneStrip(){return `<nav class="review-filmstrip" aria-label="切换精修画面">${lesson().scenes.map(s=>`<button type="button" data-review-scene="${esc(s.id)}" class="${s.id===sid?'active':''}" aria-pressed="${s.id===sid}"><span class="filmstrip-preview" aria-hidden="true">${reviewThumbnail(s,'film-'+s.id)}</span><strong>${esc(s.plan.scene.title)}</strong><small>${esc(s.id)} · ${reviewState(s)}</small></button>`).join('')}</nav>`}
function reviewHistoryPanel(s){
 const log=s.edit_log||[], hist=s.history||[], current=hist.length;
 const rows=[];
 rows.push(`<button type="button" class="history-step ${current===hist.length?'current':''}" data-history-index="${current}" ${s.locked?'disabled':''}><span class="history-label">当前画面</span><span class="history-meta">最新</span></button>`);
 for(let i=log.length-1;i>=0;i--){
  const entry=log[i], at=entry.at?new Date(entry.at*1000).toLocaleTimeString():'';
  rows.push(`<button type="button" class="history-step" data-history-index="${i}" ${s.locked?'disabled':''} title="回到此步之前的状态"><span class="history-label">${esc(entry.label||'修改')}</span><span class="history-meta">${esc(at)}</span></button>`);
 }
 if(!log.length)rows.push('<p class="muted">尚无精修记录。调整后会出现在这里，可点回某一步；Ctrl＋Z 撤销上一步。</p>');
 return `<section class="panel review-history" aria-labelledby="review-history-heading"><h3 id="review-history-heading">修改记录</h3><div class="history-list">${rows.join('')}</div><div class="actions"><button type="button" id="undo-scene-history" ${s.locked||!hist.length?'disabled':''}>撤销上一步（Ctrl＋Z）</button></div></section>`;
}
function reviewTranscriptPanel(s){
 const {start,end}=s.plan.scene;
 const words=(lesson().words||[]).filter(w=>start<=w.start&&w.start<end);
 const transcript=words.map(w=>w.display||w.text||'').join('').trim();
 const basis=s.semantic?.result?.analysis?.task_summary;
 return `<section class="panel review-transcript" aria-labelledby="review-transcript-heading">
 <h3 id="review-transcript-heading">本段口播</h3>
 ${transcript?`<p class="review-transcript-text" tabindex="0">${esc(transcript)}</p>`:'<p class="muted">这个时段没有对应的口播文字。</p>'}
 ${basis?`<details><summary>查看判断依据</summary><p>${esc(basis)}</p></details>`:''}
 </section>`;
}
function reviewLayoutPanel(s){
 const layered=s.plan.mode==='layered',native=s.plan.layout?.kind==='native_ppt_layout',disabled=s.locked?'disabled':'';
 return `<section class="panel review-layout-tools" aria-labelledby="review-layout-heading">
 <h3 id="review-layout-heading">${layered?'调整这张画面':'Agent 修改'}</h3>
 <label for="instruction">当前画面的修改意见</label>
 <textarea id="instruction" rows="5" maxlength="2000" placeholder="${layered?'例如：把标题往上移，正文改成深蓝色':'例如：让左边的正文更清楚，右边的图片保留'}" ${disabled}></textarea>
 <div class="actions"><button type="button" class="primary" id="apply-instruction" ${disabled}>理解并预览</button>
 <button type="button" id="record-instruction" ${disabled}>语音输入</button></div>
 ${layered?'':`<div class="actions"><button type="button" id="regenerate-scene" ${disabled||(!s.plan.layout?'disabled':'')}>按意见重排本张</button></div>`}
 <p id="voice-instruction-state" class="muted" role="status"></p>
 <p id="review-layout-status" role="status"></p>
 <div id="review-instruction-preview"></div>
 ${layered?'':`<details class="review-rebuild-options"><summary>更多重做选项</summary>
 <div class="actions"><button type="button" data-sample-rebuild="${esc(s.id)}" ${s.locked||lesson().design_rebuild_issue?'disabled':''}>按本项目样片重做本页</button>
 <button type="button" class="review-experimental" data-skill-rebuild="${esc(s.id)}" ${s.locked||lesson().design_rebuild_issue?'disabled':''}>实验：技能重排</button></div>
 ${lesson().design_rebuild_issue?`<p class="muted">重做 · ${esc(lesson().design_rebuild_issue)}</p>`:''}
 <p class="muted">${s.locked?'画面已锁定，解锁后可修改。':native?'当前为整页 PPT 贴图，正文不可分块。请优先「按本项目样片重做本页」拆成可编辑文字；「实验：技能重排」会离开本项目样片风格。':s.plan.layout?.kind==='ppt_editable_objects'?'当前为 PPT 可编辑对象（按原页文字框拆分）。可直接点选改字/拖移；样片重做会按本项目样片规则再生成。':s.plan.layout?.kind==='sample_text_stack'?'当前为侧板样片文字。默认按本项目样片重做；技能重排为实验项，会换成通用拓扑。':s.plan.layout?'按当前意见与本项目样片/规则生成单张预览。':'讲师画面暂无正文，切换成侧板或全屏后可重排。'}</p>
 </details>
 <details class="review-online-options" hidden><summary>在线预览选项</summary><div class="actions" id="review-layout-extras"></div></details>`}
 </section>`;
}
function updateInstructionPreview(){
 if(tab!=='design'||!$('review-instruction-preview'))return;
 const key=selectionKey(),entry=instructionPreviews.get(key),root=$('review-instruction-preview'),button=$('apply-instruction');
 const job=entry?.id&&state.jobs.find(j=>j.id===entry.id),row=entry?.row;
 const pending=entry&&!entry.error&&!row&&(!job||['queued','running','waiting_resource'].includes(job.status)||job.status==='done');
 button.disabled=scene().locked||!!pending;
 if($('regenerate-scene'))$('regenerate-scene').disabled=scene().locked||!scene().plan.layout||!!pending;
 let markup='';
 if(row){
  const stale=row.before_signature!==scene().review_signature;
  const reason=stale?'画面已变化，请按当前版本重新预览。':(row.new_issues||[]).join('；');
  markup=`<div class="instruction-result"><p><strong>理解为</strong> ${esc(row.summary)}</p>
  ${row.after_svg?`<button type="button" class="instruction-zoom-trigger" id="open-instruction-zoom"><span class="instruction-candidate" aria-hidden="true">${entry.previewImage??=reviewThumbnail({preview_svg:row.after_svg},'instruction-'+entry.id)}</span><span>放大查看修改预览</span></button>`:''}
  ${reason?`<p class="issues" role="status">${esc(reason)}</p>`:''}
  ${(row.notices||[]).map(notice=>`<p class="muted">${esc(notice)}</p>`).join('')}
  ${!reason&&!row.notices?.length&&row.color_only&&row.issues?.length?'<p class="muted">这次只修改指定区域，原有排版问题仍待处理。</p>':''}
  <div class="actions"><button type="button" class="primary" id="use-local-instruction" ${row.status!=='ready'||stale||scene().locked?'disabled':''}>采用此修改</button><button type="button" id="close-local-instruction">关闭预览</button></div></div>`;
 }else if(entry?.error||job&&!pending){
  markup=`<p class="issues" role="status">${esc(entry.error||job.error||job.message||'预览未完成')}</p>`;
 }else if(pending){
  markup=`<p class="muted" role="status">${esc(job?.status==='done'?'正在打开预览…':job?.message||'正在提交修改意见…')}</p>`;
 }
 if(root.previewMarkup!==markup){root.previewMarkup=markup;root.innerHTML=markup}
 if($('open-instruction-zoom'))$('open-instruction-zoom').onclick=e=>openInstructionZoom(row,e.currentTarget);
 if($('close-local-instruction'))$('close-local-instruction').onclick=()=>{instructionPreviews.delete(key);updateInstructionPreview()};
 if($('use-local-instruction'))$('use-local-instruction').onclick=async()=>{
  const adopt=$('use-local-instruction');if(adopt.disabled)return;adopt.disabled=true;
  let error='';
  const result=await act('ai_apply_preview',{job_id:entry.id,scene_ids:[sid],expected_revision:project().revision},message=>{error=message});
  if(key!==selectionKey()||tab!=='design')return;
  if(result){instructionPreviews.delete(key);updateInstructionPreview();$('review-layout-status').textContent='已保存，可撤销。'}
  else{adopt.disabled=false;$('review-layout-status').textContent=error||'未能采用，请重新预览。'}
 };
 if(job?.status==='done'&&!entry.row&&!entry.loading&&!entry.error){
  entry.loading=true;
  api('/api/production',{action:'ai_preview',project_id:pid,lesson_id:lid,job_id:entry.id})
   .then(result=>{entry.row=result.rows[0]})
   .catch(error=>{entry.error=error.message})
   .finally(()=>{entry.loading=false;if(key===selectionKey()&&instructionPreviews.get(key)===entry)updateInstructionPreview()});
 }
}
setInterval(updateInstructionPreview,650);
function reviewOverviewContent(prelude){
 const l=lesson(),v=workbenchCurrent(),groups=reviewGroups(l.scenes),matched=groups.filter(group=>reviewMember(group,v));
 const filters=[['all','全部'],['pending','待审'],['approved','已通过'],['locked','已锁定'],['issues','有问题']];
 const storyboard=l.layered_design?.storyboard_review,rework=l.storyboard_rework;
 if(storyboard)filters.push(['new','新创版式']);
 const step=flowState()?.steps.design,pending=l.scenes.filter(s=>!s.review_current).length;
 const blocked=l.scenes.filter(s=>reviewIssues(s));
 const layered=l.scenes.some(s=>s.plan.mode==='layered');
 const sessionFlow=state.version==='2.2-agent-layers'&&project().workflow_version===2;
 const approved=step?.action?.value==='output'||(layered&&l.design_approval?.signature===l.review_signature),ready=step?.action?.kind==='approve_design';
 const canBulk=!storyboard&&step?.action?.kind==='review'&&pending>0&&!blocked.length&&!l.design_generation_issue;
 const premiereNext=layered&&approved&&step?.action?.kind==='goto'&&step.action.value==='output';
 const canConfirm=!rework&&(ready||canBulk||premiereNext);
 const premiere=project().workflow_version===2;
 const confirmReason=rework?'待新版回传':storyboard&&pending?`还有 ${pending} 幕待审核`:premiereNext?'':reviewConfirmDisableReason(l,step,pending,blocked,approved,ready);
 const signoff=rework?'已退回重算，当前版本保留作对照。':approved?'整课已通过。':blocked.length?`有 ${blocked.length} 个时段需处理，修正后可通过整课。`:pending?(storyboard?`还有 ${pending} 幕待审核。逐幕通过后可确认整课。`:`还有 ${pending} 个时段待审核。可在卡片上逐段通过；门禁满足时可一次确认整课。`):ready?(layered?'所有画面已通过，可以确认整课设计稿。':premiere?'所有时段已通过，可以确认整课并导出 Premiere 时间线。':'所有时段已通过，可以确认整课并进入样片。'):step?.hint||'请先完成设计稿审核。';
 return `<section class="review-overview">
 <div class="review-heading"><div><h2>整课画面总览</h2><p>${layered?'本课合成图由独立文字、配图和包装图层组成。':'同一设计显示一张。默认按本项目样片生成。'}</p></div><div class="actions">${sessionFlow?'<label class="checkline"><input type="checkbox" data-layer-according-to-ppt '+(l.layered_session?.according_to_ppt?'checked':'')+'>根据 PPT 生成</label><button type="button" id="open-replacement-session">重新生成设计稿</button>':buttons(['design'])}<button type="button" ${sessionFlow?'hidden':''} data-sample-rebuild-lesson ${l.design_generation_issue||l.scenes.every(s=>s.locked)?'disabled':''}>按本项目样片重新设计</button><button type="button" class="primary" id="review-confirm-lesson" ${canConfirm?'':'disabled'} title="${esc(confirmReason)}">${premiereNext?'下一步 · 进入 Premiere 制作':approved?'整课已通过':layered?'确认整课设计稿':premiere?'确认整课并进入 Premiere 制作':'确认整课并进入样片'}</button></div></div>${sessionFlow?layerSessionMarkup(l.layered_session):''}
 <div class="review-requirements" aria-live="polite">${l.design_generation_issue?`<p><strong>生成设计稿</strong> · ${esc(l.design_generation_issue)} ${step?.action&&step.action.kind!=='review'?'<button type="button" id="review-generation-next">前往处理</button>':''}</p>`:''}<p><strong>整课审核</strong> · ${esc(signoff)}${blocked.length?` <button type="button" data-review-scene="${esc(blocked[0].id)}">打开首个问题时段</button>`:''}</p>
 <p class="muted" ${sessionFlow?'hidden':''}>整课修改意见见下方；需要跨课复用的条目可转成项目规则草稿。实验：<button type="button" class="review-experimental" data-skill-rebuild-lesson ${l.design_generation_issue||l.scenes.every(s=>s.locked)?'disabled':''}>技能重排整课（会偏离样片）</button></p></div>
 ${storyboard?storyboardCourseTools(l):reviewFeedbackMarkup()}
 <div class="review-filters"><nav aria-label="筛选审核状态">${filters.map(([key,label])=>`<button data-review-filter="${key}" aria-pressed="${v.filter===key}" class="${v.filter===key?'active':''}">${label}<span>${groups.filter(group=>reviewMember(group,{filter:key,search:''})).length}</span></button>`).join('')}</nav>
 <label>查找画面<input id="review-search" type="search" placeholder="标题或编号" value="${esc(v.search)}"></label></div>
 <p id="review-count" class="muted">${reviewCount(matched.length,groups.length,l.scenes.length)}</p>
 <div class="review-card-grid">${groups.map(group=>reviewCard(group,v)).join('')}</div>
 <div id="review-no-match" class="empty" ${matched.length?'hidden':''}>没有符合条件的画面。可清空查找或切换“全部”。</div>
 </section><details class="review-advanced"><summary>生成、教学理解与 AI 候选方案</summary>${prelude}</details>`;
}
design=function(){
 const v=workbenchCurrent(),legacy=document.createElement('div');legacy.innerHTML=oldWorkbenchDesign();const grid=legacy.querySelector('.design-grid');if(!grid)return legacy.innerHTML;
 const body=grid.lastElementChild;grid.remove();
 legacy.querySelector('#approve-design')?.remove();
 if(v.view==='overview')return reviewOverviewContent(legacy.innerHTML);
 const s=scene();if(!s)return reviewOverviewContent(legacy.innerHTML);
 const stage=document.createElement('section'),inspector=document.createElement('aside');
 stage.className='review-stage';stage.setAttribute('aria-label','当前设计稿与口播');
 inspector.className='review-inspector';inspector.setAttribute('aria-label','文字与对象属性');
 const oldInstruction=body.querySelector('#instruction')?.closest('label');
 if(oldInstruction){oldInstruction.nextElementSibling?.remove();oldInstruction.remove()}
 legacy.querySelector('#regenerate-scene')?.remove();
 legacy.querySelector('#approve-design')?.remove();
 const canvas=body.querySelector('#design-canvas'),label=body.querySelector('.canvas-label');stage.append(canvas,label);
 stage.insertAdjacentHTML('beforeend',reviewTranscriptPanel(s));
 const keep=[];
 for(const el of [...body.children]){
  if(el.matches('.background-selection,.paragraph-tools,.property'))keep.push(el);
  else if(!el.querySelector('summary')?.textContent.startsWith('本段实际口播'))stage.append(el);
 }
 const property=keep.find(el=>el.matches('.property')),paragraph=keep.find(el=>el.matches('.paragraph-tools')),background=keep.find(el=>el.matches('.background-selection'));
 if(property&&paragraph){property.append(paragraph);paragraph.querySelector('h3')?.remove();paragraph.open=true;}
 if(property){
  property.querySelector('h3').textContent='文字与对象属性';
  const fields=property.querySelector('.fields'),geometry=document.createElement('details');
  geometry.className='review-object-geometry';geometry.innerHTML='<summary>位置、大小与出字时间</summary>';
  geometry.append(fields);property.querySelector('#apply-object').closest('.actions').after(geometry);
  inspector.append(property);
 }
 if(background)inspector.append(background);
 inspector.insertAdjacentHTML('beforeend',reviewHistoryPanel(s));
 const context=`<div class="review-editor-heading"><div><button id="review-back">返回整课总览</button><span>${esc(s.id)} · ${reviewState(s)}</span></div><h2>${esc(s.plan.scene.title)}</h2><div class="review-skip"><button id="review-prev">上一画面</button><button id="review-next">下一画面</button></div></div>`;
 return `${context}<p class="review-editor-help">点击画面中的文字或图片，在属性栏编辑。按住 Shift／Ctrl 可多选。</p><div class="review-editor-grid">${stage.outerHTML}${inspector.outerHTML}<aside class="review-agent" aria-label="Agent 修改当前画面">${reviewLayoutPanel(s)}</aside></div>${reviewSceneStrip()}<details class="review-advanced"><summary>生成、教学理解与 AI 候选方案</summary>${legacy.innerHTML}</details>`;
};
function workbenchMount(){
 if(!project())return;const v=workbenchCurrent();document.body.dataset.workspaceTab=tab;document.body.dataset.reviewView=tab==='design'?v.view:'';
 let steps=$('workbench-steps');if(!steps){steps=document.createElement('div');steps.id='workbench-steps';$('project-work').insertBefore(steps,$('tab-content'))}steps.innerHTML=flowStepNav();
 document.querySelectorAll('[data-workbench-step]').forEach(b=>b.onclick=()=>flowGo(b.dataset.workbenchStep));
 flowMount();
 if(tab!=='design')return;
 document.querySelectorAll('[data-storyboard-rework]').forEach(button=>button.onclick=async()=>{
  const id=button.dataset.storyboardRework;
  const description=await ask(id?'这张画面需要怎么改？':'整课需要怎么改？');
  if(!description?.trim()||button.disabled)return;
  button.disabled=true;
  if(await act('rework_storyboard',{scene_id:id||null,description:description.trim(),expected_revision:project().revision,
      expected_design_signature:lesson().review_signature}))toast('已加入设计稿重算队列');
  else button.disabled=false;
 });
 document.querySelector('[data-storyboard-queue]')?.addEventListener('click',()=>flowGo('queue'));
 document.querySelectorAll('[data-cancel-storyboard-rework]').forEach(button=>button.onclick=async()=>{
  if(!confirm('取消本次退改？当前设计稿将恢复审核和手动调整。'))return;
  button.disabled=true;
  if(await act('cancel_storyboard_rework',{expected_revision:project().revision}))toast('本次退改已取消');
  else button.disabled=false;
 });
 $('review-back')?.addEventListener('click',workbenchOverview);
 document.querySelectorAll('[data-review-scene]').forEach(b=>b.onclick=()=>workbenchOpen(b.dataset.reviewScene));
 const jump=delta=>{const all=lesson().scenes,index=all.findIndex(s=>s.id===sid),s=all[index+delta];if(s)workbenchOpen(s.id)};
 if($('review-prev')){$('review-prev').disabled=lesson().scenes[0]?.id===sid;$('review-prev').onclick=()=>jump(-1)}
 if($('review-next')){$('review-next').disabled=lesson().scenes.at(-1)?.id===sid;$('review-next').onclick=()=>jump(1)}
 if($('review-generation-next'))$('review-generation-next').onclick=flowRun;
 if($('open-replacement-session'))$('open-replacement-session').onclick=async()=>{
  if(!confirm('重新生成设计稿？当前设计稿保留到新版回传。'))return;
  await prepareLayerSession(true);
 };
 const legacySession=document.querySelector('.review-overview [data-prepare-codex-workspace]');
 if(legacySession)legacySession.onclick=()=>openLegacyLayerSession(legacySession);
 document.querySelector('.review-overview [data-copy-layer-session]')?.addEventListener('click',async()=>{
  const session=lesson().layered_session;
  if(session)await navigator.clipboard.writeText(layerSessionPrompt(session));
  toast('课节会话指令已复制');
 });
 if($('review-confirm-lesson'))$('review-confirm-lesson').onclick=async()=>{
  const step=flowState()?.steps.design,action=step?.action;
  if(!action){toast(step?.hint||'当前还不能确认整课');return}
  if(action.kind==='goto'&&action.value==='output'){flowGo('output');return}
  if(action.kind==='approve_design'){
   if(!confirm(lesson().layered_design?'确认当前整课设计稿？':project().workflow_version===2?'确认整课设计稿，进入 Premiere 制作？':'确认整课设计稿并通过，进入样片制作？'))return;
   const owner=workbenchKey();
   if(await act('approve_design')&&owner===workbenchKey()&&tab==='design'&&flowOpen('output'))flowGo('output');
   return;
  }
  if(action.kind==='review'&&!lesson().layered_design?.storyboard_review){
   if(!confirm(lesson().layered_design?'确认整课全部画面已核对通过？':project().workflow_version===2?'确认通过所有待审画面并进入 Premiere 制作？':'确认通过整节课所有待审时段，并进入样片制作？系统会先检查每个时段的待处理问题与预检门禁。'))return;
   const owner=workbenchKey();
   if(await act('approve_all_scenes',{expected_revision:project().revision,expected_design_signature:lesson().review_signature})&&owner===workbenchKey()&&tab==='design'&&flowOpen('output'))flowGo('output');
   return;
  }
  toast(action.label?`请先「${action.label}」`:(step.hint||'请先完成预检或当前步骤要求'));
  if(action.kind==='goto')flowGo(action.value);
  else if(action.kind==='task'||action.kind==='focus'||action.kind==='review')flowRun();
 };
 async function queueSampleRebuild(sceneIds){
  const single=!!sceneIds;
  if(!confirm(single?'按本项目样片重做这张画面？会尽量拆成可编辑文字/对象，当前版保留在历史记录。':'按本项目样片重新设计整课未锁定画面？不是技能重排。当前版本会保留在历史记录。'))return;
  const options={rebuild_layout:true,rebuild_mode:'sample',expected_design_signature:lesson().review_signature};
  if(single)options.scene_ids=sceneIds;
  if(await act('task',{kind:'design',options}))toast('已加入制作队列（按本项目样片），可在「队列与费用」查看。');
 }
 async function queueSkillRebuild(sceneIds){
  const single=!!sceneIds;
  if(!confirm(single?'实验：用设计技能重排这张画面？会离开本项目样片风格，拆开 PPT/侧板硬贴。当前版保留在历史记录。':'实验：技能重排整课未锁定画面？会离开本项目样片风格。当前版本会保留在历史记录。'))return;
  const options={rebuild_layout:true,force_skill_layout:true,rebuild_mode:'skill',expected_design_signature:lesson().review_signature};
  if(single)options.scene_ids=sceneIds;
  if(await act('task',{kind:'design',options}))toast('已加入制作队列（实验技能重排），可在「队列与费用」查看。');
 }
 document.querySelectorAll('[data-sample-rebuild-lesson]').forEach(button=>button.onclick=async()=>{
  await queueSampleRebuild(null);
 });
 document.querySelectorAll('[data-skill-rebuild-lesson]').forEach(button=>button.onclick=async()=>{
  await queueSkillRebuild(null);
 });
 document.querySelectorAll('[data-sample-rebuild]').forEach(button=>button.onclick=async()=>{
  await queueSampleRebuild([button.dataset.sampleRebuild]);
 });
 document.querySelectorAll('[data-skill-rebuild]').forEach(button=>button.onclick=async()=>{
  await queueSkillRebuild([button.dataset.skillRebuild]);
 });
 document.querySelectorAll('[data-rebuild-design]').forEach(button=>button.onclick=async()=>{
  const single=button.dataset.rebuildDesign==='scene';
  await queueSampleRebuild(single?[sid]:null);
 });
 const groups=v.view==='overview'?reviewGroups(lesson().scenes):[];
 const grid=document.querySelector('.review-card-grid');
 if(grid)grid.onclick=async event=>{
  const sample=event.target.closest('[data-sample-rebuild]');
  if(sample){await queueSampleRebuild([sample.dataset.sampleRebuild]);return}
  const skill=event.target.closest('[data-skill-rebuild]');
  if(skill){await queueSkillRebuild([skill.dataset.skillRebuild]);return}
  const pass=event.target.closest('[data-approve-scene]'),merge=event.target.closest('[data-merge-design]');
  if(pass){
   const s=lesson().scenes.find(item=>item.id===pass.dataset.approveScene);
   pass.disabled=true;
   if(!await act('approve_scene',{scene_id:s.id,expected_revision:project().revision,expected_signature:s.review_signature}))pass.disabled=false;
  }
  if(merge){
   const group=groups.find(item=>item.id===merge.dataset.mergeDesign);
   if(!confirm(`将 ${group.scenes.length} 个时段统一使用 ${reviewTime(group.source)} 的画面？各时段和旧版本都会保留。`))return;
   merge.disabled=true;
   if(await act('merge_design_pages',{scene_ids:group.scenes.map(s=>s.id),expected_revision:project().revision}))toast('已合并画面，原时段保留。');
   else merge.disabled=false;
  }
 };
 const filter=()=>{
  const byId=new Map(groups.map(group=>[group.id,group]));
  let visible=0;
  document.querySelectorAll('[data-review-group]').forEach(el=>{
   const group=byId.get(el.dataset.reviewGroup),s=reviewMember(group,v);
   el.hidden=!s;if(!s)return;
   visible++;
   const open=el.querySelector('.review-card-button');
   if(open.dataset.reviewScene!==s.id)el.querySelector('.review-card-preview').innerHTML=reviewThumbnail(s,'card-'+group.id);
   open.dataset.reviewScene=s.id;
   el.querySelector('[data-review-primary-time]').textContent=reviewCardTime(group,s);
   el.querySelector('[data-review-primary-pass]').innerHTML=reviewPassButton(s);
   const badge=el.querySelector('.review-card-badge');
   const label=reviewSkillLabel(s);
   if(badge){if(label)badge.textContent=label;else badge.remove()}
   else if(label){const span=document.createElement('span');span.className='review-card-badge';span.textContent=label;el.querySelector('.review-card-open')?.before(span)}
   let sampleBtn=el.querySelector('[data-sample-rebuild]');
   if(reviewNeedsSampleRebuild(s)){
    if(!sampleBtn){sampleBtn=document.createElement('button');sampleBtn.type='button';el.querySelector('[data-review-primary-pass]')?.after(sampleBtn)}
    sampleBtn.dataset.sampleRebuild=s.id;
    sampleBtn.textContent=(s.plan.layout?.kind==='native_ppt_layout'&&!(s.plan.ppt_layout||{}).object_split)?'拆成可编辑文字':'按样片重做';
    if(lesson().design_rebuild_issue){sampleBtn.disabled=true;sampleBtn.title=lesson().design_rebuild_issue}else{sampleBtn.disabled=false;sampleBtn.removeAttribute('title')}
   }else if(sampleBtn)sampleBtn.remove();
   let skillBtn=el.querySelector('[data-skill-rebuild]');
   if(reviewNeedsSkillRebuild(s)){
    if(!skillBtn){skillBtn=document.createElement('button');skillBtn.type='button';skillBtn.className='review-experimental';(el.querySelector('[data-sample-rebuild]')||el.querySelector('[data-review-primary-pass]'))?.after(skillBtn)}
    skillBtn.dataset.skillRebuild=s.id;skillBtn.textContent='实验：技能重排';skillBtn.classList.add('review-experimental');
    if(lesson().design_rebuild_issue){skillBtn.disabled=true;skillBtn.title=lesson().design_rebuild_issue}else{skillBtn.disabled=false;skillBtn.removeAttribute('title')}
   }else if(skillBtn)skillBtn.remove();
  });
  $('review-count').textContent=reviewCount(visible,groups.length,lesson().scenes.length);
  $('review-no-match').hidden=visible>0;
  document.querySelectorAll('[data-review-filter]').forEach(b=>{b.classList.toggle('active',b.dataset.reviewFilter===v.filter);b.setAttribute('aria-pressed',String(b.dataset.reviewFilter===v.filter))});
  workbenchURL();
 };
 document.querySelectorAll('[data-review-filter]').forEach(b=>b.onclick=()=>{v.filter=b.dataset.reviewFilter;filter()});
 if($('review-search'))$('review-search').oninput=e=>{v.search=e.target.value;filter()};
 if(v.view==='overview'){for(const id of ['regenerate-scene','ai-content-current'])if($(id)){$(id).disabled=true;$(id).title='先打开一个画面精修，再对本段执行'}if(workbenchRestoreScroll){workbenchRestoreScroll=false;requestAnimationFrame(()=>{window.scrollTo(0,v.scroll||0);document.querySelector('.review-card.last-opened:not([hidden]) .review-card-button')?.focus({preventScroll:true})})}}
 else{
  const field=$('instruction'),apply=$('apply-instruction'),regenerate=$('regenerate-scene'),online=$('ai-instruction-preview');
  if(field){
   field.value=v.instruction?.[sid]??field.value;
   field.oninput=e=>{v.instruction[sid]=e.target.value;instructionPreviews.delete(selectionKey());updateInstructionPreview()};
   apply.textContent='理解并预览';
   const extras=$('review-layout-extras');
   if(online&&extras){extras.prepend(online);extras.closest('details').hidden=project().workflow_version===2;if(scene().locked)online.disabled=true;}
   if(scene().locked)$('record-instruction').disabled=true;
   const requestPreview=async redesign=>{
    if((redesign?regenerate:apply).disabled)return;
    const instruction=field.value.trim(),key=selectionKey();
    if(!instruction&&!redesign){$('review-layout-status').textContent='请先说出或写下这张画面的修改意见。';field.focus();return}
    $('review-layout-status').textContent='';
    const entry={};instructionPreviews.set(key,entry);updateInstructionPreview();
    const result=await act('task',{kind:'local_instruction',options:{scene_id:sid,instruction,redesign,selected_ids:selectedTextNodes().map(n=>n.id),expected_signature:scene().review_signature}},message=>{entry.error=message});
    if(result)entry.id=result.id;
    else if(!entry.error)entry.error='未能提交修改意见，请重试。';
    if(key===selectionKey()&&instructionPreviews.get(key)===entry)updateInstructionPreview();
   };
   apply.onclick=()=>requestPreview(false);
   if(regenerate)regenerate.onclick=()=>requestPreview(true);
   field.onkeydown=e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();apply.click();}};
   updateInstructionPreview();
  }
  const strip=document.querySelector('.review-filmstrip'),active=strip?.querySelector('button.active');if(strip&&active)strip.scrollLeft=active.offsetLeft-strip.offsetLeft-strip.clientWidth/2+active.clientWidth/2;
 }
}
render=function(){flowGuard();workbenchCurrent();oldWorkbenchRender();workbenchMount();if(project())workbenchURL()};
window.addEventListener('popstate',()=>{const q=new URL(location.href).searchParams;changeScope(q.get('project')||pid,q.get('lesson'));tab=productionTab(q.get('tab'));const v=workbenchReadURL();workbenchViews.set(workbenchKey(),v);workbenchScope=null;workbenchRestoreScroll=v.view==='overview';refresh().catch(e=>toast(e.message))});

function wireReviewHistory(){
 if(!$('design-canvas')||workbenchCurrent().view!=='detail')return;
 document.querySelectorAll('[data-history-index]').forEach(btn=>btn.onclick=()=>{
  if(scene().locked)return toast('画面已锁定，请先解锁');
  const index=+btn.dataset.historyIndex, hist=scene().history||[];
  if(index===hist.length)return toast('已是当前画面');
  act('restore_history',{scene_id:sid,index,expected_revision:project().revision});
 });
 if($('undo-scene-history'))$('undo-scene-history').onclick=()=>act('undo',{scene_id:sid});
}
const _prevWireParagraph=typeof wireParagraphEditor==='function'?wireParagraphEditor:null;
wireParagraphEditor=function(){if(_prevWireParagraph)_prevWireParagraph();wireReviewHistory()};
if(!window.__shijingHistoryKeys){
 window.__shijingHistoryKeys=true;
 document.addEventListener('keydown',e=>{
  if(!(e.ctrlKey||e.metaKey)||(e.key!=='z'&&e.key!=='Z'))return;
  if(e.target&&['INPUT','TEXTAREA','SELECT'].includes(e.target.tagName))return;
  if(tab!=='design'||!sid||!scene()||scene().locked)return;
  if(!(scene().history||[]).length)return;
  e.preventDefault();
  act('undo',{scene_id:sid});
 });
}

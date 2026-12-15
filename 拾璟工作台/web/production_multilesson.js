'use strict';

const batchLabels={inspect:'检查素材',documents:'读取文稿与 PPT',design:'生成设计稿',sample:'制作样片',
 full:'制作成片',export:'导出工程',premiere_produce:'生成 Premiere 工程与成片'};
const promotionLabels={scene:'仅本幕',lesson:'整课',project:'本项目',public_proposal:'提议加入公共库',ignore:'忽略'};
const batchViews=new Map();

function confirmRestoreImpact(impact){
 const lessons=impact.affected_lessons.map(l=>(l.change==='restored'?'当前无此课':l.name)+' → '+(l.target_name||'目标版本无此课')+
  '（输入版本 '+(l.current_input_version??'无')+' → '+(l.target_input_version??'无')+'）');
 const retained=impact.preserved_deliveries.map(a=>a.lesson_name_at_delivery+' · V'+a.version+' · '+a.download_basename);
 const message=['项目修订 '+impact.current_revision+' → '+impact.target_revision,'将回退的课节',...lessons,
  '继续保留下载的交付',...(retained.length?retained:['无'])].join('\n');
 if(impact.locked_scenes.length){
  alert(message+'\n请先解锁画面\n'+impact.locked_scenes.map(s=>s.name+' · '+s.scene_id).join('\n'));
  return false;
 }
 return confirm(message+'\n恢复将生成新修订，费用记录保留。确认恢复？');
}

function skeletonDecisionMarkup(s){
 const audit=s.plan.storyboard_p1||{},row=audit.planning||audit;
 const decision=s.plan.skeleton_decision||row.skeleton_decision||{};
 const selected=decision.selected_id||row.skeleton_id||s.plan.skeleton_id;
 const novel=decision.selected_source==='novel'||row.is_new_pattern||s.plan.is_new_pattern;
 const source={preferred:'本项目优先',project_approved:'项目批准',public_approved:'公共批准'};
 const skipped=(decision.not_selected_reasons||[]).map(item=>
  '<li>'+esc(item.skeleton_id)+' · '+esc(item.reason)+'</li>').join('');
 return `<section class="skeleton-decision"><h3>版式选择依据</h3>
 <p>推荐骨架 · ${esc(decision.recommended_id||'无')} ${esc(decision.recommended_reason||'旧稿未登记推荐理由')}</p>
 <p>实际选用 · ${esc(selected||(novel?'新创版式':'旧稿未登记'))} ${esc(source[decision.selected_source]||'')}</p>
 ${skipped?`<details><summary>未选原因</summary><ul>${skipped}</ul></details>`:''}
 ${novel?`<p>新创原因 · ${esc(decision.novel_reason||row.new_pattern_reason||'未登记')}</p>`:''}
 <h3>推广本次人工改动</h3><div class="actions">${Object.entries(promotionLabels).map(([scope,label])=>
  `<button type="button" data-promote="${scope}">${label}</button>`).join('')}</div></section>`;
}

function wireSkeletonDecision(content,s){
 const host=content.querySelector('.storyboard-inspector,.review-inspector');
 if(!host)return;
 host.insertAdjacentHTML('beforeend',skeletonDecisionMarkup(s));
 for(const button of host.querySelectorAll('[data-promote]'))button.onclick=async()=>{
  const scope=button.dataset.promote,revision=project().revision,token=scopeVersion;
  const summary=scope==='ignore'?'忽略本次改动':await ask('简述本次人工改动',s.edit_log?.at(-1)?.label||'');
  if(!summary?.trim()||token!==scopeVersion||scene()?.id!==s.id)return;
  const params={scene_id:s.id,scope,category:'layout',summary,note:'',expected_revision:revision};
  const preview=await act('promote_manual_rule',{...params,preview:true});
  if(!preview||token!==scopeVersion||scene()?.id!==s.id)return;
  if(preview.requires_confirmation&&!confirm([promotionLabels[scope],summary,
    scope==='public_proposal'?'仅提交待审核提议，公共库保持不变。':'涉及 '+preview.affected_scenes.length+' 幕',
    ...preview.affected_lessons.map(l=>l.name),'确认记录本次决定？'].join('\n')))return;
  if(await act('promote_manual_rule',{...params,confirmed:true}))toast('已记录 · '+promotionLabels[scope]);
 };
}

function retainedDownloads(rows){
 if(!rows?.length)return '';
 return '<h3>恢复后保留的较新交付</h3>'+rows.map(a=>{
  const roles={prproj:a.pr_project,mp4:a.kind==='premiere_video'?a:a.movie,srt:a.subtitle_file,
   structure_report:a.structure_report,movie_report:a.movie_failure_report||a.movie?.report,approved_timeline:a.approved_timeline};
  return '<div class="actions">'+Object.entries(roles).filter(([,r])=>r?.path_url).map(([key,r])=>{
   const name=a.download_files[key].filename;
   return `<a download="${esc(name)}" href="${esc(downloadHref(r.path_url,name))}">${esc(name)}</a>`;
  }).join('')+'</div>';
 }).join('');
}

function multilessonMarkup(rows,view,retained){
 const status={ready:'已就绪',needs_confirm:'待确认',blocked:'缺项阻断'};
 return `<details id="multilesson-board" class="panel" ${view.open?'open':''}><summary>多课看板 · ${rows.length} 课</summary>
 <div class="actions"><label>批量处理 <select id="batch-kind">${Object.entries(batchLabels).map(([key,label])=>
  `<option value="${key}" ${key===view.kind?'selected':''}>${label}</option>`).join('')}</select></label>
 <button type="button" id="batch-start">逐课检查并入队</button></div>
 <div class="table-scroll"><table><thead><tr><th>课节</th><th>阶段</th><th>开工预检</th><th>待处理事项</th><th>交付</th><th>下一步</th><th>按课回执</th></tr></thead>
 <tbody>${rows.map(r=>{
  const receipt=view.receipts.get(r.lesson_id);
  const pending=r.pending_items.map(i=>esc(i.label)).join('、');
  return `<tr><th scope="row">${esc(r.name)}</th><td>${esc(r.stage_label)}</td>
  <td data-readiness="${r.preflight_status}">${status[r.preflight_status]}</td>
  <td>${pending||'无'}</td><td>${r.delivery_count} 版</td>
  <td><button type="button" data-board-lesson="${esc(r.lesson_id)}">${esc(r.next_action.label||'查看课节')}</button></td>
  <td>${esc(r.active_job?.message||receipt?.message||'—')}
  ${receipt?.retry&&!r.active_job?`<button type="button" data-board-retry="${esc(r.lesson_id)}">单课重试</button>`:''}</td></tr>`;
 }).join('')}</tbody></table></div>${retainedDownloads(retained)}</details>`;
}

function renderMultilessonBoard(d){
 const root=$('multilesson-root');
 if(!root)return;
 const view=batchViews.get(d.id)||{kind:'inspect',open:false,receipts:new Map()};
 batchViews.set(d.id,view);
 const rows=d.multilesson_board||[];
 for(const [key,receipt] of view.receipts){
  const job=state.jobs.find(j=>j.id===receipt.job);
  if(job){
   receipt.retry=['failed','blocked','interrupted','cancelled'].includes(job.status);
   receipt.message=job.error||job.message||statuses[job.status];
  }
 }
 root.innerHTML=multilessonMarkup(rows,view,d.retained_deliveries);
 $('multilesson-board').ontoggle=e=>view.open=e.target.open;
 $('batch-kind').onchange=e=>view.kind=e.target.value;
 for(const b of root.querySelectorAll('[data-board-lesson]'))b.onclick=()=>{
  const id=b.dataset.boardLesson,next=rows.find(r=>r.lesson_id===id).next_action;
  changeScope(pid,id);
  pickLessonStage=false;
  tab=productionTab(next.kind==='goto'?next.value:next.tab);
  view.open=false;
  refresh().catch(e=>toast(e.message));
 };
 async function submit(kind,ids){
  const options={},token=scopeVersion;
  if(kind==='premiere_produce'){
   const fps=await ask('确认所选 '+ids.length+' 课本次生成工程的帧率（25 或 30 fps）');
   if(fps===null||token!==scopeVersion)return;
   if(!['25','30'].includes(fps))return toast('请选择 25 或 30 fps');
   Object.assign(options,{fps:+fps,fps_confirmed:true});
  }
  const result=await act('batch',{kind,isolate_lessons:true,lesson_ids:ids,options});
  if(!result||token!==scopeVersion)return;
  for(const j of result.queued)view.receipts.set(j.lesson_id,{kind,job:j.id,message:'已入队'});
  for(const r of result.skipped)view.receipts.set(r.lesson_id,{kind,message:r.reason,retry:true});
  view.open=true;
  renderMultilessonBoard(project());
 }
 $('batch-start').onclick=()=>submit(view.kind,rows.map(r=>r.lesson_id));
 for(const b of root.querySelectorAll('[data-board-retry]'))b.onclick=()=>{
  const id=b.dataset.boardRetry;
  return submit(view.receipts.get(id).kind,[id]);
 };
}

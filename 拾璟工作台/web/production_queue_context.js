'use strict';
function queueTaskContext(j){const id=j.scene_id||(j.options?.scene_ids?.length===1?j.options.scene_ids[0]:j.options?.scene_id);const name=j.scene_title||j.scene_titles?.[id];const last=!id&&j.last_scene_id;const path=(j.execution_path||[]).filter(x=>typeof x==='string').map(esc).join(' → ');return `<p class="queue-owner"><strong>${esc(j.project_name||j.project_id)}</strong> ／ ${esc(j.lesson_name||'项目公共任务')}</p>${path?`<p class="queue-source">实际路径：${path}</p>`:''}${id?`<p class="queue-scene">${j.status==='running'?'当前画面':j.status==='queued'?'待处理画面':'任务画面'}：<strong>${esc(id)}</strong>${name?' · '+esc(name):''}</p>`:last?`<p class="muted">最后处理画面：${esc(j.last_scene_id)}${j.last_scene_title?' · '+esc(j.last_scene_title):''}</p>`:'<p class="muted">课节／项目整体步骤，尚未进入具体画面</p>'}`}
function queueTaskProgress(j){
 const step=j.stage_progress;
 const running=j.status==='running'&&j.phase!=='waiting_resource';
 if(!step&&!running)return '';
 const amount=step?`${step.completed} / ${step.total} ${esc(step.unit)}`:'处理中';
 const value=step?`max="${step.total}" value="${step.completed}"`:'';
 return `<div class="queue-progress"><p><span>本阶段进度</span><strong>${amount}</strong></p><progress aria-label="本阶段进度" ${value}></progress></div>`;
}
function queueActiveOverview(){const running=visibleQueueJobs().filter(j=>j.status==='running');return `<div class="queue-active-summary"><h3>当前正在处理 · 本项目</h3>${running.map(j=>`<div>${queueTaskContext(j)}<p>${esc(kinds[j.kind]||j.kind)} · ${esc(j.message||'正在准备')}</p>${queueTaskProgress(j)}</div>`).join('')||'<p class="muted">本项目没有正在运行的任务。</p>'}</div>`}
function codexSessionQueue(){
 const rows=state.session_tasks||[];
 const entry=row=>`<li class="workflow-session-row">
  <div><strong>${esc(row.kind==='design_session'?'设计稿会话':'Premiere 修改会话')}</strong><p>${esc(row.lesson_name)}</p></div>
  <div><span class="session-stage">${esc(row.label)}</span>${row.detail?`<p class="issues">${esc(row.detail)}</p>`:''}</div>
  <button type="button" data-session-lesson="${esc(row.lesson_id)}" data-session-route="${esc(row.route)}">查看课节</button></li>`;
 const active=rows.filter(row=>!['done','cancelled'].includes(row.stage));
 const history=rows.filter(row=>['done','cancelled'].includes(row.stage));
 return `<section class="panel" id="codex-sessions"><h2>课节 Agent 会话</h2>
   ${active.length?`<ul class="workflow-session-list">${active.map(entry).join('')}</ul>`:'<p class="muted">暂无等待处理的课节会话。</p>'}
   ${history.length?`<details><summary>已回传与已结束（${history.length}）</summary><ul class="workflow-session-list">${history.map(entry).join('')}</ul></details>`:''}</section>`;
}
function wireSessionQueue(){
 const panel=$('codex-sessions');
 if(!panel)return;
 panel.onclick=event=>{
  const button=event.target.closest('[data-session-lesson]');
  if(!button)return;
  const target=project().lessons.find(item=>item.id===button.dataset.sessionLesson);
  if(!target)return;
  if(lid!==target.id)changeScope(pid,target.id);
  tab=target.workflow?.steps[button.dataset.sessionRoute]?.open?button.dataset.sessionRoute:'materials';
  workbenchCurrent();workbenchURL(true);render();
  if(tab==='cuts')flowFocus('workflow-rough-audio');
  if(tab==='output')$('premiere-feedback-form')?.closest('.panel').scrollIntoView({block:'start'});
 };
}
function visibleQueueJobs(){return state.jobs.filter(j=>j.project_id===pid&&!j.superseded_by)}
function historicalQueueJobs(){return state.jobs.filter(j=>j.project_id===pid&&j.superseded_by)}
function supersededQueueHistory(){
 const rows=historicalQueueJobs();
 return rows.length?'<details class="panel"><summary>已被替代的任务（'+rows.length+'）</summary>'+
  rows.map(j=>'<div class="queue-row"><div><strong>'+esc(kinds[j.kind]||j.kind)+'</strong><p>已被新版替代</p></div><div>'+
  queueTaskContext(j)+(j.kind==='storyboard'&&['failed','blocked','interrupted','budget_paused','needs_fallback_confirm'].includes(j.status)?'<p>'+esc(storyboardFailureGuidance(j).summary)+'</p>':
   '<p>'+esc(j.error||j.message||'已保留历史记录')+'</p>')+
   (j.kind==='storyboard'&&['failed','blocked','interrupted','budget_paused','needs_fallback_confirm'].includes(j.status)?'<button type="button" data-guidance-target="'+storyboardFailureGuidance(j).action_target+'">'+esc(storyboardFailureGuidance(j).action_label)+'</button>':'')+
   '</div></div>').join('')+'</details>':'';
}

'use strict';
// Drafts live only in this page's memory. Never persist an API key in browser storage.
const queueSettingsDrafts=new Map(),queueSettingsViews=new Map(),queueSettingsMessages=new Map(),queueSettingsBusy=new Set();
const queueSettingsGroups={
 provider:['provider-kind','provider-format','provider-model','provider-endpoint','provider-key','price-in','price-out','price-cached','price-image'],
 stages:['ai-stage-content','ai-stage-layout','ai-stage-instruction','ai-stage-sample','ai-single-cap'],
 budgets:['project-budget','lesson-budget'],
 request:['online-prompt','online-cap']
};
function queueSettingsScope(){return [pid,lid].join(':')}
function sharedQueueGroup(group){return group==='provider'||group==='stages'}
function queueSettingsGroupScope(group){return sharedQueueGroup(group)?'workbench-ai':queueSettingsScope()}
function queueSettingsBaseline(d,group,lessonId=lid){
 if(group==='provider')return JSON.stringify(d.providers||{});
 if(group==='stages')return JSON.stringify(d.production_ai||{});
 if(group==='budgets')return JSON.stringify([d.budget,d.lessons.find(l=>l.id===lessonId)?.budget]);
 return '';
}
function rememberQueueSettings(group){
 const scope=queueSettingsGroupScope(group),drafts=queueSettingsDrafts.get(scope)||{},previous=drafts[group];
 const values={};for(const id of queueSettingsGroups[group]){const e=$(id);if(e)values[id]=e.type==='checkbox'?e.checked:e.value}
 drafts[group]={values,baseline:previous?.baseline??queueSettingsBaseline(project(),group)};
 queueSettingsDrafts.set(scope,drafts);queueSettingsMessages.delete(scope+':'+group);updateQueueSettingsStatus(group);
}
function hasQueueSettingsDraft(){
 const root=$('queue-settings-root');if(!root)return false;
 return [root.dataset.queueScope,'workbench-ai'].some(scope=>Object.keys(queueSettingsDrafts.get(scope)||{}).length>0||[...queueSettingsBusy].some(k=>k.startsWith(scope+':')));
}
function rememberQueueSettingsView(){
 const root=$('queue-settings-root');if(!root)return;const scope=root.dataset.queueScope;
 const view=queueSettingsViews.get(scope)||{};view.open=$('provider-details')?.open;view.kind=$('provider-kind')?.value;queueSettingsViews.set(scope,view);
}
function refreshQueueTasksWhileEditing(){
 const panel=$('queue-jobs-panel');if(!panel)return;
 const holder=document.createElement('div');holder.innerHTML=queue();const next=holder.querySelector('#queue-jobs-panel');panel.replaceWith(next);
 next.querySelectorAll('[data-job]').forEach(button=>button.onclick=()=>act('job',{job_id:button.dataset.job,operation:button.dataset.op}));
 wireGuidanceLinks(next);
 if($('restore-version'))$('restore-version').onclick=async()=>{const value=await ask('恢复哪个项目版本（恢复形成新版本，费用记录保留）');if(value)act('restore_version',{revision:+value})};
}
function updateQueueSettingsStatus(group){
 const scope=queueSettingsGroupScope(group),message=$('queue-settings-status-'+group);if(!message)return;
 const dirty=!!queueSettingsDrafts.get(scope)?.[group],busy=queueSettingsBusy.has(scope+':'+group),saved=queueSettingsMessages.get(scope+':'+group);
 message.textContent=busy?'正在保存…':saved?.text||(dirty?'有未保存的修改，自动更新不会覆盖这些内容。':'已显示本机保存的设置。');
 message.classList.toggle('settings-error',saved?.error===true);
 const id={provider:'save-provider',stages:'save-production-ai',budgets:'save-budgets'}[group];if($(id))$(id).disabled=busy;
 if(group==='provider')for(const id of ['ai-deepseek-preset','ai-bailian-preset','edit-saved-provider'])if($(id))$(id).disabled=busy;
 for(const field of queueSettingsGroups[group]){const e=$(field);if(e)e.disabled=busy||(field==='provider-format'&&$('provider-kind')?.value!=='text')}
 const discard=$('discard-settings-'+group);if(discard)discard.hidden=!dirty||busy;
}
function restoreQueueSettings(){
 if(!$('queue-settings-root'))return;const scope=queueSettingsScope();$('queue-settings-root').dataset.queueScope=scope;
 const view=queueSettingsViews.get(scope),drafts={...queueSettingsDrafts.get(scope),...queueSettingsDrafts.get('workbench-ai')};
 if(view?.open!==undefined&&$('provider-details'))$('provider-details').open=view.open;
 for(const draft of Object.values(drafts))for(const [id,value] of Object.entries(draft.values)){const e=$(id);if(e){if(e.type==='checkbox')e.checked=value;else e.value=value}}
 if($('provider-format'))$('provider-format').disabled=$('provider-kind').value!=='text';
 for(const [group,ids] of Object.entries(queueSettingsGroups)){
  for(const id of ids){const e=$(id);if(!e)continue;for(const event of ['input','change'])e.addEventListener(event,()=>rememberQueueSettings(group))}
  if(!$('queue-settings-status-'+group)){
   const button=$({provider:'save-provider',stages:'save-production-ai',budgets:'save-budgets',request:'run-online'}[group]);
   if(button)button.closest('.actions').insertAdjacentHTML('afterend',`<div class="settings-feedback"><p id="queue-settings-status-${group}" role="status" aria-live="polite"></p><button type="button" id="discard-settings-${group}" hidden>放弃本组未保存修改</button></div>`);
  }
  const discard=$('discard-settings-'+group);if(discard)discard.onclick=async()=>{const groupScope=queueSettingsGroupScope(group),values=queueSettingsDrafts.get(groupScope)||{};delete values[group];queueSettingsMessages.delete(groupScope+':'+group);await refresh()};
  updateQueueSettingsStatus(group);
 }
 if($('provider-details'))$('provider-details').ontoggle=()=>rememberQueueSettingsView();
 if($('provider-kind'))$('provider-kind').addEventListener('change',()=>{const v=queueSettingsViews.get(scope)||{};v.kind=$('provider-kind').value;queueSettingsViews.set(scope,v)});
 if($('save-budgets'))$('save-budgets').onclick=()=>saveQueueSettings('settings',{budget:$('project-budget').value,lesson_budget:$('lesson-budget').value},'budgets');
}
async function saveQueueSettings(action,payload,group){
 const shared=sharedQueueGroup(group),scope=queueSettingsGroupScope(group),key=scope+':'+group,currentPid=pid,currentLid=lid;
 if(queueSettingsBusy.has(key))return null;
 rememberQueueSettings(group);const baseline=queueSettingsDrafts.get(scope)[group].baseline;
 queueSettingsBusy.add(key);updateQueueSettingsStatus(group);
 try{
  const latest=await api('/api/production-state?project='+currentPid);
  if(!shared&&(pid!==currentPid||lid!==currentLid))throw Error('当前项目或课节已切换，请回原项目保存');
  if(queueSettingsBaseline(latest.project,group,currentLid)!==baseline)throw Error('另一处已修改本组设置。你的输入已保留，请先放弃本组草稿以查看最新保存值，再决定修改。');
  const guard=shared?{expected_online_ai_revision:latest.online_ai_revision}:{expected_revision:latest.project.revision};
  const result=await api('/api/production',{action,project_id:currentPid,lesson_id:currentLid,...payload,...guard});
  const drafts=queueSettingsDrafts.get(scope)||{};delete drafts[group];
  queueSettingsMessages.set(key,{text:'已保存 · '+new Date().toLocaleTimeString()});
  await refresh();toast('已保存，当前页面可继续查看和修改。');return result;
 }catch(e){queueSettingsMessages.set(key,{text:e.message+'；未保存内容仍保留。',error:true});toast(e.message);return null}
 finally{queueSettingsBusy.delete(key);if(queueSettingsGroupScope(group)===scope)updateQueueSettingsStatus(group)}
}
window.addEventListener('beforeunload',event=>{if([...queueSettingsDrafts.values()].some(groups=>Object.keys(groups).length)){event.preventDefault();event.returnValue=''}});

'use strict';

const flowStages=[['materials','素材准备'],['cuts','剪辑与文稿'],['design','设计稿审核'],['output','制作与导出']];
const flowNames=Object.fromEntries(flowStages);
let flowRedirect=null,flowSending=null;

function flowState(){return lesson()?.workflow}
function flowPanelStep(){
 const steps=flowState()?.steps;
 if(tab!=='project_rules')return steps?.[tab];
 const step=steps?.cuts;
 if(!step)return null;
 if(project().workflow_version===2)return null;
 if(!step.open)return {...step,hint:'完成素材准备、主收音与粗剪后，即可在这里生成设计稿。',action:{kind:'goto',value:'materials',label:'返回素材准备'}};
 const action=step.action,d=project(),l=lesson();
 if(action?.value==='style'||(action?.kind==='goto'&&action.value==='project_rules'&&!d.typography?.confirmed&&d.sample_rules_review?.ready)){
  const roles=d.typography?.roles||{};
  const missing=[['side.title','侧板标题'],['side.body','侧板正文'],['full.title','全屏标题'],['full.body','全屏正文']]
   .filter(([key])=>!Number.isFinite(roles[key])).map(([,label])=>label);
  const hint=missing.length?'尚缺 '+missing.join('、')+'字号。可重新分析更清晰的样片，或按样片实测值补充。':'请核对并保存本项目样片字号。';
  return {...step,status:'待补项目字号',hint,action:{kind:'focus',value:'project-typography-editor',label:'查看并校正字号'}};
 }
 if(action?.kind==='goto'&&action.value==='project_rules'){
  const sample=d.sample_rules_review;
  const target=!sample?.ready?'sample-rule-review':!sample?.visual_ready?'sample-visual-profile':'design-preflight';
  const label=target==='sample-rule-review'?'查看样片分析':target==='sample-visual-profile'?'核对标题样式与正文区域':'查看本课预检';
  return {...step,action:{kind:'focus',value:target,label}};
 }
 if(action?.kind==='focus')return {...step,action:{kind:'goto',value:'cuts',label:'返回剪辑与文稿'}};
 return step;
}
function flowOpen(key){return !flowNames[key]||key==='materials'||!!flowState()?.steps[key]?.open}
function flowGuard(){
 if(!project()||flowOpen(tab))return;
 const previous=flowStages.slice(0,flowStages.findIndex(([key])=>key===tab)).reverse().find(([key])=>flowOpen(key));
 const fallback=previous?.[0]||'materials';
 flowRedirect={lesson:lid,from:tab,to:fallback};tab=fallback;
}
function flowGo(key){
 if(!flowOpen(key)){
  const step=flowState()?.steps[key];
  toast(step?.hint||step?.status||((flowNames[key]||'该步骤')+'尚未开放'));
  return;
 }
 flowRedirect=null;
 if(tab!==key){tab=key;workbenchURL(true);render();window.scrollTo(0,0)}
}
function flowStepNav(){
 const steps=flowState()?.steps;
 if(!steps)return '';
 return `<nav aria-label="制作流程" class="workbench-steps">${flowStages.map(([key,name],i)=>`<button type="button" data-workbench-step="${key}" class="${tab===key?'active':''}" ${tab===key?'aria-current="step"':''} ${steps[key].open?'':'disabled'}><span class="step-number">${i+1}</span><span><strong>${name}</strong><small>${esc(steps[key].status)}</small></span></button>`).join('')}</nav>`;
}
function flowTask(action){
 if(action?.kind!=='task')return null;
 return (state?.jobs||[]).find(j=>j.project_id===pid&&(action.value==='sample_rules'?j.lesson_id==null:j.lesson_id===lid)&&j.kind===action.value&&['queued','running','waiting_resource'].includes(j.status));
}
function flowPanelHTML(step){
 const action=step.action,job=flowTask(action),sending=flowSending===workbenchKey()+':'+tab;
 const checks=flowState().checklist;
 const badge=(name,ok,extra)=>`<span class="flow-check ${ok?'is-ready':'is-missing'}">${ok?'✓':'待补'} ${name}${extra?`：${esc(extra)}`:''}</span>`;
 const missing=tab==='materials'?`<div class="flow-checks">${checks.namebar?badge('讲师与人名条',true):'<span class="flow-check">讲师与人名条可稍后补充</span>'}${badge('项目公共素材',!checks.missing_shared.length,checks.missing_shared.join('、'))}${badge('本课正机位',checks.main)}</div>`:'';
 const redirect=flowRedirect?.lesson===lid&&flowRedirect.to===tab?`<p class="flow-redirect">${flowNames[flowRedirect.from]}尚未开放，已返回${flowNames[tab]}。</p>`:'';
 return `${redirect}<div class="flow-summary"><div><strong>${esc(step.status)}</strong><p>${esc(step.hint)}</p></div><div class="flow-actions">${job?`<span role="status">${esc(statuses[job.status])} · ${esc(job.message||kinds[job.kind])}</span><button type="button" data-flow-queue>查看队列</button>`:action?`<button type="button" class="primary" data-flow-action ${sending?'disabled':''}>${sending?'正在提交…':esc(action.label)}</button>`:''}${!job&&step.sample_id&&!step.sample_approved?'<button type="button" data-flow-sample>播放样片</button>':''}</div></div>${job?queueTaskProgress(job):''}${missing}`;
}
function flowFocus(id,play=false){
 const el=$(id);if(!el)return;
 if(el instanceof HTMLDetailsElement)el.open=true;
 el.scrollIntoView({block:'center',behavior:'smooth'});
 if(el.matches('input,button'))el.focus({preventScroll:true});
 if(play)el.querySelector('video')?.play().catch(()=>{});
}
async function flowRun(){
 const step=flowPanelStep(),action=step?.action;
 if(!action||(!step.open&&tab!=='project_rules')||flowTask(action)||flowSending)return;
 if(action.kind==='goto'){
  flowGo(productionTab(action.value));
  if(action.value==='style')flowFocus('project-typography-editor');
  if(action.value==='project_rules'&&lesson()?.design_preflight&&!lesson().preflight_ready)flowFocus('design-preflight');
  else if(action.value==='project_rules'&&action.label.includes('样片'))flowFocus('sample-rule-review');
  return;
 }
 if(action.kind==='focus')return flowFocus(action.value);
 if(action.kind==='review'){
  const v=workbenchCurrent();v.filter='pending';v.search='';v.view='overview';render();flowFocus('review-count');return;
 }
 const owner=workbenchKey(),section=tab;
 flowSending=owner+':'+section;refreshWorkflowPanel();
 try{
  if(action.kind==='task'){
   const options=action.value==='premiere_produce'?await confirmPremiereDelivery():undefined;
   if(action.value==='premiere_produce'&&(!options||owner!==workbenchKey()||tab!==section))return;
   await act('workflow_task',{step:section==='project_rules'?'cuts':section,kind:action.value,options});
  }
  if(action.kind==='start'&&await act('workflow_start',{expected_revision:project().revision})&&owner===workbenchKey()&&tab===section)flowGo('cuts');
  if(action.kind==='approve_design'&&await act('approve_design')&&owner===workbenchKey()&&tab===section&&flowOpen('output'))flowGo('output');
  if(action.kind==='approve_sample')await act('approve_sample',{artifact_id:action.value});
 }finally{flowSending=null;refreshWorkflowPanel()}
}
function refreshWorkflowPanel(){
 refreshRoughDesignAction();
 const panel=$('workflow-panel'),step=flowPanelStep();
 if(!panel||!step)return;
 const html=flowPanelHTML(step);
 if(panel.flowHTML!==html){panel.flowHTML=html;panel.innerHTML=html;panel.querySelector('[data-flow-action]')?.addEventListener('click',flowRun);panel.querySelector('[data-flow-queue]')?.addEventListener('click',()=>flowGo('queue'));panel.querySelector('[data-flow-sample]')?.addEventListener('click',()=>flowFocus('workflow-artifact-'+step.sample_id,true))}
 const bottom=$('workflow-materials-next');
 if(bottom){bottom.hidden=!step.action;bottom.disabled=!!flowSending;bottom.textContent=step.action?.label||''}
}
function flowMount(){
 for(const b of document.querySelectorAll('[data-tab]')){
  if(b.dataset.tab==='output')b.textContent=project().workflow_version===2?'Premiere 制作':'样片与导出';
  const key=b.dataset.tab;b.disabled=!flowOpen(key);b.title=b.disabled?(flowState()?.steps[key]?.hint||'完成上一步后开放'):'';b.onclick=()=>flowGo(key);
 }
 $('workflow-panel')?.remove();
 if(!flowPanelStep())return;
 const panel=document.createElement('section');panel.id='workflow-panel';panel.className='workflow-panel';panel.setAttribute('aria-label','当前步骤');$('tab-content').before(panel);
 $('workflow-materials-next')?.addEventListener('click',flowRun);
 refreshWorkflowPanel();
}

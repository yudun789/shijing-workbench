'use strict';
const backgroundRoles=['side','full','person_background'];
function backgroundCount(role){return (project()?.background_options?.[role]||[]).length}
function backgroundSelectionPanel(){
 const s=scene();if(!s)return '';const active=s.plan.mode==='full'?['full']:s.plan.mode==='side'?['person_background','side']:['person_background'];
 return `<section class="panel background-selection"><h3>本画面底板款式</h3><p class="muted">系统按文件名用途与本段内容匹配选择；信息不足时延续默认款。人工选择优先保留，切换只让本画面重新待审，可撤销。</p>${active.map(role=>{const rows=project().background_options?.[role]||[],choice=s.plan.background_choices?.[role],current=rows.find(a=>a.id===choice?.asset_id);return `<div class="background-role"><label for="background-choice-${role}">${esc(roles[role])}<select id="background-choice-${role}" ${s.locked?'disabled':''}>${choice&&!current?`<option value="" selected disabled>${esc(choice.name)}（已移出，当前仍保留）</option>`:''}${rows.map((a,i)=>`<option value="${esc(a.id)}" ${choice?choice.asset_id===a.id?'selected':'':i===0?'selected':''}>${esc(a.display_name)}</option>`).join('')}</select></label><p class="muted">${choice?esc((choice.source==='manual'?'人工选择：':'自动选择：')+(current?.display_name||choice.name)+' · '+choice.reason):'沿用当前项目默认底板'}</p><button data-apply-background="${role}" ${s.locked||!rows.length?'disabled':''}>应用到本画面</button></div>`}).join('')}</section>`
}
function wireBackgroundVariants(){
 document.querySelectorAll('[data-apply-background]').forEach(button=>button.onclick=async()=>{
  const role=button.dataset.applyBackground;if(!$('background-choice-'+role).value)return toast('请先选择一款仍在候选库中的底板');button.disabled=true;button.textContent='正在更新预览…';
  const result=await act('background_choice',{scene_id:sid,role,asset_id:$('background-choice-'+role).value,expected_signature:scene().review_signature,expected_revision:project().revision});
  if(result)toast('已切换本画面底板；人工选择会保留，可撤销。');else{button.disabled=false;button.textContent='应用到本画面'}
 });
}

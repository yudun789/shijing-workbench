'use strict';
const projectRuleKinds={title_gap:'标题与正文最小间距',letter_spacing:'正文字间距',line_height:'正文行距',paragraph_gap:'正文段间距',text_align:'正文对齐'};
let projectRuleView={project:null,ruleId:null,form:null,preview:null,busy:false};
function initProjectRules(){if(projectRuleView.project!==pid)projectRuleView={project:pid,ruleId:null,form:null,preview:null,busy:false};if(!projectRuleView.form)projectRuleView.form={description:'',kind:'title_gap',scope:'project',modes:['side','full'],values:{side:80,full:80},lesson_id:lid,scene_id:sid};return projectRuleView}
function projectRuleSummary(s){const names={left:'左对齐',center:'居中',right:'右对齐'};return projectRuleKinds[s.kind]+'：'+s.modes.map(m=>(m==='side'?'侧板 ':'全屏 ')+(s.kind==='text_align'?names[s.values[m]]:s.values[m]+(s.kind==='line_height'?'倍':'像素'))).join('；')}
function projectRuleScope(s){const l=project()?.lessons.find(x=>x.id===s.lesson_id);return s.scope==='project'?'整个项目':s.scope==='lesson'?(l?.name||'本课'):(l?.name||'本课')+' · '+s.scene_id}
function projectRules(){const v=initProjectRules(),f=v.form,align=f.kind==='text_align',lessonForScope=project().lessons.find(l=>l.id===(f.lesson_id||lid));const agent=project().workflow_version===2;return `${stingerPacingCard(project())}${agent?agentSampleRulesMarkup():visualRepairMarkup()+designPreflightMarkup()+sampleRulesMarkup()+typographyEditor()+sampleVisualMarkup()}${typeof regionReview==='function'?regionReview(project()):''}${projectFeedbackMarkup()}<section class="panel project-rule-editor"><p class="eyebrow">项目排版规则</p><h2>把一次要求保存为持续遵守的规则</h2><p class="muted">想让多张画面遵守同一条排版要求时再填写。先保存草稿，批量预览后选择画面应用。保存草稿不会修改设计稿。</p><label>用一句话描述要求<textarea id="project-rule-description" rows="2" placeholder="例如：标题与正文的间距增大一点">${esc(f.description)}</textarea></label><div class="actions"><button id="project-rule-interpret">把描述整理为下面的规则</button><button id="project-rule-new">新建另一条规则</button></div><p id="project-rule-explanation" class="muted"></p><div class="fields"><label>规则类型<select id="project-rule-kind">${Object.entries(projectRuleKinds).map(([k,n])=>`<option value="${k}" ${f.kind===k?'selected':''}>${n}</option>`).join('')}</select></label><label>作用范围<select id="project-rule-scope">${[['project','整个项目'],['lesson','指定课节'],['scene','指定画面']].map(([k,n])=>`<option value="${k}" ${f.scope===k?'selected':''}>${n}</option>`).join('')}</select></label>${f.scope!=='project'?`<label>课节<select id="project-rule-lesson">${project().lessons.map(l=>`<option value="${l.id}" ${lessonForScope?.id===l.id?'selected':''}>${esc(l.name)}</option>`).join('')}</select></label>`:''}${f.scope==='scene'?`<label>画面<select id="project-rule-scene">${(lessonForScope?.scenes||[]).map(s=>`<option value="${s.id}" ${f.scene_id===s.id?'selected':''}>${esc(s.id+' · '+s.plan.scene.title)}</option>`).join('')}</select></label>`:''}${['side','full'].map(m=>`<div><label class="checkline"><input type="checkbox" id="project-rule-mode-${m}" ${f.modes.includes(m)?'checked':''}>用于${m==='side'?'侧板':'全屏'}</label><label>${m==='side'?'侧板':'全屏'}${align?'对齐方式':f.kind==='line_height'?'行距（倍）':'数值（像素）'}${align?`<select id="project-rule-value-${m}">${[['left','左对齐'],['center','居中'],['right','右对齐']].map(([k,n])=>`<option value="${k}" ${f.values[m]===k?'selected':''}>${n}</option>`).join('')}</select>`:`<input id="project-rule-value-${m}" type="number" step="${f.kind==='line_height'?'.05':'.5'}" value="${esc(f.values[m])}">`}</label></div>`).join('')}</div><p class="muted">标题间距是标题底部到正文顶部的最小距离，只在距离不足时下移正文。对齐作用于框内文字。相对描述会转为固定候选值，重复生成不会累加。</p><div class="actions"><button id="project-rule-save" class="primary">保存规则草稿</button></div><p class="muted">${v.ruleId?'正在编辑已保存规则；再次保存会保留原启用版本，待预览应用后更新。':'尚未保存。'}</p></section><section class="panel"><h2>本项目已保存规则</h2><p class="muted">已启用 ${(project().project_layout_rules||[]).filter(r=>r.enabled).length} 条，后续排版会自动沿用。有草稿时请先预览，再决定是否应用。</p>${(project().project_layout_rules||[]).map(r=>{const s=r.draft||r.spec;return `<div class="project-rule-row"><div><strong>${esc(projectRuleSummary(s))}</strong><p class="muted">${esc(projectRuleScope(s))} · ${r.enabled?'已启用':'未启用'}${r.draft?' · 有待应用草稿':''}</p>${r.enabled&&r.draft?`<p class="muted">当前生效：${esc(projectRuleSummary(r.spec))}；上方数值为待应用草稿。</p>`:''}<p>${esc(s.description||'按所选数值执行')}</p></div><div class="actions"><button data-project-rule-edit="${r.id}">查看／编辑</button><button data-project-rule-preview="${r.id}" class="primary">批量预览</button>${r.enabled?`<button data-project-rule-pause="${r.id}">停用后续执行</button>`:''}</div></div>`}).join('')||'<p class="muted">暂无规则。先保存一条草稿，再查看影响范围。</p>'}<label class="checkline"><input type="checkbox" id="project-rule-override">本次允许按规则调整已有人工排版（仍跳过锁定画面）</label><p class="muted">默认人工调整优先。停用不会还原已经改过的画面；可在设计稿逐段撤销，或在队列中恢复历史项目版本。已启用规则会用于后续匹配画面的生成。</p></section><div id="project-rule-preview-result">${projectRulePreviewMarkup()}</div>${projectRuleTools()}`}
function projectRulePreviewMarkup(){const p=projectRuleView.preview;if(!p)return '<p class="muted">保存后点击某条规则的“批量预览”，查看修改前后效果。</p>';const statuses={ready:'可应用',unchanged:'已符合',locked:'锁定保留',manual:'人工排版保留',blocked:'需先调整',empty:'无正文'};const stale=p.revision!==project().revision;return `<section class="panel"><h2>批量预览 · ${esc(p.summary)}</h2><p>共 ${p.rows.length} 个匹配画面：${Object.entries(p.counts).filter(([,n])=>n).map(([k,n])=>statuses[k]+' '+n).join('，')}。</p><p class="muted">${p.override_manual?'本次允许调整人工排版。':'人工排版优先保留。'}锁定画面保留。越框或重叠的画面不能勾选。</p>${stale?'<div class="notice warning">项目已有新版本，请重新预览后再应用。</div>':''}<div class="actions"><button id="project-rule-select-all">全选可应用</button><button id="project-rule-clear">清空选择</button><button id="project-rule-apply" class="primary" ${stale?'disabled':''}>应用所选画面并启用规则</button></div><p class="muted">未勾选画面这次不改；启用后，后续重新生成的匹配画面会遵守规则。应用后仅实际改动的画面重新待审，已有样片记录保留。</p>${p.rows.map(r=>`<article class="project-rule-preview-row"><label class="checkline"><input type="checkbox" data-rule-scene="${esc(r.key)}" ${r.status==='ready'?'checked':'disabled'}><strong>${esc(r.scene_id)} · ${esc(r.title)}</strong></label><p class="muted">${esc(r.lesson_name)} · ${statuses[r.status]}${r.before_value!=null?' · '+esc(ruleMetric(r.before_value))+' → '+esc(ruleMetric(r.after_value)):''}</p>${r.reason?`<p class="issues">${esc(r.reason)}</p>`:''}${r.issues.length?`<details><summary>本画面还有 ${r.issues.length} 项审核提示</summary><p class="issues">${r.issues.map(esc).join('<br>')}</p></details>`:''}<details class="rule-compare"><summary>展开修改前后画面</summary><div class="rule-compare-grid"><div><p class="muted">修改前</p><div class="rule-thumbnail">${r.before_svg}</div></div><div><p class="muted">预览效果</p><div class="rule-thumbnail">${r.after_svg}</div></div></div></details></article>`).join('')||'<p class="notice">此范围内没有匹配设计稿，可以启用后用于未来生成，或检查课节、画面类型设置。</p>'}</section>`}
function ruleMetric(v){return typeof v==='number'?Math.round(v*100)/100:({left:'左对齐',center:'居中',right:'右对齐'}[v]||v)}
function captureProjectRuleForm(){const f=initProjectRules().form;if(!$('project-rule-kind'))return f;f.description=$('project-rule-description').value;f.kind=$('project-rule-kind').value;f.scope=$('project-rule-scope').value;f.lesson_id=$('project-rule-lesson')?.value||f.lesson_id||lid;f.scene_id=$('project-rule-scene')?.value||f.scene_id||sid;f.modes=['side','full'].filter(m=>$('project-rule-mode-'+m).checked);for(const m of ['side','full'])f.values[m]=$('project-rule-value-'+m).value;return f}
function invalidateProjectRulePreview(){projectRuleView.preview=null;const el=$('project-rule-preview-result');if(el)el.innerHTML='<p class="muted">设置已变化，请先保存草稿，再重新预览。</p>'}
async function requestProjectRulePreview(id){const override=!!$('project-rule-override')?.checked;projectRuleView.busy=true;projectRuleView.preview=null;$('project-rule-preview-result').innerHTML='<section class="panel" role="status">正在计算批量预览，尚未修改设计稿。画面较多时请稍候…</section>';document.querySelectorAll('[data-project-rule-preview]').forEach(b=>b.disabled=true);try{toast('正在计算匹配画面的预览…');const p=await api('/api/production',{action:'project_rule_preview',project_id:pid,rule_id:id,override_manual:override});projectRuleView.preview=p;$('project-rule-preview-result').innerHTML=projectRulePreviewMarkup();wireProjectRulePreview();$('project-rule-preview-result').scrollIntoView({behavior:'smooth',block:'start'});toast('预览已生成，尚未修改设计稿')}catch(e){$('project-rule-preview-result').innerHTML='<p class="issues">'+esc(e.message)+'；请重新预览。</p>';toast(e.message)}finally{projectRuleView.busy=false;document.querySelectorAll('[data-project-rule-preview]').forEach(b=>b.disabled=false)}}
function stingerPacingCard(d){
 const path=d.shared?.sample_project?.path,p=d.stinger_pacing;
 const ready=p&&!p.stale,enabled=ready&&p.confirmed===true;
 const message=p?.stale?'样片已变化，请重新学习并确认。':p?
  `${esc(p.media_name)} · ${p.source_duration_sec} 秒 → ${p.target_duration_sec} 秒 · ${p.speed_ratio}× · 观测 ${p.observation_count} 次 · 接点前 ${Math.round(100*p.pre_cut_ratio)}%`:
  !path?'请先关联样片工程。':d.stinger_pacing_analyzed===path?'没有找到可核实的变速转场。':'分析样片工程中的动态转场，确认后用于工程和成片。';
 return `<section class="panel"><h2>样片转场节奏学习</h2><strong>${enabled?'已确认启用':'未确认（保持原速）'}</strong><p>${message}</p>
 <div class="actions"><button data-pacing="refresh" ${path?'':'disabled'}>${p||d.stinger_pacing_analyzed?'从样片重新学习':'分析样片转场节奏'}</button>
 <button data-pacing="enable" ${ready&&!enabled?'':'disabled'}>确认启用该转场节奏</button>
 <button data-pacing="reset" ${enabled?'':'disabled'}>恢复原速</button></div></section>`;
}
function wireStingerPacing(){
 document.querySelectorAll('[data-pacing]').forEach(button=>button.onclick=()=>{
  const mode=button.dataset.pacing;
  return act('confirm_stinger_pacing',{expected_revision:project().revision,sample_sha256:project().stinger_pacing?.sample_sha256,
   ...(mode==='refresh'?{refresh:true}:{confirmed:mode==='enable'})});
 });
}
function wireProjectRules(){wireStingerPacing();wireSampleRulesAndFeedback();document.querySelectorAll('[data-open-project-rules]').forEach(b=>b.onclick=()=>{initProjectRules();tab='project_rules';render()});if(!$('project-rule-kind'))return;
 const f=initProjectRules().form;
 for(const id of ['project-rule-description','project-rule-value-side','project-rule-value-full'])$(id).oninput=()=>{captureProjectRuleForm();invalidateProjectRulePreview()};
 for(const id of ['project-rule-scope','project-rule-mode-side','project-rule-mode-full','project-rule-scene'])if($(id))$(id).onchange=()=>{captureProjectRuleForm();invalidateProjectRulePreview();render()};
 if($('project-rule-lesson'))$('project-rule-lesson').onchange=()=>{captureProjectRuleForm();f.scene_id=project().lessons.find(l=>l.id===f.lesson_id)?.scenes[0]?.id;invalidateProjectRulePreview();render()};
 $('project-rule-kind').onchange=()=>{captureProjectRuleForm();const defaults={title_gap:80,letter_spacing:1,line_height:1.4,paragraph_gap:24,text_align:'left'};f.values={side:defaults[f.kind],full:defaults[f.kind]};invalidateProjectRulePreview();render()};
 $('project-rule-new').onclick=()=>{projectRuleView.form=null;projectRuleView.ruleId=null;invalidateProjectRulePreview();render()};
 $('project-rule-interpret').onclick=async()=>{try{const p=await api('/api/production',{action:'project_rule_parse',project_id:pid,...captureProjectRuleForm()});projectRuleView.form={...p.spec,values:{side:80,full:80,...p.spec.values}};invalidateProjectRulePreview();render();$('project-rule-explanation').textContent=p.explanation}catch(e){toast(e.message)}};
 $('project-rule-save').onclick=async()=>{try{const d=await api('/api/production',{action:'project_rule_save',project_id:pid,rule_id:projectRuleView.ruleId,spec:captureProjectRuleForm(),expected_revision:project().revision});projectRuleView.ruleId=projectRuleView.ruleId||d.project_layout_rules.at(-1).id;invalidateProjectRulePreview();await refresh();toast('草稿已保存，设计稿尚未改动。点击批量预览查看效果。')}catch(e){toast(e.message)}};
 document.querySelectorAll('[data-project-rule-edit]').forEach(b=>b.onclick=()=>{const r=project().project_layout_rules.find(r=>r.id===b.dataset.projectRuleEdit);projectRuleView.ruleId=r.id;projectRuleView.form=structuredClone(r.draft||r.spec);projectRuleView.form.values={side:80,full:80,...projectRuleView.form.values};invalidateProjectRulePreview();render();$('project-rule-description').scrollIntoView({behavior:'smooth',block:'center'})});
 document.querySelectorAll('[data-project-rule-preview]').forEach(b=>b.onclick=()=>{if(!projectRuleView.busy)requestProjectRulePreview(b.dataset.projectRulePreview)});
 document.querySelectorAll('[data-project-rule-pause]').forEach(b=>b.onclick=async()=>{try{await api('/api/production',{action:'project_rule_pause',project_id:pid,rule_id:b.dataset.projectRulePause,expected_revision:project().revision});invalidateProjectRulePreview();await refresh();toast('已停用后续执行，现有画面保持当前版本')}catch(e){toast(e.message)}});
 $('project-rule-override').onchange=invalidateProjectRulePreview;wireProjectRulePreview();
}
function wireProjectRulePreview(){if(!$('project-rule-apply'))return;$('project-rule-select-all').onclick=()=>document.querySelectorAll('[data-rule-scene]:not(:disabled)').forEach(c=>c.checked=true);$('project-rule-clear').onclick=()=>document.querySelectorAll('[data-rule-scene]').forEach(c=>c.checked=false);$('project-rule-apply').onclick=async()=>{const p=projectRuleView.preview;if(!p)return;const button=$('project-rule-apply');button.disabled=true;try{const selected_keys=[...document.querySelectorAll('[data-rule-scene]:checked:not(:disabled)')].map(c=>c.dataset.ruleScene);await api('/api/production',{action:'project_rule_apply',project_id:pid,rule_id:p.rule_id,token:p.token,override_manual:p.override_manual,selected_keys,expected_revision:p.revision});projectRuleView.preview=null;await refresh();toast('规则已启用，本次更新 '+selected_keys.length+' 个画面；可在设计稿查看和撤销')}catch(e){toast(e.message);button.disabled=false}}}

const designFeedbackDrafts=new Map();
function designPreflightMarkup(){
 const l=lesson(),check=l?.design_preflight;
 if(!l||!project().sample_rules_review?.visual_required)return '';
 const labels={presenter:'讲师',side:'人物与侧板',full:'全屏'};
 const fig=(image,label)=>`<figure><a href="${esc(image.path_url)}" target="_blank" rel="noopener"><img src="${esc(image.path_url)}" alt="${esc(label)}"></a><figcaption>${esc(label)}</figcaption></figure>`;
 const canRun=l.preflight_available;
 const busy=state.jobs.some(j=>j.lesson_id===l.id&&j.kind==='design_preflight'&&['queued','running'].includes(j.status));
 return `<section class="panel" id="design-preflight"><h2>整课生成前预检</h2><p class="muted">当前课节 · ${esc(l.name)}。核对标题、正文、PPT 排版，以及三个时间点的人物边缘和布边。</p>${check?`<p class="notice">${check.approved?'本课预检已确认':check.issues.length?'发现版面问题，整课生成已暂停':'请核对样张后确认'}</p>${check.issues.length?`<ul class="issues">${check.issues.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:''}<div class="sample-rule-frames">${check.items.map(item=>fig(item.image,(labels[item.mode]||item.mode)+' · '+item.title)).join('')}</div><h3>人物抠像抽查</h3><div class="sample-rule-frames">${check.portraits.map(item=>fig(item.image,item.second+' 秒')).join('')}</div>`:''}<div class="actions">${check&&!check.approved&&!check.issues.length?`<button type="button" id="approve-design-preflight" class="primary" ${busy?'disabled':''}>确认本课预检</button>`:''}<button type="button" data-task="design_preflight" ${!canRun||busy?'disabled':''}>${busy?'预检正在处理':check?'重新生成本课预检':'生成本课预检样张'}</button><button type="button" id="preflight-to-cuts">返回剪辑与文稿</button></div></section>`;
}

function sampleVisualMarkup(){
 const d=project(),review=d.sample_rules_review,report=d.sample_design_rules;
 if(!report||!review.visual_required)return '<section class="panel" id="sample-visual-profile"><h2>本项目标题与正文区域</h2><p class="muted">当前项目暂无样片区域标注任务。正文安全框请使用下方通用的「底板文字安全框」（所有项目均可拖动/缩放）。</p></section>';
 const profile=review.visual_ready?d.visual_profile:null;
 const tuple=b=>b?[b.x,b.y,b.w,b.h].join(','):'';
 const input=(id,label,value,placeholder='')=>`<label>${label}<input id="sample-visual-${id}" value="${esc(value)}" placeholder="${esc(placeholder)}"></label>`;
 const titles=['full','side'].map(mode=>{
  const label=mode==='full'?'全屏':'侧板',stored=profile?.titles?.[mode],suggestion=report.frames.find(f=>f.mode===mode&&f.title)?.title;
  const body=profile?.body_regions?.[mode],bodyHint=report.frames.find(f=>f.mode===mode&&f.body);
  const marker=stored?.marker||suggestion?.marker;
  return `<fieldset><legend>${label}标题样式</legend><div class="fields">${input(mode+'-title',label+'标题区域',tuple(stored)||suggestion?.box?.join(','),'x,y,宽,高')}${input(mode+'-color','标题字色',stored?.color||suggestion?.color,'#RRGGBB')}${input(mode+'-body-color','正文颜色',body?.color||bodyHint?.body_color||'','#RRGGBB')}${input(mode+'-background','标题底色（可空）',stored?.background??suggestion?.background,'#RRGGBB')}<label>对齐<select id="sample-visual-${mode}-align">${[['','未观测'],['left','左'],['center','居中'],['right','右']].map(([key,name])=>`<option value="${key}" ${(stored?.align||suggestion?.align)===key?'selected':''}>${name}</option>`).join('')}</select></label>${input(mode+'-weight','字重',stored?.weight??suggestion?.weight??'')}${input(mode+'-radius','标题底色圆角',stored?.radius??suggestion?.radius??'')}${input(mode+'-marker','装饰条区域（可空）',marker?.box?.join(',')||tuple(marker),'x,y,宽,高')}${input(mode+'-marker-color','装饰条颜色（可空）',marker?.color,'#RRGGBB')}</div></fieldset>`;
 }).join('');
 const targets=[['full-title','全屏标题'],['full-marker','全屏装饰条'],['side-board','侧板底板'],['side-title','侧板标题'],['side-marker','侧板装饰条']];
 const board=profile?.side_board||report.frames.find(f=>f.mode==='side'&&f.side_board)?.side_board;
 const firstFrame=Math.max(0,report.frames.findIndex(f=>f.mode==='full'));
 return `<details class="panel" id="sample-visual-profile" ${profile?'':'open'}><summary>本项目标题与正文区域</summary><p class="notice">${profile?(profile.auto_confirmed?'样片估计 · 可打开核对并保存':'已确认 · 本项目独立使用'):'待确认 · 以本项目样片为准'}</p><p class="muted">先选截图和标注项，在画面上框出标题或装饰条位置。区域按 1920×1080 换算。自动建议可以修改。小数会四舍五入，越界会收进画面；侧板底板显示区域可留空。正文位置与大小以下方「底板文字安全框」为准，确认过就不必再填。已确认后仍可打开修改并保存。</p><div class="fields"><label>当前样片截图<select id="sample-visual-frame">${report.frames.map((f,index)=>`<option value="${index}" ${index===firstFrame?'selected':''}>${esc(f.second+' 秒 · '+f.observation)}</option>`).join('')}</select></label><label>在图上标注<select id="sample-visual-target">${targets.map(([key,label])=>`<option value="${key}">${label}</option>`).join('')}</select></label></div>${report.frames.length?`<div id="sample-visual-canvas" style="position:relative;touch-action:none;max-width:760px"><img id="sample-visual-image" alt="当前项目样片画面" draggable="false" src="${esc(report.frames[firstFrame].frame.path_url)}" style="display:block;width:100%;aspect-ratio:16/9"><span id="sample-visual-overlay" hidden style="position:absolute;pointer-events:none;border:2px solid #ff9848;background:#ff984822"></span></div>`:''}${titles}${input('side-board','侧板底板显示区域（可空）',board?.join(','),'x,y,宽,高')}<button type="button" class="primary" id="sample-visual-confirm">${profile?'保存对标题与正文区域的修改':'确认本项目标题与正文区域'}</button></details>`;
}

function wireVisualPreflight(){
 const toCuts=$('preflight-to-cuts');
 if(toCuts)toCuts.onclick=()=>flowGo('cuts');
 const approve=$('approve-design-preflight');
 if(approve)approve.onclick=async()=>{
  approve.disabled=true;
  if(await act('design_preflight_approve',{preflight_token:lesson().design_preflight.token,expected_revision:project().revision}))toast('本课预检已确认。可以生成整课设计稿。');
  else approve.disabled=false;
 };
 const save=$('sample-visual-confirm'),canvas=$('sample-visual-canvas');
 if(!save)return;
 const field=key=>$('sample-visual-'+key);
 const parseBox=(key,label,optional=false)=>{
  const raw=(field(key).value||'').trim();
  const placeholder=/^x[,，\s]+y[,，\s]+宽[,，\s]+高$/;
  if(!raw || placeholder.test(raw)){
   if(optional){ if(raw) field(key).value=''; return null; }
   throw new Error(label+'请填写四个数字（x,y,宽,高）');
  }
  const parts=raw.split(/[,，\s]+/).filter(Boolean);
  const numbers=parts.map(Number);
  if(parts.length!==4 || numbers.some(number=>!Number.isFinite(number))) throw new Error('无法识别'+label+'，请填写四个数字（x,y,宽,高）');
  let [x,y,w,h]=numbers.map(number=>Math.round(number));
  const minSize=4,canvasW=1920,canvasH=1080;
  x=Math.min(Math.max(0,x),canvasW-minSize);
  y=Math.min(Math.max(0,y),canvasH-minSize);
  w=Math.min(Math.max(minSize,w),canvasW-x);
  h=Math.min(Math.max(minSize,h),canvasH-y);
  const values=[x,y,w,h];
  field(key).value=values.join(',');
  return values;
 };
 if(canvas){
  const frames=project().sample_design_rules.frames,overlay=field('overlay');
  field('frame').onchange=()=>{field('image').src=frames[+field('frame').value].frame.path_url;overlay.hidden=true};
  field('target').onchange=()=>{overlay.hidden=true};
  let start;
  const point=e=>{const r=canvas.getBoundingClientRect();return [Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))]};
  function draw(e){
   const end=point(e),x=Math.min(start[0],end[0]),y=Math.min(start[1],end[1]),w=Math.abs(start[0]-end[0]),h=Math.abs(start[1]-end[1]);
   Object.assign(overlay.style,{left:x*100+'%',top:y*100+'%',width:w*100+'%',height:h*100+'%'});
   const left=Math.round(x*1920),top=Math.round(y*1080);
   return [left,top,Math.round((x+w)*1920)-left,Math.round((y+h)*1080)-top];
  }
  canvas.onpointerdown=e=>{start=point(e);canvas.setPointerCapture(e.pointerId);overlay.hidden=false;draw(e)};
  canvas.onpointermove=e=>{if(start)draw(e)};
  canvas.onpointerup=e=>{if(!start)return;const values=draw(e);start=null;if(values[2]>=4&&values[3]>=4)field(field('target').value).value=values.map(Math.round).join(',');else overlay.hidden=true};
  canvas.onpointercancel=()=>{start=null;overlay.hidden=true};
 }
 save.onclick=async()=>{
  try{
   const board=parseBox('side-board','侧板底板显示区域',true);
   const visual_profile={};
   if(board)visual_profile.side_board=board;
   for(const mode of ['full','side']){
    const label=mode==='full'?'全屏':'侧板';
    if(!field(mode+'-title').value.trim())continue;
    const markerRaw=field(mode+'-marker').value.trim();
    const marker=markerRaw?{box:parseBox(mode+'-marker',label+'装饰条'),color:field(mode+'-marker-color').value.trim()}:null;
    visual_profile[mode]={box:parseBox(mode+'-title',label+'标题区域'),color:field(mode+'-color').value.trim(),background:field(mode+'-background').value.trim(),align:field(mode+'-align').value,weight:field(mode+'-weight').value.trim()?Number(field(mode+'-weight').value):null,radius:field(mode+'-radius').value.trim()?Number(field(mode+'-radius').value):null,marker};
    visual_profile[mode+'_body_color']=field(mode+'-body-color').value.trim();
   }
   if(!visual_profile.full&&!visual_profile.side)throw new Error('请至少填写已确认到的标题区域');
   const missing=['full','side'].filter(mode=>visual_profile[mode]&&!(project().regions||{})[mode]?.confirmed).map(mode=>mode==='full'?'全屏':'侧板');
   if(missing.length)throw new Error('请先在下方「底板文字安全框」中保存'+missing.join('和')+'区域，确认过就不必在上方填写正文位置');
   save.disabled=true;
   if(await act('visual_profile_confirm',{visual_profile,report_token:project().sample_rules_review.token,expected_revision:project().revision}))toast('已保存本项目标题样式。正文位置以下方「底板文字安全框」为准。');
   else save.disabled=false;
  }catch(error){toast(error.message||String(error));}
 };
}
function visualRepairMarkup(){
 const review=lesson()?.visual_repair_preview;
 if(!review?.items?.length)return '';
 const modeNames={presenter:'讲师开场',side:'讲师与侧板',full:'全屏'};
 const cards=review.items.map(item=>`<figure><a href="${esc(item.image.path_url)}" target="_blank" rel="noopener"><img src="${esc(item.image.path_url)}" alt="${esc(item.title)}"></a><figcaption><strong>${esc(item.title)}</strong><br>${esc(modeNames[item.mode]||item.mode)}${item.ppt_page?' · PPT 第 '+item.ppt_page+' 页':''}</figcaption></figure>`).join('');
 return `<section class="panel" id="visual-repair-review"><h2>设计稿修正样张</h2><p>全屏标题按本项目样片使用橙色竖线和深绿色文字。匹配的 PPT 页保留正文、图表和布局。人物样张使用按正机位重新调过的抠像参数。</p><p class="muted">先核对这四张。确认后可去「剪辑与文稿」更新人物合成，再到「设计稿审核」更新整课。</p><div class="sample-rule-frames">${cards}</div><div class="actions">${review.motion?.path_url?`<a href="${esc(review.motion.path_url)}" target="_blank" rel="noopener">播放 7 秒抠像片段</a>`:''}<button type="button" id="visual-repair-to-cuts">前往剪辑与文稿</button></div></section>`;
}
function sampleTypographyMarkup(d,busy){
 if(d.workflow_version!==2)return '';
 const typography=d.typography||{},roles=typography.roles||{},inherited=typography.inherited_roles||{};
 const label=busy?`${esc(agentRouteLabel('analysis'))} 正在提取项目字号。`:typography.confirmed?'本项目字号已就绪。':
  `${esc(agentRouteLabel('analysis'))} 根据本项目样片填写字号。标题或正文证据不足时，可换样片重新分析。`;
 const mode=m=>`<p>${m==='side'?'侧板':'全屏'} · ${[['title','标题'],['body','正文'],['label','小标题'],['caption','图注']].map(([key,name])=>{
  const role=m+'.'+key,value=roles[role];
  return `${name} ${Number.isFinite(value)?value+' px'+(inherited[role]?'（沿用正文）':''):'待分析'}`;
 }).join(' · ')}</p>`;
 return `<div class="notice"><strong>项目字号</strong><p>${label}</p>${mode('side')}${mode('full')}</div>`;
}

function agentSampleRulesMarkup(){
 const d=project(),report=d.sample_design_rules;
 const busy=state.jobs.some(j=>j.project_id===pid&&['design','sample_rules'].includes(j.kind)&&j.phase==='sample_rules'&&['queued','running'].includes(j.status));
 const heading='本项目样片规则';
 if(!d.shared.sample)return `<section class="panel"><h2>${heading}</h2><p>还没有样片。请在素材准备关联样片，用它确定后续画面的字号和排版。</p></section>`;
 const current=Boolean(d.sample_rules_review?.ready&&report);
 return `<section class="panel" id="sample-rule-review"><h2>${heading}</h2><p class="muted">这里记录样片的字号和排版习惯，通常无需手动设置。</p><p>${busy?`${esc(agentRouteLabel('analysis'))} 正在分析本项目样片。`:current?'本项目后续课节会自动沿用已分析的样片规则。':`首次确认粗剪后，${esc(agentRouteLabel('analysis'))} 会分析样片并接着生成设计稿。`}</p>
 ${current?`<details><summary>查看分析结果与字号</summary>${sampleTypographyMarkup(d,busy)}<ul>${(report.rules||[]).map(r=>`<li><strong>${esc(r.title)}</strong> · ${esc(r.detail)}</li>`).join('')}</ul>${(report.frames||[]).map(f=>f.frame?.path_url?`<p><a href="${esc(f.frame.path_url)}" target="_blank" rel="noopener">样片 ${esc(f.second)} 秒</a> · ${esc(f.observation)}</p>`:'').join('')}</details>`:''}</section>`;
}

function sampleRulesMarkup(){
 const d=project(),review=d.sample_rules_review;
 if(!review?.required)return '<section class="panel" id="sample-rule-review"><h2>样片设计规则</h2><p class="muted">先关联本项目样片，再确认项目设计规则、标题和正文区域。</p></section>';
 const report=d.sample_design_rules;
 const busy=state.jobs.some(j=>j.project_id===pid&&j.kind==='sample_rules'&&['queued','running'].includes(j.status));
 const status=busy?'样片分析已排队或正在处理，可在队列查看。':review.ready?(report?.reviewed_at&&!report?.auto_confirmed?'已审核 · 已保存的规则用于后续生成':'样片已分析 · 可核对观测结果并选择规则'):report?'待审核 · 勾选要采用的规则':'待分析 · 先生成规则候选并审核';
 return `<section class="panel" id="sample-rule-review"><h2>样片设计规则</h2><p class="notice">${status}</p>${sampleTypographyMarkup(d,busy)}${report?`<p>${esc(report.sample_name)} · ${esc(report.method)}</p><p class="muted">下列建议来自截图中可观察到的形式。可按项目实际需要取舍。</p><div class="sample-rule-list">${report.rules.map(rule=>`<label class="checkline"><input type="checkbox" data-sample-rule="${esc(rule.id)}" ${(!review.ready||report.accepted.includes(rule.id))?'checked':''}><span><strong>${esc(rule.title)}</strong><br>${esc(rule.detail)}<br><small>样片依据 ${rule.evidence.map(second=>second+' 秒').join('、')}</small></span></label>`).join('')||'<p class="muted">本次没有可靠的自动规则建议，可查看截图后继续使用项目手动规则。</p>'}</div><div class="sample-rule-frames">${report.frames.map(frame=>`<figure><a href="${esc(frame.frame.path_url)}" target="_blank" rel="noopener"><img src="${esc(frame.frame.path_url)}" alt="样片第 ${frame.second} 秒截图" loading="lazy"></a><figcaption><strong>${frame.second} 秒</strong> · ${esc(frame.observation)}</figcaption></figure>`).join('')}</div>`:''}<div class="actions">${report?`<button type="button" id="confirm-sample-rules" class="primary" ${busy?'disabled':''}>${review.ready?'保存对规则的修改':'确认所选样片规则'}</button>`:''}<button type="button" data-task="sample_rules" ${busy?'disabled':''}>${d.workflow_version===2?(report?'重新分析样片与字号':'分析样片与字号'):(report?'重新分析样片':'分析样片并生成规则')}</button></div></section>`;
}

function feedbackEntries(notes){
 return notes.map(note=>`<article class="artifact"><p class="muted">来源课节 · ${esc(note.lesson_name)}</p><ul>${note.entries.map((entry,index)=>`<li>${esc(entry.text)} ${entry.rule_id?`<button type="button" data-feedback-preview="${esc(entry.rule_id)}">批量预览草稿</button>`:`<button type="button" data-feedback-note="${esc(note.id)}" data-feedback-index="${index}">转为项目规则草稿</button>`}</li>`).join('')}</ul></article>`).join('');
}

function projectFeedbackMarkup(){
 const notes=project().project_design_feedback||[];
 return notes.length?`<section class="panel" id="project-feedback-records"><h2>整课审核意见</h2>${feedbackEntries([...notes].reverse())}</section>`:'';
}

function reviewFeedbackMarkup(){
 const notes=(project().project_design_feedback||[]).filter(note=>note.lesson_id===lid);
 const draft=designFeedbackDrafts.get([pid,lid].join(':'))||'';
 const codex=lesson()?.layered_design&&project()?.workflow_version===2;
 return `<section class="panel review-feedback"><h3>整课修改意见</h3><p class="muted">一行写一项。${codex?'交给本课 Codex 后，在会话中点发送开始修改。':'需要在项目内复用的条目，可单独转成规则草稿。'}</p><label>整体意见<textarea id="review-feedback-text" rows="3" maxlength="3000" placeholder="例如：全屏标题和正文的间距增加 20 像素&#10;侧板正文居中">${esc(draft)}</textarea></label><div class="actions">${codex?'<button type="button" id="codex-review-feedback" class="primary">交给 Codex 修改整课</button>':''}<button type="button" id="save-review-feedback" ${codex?'':'class="primary"'}>保存本课意见</button></div>${feedbackEntries(notes.slice(-1))}</section>`;
}

function wireSampleRulesAndFeedback(){
 wireVisualPreflight();
 const repair=$('visual-repair-to-cuts');
 if(repair)repair.onclick=()=>flowGo('cuts');
 const confirmation=$('confirm-sample-rules');
 if(confirmation)confirmation.onclick=async()=>{
  const selected_rules=[...document.querySelectorAll('[data-sample-rule]:checked')].map(input=>input.dataset.sampleRule);
  confirmation.disabled=true;
  const result=await act('sample_rules_confirm',{selected_rules,report_token:project().sample_rules_review.token,expected_revision:project().revision});
  if(result)toast('已确认样片规则，可进入剪辑与文稿生成，或更新现有设计稿。');
  else confirmation.disabled=false;
 };
 const text=$('review-feedback-text'),save=$('save-review-feedback');
 if(text&&save){
  const scope=[pid,lid].join(':');
  text.oninput=()=>designFeedbackDrafts.set(scope,text.value);
  const codex=$('codex-review-feedback');
  if(codex)codex.onclick=async()=>{
   if(!text.value.trim())return toast('请先填写整体意见');
   codex.disabled=save.disabled=true;
   try{
    const session=await act('prepare_layered_feedback',{description:text.value,expected_revision:project().revision,
       expected_design_signature:lesson().review_signature});
    if(session){designFeedbackDrafts.delete(scope);location.assign(layerSessionUrl(session))}
   }finally{codex.disabled=save.disabled=false}
  };
  save.onclick=async()=>{
   if(!text.value.trim())return toast('请先填写整体意见');
   save.disabled=true;
   try{
    await api('/api/production',{action:'project_design_feedback',project_id:pid,lesson_id:lid,description:text.value,expected_revision:project().revision});
    designFeedbackDrafts.delete(scope);await refresh();toast('已保存本课意见。');
   }catch(error){toast(error.message);save.disabled=false;}
  };
 }
 for(const button of document.querySelectorAll('[data-feedback-note]'))button.onclick=async()=>{
  button.disabled=true;
  if(await act('project_feedback_draft',{note_id:button.dataset.feedbackNote,entry_index:+button.dataset.feedbackIndex,expected_revision:project().revision}))toast('已生成项目规则草稿，预览后可启用。');
  else button.disabled=false;
 };
 for(const button of document.querySelectorAll('[data-feedback-preview]'))button.onclick=()=>{
  const id=button.dataset.feedbackPreview;
  if(tab!=='project_rules')flowGo('project_rules');
  if(!projectRuleView.busy)requestProjectRulePreview(id);
 };
}

const templateLibraryDrafts = new Map();
const templateLibraryOpen = new Set();
const templateMode = {opening:'片头', ending:'片尾', presenter:'讲师', side:'侧板', full:'全屏', other:'其他'};
const templateContent = {introduction:'导入', definition:'概念定义', list:'分项列表', comparison:'对照比较',
 process:'流程步骤', illustrated:'图文讲解', example:'案例', formula:'公式', summary:'总结', other:'其他'};

function templateName(row){
 return [templateMode[row.mode], templateContent[row.content_type]].filter(Boolean).join(' · ');
}

const candidateHelp='<p class="muted">「通过」把认可的版式收入可用骨架库，供后续排版参考。「修正」适合版式可用、适用或例外说明不准的情况，改完说明后保留。「否决」需填写原因，排除后不再推荐。</p>';
function skeletonPolicyButtons(row,library){
 const status=library.skeleton_preferences?.[row.id]||(library.patterns_used?.[row.id]?'preferred':'default');
 const button=(value,label)=>`<button type="button" data-skeleton="${esc(row.id)}" data-status="${value}" data-version="${row.version}">${label}</button>`;
 return `<div class="actions">${status==='preferred'?button('default','取消优先'):button('preferred','加入优先')}
 ${status==='excluded'?button('default','取消排除'):button('excluded','本项目排除')}</div>`;
}
function templateCard(row, scope){
 const status = {pending:'待审', approve:'已通过', reject:'已否决'};
 const relation = {duplicate:'已有骨架，可合并新证据', variant:'版式变体', new:'新候选'};
 const roleNames = {title:'标题',body:'正文',presenter:'讲师',side_board:'侧板',images:'配图'};
 const sources = row.source_refs.map(ref=>{
  const sourceProject = state.projects.find(project=>project.id===ref.project_id);
  const label = project().template_library.samples.find(s=>s.sample_id===ref.sample_id)?.label;
  const locate = ref.objects.map(o=>[o.track,o.object_id,o.component_id].join(' / ')).join('；');
  return `<li>${esc([sourceProject?.name||ref.project_id,label||ref.sample_id,ref.second.toFixed(3)+' s',
                    locate||'画面证据',ref.video_sha256.slice(0,12)].join(' · '))}</li>`;
 }).join('');
 const picture = 'data:image/svg+xml,'+encodeURIComponent(row.thumbnail);
 return `<article class="artifact">
  <strong>${esc(templateName(row))}</strong>
  <p class="muted">${row.sample_count} 节样品 · ${row.frame_count} 帧 · ${row.projects.length} 个项目
   ${row.relation?' · '+esc(relation[row.relation]):''} ${row.status?' · '+esc(status[row.status]):''}</p>
  <img alt="骨架槽位示意" width="160" height="90" src="${esc(picture)}">
  <p>${esc(row.observed_roles.map(role=>roleNames[role]).join('、'))}</p>
  <p>适用　${esc(row.applies)}</p><p>例外　${esc(row.exceptions)}</p>
  <details><summary>几何统计与来源</summary>
   <ul>${Object.entries(row.layout).map(([role,box])=>`<li>${esc(roleNames[role])} · ${esc(JSON.stringify(box))}</li>`).join('')}</ul>
   <ul>${sources}</ul>
  </details>
  ${row.status==='pending'?`${candidateHelp}<div class="actions">${[['approve','通过'],['correct','修正'],['reject','否决']].map(
  ([decision,label])=>`<button type="button" data-template-review="${esc(row.id)}" data-token="${esc(row.token)}"
   data-scope="${scope}" data-decision="${decision}">${label}</button>`).join('')}</div>`:''}
  ${scope==='approved'?skeletonPolicyButtons(row,project().template_library):''}
 </article>`;
}

const imageStyleModes=['待后续确认','写实为主','统一插画','以现有课件或实拍为主'];
const illustrationFields=[
 ['medium','媒介','如扁平矢量、扁平科技插画',true],
 ['line_style','线条','如细均匀描边、无线条色块',true],
 ['palette','用色','如低饱和蓝灰主色 + 高对比强调色',true],
 ['texture','材质','如哑光纸面'],['perspective','透视','如平视'],
 ['references','参考图','参考图说明'],['forbidden','禁用项','如禁止文字标注、禁止重暗底框']
];
function illustrationMarkup(approved){
 const spec=approved?.image_style_spec||{};
 return `<fieldset id="illustration-style" hidden disabled>
  <legend>统一插画 · 全课共用</legend>
  <p id="illustration-error" class="issues" role="alert" hidden></p>
  <button type="button" id="illustration-suggest">带入样片建议</button>
  <p class="muted" id="illustration-source">建议会填入草稿。请审阅后点击「确认项目皮肤」保存。</p>
  <div class="fields">${illustrationFields.map(([key,label,hint,required])=>
   `<label>${key==='references'?'参考图说明':label}${required?' *':''}<input id="illustration-${key}" maxlength="200"
    placeholder="${hint}" value="${esc(spec[key]||'')}" ${required?'required aria-describedby="illustration-error"':''}></label>`).join('')}</div>
  <p>保存预览 · <output id="illustration-preview"></output></p>
  ${approved?.image_style_description?`<p class="muted">已保存 · ${esc(approved.image_style_description)}</p>`:''}
 </fieldset>`;
}
function wireIllustrationStyle(button,skin){
 const mode=$('template-image-style'),fields=$('illustration-style');
 const input=key=>$('illustration-'+key);
 const shortcuts=document.querySelectorAll('[data-image-style]');
 const error=$('illustration-error');
 let attempted=false;
 function validate(){
  const missing=[];
  for(const [key,label,,required] of illustrationFields){
   if(!required)continue;
   const invalid=attempted&&!input(key).value.trim();
   input(key).setAttribute('aria-invalid',String(invalid));
   if(invalid)missing.push({key,label});
  }
  error.hidden=!missing.length;
  error.textContent=missing.length?'保存已拦截：请填写'+missing.map(item=>'插画'+item.label).join('、'):'';
  return missing[0];
 }
 function preview(){
  validate();
  const spec={},parts=[];
  for(const [key,label] of illustrationFields){
   const value=input(key).value.trim();
   if(value){spec[key]=value;parts.push(label+'：'+value)}
  }
  const description=parts.join('；');
  $('illustration-preview').textContent=description||'请填写媒介、线条和用色';
  return {image_style_spec:spec,image_style_description:description};
 }
 mode.onchange=()=>{
  fields.hidden=fields.disabled=mode.value!=='统一插画';
  if(fields.hidden)attempted=false;
  for(const item of shortcuts)item.setAttribute('aria-pressed',String(item.dataset.imageStyle===mode.value));
  preview();
 };
 for(const item of shortcuts)item.onclick=()=>{
  mode.value=item.dataset.imageStyle;
  mode.onchange();
  if(!fields.hidden)input('medium').focus();
 };
 fields.oninput=preview;
 mode.onchange();
 $('illustration-suggest').onclick=()=>{
  const colors=[...new Set([skin.title_roles.color?.[0]?.[0],skin.body_colors?.[0]?.[0]].filter(Boolean))];
  $('illustration-source').textContent=(colors.length?'用色取自样片，媒介与线条为默认建议。':'样片未提取到色板，已填入默认建议。')+
   '请审阅后点击「确认项目皮肤」保存。';
  const draft={medium:'扁平矢量插画',line_style:'细均匀描边',
   palette:colors.length?'沿用样片色板 '+colors.join('、')+'，强调色保持高对比':'低饱和主色，强调色保持高对比'};
  for(const [key,value] of Object.entries(draft))input(key).value=value;
  preview();
 };
 button.onclick=()=>{
  const payload={token:button.dataset.token,image_style:mode.value};
  if(mode.value==='统一插画'){
   attempted=true;
   const missing=validate();
   if(missing){input(missing.key).focus();toast(error.textContent);return}
   Object.assign(payload,preview());
  }
  return act('template_approve_skin',payload);
 };
}

function templateLibraryMarkup(){
 const library = project()?.template_library;
 if(!library)return '';
 const pair=library.imported_sample_pair||{};
 const importedLine=pair.ready?`${pair.label} | ${pair.video} | ${pair.project_file}`:'';
 const draft = templateLibraryDrafts.has(pid)?templateLibraryDrafts.get(pid):(library.samples.length?'':importedLine);
 const busy = state.jobs.find(j=>j.kind==='template_study'&&['queued','running'].includes(j.status));
 const skin = library.skin_candidate;
 const pending=skin&&(!library.approved_skin||library.approved_skin.token!==skin.token||
  !library.approved_skin.image_style||library.approved_skin.image_style==='待后续确认');
 return `<details class="panel" id="template-library-panel" ${pending||templateLibraryOpen.has(pid)?'open':''}>
  <summary>两层模板库</summary>
  <section id="template-study-section">
   <h2>批量提炼</h2>
   <p class="muted">从成片和对应工程中提取版式、字体和配色。已有 ${library.samples.length} 节样品，${busy?'正在提炼，请等待完成。':'只在首次建立模板或补充样品时操作。'}</p>
   ${pair.ready?`<div class="actions"><button type="button" id="template-study-use-imported" ${busy?'disabled':''}>一键使用本项目已导入样片提炼</button><button type="button" id="template-study-prefill">带入下方批量框</button></div>`:''}
   ${pair.has_video!==pair.has_project_file?`<p class="muted">已导入样片${pair.has_video?'成片，尚缺样片工程':'工程，尚缺样片成片'}。补齐后可一键提炼。</p>`:''}
   <label>同课样品路径<textarea rows="3" id="template-study-input" placeholder="课节名 | 成片路径 | Premiere 工程路径 | 主序列 UID（可选）">${esc(draft)}</textarea></label>
   <p class="muted">每行一对已经核对同课的样品，最多十对。路径须位于工作区，或已导入本项目。主序列唯一匹配时可省略 UID。</p>
   <button type="button" id="template-study-run" ${busy?'disabled':''}>排队提炼样品</button>
   ${busy?`<p role="status">${esc(busy.message)}</p>`:''}
   <ul>${library.samples.map(s=>`<li>${esc(s.label)} · ${esc(s.sequence_name)} · ${s.frame_count} 帧</li>`).join('')}</ul>
  </section>
  ${skin?`<section id="template-skin-section"><h2>项目皮肤</h2>
   <p>${pending?'待确认样片皮肤，请核对字体和配色，选好配图风格后点击「确认项目皮肤」。':'当前样品的皮肤已确认。全课沿用这套字体、配色和配图风格，无需重复确认。'}</p>
   <details><summary>标题样式与包装索引</summary>
    <ul>${Object.entries(skin.title_roles).map(([key,values])=>`<li>${esc(key)} · ${esc(values.map(v=>v.join(' × ')).join('、'))}</li>`).join('')}</ul>
    <ul>${skin.media_index.map(a=>`<li>${esc(a.name)} · ${a.relative_path?'本地候选':'工程引用待宿主复核'}</li>`).join('')}</ul>
   </details>
   <label>项目配图风格<select id="template-image-style">${imageStyleModes.map(
    label=>`<option ${library.approved_skin?.image_style===label?'selected':''}>${label}</option>`).join('')}</select></label>
   <div class="actions image-style-modes" role="group" aria-label="快速切换配图风格">
    ${imageStyleModes.map(label=>`<button type="button" data-image-style="${label}" aria-controls="illustration-style">${label}${label==='统一插画'?'（需填写媒介/线条/用色）':''}</button>`).join('')}
   </div>
   ${illustrationMarkup(library.approved_skin)}
   <button type="button" id="template-approve-skin" data-token="${esc(skin.token)}">确认项目皮肤</button>
  </section>`:'<section id="template-skin-section"><h2>项目皮肤</h2><p>还没有可确认的字体和配色，请先提炼一对样品。</p></section>'}
  <section><h2>项目候选</h2><p>从本项目样片提取的版式，仅供本项目使用。待审 ${library.project_candidates.filter(r=>r.status==='pending').length} 项。</p>${candidateHelp}${library.project_candidates.map(row=>templateCard(row,'project')).join('')||'<p>暂无候选</p>'}</section>
  <section><h2>公共候选</h2>
   <p>从已交付课节中挑选可跨项目复用的版式。待审 ${library.public_candidates.filter(r=>r.status==='pending').length} 项，需要补充时再提炼。</p>${candidateHelp}
   ${(library.manual_promotions||[]).filter(r=>r.status==='pending_review').map(r=>
    `<p>人工提议 · 待审核 · ${esc(r.summary)}（修订 ${esc(r.revision)} · 来源幕 ${esc(r.scene_id)}）</p>`).join('')}
   <button type="button" id="template-close">提炼已交付课节</button>
   ${library.closure?`<p>结项候选来自 ${library.closure.length} 个已批准交付。</p>`:''}
   ${library.public_candidates.map(row=>templateCard(row,'public')).join('')||'<p>暂无候选</p>'}
  </section>
  <section><h2>骨架选用策略</h2><p>排版时优先参考主动加入的骨架，不改动字体和配色。排除的骨架不会进入本项目候选。</p>
   <p>主动加入优先 ${library.preferred_count||0} 个 · 本项目排除 ${library.excluded_count||0} 个</p>
   <p>当前项目实际使用 · 已批准骨架 ${library.actual_usage?.approved_scene_count||0} 幕 / 新创 ${library.actual_usage?.novel_scene_count||0} 幕</p>
   <label class="checkline"><input type="checkbox" id="allow-novel" ${library.allow_novel!==false?'checked':''}>允许 AI 新创版式</label>
   <h3>本项目已批准版式</h3>${(library.approved_patterns||[]).map(row=>templateCard(row,'approved')).join('')||'<p>暂无批准版本</p>'}
   <h3>已批准公共骨架</h3>${library.approved.map(row=>templateCard(row,'approved')).join('')||'<p>暂无批准版本</p>'}</section>
 </details>`;
}

function wireTemplateLibrary(){
 const panel = $('template-library-panel');
 if(!panel)return;
 const projectId = pid;
 panel.ontoggle = () => panel.open ? templateLibraryOpen.add(projectId) : templateLibraryOpen.delete(projectId);
 const input = $('template-study-input');
 input.oninput = () => templateLibraryDrafts.set(projectId,input.value);
 const pair=project().template_library.imported_sample_pair;
 const importedLine=pair?.ready?`${pair.label} | ${pair.video} | ${pair.project_file}`:'';
 const prefill=$('template-study-prefill');
 if(prefill)prefill.onclick=()=>{input.value=importedLine;templateLibraryDrafts.set(projectId,input.value);input.focus()};
 const imported=$('template-study-use-imported');
 if(imported)imported.onclick=async()=>{
  const job=await act('task',{kind:'template_study',options:{samples:[{label:pair.label,video:pair.video,project_file:pair.project_file}]}});
  if(job)templateLibraryDrafts.delete(projectId);
 };
 $('template-study-run').onclick = async () => {
  const samples = input.value.split('\n').map(line=>line.trim()).filter(Boolean).map(line=>line.split('|').map(value=>value.trim()));
  if(!samples.length||samples.some(row=>row.length<3||row.length>4||row.slice(0,3).some(value=>!value))){
   return toast('每行填写课节名、成片路径、工程路径，用竖线分隔。');
  }
  const job = await act('task',{kind:'template_study',options:{samples:samples.map(([label,video,project_file,sequence_uid])=>
   ({label,video,project_file,sequence_uid}))}});
  if(job){templateLibraryDrafts.delete(projectId);const field = $('template-study-input');if(field)field.value='';}
 };
 $('template-close').onclick = () => act('template_prepare_closure');
 const skin = $('template-approve-skin');
 if(skin)wireIllustrationStyle(skin,project().template_library.skin_candidate);
 for(const button of panel.querySelectorAll('[data-template-review]'))button.onclick = async () => {
  const {scope,token,decision,templateReview:candidate_id}=button.dataset;
  const options = {scope,token,decision,candidate_id};
  const row = project().template_library[scope+'_candidates'].find(x=>x.id===candidate_id);
  if(decision==='reject'){
   options.note=await ask('否决原因');if(!options.note?.trim())return;
  }
  if(decision==='correct'){
   options.applies=await ask('适用条件',row.applies);if(!options.applies?.trim())return;
   options.exceptions=await ask('例外或不适用条件',row.exceptions);if(!options.exceptions?.trim())return;
  }
  await act('template_review',options);
 };
 for(const button of panel.querySelectorAll('[data-skeleton]'))button.onclick=()=>act('template_skeleton_policy',
  {skeleton_id:button.dataset.skeleton,status:button.dataset.status,version:+button.dataset.version});
 const novel=panel.querySelector('#allow-novel');
 if(novel)novel.onchange=async()=>{if(!await act('template_skeleton_policy',{allow_novel:novel.checked}))novel.checked=!novel.checked};
}

const templateBaseRules = projectRules;
projectRules = function(){return templateLibraryMarkup()+templateBaseRules();};
const templateBaseWire = wireProjectRules;
wireProjectRules = function(){templateBaseWire();wireTemplateLibrary();};

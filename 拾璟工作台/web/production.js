'use strict';
const productionTab=value=>value==='style'?'project_rules':['materials','cuts','design','output','project_rules','knowledge','queue'].includes(value)?value:'materials';
const $=id=>document.getElementById(id),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let state=null,pid=new URL(location.href).searchParams.get('project')||localStorage.getItem('shijing-project'),lid=new URL(location.href).searchParams.get('lesson'),tab=productionTab(new URL(location.href).searchParams.get('tab')),sid=null,selected=null,toastTimer,drag=null,pendingState=null;
const roles={intro:'片头',outro:'片尾',person_background:'人物背景板',side:'侧板',full:'全屏底板',sample:'项目样片',sample_project:'样片 Premiere 工程',transition:'转场素材',font:'字体',music:'背景音乐',namebar:'公共人名条（无字底板）',teacher_namebar:'老师专属人名条（已含姓名）',main_video:'正机位视频',side_video:'侧机位视频',audio:'独立音频',script:'文稿',ppt:'PPT',library:'本课素材库',shared_library:'公共素材库'};
const kinds={agent_keying:'设计 Agent 校准人物抠像与构图',prepare_editing:'一键处理口播、文稿与删剪',voice_instruction:'语音描述转文字',inspect:'检查素材',auditions:'提取全部音轨试听',sync:'同步分析',transcribe:'本地转写',documents:'读取文稿与PPT',cuts:'识别冗余候选',rough_audio:'生成粗剪试听',design_preflight:'整课生成前预检',compose:'剪辑并合成人物',design:'生成设计稿（样片优先）',semantic:'理解教学任务',sample:'三分钟样片',full:'完整成片',export:'可编辑工程',export_pr:'PR原生文字编辑包',premiere_produce:'生成 Premiere 工程与成片',premiere_movie_retry:'仅重试渲染本版成片',export_nle:'PR／剪映时间线包',nle_project:'PR／剪映时间线包',key_preview:'预览人物抠像',bundle:'分享规则包',chart:'图表重绘',reference:'参考学习',assemble:'合并已选录制段',audio_preview:'生成已选收音回放',defects:'检查人物跳变',regions:'识别文字区域',sample_rules:'分析项目样片规则',image_search:'联网找图',online:'文字/生图调用',ai_content:'在线内容策划预览',ai_instruction:'在线描述修改预览',ai_probe:'验证API连接与格式'};
const statuses={queued:'排队中',running:'处理中',done:'已完成',blocked:'需要处理',failed:'处理失败',interrupted:'可恢复',paused:'已暂停',budget_paused:'因额度暂停',waiting_resource:'等待本机模型资源',cancelling:'正在取消',cancelled:'已取消',superseded:'已被新版替代',needs_fallback_confirm:'等待确认是否回退'};
kinds.local_instruction='本机理解修改意见';
kinds.template_study='提炼两层模板库';
function toast(t){$('toast').textContent=t;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,10000)}
async function api(url,data){let r=await fetch(url,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{}),v=await r.json();if(!r.ok)throw Object.assign(Error(v.error||'操作未完成'),{status:r.status});return v}
let refreshTicket=0,scopeVersion=0;
let pickLessonStage=!new URL(location.href).searchParams.has('tab');
const lessonStageText={materials:'素材准备',design_review:'待审核',design:'待审核',
 confirm_design:'待整课确认',premiere:'Premiere 制作',completed:'成片已发布'};
function project(){return state?.project?.id===pid?state.project:null}function lesson(){return project()?.lessons.find(l=>l.id===lid)}function scene(){return lesson()?.scenes.find(s=>s.id===sid)}
function agentRouteLabel(kind){
 const route=state?.agent_settings?.routes?.[kind];
 if(!route?.backend||!route?.model)return kind==='analysis'?'分析 Agent':'设计 Agent';
 return `${route.backend==='antigravity'?'Antigravity':route.backend==='codex'?'Codex':route.backend}（${route.model}）`;
}
function agentRouteSummary(kind){
 const settings=state?.agent_settings;
 const route=kind==='image_generation'?settings?.image_generation:settings?.routes?.[kind];
 if(!route?.backend||!route.model||!route.reasoning_effort)return '未配置';
 return [route.backend,route.model,route.reasoning_effort].join(' · ');
}
function storyboardSkinReady(){
 const skin=project()?.template_library?.approved_skin;
 if(!skin||!['写实为主','统一插画','以现有课件或实拍为主'].includes(skin.image_style))return false;
 if(skin.image_style!=='统一插画')return true;
 const desc=skin.image_style_description;
 if(typeof desc==='string'&&desc.trim())return true;
 const spec=skin.image_style_spec;
 return !!spec&&['medium','line_style','palette'].every(key=>typeof spec[key]==='string'&&spec[key].trim())&&
  ['medium','line_style','palette','texture','perspective','references','forbidden'].every(key=>
   spec[key]==null||typeof spec[key]==='string'&&[...spec[key].trim()].length<=200);
}
function storyboardFailureGuidance(job){
 const source=String(job?.raw_error||job?.error||job?.message||'');
 const saved=job?.failure_guidance;
 if(job?.status==='budget_paused'&&job.quota_snapshot&&saved?.action_target==='queue'){
  return {code:saved.code,summary:(job.quota_snapshot.summary||'配图额度未确认')+'。请确认额度后重试',action_target:'queue',action_label:'查看配图额度'};
 }
 const targets=['project_skin','template_library','agent_settings','cuts','materials','design'];
  const cleanDetail=value=>typeof value==='string'&&value.length>0&&value.length<=240&&value===value.trim()&&/[\u4e00-\u9fff]/.test(value)&&!/(?:traceback|\b[A-Za-z_][\w.]*(?:Error|Exception)\s*:|[/\\:\r\n\x00-\x1f])/i.test(value);
  const fallback={code:'unknown',summary:'设计稿生成未完成，请检查本课设计稿和任务设置后重试。',action_label:'前往剪辑与文稿',action_target:'cuts'};
  if(source.trim().startsWith('设计 Agent 打回本版')){
   const unsafe=/(?:traceback|\b(?:[A-Za-z_][\w.]*)?(?:Error|Exception)\s*:|\\|[A-Za-z]:|\/(?:etc|Users|home|tmp|var)\/|\.(?:py|js|json|exe|ps1)\b|[\x00-\x1f\x7f-\x9f])/i.test(source);
   const brief=unsafe?'审核意见包含无法安全展示的内容':source.trim().slice(0,200);
   const hasDesign=!!(job?.has_existing_design||job?.design_exists||saved?.action_target==='design');
   return {code:'review_rejected',summary:`设计审核退改：${brief}。请点「继续」按审核意见自动重算。`,action_label:hasDesign?'查看设计稿':'前往剪辑与文稿',action_target:hasDesign?'design':'cuts'};
  }
  if(/(?:Traceback|\b[A-Za-z_][\w.]*(?:Error|Exception)\s*:|[/\\:\r\n\x00-\x1f])/i.test(source))return fallback;
  if(cleanDetail(source)&&/(?:第\s*\d+\s*幕|实际出字倒序|出场顺序|reveal_at|storyboard-checks\.json|渲染包装|讲师头顶|讲师底边|悬空截断|图文比|侧板应使用)/.test(source))return {code:'unknown',summary:`设计稿校验未通过：${source}。请检查本课设计稿和任务设置后重试。`,action_label:'前往剪辑与文稿',action_target:'cuts'};
  if(cleanDetail(source)&&/(?:生图未通过|Codex 生图)/.test(source)){
   const reason=source.includes('生图未通过')?source.split('生图未通过',2)[1].replace(/^[： ；]+/,''):source;
   return {code:'image_generation',summary:`分镜配图生成未通过${reason?'：'+reason:''}。请检查生图设置后重试。`,action_label:'前往 Agent 设置',action_target:'agent_settings'};
  }
 if(saved?.code==='unknown'&&cleanDetail(source)&&targets.includes(saved.action_target))return {...saved,summary:`设计稿校验未通过：${source}。请检查本课设计稿和任务设置后重试。`};
  if(saved&&targets.includes(saved.action_target)&&typeof saved.summary==='string'&&!/(?:Traceback|\b[A-Za-z_][\w.]*(?:Error|Exception)\s*:|[/\\:\r\n\x00-\x1f])/i.test(saved.summary))return saved;
 if(/项目皮肤|配图风格/.test(source))return {code:'skin_unapproved',summary:'项目皮肤或配图风格尚未批准，请先到项目皮肤确认。',action_label:'前往项目皮肤',action_target:'project_skin'};
 if(/样片|骨架/.test(source))return {code:'sample_missing',summary:'项目样片或模板依据需要补齐，请检查两层模板库。',action_label:'前往两层模板库',action_target:'template_library'};
 if(/usage_limit|用量|额度|429/i.test(source))return {code:'agent_quota',summary:'设计 Agent 用量已达上限，请在额度恢复后重试。',action_label:'前往 Agent 设置',action_target:'agent_settings'};
 if(/route_missing|backend_unavailable|model_unavailable|cli_missing|后端|型号|模型|CLI|Agent 设置|Agent 后端设置|配置/i.test(source))return {code:'agent_config',summary:'设计 Agent 配置不可用，请检查 Agent 设置。',action_label:'前往 Agent 设置',action_target:'agent_settings'};
 if(/timeout_without_salvage|invalid_response|超时|无法使用的结果|缺少 plan 或 draft/i.test(source))return {code:'agent_timeout_or_format',summary:'设计 Agent 超时或返回结果无法使用，请检查 Agent 设置后重试。',action_label:'前往 Agent 设置',action_target:'agent_settings'};
 if(/粗剪|删剪|口播|跳帧/.test(source))return {code:'cuts',summary:'剪辑或口播时间依据需要核对，请返回剪辑与文稿。',action_label:'前往剪辑与文稿',action_target:'cuts'};
 if(/素材|文件/.test(source))return {code:'materials',summary:'生成所需素材无法使用，请检查素材准备。',action_label:'前往素材准备',action_target:'materials'};
 if(cleanDetail(source))return {code:'unknown',summary:`设计稿校验未通过：${source}。请检查本课设计稿和任务设置后重试。`,action_label:'前往剪辑与文稿',action_target:'cuts'};
  return fallback;
}
function goToGuidanceTarget(target){
 if(target==='agent_settings')return $('open-agent-settings')?.click();
 const destination={output:'output',queue:'queue',project_rules:'project_rules',project_skin:'project_rules',template_library:'project_rules',cuts:'cuts',materials:'materials',design:'design'}[target];
 if(!destination)return;
 tab=destination;workbenchURL(true);render();
 if(target==='queue')return $('quota-guard')?.scrollIntoView({block:'start'});
 if(target==='project_skin'||target==='template_library'){
  const panel=$('template-library-panel');if(panel){panel.open=true;templateLibraryOpen.add(pid)}
  (target==='project_skin'?$('template-skin-section')||$('template-study-section')||panel:$('template-study-section')||panel)?.scrollIntoView({behavior:'smooth',block:'start'});
 }else window.scrollTo(0,0);
}
function wireGuidanceLinks(root=document){
 root.querySelectorAll('[data-guidance-target]').forEach(button=>button.onclick=()=>goToGuidanceTarget(button.dataset.guidanceTarget));
}
function changeScope(projectId,lessonId=null){scopeVersion++;pid=projectId;lid=lessonId;sid=null;selected=null;drag=null;pendingState=null;if(state){$('project-work').hidden=true;$('tab-content').replaceChildren()}}
async function act(action,extra={},reportError=null,onCommitted=null){
 const scope=scopeVersion;
 try{
  if(action==='restore_version'){
   const impact=await api('/api/production',{action:'preview_restore_version',project_id:pid,revision:extra.revision});
   if(scope!==scopeVersion||!confirmRestoreImpact(impact))return null;
   extra={...extra,expected_revision:impact.current_revision};
  }
  const guards={};
  if(['approve_scene','lock'].includes(action))guards.expected_signature=scene()?.review_signature;
  if(action==='approve_design')guards.expected_design_signature=lesson()?.review_signature;
  if(action==='approve_sample')guards.artifact_id=lesson()?.workflow?.steps.output.sample_id;
  const client_op_id=extra.client_op_id||crypto.randomUUID();
  const result=await api('/api/production',{action,project_id:pid,lesson_id:lid,...guards,...extra,client_op_id});
  if(scope!==scopeVersion)return null;
  onCommitted?.();
  if(result?.memory_sync?.status==='pending')toast(result.notice||'项目已保存，复盘文件待同步');
  if(['create','import_existing'].includes(action)){changeScope(result.id);localStorage.setItem('shijing-project',pid)}
  if(action==='edit_layer'&&extra.interactive===true||action==='promote_manual_rule'&&extra.preview===true)return result;
  await refresh();
  return result;
 }catch(e){
  if(scope===scopeVersion){
   if(reportError)await reportError(e.message,e.status);else toast(e.message);
   if(action==='edit'&&document.querySelector('#design-canvas [transform]'))render();
  }
  return null;
 }
}
async function ask(title,value=''){const d=$('text-dialog');$('dialog-title').textContent=title;$('dialog-value').value=value;d.returnValue='';d.showModal();return new Promise(resolve=>d.addEventListener('close',()=>resolve(d.returnValue==='ok'?$('dialog-value').value:null),{once:true}))}
function projectState(id){return api('/api/production-state'+(id?'?project='+encodeURIComponent(id):''))}
function projectSummary(id,lessonId){
 const params=new URLSearchParams();
 if(id)params.set('project',id);
 if(lessonId)params.set('lesson',lessonId);
 return api('/api/production-summary?'+params);
}
function syncLessonSelection(){
 const d=project();
 if(d&&!d.lessons.some(l=>l.id===lid)){
  lid=d.lessons[0]?.id;
  sid=null;
  selected=null;
 }
}
async function refresh(){
 const scope=scopeVersion,ticket=++refreshTicket,active=()=>scope===scopeVersion&&ticket===refreshTicket;
 pendingState=null;
 let fresh=await projectState(pid);
 if(!active())return;
 if(!fresh.project){
  const next=visibleProjects(fresh).find(item=>projectStatus(item)==='active');
  if(next){
   fresh=await projectState(next.id);
   if(!active())return;
   pid=next.id;
   localStorage.setItem('shijing-project',pid);
  }else{
   pid=null;
   lid=null;
   localStorage.removeItem('shijing-project');
   const url=new URL(location.href);
   for(const key of ['project','lesson','view','scene','filter','q'])url.searchParams.delete(key);
   history.replaceState(null,'',url);
  }
 }
 if(fresh.project&&fresh.project.id!==pid)return;
 state=fresh;
 syncLessonSelection();
 if(pickLessonStage&&lesson()){
  const next={completed:'output',premiere:'output',confirm_design:'design',design_review:'design'};
  if(next[lesson().stage])tab=next[lesson().stage];
  pickLessonStage=false;
 }
 if(lesson()&&!lesson().scenes.some(s=>s.id===sid))sid=lesson().scenes[0]?.id;
 render();
}
function buttons(names){return names.map(k=>{
 const needsAudio=['transcribe','cuts','rough_audio','compose','design','semantic','sample','full','export','export_nle'].includes(k);
 let reason='';
 if(needsAudio&&!lesson()?.main_audio_ready)reason='请先在「剪辑与文稿」确认主收音';
 else if(k==='design')reason=lesson()?.design_generation_issue||'';
 else if(k==='semantic')reason=lesson()?.design_rebuild_issue||'';
 return `<button data-task="${k}" class="${['design','sample','full'].includes(k)?'primary':''}" ${reason?'disabled title="'+esc(reason)+'"':''}>${esc(kinds[k])}</button>${k==='design'?'<label class="checkline"><input type="checkbox" id="according-to-ppt">根据 PPT 生成</label>':''}`;
}).join('')}
function render(){
 const d=project(),l=lesson();
 renderProjectNavigation(d);
 $('empty').hidden=!!d;
 $('project-work').hidden=!d;
 if(!d)return;
 renderSaveState();
 if(typeof renderMultilessonBoard==='function')renderMultilessonBoard(d);
 $('project-name').textContent=d.name;
 $('lesson-name').textContent=l?.name||'项目设置';
 $('lesson-state').textContent=l?`${l.scenes.length} 段设计 · ${l.scenes.filter(s=>s.review_current).length} 段已有通过记录`:'添加课节后开始制作';
 document.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('active',b.dataset.tab===tab));
 rememberQueueSettingsView();
 const content=$('tab-content');
 content.querySelectorAll('[data-cut-player]').forEach(player=>player.pause());
 if(!l&&tab==='materials'){
  content.innerHTML=assetImportProgress()+assetManagerBar()+sharedMaterials();
  wireAssetImport();
  wireAssetManager();
  return;
 }
 if(!l&&['cuts','design','output'].includes(tab)){
  content.innerHTML='<div class="empty">先在项目侧栏添加课节。</div>';
  return;
 }
 const preflight=readinessCard(l?.readiness_preflight,$('readiness-preflight')?.open);
 content.innerHTML=preflight+({materials:materials,cuts:cuts,design:design,output:output,project_rules:projectRules,knowledge:projectKnowledge,queue:queue}[tab])();
 if(tab==='queue'){
  // The layered workflow keeps only sessions and jobs from the original queue markup.
  content.insertAdjacentHTML('afterbegin',quotaPanel(state.codex_quota,state.quota_guard));
  if(!$('call-details'))content.insertAdjacentHTML('beforeend',callDetails(d,l,d.cost_summary));
  content.insertAdjacentHTML('beforeend',storagePanel());
  wireStoragePanel();
  wireQuotaGuard();
 }
 wire();
 if(tab==='design'&&scene()&&typeof wireSkeletonDecision==='function')wireSkeletonDecision(content,scene());
}
function assetRows(source,list){
 return list.map(role=>{
  const asset=source[role],managed=managedRows(role),current=managed.find(item=>item.status==='active');
  const library=isAssetLibrary(role),candidate=isAssetCandidate(role);
  let name=asset?(current?.display_name||asset.display_name||asset.path.split(/[\\/]/).at(-1)):'尚未选择';
  if(library)name=asset?(asset.file_count?'已添加 '+asset.file_count+' 个文件':'已关联素材库'):'尚未添加';
  else if(candidate&&role!=='font'&&project()?.workflow_version===2)name=role==='transition'?'Premiere 出片时选用':`由 ${agentRouteLabel('design')} 按分镜选择`;
  const optional=library||['music','font','script','ppt','side_video','audio','namebar','teacher_namebar','sample_project','transition'].includes(role);
  const instruction=library?(role==='shared_library'?'标题框、角标、重点内容衬底等 · 支持所有文件类型':'图片、视频、音频、文档等 · 支持所有文件类型'):
   (role==='sample'?'整课生成必需 · ':optional?'可选 · ':'必选 · ')+'将文件拖到此处，或点击浏览 · '+assetAccept(role);
  const button=library?'添加文件':role==='font'?'添加字体':backgroundRoles.includes(role)?'添加底板':role==='transition'?'添加转场':asset?'更换文件':'浏览文件';
  return `<div class="asset-row asset-drop" data-asset-drop="${role}">
   <span>${library?'素材库':esc(roles[role])}</span>
   <div class="path">${candidate?'<small>候选：'+managed.filter(item=>item.status!=='archived').length+' 款 · 可多选添加</small>':''}
    <strong title="${asset&&!library?esc(asset.path):''}">${esc(name)}</strong>
    ${role==='font'?'<small>'+(project()?.workflow_version===2?'':'正文使用上方字体 · ')+esc(fontMaterialSummary(managed))+'</small>':''}
    <small>${instruction}</small></div>
   <div class="asset-buttons"><button data-asset="${role}" ${library?'aria-label="添加'+roles[role]+'文件"':''}>${button}</button>
   ${managed.length?'<button data-open-asset-manager="'+role+'">管理</button>':''}
   ${library?'<button data-asset-folder="'+role+'">选择文件夹</button>':''}</div>
   <input type="file" hidden data-asset-input="${role}" ${library?'':'accept="'+assetAccept(role)+'"'} ${library||candidate?'multiple':''}>
   ${library?'<input type="file" hidden multiple webkitdirectory data-asset-directory="'+role+'">':''}</div>`;
 }).join('');
}
function sampleFontPanel(){
 const d=project(),status=d.sample_font_status||{},fonts=status.fonts||[];
 if(d.workflow_version!==2)return '';
 const uploaded=managedRows('font').filter(row=>row.status!=='archived'),local=d.local_font_library||[];
 return `<section class="panel"><h2>样片工程字体检查</h2><p class="muted">${esc(status.check_status==='missing_unresolved'?'已登记缺字体，需补提供后继续':status.check_status==='resolved'?'缺字体已补齐':status.check_status==='checked_ok'?'已检查，无缺字体':'未提示缺字体，默认直接使用样片工程字体')}</p>${fonts.length?fonts.map((font,i)=>{const rep=status.replacements?.[font.postscript_name];return `<div class="fields"><label class="checkline"><input type="checkbox" data-sample-missing="${i}" ${status.missing_fonts?.includes(font.postscript_name)?'checked':''}>${esc(font.postscript_name)} · 样片使用 ${font.usage_count} 处</label><select data-sample-replacement="${i}"><option value="">未选择替代</option>${uploaded.map(a=>`<option value="uploaded:${esc(a.id)}" ${rep?.kind==='uploaded'&&rep.path===a.path?'selected':''}>上传：${esc(a.display_name)}</option>`).join('')}${local.map((a,j)=>`<option value="local_library:${j}" ${rep?.kind==='local_library'&&rep.path===a.path?'selected':''}>本机字体库：${esc(a.postscript_name)}</option>`).join('')}</select></div>`}).join(''):'<p class="muted">请先关联样片 Premiere 工程。</p>'}<div class="actions"><button type="button" id="save-sample-font-check" ${fonts.length?'':'disabled'}>保存字体检查</button><button type="button" data-open-asset-manager="font">上传替代字体</button></div></section>`;
}
function namebarPanel(d,l){
 if(d.workflow_version!==2)return `<section class="panel"><h2>讲师与人名条</h2><p class="muted">人名条支持图片或视频。素材已有正确姓名时，核对后直接复用；没有才填写讲师资料。视频人名条在讲师开场和结尾各静音播放一次，设计稿显示代表帧。暂时没有资料时，可先进入剪辑，开场设计审核前再补。</p><div class="fields"><label>姓名<input id="teacher-name" value="${esc(d.instructor?.name||'')}"></label><label>单位<input id="teacher-unit" value="${esc(d.instructor?.unit||'')}"></label><label>职称<input id="teacher-title" value="${esc(d.instructor?.title||'')}"></label><label class="checkline"><input id="namebar-verified" type="checkbox" ${d.shared.namebar?.contains_name_verified?'checked':''} ${d.shared.namebar?'':'disabled'}>已核对提供的人名条包含当前讲师正确姓名${d.shared.namebar?'':'（请先关联人名条素材）'}</label></div><div class="actions"><button type="button" id="save-teacher">保存已核对资料</button></div></section>`;
 const teacher=l.instructor?.name?l.instructor:d.instructor||{},spec=l.namebar_spec||{};
 return `<section class="panel"><h2>讲师与人名条</h2><p class="muted">情况一：公共人名条是无字底板，工程另加可编辑姓名文字层。情况二：本课老师专属人名条已含姓名，工程只放这一层。位置和出入场从样片工程学习。</p><p>当前：${esc(spec.mode==='teacher_asset'?'情况二 · 老师专属人名条':spec.mode==='blank_shared_with_text'?'情况一 · 公共无字条 + 原生文字':'尚未关联人名条')}</p><div class="fields"><label>本课讲师姓名<input id="teacher-name" value="${esc(teacher.name||'')}"></label><label>单位<input id="teacher-unit" value="${esc(teacher.unit||'')}"></label><label>职称<input id="teacher-title" value="${esc(teacher.title||'')}"></label></div><div class="actions"><button type="button" id="save-teacher">保存本课已核对讲师资料</button></div></section>`;
}
function sharedMaterials(){
 const roles=['intro','outro','person_background','side','full','sample','sample_project','transition','font','music','namebar','shared_library'];
 return `<section class="panel"><h2>项目公共素材</h2>${assetRows(project().shared,roles)}</section>`;
}

function materials(){const d=project(),l=lesson();return `${assetImportProgress()}${assetManagerBar()}<p class="muted">浏览或拖入文件会复制到本机项目素材目录，保留原文件。大视频分块导入并显示进度，不上传云端。侧板、全屏和人物背景可导入多款，由 ${esc(agentRouteLabel('design'))} 按分镜选用。样片 Premiere 工程和转场素材可按需用于出片。</p><div class="notice">画面与主收音独立选择。先提取所有候选音轨，试听后选择，再确认同步；多机位不会作为重复口播删除。</div><div class="grid-two"><section class="panel"><h2>本课素材</h2>${assetRows(l.assets,['main_video','side_video','teacher_namebar','audio','script','ppt','library'])}<div class="actions">${buttons(['inspect'])}</div></section>${sharedMaterials()}</div>${namebarPanel(d,l)}${sampleFontPanel()}${recordingPreparation()}<div class="workflow-continue"><button type="button" class="primary" id="workflow-materials-next" hidden></button></div>`}
function recordingPreparation(){const l=lesson();return `<details id="workflow-recordings"><summary>多段录制：每段单独选择收音与同步</summary><section class="panel"><p class="muted">按课程顺序添加录制段；同一段的正、侧机位属于一组。每组独立选择音轨并确认偏移后合并，再进行转写与剪辑。</p><div class="actions"><button id="add-recording">添加录制段</button>${buttons(tab==='cuts'?['auditions','assemble']:[])}</div>${(l.recordings||[]).filter(g=>g.id).map((g,i)=>`<div class="artifact"><strong>第${i+1}段</strong><p class="muted">正机位：${esc(g.main)}<br>侧机位：${esc(g.side||'未提供')}<br>收音：${esc(g.selected_audio?.path||'未选择')}</p><label>音画偏移（秒）<input id="recording-offset-${g.id}" type="number" step="0.001" value="${g.av_offset}"></label><button data-recording-sync="${g.id}">${g.sync_confirmed?'更新同步确认':'确认本段同步'}</button></div>`).join('')}</section></details>`}
function audioPreparation(){const d=project(),l=lesson();
 const main=l.assets?.main_video, source=main?.fingerprint||main?.path;
 const matchesSource=key=>key&&source&&(typeof key==='string'?key===source:key.path===source.path&&key.bytes===source.bytes&&key.mtime_ns===source.mtime_ns);
 const keying=l.keying&&(!l.keying_source||matchesSource(l.keying_source))?l.keying:matchesSource(d.keying_source)?d.keying:null;
 const legacy=d.workflow_version!==2;
 const tracks=(l.auditions||[]).map((a,i)=>({a,i})), selected=l.selected_audio;
 const current=selected&&tracks.find(({a})=>!a.recording_id&&a.source===selected.path&&a.stream_index===selected.stream_index&&a.channel===selected.channel);
 const others=tracks.filter(track=>track!==current);
 const trackMarkup=tracks=>tracks.map(({a,i})=>`<div class="track"><strong>${a.recording_id?'第'+(l.recordings.filter(g=>g.id).findIndex(g=>g.id===a.recording_id)+1)+'录制段 · ':''}${esc(roles[a.role])} · 音轨 ${a.stream_index} · ${esc({stereo:'原声道',left:'左声道',right:'右声道'}[a.channel])}</strong><small>${esc(a.source)}</small><audio controls preload="none" src="${a.path_url}"></audio>${a===current?.a?'<span>当前主收音</span>':`<button data-select-track="${i}">使用这条收音</button>`}</div>`).join('');
 return `<section class="panel" id="workflow-audio"><h2>选择主收音</h2>${l.selected_audio?`<p>当前：${esc(l.selected_audio.path)} · 流 ${l.selected_audio.stream_index} · ${esc(l.selected_audio.channel)}</p>`:'<p class="muted">尚未选择</p>'}${trackMarkup(current?[current]:[])}${l.selected_audio&&others.length?`<details><summary>其他试听音轨（${others.length} 条）</summary>${trackMarkup(others)}</details>`:trackMarkup(others)}<div class="actions">${buttons(['auditions','sync'])}</div><div class="fields"><label>音频相对视频偏移（秒）<input id="av-offset" type="number" step="0.001" value="${l.av_offset}"></label><div><p class="muted">正数表示：视频时刻加偏移后读取音频。分析结果需实际试听核对。</p><button id="confirm-sync">${l.sync_confirmed?'更新同步确认':'我已核对同步'}</button></div></div></section>${legacy?`<details><summary>手动调整人物抠像与构图</summary><section class="panel"><div class="fields"><label>抠像方式<select id="key-method"><option value="colorkey">按颜色</option><option value="chromakey" ${keying?.method==='chromakey'?'selected':''}>按色度</option></select></label><label>裁去绿幕外布边（可空）<input id="key-crop" placeholder="x,y,宽,高" value="${esc(keying?.crop?.join(',')||'')}"></label><label>绿幕颜色<input id="key-color" value="${esc(keying?.color||'')}"></label><label>色键范围<input id="key-similarity" type="number" step="0.01" value="${keying?.similarity??.07}"></label><label>边缘柔化<input id="key-blend" type="number" step="0.01" value="${keying?.blend??.02}"></label><label>人物大小倍数<input id="key-scale" type="number" step="0.05" value="${keying?.scale??1}"></label><label>人物水平偏移<input id="key-x" type="number" value="${keying?.x||0}"></label><label>人物垂直偏移<input id="key-y" type="number" value="${keying?.y||0}"></label></div><div class="actions"><button id="save-keying">保存构图参数</button>${buttons(['key_preview','defects','compose'])}</div>${l.key_preview?`<div class="canvas"><svg viewBox="0 0 1920 1080"><image href="${l.key_preview.background.path_url}" width="1920" height="1080"/><image id="teacher-drag" href="${l.key_preview.foreground.path_url}" x="${l.key_preview.x}" y="${l.key_preview.y}" width="${l.key_preview.w}" height="${l.key_preview.h}"/></svg></div><p class="muted">拖动人物预览后保存构图参数，重新合成后生效。</p>`:''}</section></details>`:''}`}
function scriptDiffBasis(l){
 if(l.script_diff_dirty)return '<p role="status">收音或偏移已更新，待重算差异</p>';
 const basis=l.script_diff_basis;
 if(!basis)return '';
 const audio=(basis.audio_path||'').split(/[\\/]/).pop();
 return `<p class="muted">比对收音 ${esc(audio)} · 音轨 ${esc(basis.stream_index??'—')} ${esc(basis.channel||'')} · 偏移 ${Number(basis.av_offset).toFixed(3)} 秒 · 转写摘要 ${esc(basis.transcript_signature.slice(0,12))}</p>`;
}
function cutReceipt(l){
 const r=l.last_cut_receipt;
 if(!r||r.input_version!==l.input_version||r.preview_signature!==l.rough_signature)return '';
 return `<div class="notice" role="status">已选 ${r.selected_count} 段 · 新增 ${r.added_count} · 启用 ${r.enabled_count} · 合并 ${r.merged_count} · 跳过 ${r.duplicate_skipped_count}
  <p>净删 ${r.net_deleted_seconds.toFixed(2)} 秒 · 预计正文 ${r.expected_body_duration.toFixed(2)} 秒 · ${r.join_count} 个接点</p>
  ${r.can_undo?`<button type="button" id="undo-cut-batch" data-batch="${esc(r.batch_id)}">撤销本批删剪</button>`:''}</div>`;
}
function cuts(){
 const l=lesson();
 return recordingPreparation()+audioPreparation()+cutsWorkspace(l)+`${(l.defect_candidates||[]).map(r=>`<div class="artifact"><p>人物画面 ${r.source_start.toFixed(2)}—${r.source_end.toFixed(2)}秒 · ${esc(r.reason)} · ${r.reviewed?'已核对':'待核对'}</p><div class="actions"><button data-seek-source="${Math.max(0,r.source_start-1)}">播放附近</button><button data-defect="${r.id}" data-choice="cover">在知识点处用全屏覆盖</button><button data-defect="${r.id}" data-choice="ignore">这是正常动作 忽略</button></div></div>`).join('')}`;
}
function design(){const l=lesson(),s=scene();return `${designSkillsNotice()}${productionAINotice()}${productionAIReviewPanel()}<div class="actions">${buttons(['design','semantic'])}<button data-open-project-rules>项目规则与批量预览</button><button id="regenerate-scene">仅重新排版本段</button></div>${l.design_generation?`<div class="notice">最近生成：${new Date(l.design_generation.at*1000).toLocaleString()} · 已重算 ${l.design_generation.refreshed_scenes.length} 段 · 段前标记 ${l.design_generation.marker_count} 处${l.design_generation.locked_skipped.length?' · 锁定保留 '+l.design_generation.locked_skipped.join('、'):''}。人工修改优先保留，其余画面按当前规则生成。</div>`:''}<p class="muted">在画面上选择正文或图片并拖动；双击文字可直接改字，按 Ctrl＋Enter 保存。精修可改对齐与字号；Ctrl＋Z 撤销，修改记录可点回某一步。标题仍保持模板样式。每次调整自动保存，仅本段重新待审。</p>${s?`<div class="design-grid"><div class="scene-list">${l.scenes.map(x=>`<button class="scene-row ${x.id===sid?'active':''}" data-scene="${x.id}">${esc(x.plan.scene.title)}<small>${x.id} · ${x.locked?'已锁定':x.review_current?'当前版本通过':'待审核'}</small></button>`).join('')}</div><div><div id="design-canvas" class="canvas">${s.preview_svg}</div><div class="canvas-label"><span>${s.plan.scene.start.toFixed(1)}—${s.plan.scene.end.toFixed(1)}秒</span><span>1920×1080 · ${esc(s.plan.mode_label)}</span></div>${backgroundSelectionPanel()}<p class="muted">本段段前标记：${(s.plan.layout?.nodes||[]).filter(n=>n.marker).length} 处 · ${s.plan.rule_application?.refreshed?'已按当前规则重算':'已有版本'} · 字号沿用已确认基准</p><details><summary>查看本段采用的规则</summary><ul>${(s.plan.rule_trace||[]).map(r=>`<li>${esc(r.id)} ${esc(r.title)}：${esc(r.reason)}</li>`).join('')}</ul></details><div class="issues">${(s.review_blockers||s.plan.blockers).map(esc).join('<br>')}</div><div class="actions"><button data-mode="presenter">仅讲师</button><button data-mode="side">人物＋侧板</button><button data-mode="full">全屏</button><button id="confirm-content">我已核对本段内容</button><button id="approve-scene" class="primary">本段通过</button><button id="undo-scene">撤销本段上次修改</button><button id="lock-scene">${s.locked?'解锁':'锁定'}</button></div>${sceneDesignSkills()}${textEditorPanel()}<section class="panel property"><h3>画面内调整</h3><p id="object-label" class="muted">选择画面中的文字或图片</p><div class="fields"><label>横向位置<input id="object-x" type="number"></label><label>纵向位置<input id="object-y" type="number"></label><label>文字框/图片宽度<input id="object-w" type="number"></label><label>图片高度<input id="object-h" type="number"></label><label>本段出现时机（秒）<input id="object-time" type="number" step="0.033"></label></div><label>正文内容<textarea id="object-text" rows="3"></textarea></label><div class="actions"><button id="apply-object">保存选中对象</button></div><label>用一句话修改<input id="instruction" placeholder="例如：正文字间距大一点／选中的段落左对齐／段间距增加8像素"></label><div class="actions"><button id="apply-instruction">应用描述中的修改</button><button id="record-instruction">麦克风描述修改</button><span id="voice-instruction-state" class="muted"></span></div></section><details><summary>从已提供的PPT或素材库选图</summary><div class="figure-library">${(l.media_library||[]).map((m,i)=>`<button data-library-figure="${i}"><img loading="lazy" src="${m.path_url}" alt=""><small>${esc(m.label)}</small></button>`).join('')||'请先读取文稿/PPT及素材库'}</div></details><details><summary>本段实际口播与判断依据</summary><p>${esc(l.words.filter(w=>s.plan.scene.start<=w.start&&w.start<s.plan.scene.end).map(w=>w.display||w.text).join(''))}</p><p>${esc((s.semantic?.result?.analysis?.task_summary)||'基础文字线索或既有项目人工修改')}</p></details></div></div>`:'<div class="empty">先读取文稿/PPT、完成剪辑与人物合成，再生成设计稿。导入现有两节课时可复用已通过的粗剪。</div>'}`}
function safeDownloadName(lessonName,version,ext,suffix=''){
 const base=String(lessonName||'课节').replace(/[<>:"/\\|?*\x00-\x1f\x7f]/g,'－').replace(/\s+/g,' ').trim()||'课节';
 return `${base}_v${version}${suffix}.${ext}`;
}
function deliveryFilename(a,l,version,key,ext=key,suffix=''){
 return a.download_files?.[key]?.filename||(a.download_basename?a.download_basename+suffix+'.'+ext:
  safeDownloadName(a.lesson_name_at_delivery||l.name,version,ext,suffix));
}
function downloadHref(url,filename){return `${url}${url.includes('?')?'&':'?'}download=${encodeURIComponent(filename)}`}
const previewLabel='离线预览成片（转场近似，正式交付以 Premiere 宿主渲染为准）';
async function confirmPremiereDelivery(){
 const l=lesson(),version=l.next_premiere_version,scope=scopeVersion;
 if(!Number.isInteger(version)){toast('请刷新课节后再确认版本');return null}
 const dialog=document.createElement('dialog');
 dialog.innerHTML='<form method="dialog"><h2>确认本次交付</h2><p>'+esc(l.name)+' · V'+version+'</p>'+
  '<label>目标帧率<select required name="fps"><option value="">请选择帧率</option><option value="25">25 fps</option><option value="30">30 fps</option></select></label>'+
  '<p>可编辑 Premiere 工程（.prproj）、已批准时间线、工程与成片回读报告</p>'+
  '<p>MP4 · '+previewLabel+'</p>'+
  '<div class="actions"><button value="cancel" formnovalidate>取消</button><button class="primary" value="ok">确认并生成 V'+version+'</button></div></form>';
 const select=dialog.querySelector('select');
 select.value=$('premiere-fps')?.value??String(project().output?.fps||'');
 document.body.append(dialog);
 dialog.showModal();
 await new Promise(resolve=>dialog.addEventListener('close',resolve,{once:true}));
 dialog.remove();
 if(dialog.returnValue!=='ok'||scope!==scopeVersion||lesson()?.id!==l.id)return null;
 return {fps:Number(select.value),fps_confirmed:true,target_version:version};
}
function premiereProjectOutput(l,current){
 const projects=l.artifacts.filter(a=>a.kind==='premiere_project').slice().sort((a,b)=>(b.pr_project?.version||0)-(a.pr_project?.version||0));
 if(!projects.length)return '';
 const states={pending:'待人工验收',passed:'人工验收通过',failed:'人工验收未通过'};
 const checks={media:'媒体链接已核对',editability:'文字、原生形状和遮罩可编辑',animation:'动画和切点已核对'};
 const awaiting=!l.design_approval;
 return '<section class="panel"><h2>Premiere 工程与人工验收</h2>'+(awaiting?'<p class="notice">当前设计稿有未确认改动。以下历史工程仍可查看与下载；确认整课设计稿后可生成新版。</p>':'')+projects.map(a=>{
  const review=a.host_review||{},dependencies=review.dependencies||[],version=a.pr_project.version;
  const filename=ext=>deliveryFilename(a,l,version,ext);
  const reportName=deliveryFilename(a,l,version,'structure_report','json','-工程回读');
  const timelineName=deliveryFilename(a,l,version,'approved_timeline','json','-已批准时间线');
  const encoder=a.movie?.encoder;
  const differences=a.movie?.known_differences?.length?a.movie.known_differences:a.known_differences||[];
  const methods={directional_soft_wipe_fade:'平滑方向擦除与渐隐',linear_fade:'线性渐变',
   linear_interpolation:'线性插值',static_parameter:'保留静态参数'};
  const preview='<p><strong>MP4 · '+previewLabel+'</strong></p>'+
   (encoder?.fallback_reason?'<p class="notice">编码器已自动回退：'+esc(encoder.actual||'libx264')+'（原因：'+esc(encoder.fallback_reason)+'）</p>':
    encoder?.actual?'<p class="muted">编码器 · '+esc(encoder.actual)+'</p>':'')+
   (differences.length?'<details><summary>离线预览已知差异（以 Premiere 宿主渲染为准）</summary><ul>'+
    differences.map(d=>'<li>'+esc([d.match_name,'× '+d.count,methods[d.approximation]||d.approximation,
     '分镜 '+(d.scenes||[]).join('、')].join(' · '))+'</li>').join('')+'</ul></details>':'');
  const tag=esc(a.delivery_relation_label||(a.id===current?'当前版本':'历史版本（对应旧版设计稿）'));
  const missing=a.delivery_status==='movie_failed'||a.movie_available===false||!a.movie?.path;
  const busy=state.jobs.some(j=>j.lesson_id===l.id&&['queued','running','cancelling'].includes(j.status)&&
    (j.id===a.job_id||j.kind==='premiere_movie_retry'&&j.options?.artifact_id===a.id));
  const failure=a.delivery_stages?.movie_rendered?.error||a.delivery_stages?.movie_verified?.error;
  const retry=missing?'<p class="notice">'+esc(busy?'正在处理本版成片…':failure?'成片失败 · '+failure:'本版成片缺失')+'</p>'+
   (busy||a.delivery_relation==='newer_than_restored'?'':'<button type="button" data-movie-retry="'+esc(a.id)+'">仅重试渲染本版成片（V'+esc(version)+'）</button>'):'';
  const movieReport=a.movie_failure_report||a.movie?.report, movieReportName=deliveryFilename(a,l,version,'movie_report','json','-成片回读');
  const describe=d=>[d.category==='builtin'?'内置':d.category==='third_party'?'第三方或未知':'待核对',
   d.kind==='transition'?'转场':'效果',d.match_name,d.count?'× '+d.count:'',
   ({sample_transition:'样片转场',project_filter:'工程滤镜',animation_case:'动画案例'})[d.source]||'',
   ({fallback:'回退',borrowed:'借用'})[d.source_type]||'',d.scenes?.join('、')||d.scene_id].filter(Boolean).join(' · ');
  const form=a.id!==current||a.delivery_relation==='newer_than_restored'?'':'<form data-project-host-review="'+esc(a.id)+'">'+
   '<fieldset><legend>人工核验</legend><p>请在 Premiere 导出有声短段放至工程同目录，不可复用离线 MP4。请逐项核对第三方插件依赖状态。</p>'+Object.entries(checks).map(([key,label])=>
   '<label class="checkline"><input type="checkbox" name="'+key+'" '+(review.checks?.[key]?'checked':'')+'> '+esc(label)+'</label>').join('')+
   dependencies.map((d,i)=>'<div class="fields"><label>'+esc(describe(d))+
   '<select name="effect-'+i+'">'+Object.entries({unknown:'未知',installed:'已装',missing:'缺失'}).map(([v,title])=>
   '<option value="'+v+'" '+(d.status===v?'selected':'')+'>'+title+'</option>').join('')+
   '</select></label><label>缺失或未知原因<input name="reason-'+i+'" value="'+esc(d.reason||'')+'"></label></div>').join('')+
   '<label>工程同目录中的核验短段路径<input name="preview" value="'+esc(review.preview?.path||'')+'"></label>'+
   '<label>备注<textarea name="notes">'+esc(review.notes||'')+'</textarea></label>'+
   '<div class="actions"><button name="decision" value="passed">登记验收通过</button>'+
   '<button name="decision" value="failed">登记验收未通过</button></div></fieldset></form>';
  return '<div class="artifact" id="workflow-artifact-'+esc(a.id)+'"><strong>工程 V'+
   esc(version)+' · '+esc(a.fps||30)+' fps · '+esc(states[review.status]||'待人工验收')+'</strong><p class="muted">'+tag+'</p><p>'+esc(a.pr_project.path)+'</p>'+
   (a.project_dependencies?.length?'<details><summary>工程效果与转场依赖</summary><ul>'+a.project_dependencies.map(d=>'<li>'+esc(describe(d))+'</li>').join('')+'</ul></details>':'')+
   preview+retry+(!missing&&a.movie?'<p>成片回读 · '+({passed:'通过',failed:'未通过'}[movieReport?.status]||'缺少独立报告')+'</p>':'')+
   (!missing&&a.movie?.path_url?'<video controls preload="none" src="'+esc(a.movie.path_url)+'"></video>':'')+
   '<div class="actions"><a href="'+esc(downloadHref(a.path_url,filename('prproj')))+'" download="'+esc(filename('prproj'))+'">下载 .prproj</a>'+
   (!missing&&a.movie?.path_url?'<a href="'+esc(downloadHref(a.movie.path_url,filename('mp4')))+'" download="'+esc(filename('mp4'))+'">下载离线预览成片 MP4</a>':'')+
   (a.approved_timeline?.path_url?'<a href="'+esc(downloadHref(a.approved_timeline.path_url,timelineName))+'" download="'+esc(timelineName)+'">下载已批准时间线</a>':'')+
   (movieReport?.path_url?'<a href="'+esc(downloadHref(movieReport.path_url,movieReportName))+'" download="'+esc(movieReportName)+'">下载成片回读报告</a>':'')+
   (a.structure_report?.path_url?'<a href="'+esc(downloadHref(a.structure_report.path_url,reportName))+'" download="'+esc(reportName)+'">下载工程回读报告</a>':'')+
   (a.subtitle_file?.path_url?'<a href="'+esc(downloadHref(a.subtitle_file.path_url,filename('srt')))+'" download="'+esc(filename('srt'))+'">下载字幕</a>':'')+'</div>'+form+'</div>';
 }).join('')+'</section>';
}
function premiereOutput(l){
 const current=l.workflow?.steps.output.current_artifact_id;
 const videos=l.artifacts.filter(a=>a.kind==='premiere_video').slice().sort((a,b)=>
  (b.pr_project?.version??b.version??0)-(a.pr_project?.version??a.version??0)||(b.created??0)-(a.created??0));
 if(l.layered_design||videos.length||l.artifacts.some(a=>a.kind==='premiere_project'))return (l.layered_design?'<section class="panel"><h2>Premiere 工程帧率</h2><div class="fields"><label>fps<select id="premiere-fps">'+(![25,30].includes(project().output?.fps)?'<option value="" disabled selected>请选择 25 或 30 fps</option>':'')+'<option value="25" '+(project().output?.fps===25?'selected':'')+'>25 fps</option><option value="30" '+(project().output?.fps===30?'selected':'')+'>30 fps</option></select></label></div><div class="actions"><button id="save-premiere-fps">保存默认帧率</button>'+(current&&l.design_approval?'<button id="premiere-new-version">生成新版工程与成片</button>':'')+'<span>'+(project().output?.fps_confirmed?'默认 '+esc(project().output?.fps)+' fps':'待确认')+'</span></div></section>':'')+premiereProjectOutput(l,current)+(videos.length?'<section class="panel"><h2>历史成片与 Premiere 工程</h2>'+videos.map((a,index)=>{
  const version=a.pr_project?.version??a.version??index+1;
  const name=ext=>deliveryFilename(a,l,version,ext);
  const reports=[['structure_report',a.structure_report,'工程回读'],['movie_report',a.movie_failure_report||a.movie?.report,'成片回读'],
   ['approved_timeline',a.approved_timeline,'已批准时间线']].filter(([,file])=>file?.path_url).map(([key,file,label])=>{
    const filename=deliveryFilename(a,l,version,key,'json','-'+label);
    return '<a href="'+esc(downloadHref(file.path_url,filename))+'" download="'+esc(filename)+'">下载'+label+(key==='approved_timeline'?'':'报告')+'</a>';
   }).join('');
  return (
  '<div class="artifact" id="workflow-artifact-'+esc(a.id)+'"><strong>'+
  esc(a.delivery_relation_label||(a.id===current?'当前版本':'历史版本（对应旧版设计稿）'))+' · V'+esc(version)+' · '+new Date(a.created*1000).toLocaleString()+
  '</strong><video controls preload="none" src="'+esc(a.path_url)+'"></video><div class="actions">'+
  '<a href="'+esc(downloadHref(a.path_url,name('mp4')))+'" download="'+esc(name('mp4'))+'">下载成片</a>'+
  (a.pr_project?.path_url?'<a href="'+esc(downloadHref(a.pr_project.path_url,name('prproj')))+'" download="'+esc(name('prproj'))+'">'+(a.native_graphics?.text_layers?'下载可编辑 PR 工程':'下载 PR 工程')+'</a>':'')+
  reports+
  (a.subtitle_file?.path_url?'<a href="'+esc(downloadHref(a.subtitle_file.path_url,name('srt')))+'" download="'+esc(name('srt'))+'">下载字幕</a>':'')+'</div>'+
  (a.id===current&&a.native_graphics?.text_layers?'<p class="muted">在 PR 打开工程，播放头停在文字已出现的位置。按 T，在节目监视器里点文字即可编辑。</p>':'')+'</div>');
 }).join('')+'</section>'+(videos.some(a=>a.id===current)?premiereFeedbackMarkup(l,current):''):'');
 const packages=l.artifacts.filter(a=>a.kind==='nle_project'&&a.premiere_finishing).slice().reverse();
 return packages.length?`<section class="panel"><h2>本课 Premiere 时间线</h2>${packages.map(a=>`<div class="artifact" id="workflow-artifact-${esc(a.id)}"><strong>${new Date(a.created*1000).toLocaleString()}</strong><div class="actions"><a href="${esc(a.path_url)}" download>下载时间线包</a></div></div>`).join('')}<p class="muted">解压后在 Premiere 导入 Premiere.xml。对正机位轨应用 Ultra Key，再调整人物位置、缩放和裁切。</p></section>`:'';
}
function output(){const d=project(),l=lesson();if(d.workflow_version===2)return premiereOutput(l);
 const delivered=a=>['premiere_project','premiere_video'].includes(a.kind);
 const history=l.artifacts.some(delivered)?premiereOutput({...l,artifacts:l.artifacts.filter(delivered)}):'';
 return `${history}<div class="notice">整条设计稿通过 → 正文开头三分钟样片 → 样片通过 → 完整成片。片头另计。局部调整只重审受影响段；更换整套风格须重走样片审核。</div><section class="panel"><h2>制作与导出</h2><details><summary>整项目批量任务</summary><div class="actions"><button data-batch="design">整个项目生成设计稿</button><button data-batch="sample">整个项目排队制作样片</button><button data-batch="full">整个项目排队制作成片</button></div></details><div class="actions">${buttons(['export','export_nle'])}<button disabled title="本机Adobe模板导出尚未跑通，暂不启用">PR原生文字编辑包 · 待完善</button></div><p class="muted">完整输出：1920×1080 · 30帧 · MP4，另附SRT。可编辑工程在本地画面编辑器中继续修改；PR可编辑文字需使用对应工程导出能力。</p><div class="fields"><label class="checkline"><input id="burn-subtitles" type="checkbox" ${d.output.burn_subtitles?'checked':''}>画面内嵌字幕（默认关闭）</label><label>字幕底边位置<input id="subtitle-y" type="number" value="${d.output.subtitle_y}"></label><label class="checkline"><input id="denoise" type="checkbox" ${d.output.denoise?'checked':''}>降噪</label><label>目标响度<input id="loudness" type="number" value="${d.output.loudness}"></label><label>背景音乐音量比例<input id="music-gain" type="number" step="0.01" value="${d.output.music_gain}"></label></div><div class="actions"><button id="save-output">保存输出设置</button></div></section><section class="panel"><h2>已有结果</h2>${l.artifacts.filter(a=>!delivered(a)).reverse().map(a=>`<div class="artifact" id="workflow-artifact-${esc(a.id)}"><strong>${esc(kinds[a.kind]||a.kind)}</strong><small> · ${new Date(a.created*1000).toLocaleString()}</small>${a.kind==='sample'||a.kind==='full'?`<video controls preload="metadata" src="${a.path_url}"></video>`:''}<div class="actions"><a href="${a.path_url}" download>下载文件</a>${a.srt_url?`<a href="${a.srt_url}" download>下载独立字幕</a>`:''}${['chart','downloaded_image','ai_image'].includes(a.kind)&&sid?`<button data-use-figure="${a.id}">用作当前分镜配图</button>`:''}${a.editor_url?`<a href="${esc(a.editor_url)}" target="_blank" rel="noopener">打开可编辑工程</a>`:''}</div></div>`).join('')||'<p class="muted">生成完成的结果会显示在这里，每次输出保留独立版本。</p>'}</section>`}
function typographyEditor(){const d=project(),typ=d.typography,measured=d.typography_measurement,shown={...measured?.roles,...typ.roles},roleNames={'title':'标题','body':'正文','label':'独立小标题','caption':'图注'};return `<details class="panel" id="project-typography-editor"><summary>校正项目字号</summary>${typographyEvidence(d,measured)}${d.workflow_version===2&&d.shared.sample?`<div class="actions"><button type="button" class="primary" id="agent-fill-fonts" ${state.jobs.some(j=>j.kind==='sample_rules'&&['queued','running'].includes(j.status))?'disabled':''}>由 ${esc(agentRouteLabel('analysis'))} 补齐字号</button></div>`:''}<p>${d.workflow_version===2?`${esc(agentRouteLabel('analysis'))} 根据项目样片填写。这里可查看结果或自行校正。`:'请按本项目样片补全各层级。'}${d.workflow_version===2?'独立小标题、图注未测到时，可留空并沿用同一版式的正文字号。':''}</p><div class="notice ${typ.confirmed?'':'warning'}">${typ.confirmed?'字号基准已确认：'+esc(typ.basis):'尚未确认字号基准。历史试排值不等于样片的精确字号，正式导出会暂停。'}</div><div class="grid-two">${['side','full'].map(mode=>`<div><h3>${mode==='side'?'侧板':'全屏'}</h3><div class="fields">${Object.entries(roleNames).map(([role,name])=>`<label>${name}字号<input data-font-role="${mode}.${role}" type="number" step="0.1" value="${shown[mode+'.'+role]??''}"></label>`).join('')}</div></div>`).join('')}</div><label>字幕字号（需要内嵌字幕时填写）<input data-font-role="subtitle" type="number" value="${shown.subtitle??''}"></label><details><summary>其他使用到的文字层级</summary><div class="fields">${[['namebar.name','人名条姓名'],['namebar.detail','人名条单位职称']].map(([r,n])=>`<label>${n}<input data-font-role="${r}" type="number" value="${shown[r]??''}"></label>`).join('')}</div></details><label>基准来源说明<input id="font-basis" value="${esc(typ.basis||measured?.basis||'')}"></label><div class="actions"><button id="confirm-fonts">保存并确认以上字号基准</button><button id="reapply-fonts">应用到当前课设计稿</button></div></details>`}
function projectRuleTools(){const d=project();return `<details class="panel"><summary>规则包、配图与图表工具</summary><div class="panel"><h3>规则包与风格</h3><p class="muted">人工明确修改 ＞ 项目样片 ＞ 风格/课程 ＞ 通用；安全框和样片字号硬要求仍检查。</p><div class="actions"><a href="/sample/layout/排版规则审阅.html" target="_blank">查看正文排版规则</a>${buttons(['regions','bundle'])}<button id="import-bundle">导入规则包副本</button><button id="change-style">更换整套风格并重新审核</button></div>${d.artifacts.map(a=>`<p><a href="${a.path_url}" download>下载规则分享包</a></p>`).join('')}</div><section class="panel"><h2>补充配图</h2><label>找图主题<input id="image-query"></label><div class="actions"><button id="search-images">查找带来源的图片</button></div>${(lesson()?.image_search_results||[]).map((r,i)=>`<div class="artifact"><p>${esc(r.title)} · ${esc(r.license)}</p><a href="${esc(r.source)}" target="_blank" rel="noopener">查看来源与授权</a> <button data-download-image="${i}">已核对授权 下载到本地</button></div>`).join('')}</section><section class="panel"><h2>按真实数据重绘图表</h2><div class="fields"><label>图表标题<input id="chart-title"></label><label>类型<select id="chart-type"><option value="bar">柱形图</option><option value="line">折线图</option></select></label><label>标签（用逗号分隔）<input id="chart-labels"></label><label>数值（用逗号分隔）<input id="chart-values"></label></div><label>数据来源<input id="chart-source"></label><div class="actions"><button id="make-chart">生成图表</button></div></section></details>`}
function readinessCard(report,open=false){
 if(!report)return '';
 const labels={ready:'可继续',needs_confirm:'需确认',blocked:'被阻断'};
 const destinations={materials:'素材与声音',cuts:'剪辑与文稿',design:'设计稿',project_rules:'项目规则',project_skin:'项目皮肤',agent_settings:'Agent 设置',queue:'配图额度',output:'制作与导出'};
 const badge=status=>`<strong class="${status==='blocked'?'issues':status==='ready'?'local-tag':'notice'}">${labels[status]}</strong>`;
 const counts=Object.keys(labels).map(key=>labels[key]+' '+report.counts[key]).join(' · ');
 return `<details class="panel" id="readiness-preflight" ${open?'open':''}>
  <summary>开工预检摘要　${badge(report.overall_status)}　<small>${esc(counts)}</small></summary>
  ${report.groups.map(group=>`<h3>${esc(group.title)}　${badge(group.status)}</h3>
   ${group.items.map(item=>`<div class="actions"><b>${esc(item.label)}</b> ${badge(item.status)}
    <span class="muted">${esc(item.detail)}</span>
    ${item.status!=='ready'&&destinations[item.target]?`<button type="button" data-guidance-target="${esc(item.target)}">前往${destinations[item.target]}</button>`:''}</div>`).join('')}`).join('')}
 </details>`;
}

function quotaPanel(snapshot,guard){
 const quota=snapshot||{},status={ok:'正常',low_quota:'低于阈值自动暂停',unreadable:'日志不可读需确认'};
 const windowText=w=>w?.remaining_percent==null?'余量未知':`剩余 ${w.remaining_percent}%`;
 const field=(label,key,w)=>`<label>${label} · ${esc(windowText(w))}<br><small>重置时间 ${esc(w?.resets_at_local||'未知')}</small><br>
  暂停阈值（%）<input type="number" name="${key}" required min="0" max="100" step="any" value="${esc(guard?.[key]??'')}"></label>`;
 return `<form id="quota-guard" class="panel">
  <h2>Codex 配图额度保护</h2><p class="${quota.ok?'muted':'issues'}">${status[quota.status]||status.unreadable} · 查询时间 ${esc(quota.checked_at||'未知')} ${esc((quota.reasons||[]).join('，'))}</p>
  <div class="fields">${field('5 小时','min_5h_percent',quota.five_hour)}${field('每周','min_weekly_percent',quota.weekly)}</div>
  <div class="actions"><button type="submit" id="save-quota-guard">保存项目阈值</button><small>只检查新配图。暂停后请先核对额度，再点任务行的「继续」重新检查。</small></div>
 </form>`;
}

function wireQuotaGuard(){
 const form=$('quota-guard');
 if(!form)return;
 form.oninput=()=>form.dataset.dirty='yes';
 form.onsubmit=async event=>{
  event.preventDefault();
  const button=$('save-quota-guard');
  button.disabled=true;
  try{
   const fields=Object.fromEntries(new FormData(form));
   if(await act('save_quota_guard',{...fields,expected_revision:project().revision}))toast('已保存项目配图额度阈值');
  }finally{button.disabled=false}
 };
}

function storagePanel(){
 return `<section class="panel" id="storage-panel">
  <h2>存储占用与缓存治理</h2>
  <p>先扫描查看正式交付和可重建缓存各占多少空间。扫描不会删除文件。只有勾选并再次确认后，才会清理所选项目。</p>
  <div class="actions"><button type="button" id="scan-storage">扫描占用</button><span id="storage-status" role="status"></span></div>
  <div id="storage-report"></div>
 </section>`;
}
function storageSize(bytes){
 let value=bytes,unit=0;
 while(value>=1024&&unit<3){value/=1024;unit++}
 return value.toLocaleString(undefined,{maximumFractionDigits:2})+' '+['B','KiB','MiB','GiB'][unit];
}
function wireStoragePanel(){
 const scan=$('scan-storage'),output=$('storage-report'),status=$('storage-status'),projectId=pid;
 const request=(action,fields={})=>api('/api/production',{action,project_id:projectId,...fields});
 scan.onclick=async()=>{
  scan.disabled=true;
  output.replaceChildren();
  status.textContent='正在核对项目、历史工程与交付引用…';
  try{
   const report=await request('scan_storage');
   if(!scan.isConnected||pid!==projectId)return;
   const {totals,categories,items,has_active_jobs}=report;
   status.textContent=totals.file_count+' 个文件，共 '+storageSize(totals.total_bytes)+'，可清理 '+storageSize(totals.reclaimable_bytes);
   const groups={rebuildable_cache:'可重建缓存',orphan_temp:'孤立临时项',protected_delivery:'受保护的交付与项目资料'};
   const section=([key,label])=>{
    const rows=items.filter(row=>row.category===key);
    return `<details data-storage-group="${esc(key)}"><summary>${label} · ${storageSize(categories[key].bytes)}（${rows.length} 项）</summary>
     <div style="max-height:20rem;overflow:auto;overflow-wrap:anywhere">${rows.map(row=>{
      const text=`${esc(row.rel_path)} · ${storageSize(row.bytes)}<br><small>${esc(row.reason)} ${esc(row.referenced_by.join('、'))}</small>`;
      return key!=='protected_delivery'&&row.cleanable&&!has_active_jobs?`<label class="checkline"><input type="checkbox" data-storage-category="${esc(key)}" value="${esc(row.id)}"><span>${text}</span></label>`:`<p>${text}</p>`;
     }).join('')}</div></details>`;
   };
   output.innerHTML=(has_active_jobs?'<p class="notice">项目有活动任务，请在任务结束后重新扫描。</p>':'')+
    report.warnings.map(w=>`<p class="issues">${esc(w)}</p>`).join('')+
    Object.entries(groups).map(section).join('')+
    `<div class="actions">
     <button type="button" id="select-rebuildable-cache" disabled>一键全选可重建缓存</button>
     <button type="button" id="clear-storage-selection" disabled>取消全选</button>
     <button type="button" id="clean-storage" disabled>清理所选项</button>
    </div><p id="storage-selection" role="status"></p>`;
   const clean=$('clean-storage'),selectCache=$('select-rebuildable-cache'),clear=$('clear-storage-selection');
   const summary=$('storage-selection');
   const selected=()=>Array.from(output.querySelectorAll('input:checked'),box=>box.value);
   const updateSelection=()=>{
    const count=selected().length;
    clean.disabled=has_active_jobs||!count;
    if(clear)clear.disabled=!count;
    if(summary)summary.textContent=`已勾选 ${count} 项。点击「清理所选项」并再次确认后才会删除。`;
   };
   output.onchange=updateSelection;
   const clearSelection=()=>{
    for(const box of output.querySelectorAll('input:checked'))box.checked=false;
   };
   if(selectCache){
    const caches=output.querySelectorAll('input[type="checkbox"][data-storage-category="rebuildable_cache"]');
    selectCache.disabled=has_active_jobs||!caches.length;
    selectCache.onclick=()=>{
     if(selectCache.disabled)return;
     clearSelection();
     for(const box of caches)box.checked=true;
     output.querySelector('details[data-storage-group="rebuildable_cache"]').open=true;
     updateSelection();
    };
   }
   if(clear)clear.onclick=()=>{clearSelection();updateSelection()};
   updateSelection();
   clean.onclick=async()=>{
    const item_ids=selected();
    const selectedIds=new Set(item_ids);
    const bytes=items.filter(i=>selectedIds.has(i.id)).reduce((n,i)=>n+i.bytes,0);
    if(!item_ids.length||!confirm(`确认永久删除所选 ${item_ids.length} 项（${storageSize(bytes)}）？此操作无法撤销。`))return;
    scan.disabled=true;
    output.replaceChildren();
    status.textContent='正在重新核对引用与扫描结果…';
    try{
     const result=await request('clean_storage',{scan_token:report.scan_token,item_ids,confirmed:true});
     status.textContent=`已清理 ${result.deleted_count} 项，释放 ${storageSize(result.freed_bytes)}。`;
    }catch(error){status.textContent=error.message}
    finally{scan.disabled=false}
   };
  }catch(error){status.textContent=error.message}
  finally{scan.disabled=false}
 };
}

function imageCallStatus(call){
 const outcomes={generated:'首次生成',reused:'缓存复用',retried:'重试生成',quota_paused:'额度暂停',failed:'失败'};
 return outcomes[call.outcome]?`${outcomes[call.outcome]} · ${call.cache_hit?'缓存命中':'未命中'}`:null;
}

function storyboardJobSummary(job){
 const summary=job.image_summary,steps=job.step_checkpoints;
 const labels={plan_anchors:'时间锚点',layout_image_plan:'版式与配图计划',generate_images:'生成配图',render_layers:'渲染图层',visual_review:'视觉审核'};
 const states={passed:'完成',pending:'待执行',running:'执行中',failed:'中断',quota_paused:'额度暂停'};
 const rows=Object.keys(labels).map(key=>[labels[key],steps?.[key]]);
 const progress=steps?rows.map(([label,row])=>label+' '+(row?.status==='passed'&&row.reused?'已复用':states[row?.status]||'待执行')).join(' · '):'';
 return (summary?.planned!=null?`<p>规划 ${esc(summary.planned)} 张 · 缓存命中 ${esc(summary.cache_hits)} 张 · 预计新生成 ${esc(summary.to_generate)} 张 · 已生成 ${esc(summary.generated)} 张${summary.failed?' · 失败 '+esc(summary.failed)+' 张':''}</p>`:'')
  +(steps?`<small>已完成 ${rows.filter(([,r])=>r?.status==='passed').length}/5 · ${esc(progress)}</small>`:'');
}

function queueJobFailure(j){
 if(j.kind!=='storyboard')return '';
 if(!['failed','blocked','interrupted','budget_paused','needs_fallback_confirm'].includes(j.status))return '';
 const guidance=storyboardFailureGuidance(j);
 return `<p class="issues">${esc(guidance.summary)}</p><button type="button" data-guidance-target="${guidance.action_target}">${esc(guidance.action_label)}</button>`;
}
function callDetails(d,l,cost){return `<section class="panel" id="call-details"><h2>调用费用明细</h2><p class="muted">金额统一为人民币；使用接口返回用量和你填写的单价记录，核对账单后可以修正。${l?.duration&&cost[lid]?.actual?'本课当前平均 '+(cost[lid].actual/(l.duration/60)).toFixed(3)+' 元/分钟。':'尚无可统计的实际每分钟费用。'}</p><div class="table-scroll"><table><tr><th>课节</th><th>调用</th><th>预计最高</th><th>已记录</th><th>状态</th><th></th></tr>${d.calls.map(c=>`<tr><td>${esc(d.lessons.find(l=>l.id===c.lesson_id)?.name||'项目')}</td><td>${esc(c.purpose)}${c.source_model?'<br><small>'+esc(c.source_model)+'</small>':''}${c.billing?.basis==='deepseek_peak_upper_bound'?'<br><small>高峰单价记录 · 待账单核对</small>':''}</td><td>${c.reserved.toFixed(4)}</td><td>${c.actual==null?'待核对':c.actual.toFixed(4)}</td><td>${esc(imageCallStatus(c)||{reserved:'已预留',sent:'请求中',unknown:'费用待核',usage_recorded:'按用量记录',reconciled:'账单已核对'}[c.status]||c.status)}</td><td><button ${c.step==='generate_images'?'hidden':''} data-reconcile="${c.id}" ${c.status==='sent'?'disabled':''}>核对实际费用</button></td></tr>`).join('')}</table></div></section>`}
function queue(){const d=project(),l=lesson(),cost=d.cost_summary;return `${codexSessionQueue()}<div id="queue-settings-root" data-queue-scope="${esc(queueSettingsScope())}"></div><div class="grid-three"><section class="panel"><p class="muted">项目已记录费用</p><div class="value">${cost.project.actual.toFixed(2)} <small>元</small></div><p class="muted">保留/待结算 ${cost.project.reserved_or_unsettled.toFixed(2)} 元</p></section><section class="panel"><p class="muted">本课已记录费用</p><div class="value">${(cost[lid]?.actual||0).toFixed(2)} <small>元</small></div><p class="muted">本地处理不计API费用</p></section><section class="panel"><label>项目额度<input id="project-budget" type="number" step="0.01" value="${d.budget??''}"></label><label>本课额度<input id="lesson-budget" type="number" step="0.01" value="${l?.budget??''}"></label><div class="actions"><button id="save-budgets">保存额度</button></div></section></div>${productionAISettings()}<details id="provider-details" open><summary>工作台共用 API · 查看与修改</summary><section class="panel"><p class="muted">仅向你配置的兼容接口发送文字。原视频、原音频不上传。密钥在本机加密保存，不放进分享包。</p><div class="fields"><label>服务类型<select id="provider-kind"><option value="text">文字</option><option value="image">生图</option></select></label><label>模型名<input id="provider-model"></label><label>HTTPS完整请求地址<input id="provider-endpoint"></label><label>API密钥<input id="provider-key" type="password" autocomplete="off"></label><label>输入价格（元/百万Token）<input id="price-in" type="number" step="0.001" value="0"></label><label>输出价格（元/百万Token）<input id="price-out" type="number" step="0.001" value="0"></label><label>生图价格（元/张，1536×1024）<input id="price-image" type="number" step="0.001" value="0"></label></div><div class="actions"><button id="save-provider">保存共用 API</button></div><label>文字请求/图片描述<textarea id="online-prompt" rows="3"></textarea></label><label>本次预计最高费用（元）<input id="online-cap" type="number" step="0.01"></label><div class="actions"><button id="run-online">按额度排队调用</button></div><p class="muted">超时不会自动重发；费用未知时继续保留额度，核对账单后处理。</p></section></details>${callDetails(d,l,cost)}<section class="panel" id="queue-jobs-panel"><h2>制作队列</h2>${queueActiveOverview()}<div class="actions"><button id="restore-version">恢复历史项目版本</button></div><p class="muted">视频重处理串行执行。暂停在当前可恢复步骤后生效；技术失败可继续。等待审核和费用暂停不会自动通过。</p>${visibleQueueJobs().map(j=>`<div class="queue-row"><div><strong>${esc(kinds[j.kind]||j.kind)}</strong><p>${esc(statuses[j.status]||j.status)}</p><small>${new Date(j.created*1000).toLocaleString()}</small></div><div>${queueTaskContext(j)}${storyboardJobSummary(j)}${j.kind==='storyboard'&&['failed','blocked','interrupted','budget_paused','needs_fallback_confirm'].includes(j.status)?'':j.message&&j.message!==j.error?`<p>${esc(j.message)}</p>`:''}${j.status!=='done'?queueTaskProgress(j):''}${j.kind==='storyboard'?queueJobFailure(j):j.error&&j.status!=='needs_fallback_confirm'&&!(j.fallback_reason&&!j.allow_fallback)?`<p class="issues">${esc(j.error)}</p>`:''}${j.kind==='voice_instruction'&&j.result?`<p>识别文字：${esc(j.result.text)}</p><button data-use-voice="${j.id}">放入修改描述框</button>`:''}</div><div class="actions">${['queued','running'].includes(j.status)?`<button data-job="${j.id}" data-op="pause">暂停</button>`:''}${['failed','blocked','paused','interrupted','budget_paused'].includes(j.status)&&!(j.fallback_reason&&!j.allow_fallback)?`<button data-job="${j.id}" data-op="resume">继续</button>`:''}${!['done','cancelled','cancelling','superseded'].includes(j.status)?`<button data-job="${j.id}" data-op="cancel">取消</button>`:''}${(j.status==='needs_fallback_confirm'||(j.fallback_reason&&!j.allow_fallback&&['failed','blocked'].includes(j.status)))?`<div class="fallback-confirm"><p class="notice">${esc(j.fallback_prompt||j.message||'本机 Agent 未能完成任务，是否改用在线 DeepSeek 和本机 Qwen？')}</p><button type="button" data-fallback-job="${j.id}" data-fallback-decision="allow">使用回退</button><button type="button" data-fallback-job="${j.id}" data-fallback-decision="decline" ${j.fallback_declined?'disabled':''}>暂不</button></div>`:''}</div></div>`).join('')||'<p class="muted">尚无任务</p>'}</section>${supersededQueueHistory()}`}
function wireQueueActions(){
 document.querySelectorAll('[data-job]').forEach(b=>b.onclick=()=>{const j=state.jobs.find(row=>row.id===b.dataset.job);if(j)act('job',{job_id:j.id,operation:b.dataset.op,run_id:j.run_id,state_version:j.state_version})});
 document.querySelectorAll('[data-fallback-job]').forEach(b=>b.onclick=()=>act('confirm_agent_fallback',{job_id:b.dataset.fallbackJob,decision:b.dataset.fallbackDecision}));
}
function wire(){
 wireSessionQueue();wireProjectKnowledge();wireGuidanceLinks();
 document.querySelectorAll('[data-movie-retry]').forEach(button=>button.onclick=()=>{
  const artifact=lesson().artifacts.find(a=>a.id===button.dataset.movieRetry);
  act('task',{kind:'premiere_movie_retry',options:{artifact_id:artifact.id,project_sha256:artifact.pr_project.sha256}});
 });
 if($('premiere-new-version'))$('premiere-new-version').onclick=async()=>{
  const options=await confirmPremiereDelivery();
  if(options)await act('task',{kind:'premiere_produce',options});
 };
 document.querySelectorAll('[data-project-host-review]').forEach(form=>form.onsubmit=event=>{
  event.preventDefault();
  const artifact=lesson().artifacts.find(a=>a.id===form.dataset.projectHostReview);
  const values=new FormData(form);
  const dependencies=artifact.host_review.dependencies.map((item,i)=>({...item,
   status:values.get('effect-'+i),reason:values.get('reason-'+i)}));
  act('record_premiere_host_review',{artifact_id:artifact.id,project_sha256:artifact.pr_project.sha256,
   status:event.submitter.value,preview_path:values.get('preview'),notes:values.get('notes'),dependencies,
   checks:{media:values.has('media'),editability:values.has('editability'),animation:values.has('animation')}});
 });
 const roughDesign=$('rough-design-action');
 if(roughDesign){
  roughDesign.actionHTML=roughDesignAction(lesson());
  roughDesign.onclick=async event=>{
   const button=event.target.closest('button');
   if(!button)return;
    if(button.hasAttribute('data-guidance-target'))return goToGuidanceTarget(button.dataset.guidanceTarget);
    if(button.hasAttribute('data-rough-design-view'))return flowGo('design');
   if(button.hasAttribute('data-rough-design-queue'))return flowGo('queue');
   if(button.hasAttribute('data-prepare-codex-workspace'))return openLegacyLayerSession(button);
   if(button.hasAttribute('data-copy-layer-session')){
    const session=lesson().layered_session;
    if(session)await navigator.clipboard.writeText(layerSessionPrompt(session));
    return toast('课节会话指令已复制');
   }
   if(button.id!=='confirm-rough-design'||button.disabled)return;
   button.disabled=true;
   const l=lesson();
   try{
    await prepareLayerSession();
   }finally{button.disabled=false}
  };
 }
 document.querySelectorAll('[data-reconcile]').forEach(b=>b.onclick=async()=>{const v=await ask('按账单核对本次实际费用（人民币元，可为0）');if(v!==null&&v!=='')act('reconcile_call',{call_id:b.dataset.reconcile,actual:v})});document.querySelectorAll('[data-defect]').forEach(b=>b.onclick=()=>act('defect_review',{candidate_id:b.dataset.defect,choice:b.dataset.choice}));document.querySelectorAll('[data-library-figure]').forEach(b=>b.onclick=()=>act('set_figure',{scene_id:sid,path:lesson().media_library[+b.dataset.libraryFigure].path,expected_revision:project().revision}));document.querySelectorAll('[data-word-index]').forEach(b=>b.onclick=async()=>{const index=+b.dataset.wordIndex,w=lesson().words[index],value=await ask('校订此处识别文字（'+w.start.toFixed(2)+'秒）',w.display||w.text);if(value)act('edit_word',{word_index:index,value,expected_revision:project().revision})});document.querySelectorAll('[data-batch]').forEach(b=>b.onclick=()=>act('batch',{kind:b.dataset.batch}));document.querySelectorAll('[data-task]').forEach(b=>b.onclick=()=>act('task',{kind:b.dataset.task,options:b.dataset.task==='design'?{according_to_ppt:!!document.getElementById('according-to-ppt')?.checked}:{}}));document.querySelectorAll('[data-select-track]').forEach(b=>b.onclick=()=>{const a=lesson().auditions[+b.dataset.selectTrack];act(a.recording_id?'recording_audio':'audio',{recording_id:a.recording_id,path:a.source,stream_index:a.stream_index,channel:a.channel})});document.querySelectorAll('[data-cut]').forEach(b=>b.onchange=()=>act('cut',{cut_id:b.dataset.cut,enabled:b.checked}));document.querySelectorAll('[data-adopt-cut]').forEach(b=>b.onclick=()=>act('adopt_cut',{cut_id:b.dataset.adoptCut}));wireQueueActions();document.querySelectorAll('[data-scene]').forEach(b=>b.onclick=()=>{sid=b.dataset.scene;selected=null;render()});document.querySelectorAll('[data-mode]').forEach(b=>b.onclick=()=>act('edit',{scene_id:sid,patch:{mode:b.dataset.mode},expected_revision:project().revision}));document.querySelectorAll('[data-save-region]').forEach(b=>b.onclick=()=>{const role=b.dataset.saveRegion;const numbers=['x','y','w','h'].map(k=>Number($('region-'+role+'-'+k).value));if(numbers.some(n=>!Number.isFinite(n)))return toast('文字区域请填写有效数字');let [x,y,w,h]=numbers.map(n=>Math.round(n));const minSize=30;x=Math.min(Math.max(0,x),1920-minSize);y=Math.min(Math.max(0,y),1080-minSize);w=Math.min(Math.max(minSize,w),1920-x);h=Math.min(Math.max(minSize,h),1080-y);const box={x,y,w,h};for(const key of ['x','y','w','h'])$('region-'+role+'-'+key).value=box[key];act('region',{role,box})});
 document.querySelectorAll('[data-use-figure]').forEach(b=>b.onclick=()=>{const a=lesson().artifacts.find(a=>a.id===b.dataset.useFigure);act('set_figure',{scene_id:sid,path:a.path})});document.querySelectorAll('[data-download-image]').forEach(b=>b.onclick=()=>{const r=lesson().image_search_results[+b.dataset.downloadImage];act('task',{kind:'image_download',options:{...r,usage_confirmed:true}})});
 document.querySelectorAll('[data-recording-sync]').forEach(b=>b.onclick=()=>act('recording_sync',{recording_id:b.dataset.recordingSync,offset:+$('recording-offset-'+b.dataset.recordingSync).value}));
 const bind=(id,fn)=>{if($(id))$(id).onclick=fn};bind('add-recording',async()=>{const main=await ask('本段正机位完整路径');if(!main)return;const side=await ask('本段侧机位完整路径，没有可留空');if(side===null)return;act('recording',{main,side})});bind('search-images',()=>act('task',{kind:'image_search',options:{query:$('image-query').value}}));bind('save-provider',()=>act('provider',{kind:$('provider-kind').value,model:$('provider-model').value,endpoint:$('provider-endpoint').value,api_key:$('provider-key').value,input_per_million:+$('price-in').value,output_per_million:+$('price-out').value,per_image:+$('price-image').value}));bind('run-online',()=>act('task',{kind:'online',options:{provider_kind:$('provider-kind').value,prompt:$('online-prompt').value,max_cost:$('online-cap').value}}));bind('save-teacher',saveInstructor);bind('save-sample-font-check',saveSampleFontCheck);bind('regenerate-scene',()=>act('task',{kind:'design',options:{scene_ids:[sid]}}));bind('confirm-content',()=>act('confirm_content',{scene_id:sid}));bind('restore-version',async()=>{const v=await ask('恢复哪个项目版本（恢复形成新版本，费用记录保留）');if(v)act('restore_version',{revision:+v})});bind('confirm-sync',()=>act('sync_confirm',{offset:+$('av-offset').value}));bind('prepare-editing',flowRun);bind('confirm-cuts',submitCutWorkspace);bind('approve-scene',()=>act('approve_scene',{scene_id:sid}));bind('approve-sample',()=>act('approve_sample'));bind('undo-scene',()=>act('undo',{scene_id:sid}));bind('lock-scene',()=>act(scene().locked?'unlock':'lock',{scene_id:sid}));bind('apply-instruction',()=>act('natural',{scene_id:sid,instruction:$('instruction').value,selected_ids:selectedTextNodes().map(n=>n.id),expected_revision:project().revision}));bind('change-style',()=>act('style'));bind('save-budgets',()=>act('settings',{budget:$('project-budget').value,lesson_budget:$('lesson-budget').value}));bind('save-premiere-fps',()=>{const raw=$('premiere-fps').value;act('settings',{fps:raw?Number(raw):null})});bind('save-output',()=>act('settings',{burn_subtitles:$('burn-subtitles').checked,subtitle_y:+$('subtitle-y').value,denoise:$('denoise').checked,loudness:+$('loudness').value,music_gain:+$('music-gain').value}));bind('agent-fill-fonts',async()=>{if(await act('task',{kind:'sample_rules',options:{typography_only:true}}))flowFocus('project-typography-editor')});bind('confirm-fonts',()=>{const fonts=Object.fromEntries([...document.querySelectorAll('[data-font-role]')].filter(i=>i.value!=='').map(i=>[i.dataset.fontRole,+i.value]));act('typography',{roles:fonts,confirmed:true,basis:$('font-basis').value,measurement_source:project().typography_measurement?.source})});bind('reapply-fonts',()=>act('reapply_typography'));bind('import-bundle',async()=>{let path=await ask('规则包完整路径（.zip）');if(path)act('import_bundle',{path})});bind('make-chart',()=>act('task',{kind:'chart',options:{title:$('chart-title').value,type:$('chart-type').value,labels:$('chart-labels').value.split(/[,，]/),values:$('chart-values').value.split(/[,，]/).map(Number),source:$('chart-source').value}}));bind('save-keying',()=>act('keying',{color:$('key-color').value,similarity:+$('key-similarity').value,blend:+$('key-blend').value,x:+$('key-x').value,y:+$('key-y').value,scale:+$('key-scale').value,method:$('key-method').value,crop:$('key-crop').value.trim()?$('key-crop').value.trim().split(/[,，\s]+/).map(Number):null}));bind('apply-object',saveObject);wireCanvas();wireParagraphEditor();wireVoiceInstruction();wireProjectRules();wireDesignSkills();wireProductionAI();restoreQueueSettings();wireAssetImport();wireAssetManager();wireBackgroundVariants();wireTeacher();wireSource();wireManualCut();wireCutPreviews();wireRoughAudioAndRegions();wireCutWorkspace()}
function selectObject(type,id){return selectEditorObject(type,id)}
function saveObject(){return saveEditorObject()}
function wireCanvas(){return wireTextCanvas()}
initProjectNavigation();document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{tab=b.dataset.tab;render()});refresh().catch(e=>toast(e.message));
function renderSaveState(message=''){
 const status=$('save-state');
 status.onclick=null;
 status.textContent=[message||'已本地保存 · 版本 '+project().revision,
  state.memory_sync?.status==='pending'?'项目已保存，复盘文件待同步':''].filter(Boolean).join(' · ');
}
function layerEditorBusy(){
 return tab==='design'&&(
  typeof isEditingLayerFields==='function'&&isEditingLayerFields()||
  typeof hasUnsavedLayerDrafts==='function'&&hasUnsavedLayerDrafts(sid));
}
function productionEditing(){
 return layerEditorBusy()||drag||document.activeElement?.matches('input,textarea,select,[contenteditable]')||
  $('quota-guard')?.dataset.dirty==='yes'||(typeof hasQueueSettingsDraft==='function'&&hasQueueSettingsDraft())||
  (tab==='materials'&&typeof assetImportBusy==='function'&&assetImportBusy());
}
function applyPendingLayerState(){
 if(!pendingState||productionEditing()||pendingState.project?.id!==pid)return;
 state=pendingState;
 pendingState=null;
 syncLessonSelection();
 render();
}
function updatePollFields(fresh){
 const different=(a,b)=>JSON.stringify(a)!==JSON.stringify(b);
 const projectsChanged=different(state.projects,fresh.projects);
 const jobsChanged=different(state.jobs,fresh.jobs);
 const quotaChanged=different(state.codex_quota,fresh.codex_quota)||different(state.quota_guard,fresh.quota_guard);
 const syncChanged=state.memory_sync?.status!==fresh.memory_sync?.status;
 for(const key of ['projects','jobs','memory_sync','codex_quota','quota_guard']){
  if(key in fresh){
   state[key]=fresh[key];
  }
 }
 if(projectsChanged&&typeof renderProjectNavigation==='function')renderProjectNavigation(project());
 if(jobsChanged){
  if($('rough-job-status')&&lesson())$('rough-job-status').textContent=roughJobStatus(lesson());
  if(typeof refreshWorkflowPanel==='function')refreshWorkflowPanel();
  if(tab==='queue'&&$('queue-jobs-panel')){
   refreshQueueTasksWhileEditing();
   wireQueueActions();
   wireVoiceInstruction();
  }
 }
 const quota=$('quota-guard');
 if(quotaChanged&&quota&&quota.dataset.dirty!=='yes'&&!quota.contains(document.activeElement)){
  quota.outerHTML=quotaPanel(state.codex_quota,state.quota_guard);
  wireQuotaGuard();
 }
 const report=fresh.current_lesson_preflight??fresh.project.lessons?.find(row=>row.id===lid)?.readiness_preflight;
 if(report&&lesson()){
  const card=$('readiness-preflight');
  if(card?.contains(document.activeElement))card.dataset.refreshPending="yes";
  else if(card&&(card.dataset?.refreshPending||different(lesson().readiness_preflight,report))){
   card.outerHTML=readinessCard(report,card.open);
   wireGuidanceLinks($('readiness-preflight'));
  }
  lesson().readiness_preflight=report;
 }
 if(syncChanged||$('save-state')?.textContent?.startsWith('刷新失败'))renderSaveState();
}
async function pollProductionState(){
 if(!state||drag||!project()||pollProductionState.running)return;
 const scope=scopeVersion,ticket=refreshTicket;
 const active=()=>scope===scopeVersion&&ticket===refreshTicket;
 const stale=f=>f.project?.id!==pid||f.project.revision<Math.max(state.project.revision,pendingState?.project?.revision||0);
 const differs=(a,b)=>a.project.revision!==b.project.revision||a.online_ai_revision!==b.online_ai_revision||
  a.agent_settings?.revision!==b.agent_settings?.revision;
 pollProductionState.running=true;
 try{
  const fresh=typeof projectSummary === 'function' ? await projectSummary(pid, lid) : await projectState(pid);
  if(!active())return;
  if(!fresh.project){
   if(productionEditing())renderSaveState('项目已变化，结束编辑后刷新');
   else await refresh();
   return;
  }
  if(stale(fresh))return;
  if(differs(fresh,pendingState||state)){
   const full=typeof projectSummary==='function'?await projectState(pid):fresh;
   if(!active()||stale(full)||full.project.revision<fresh.project.revision)return;
   pendingState=full;
  }else if(pendingState){
   // Keep live status current while the editor holds a previously fetched version.
   for(const key of ['projects','jobs','memory_sync','codex_quota','quota_guard']){
    if(key in fresh)pendingState[key]=fresh[key];
   }
   const current=pendingState.project.lessons?.find(row=>row.id===lid);
   if(current&&fresh.current_lesson_preflight)current.readiness_preflight=fresh.current_lesson_preflight;
  }
  if(pendingState){
   if(productionEditing()){
    renderSaveState('后台有更新，结束编辑后刷新');
    return;
   }
   applyPendingLayerState();
   return;
  }
  updatePollFields(fresh);
 }catch{
  if(active())renderSaveState('刷新失败，已保留本地改动');
 }finally{pollProductionState.running=false}
}
setInterval(pollProductionState,4000);

function inlineText(id,title,formula=false){
 if(scene().locked)return toast('画面已锁定，请先解锁');const canvas=$('design-canvas');if(canvas.querySelector('.inline-text'))return;
 const n=formula?{...scene().plan.layout.image,text:scene().plan.formula.text,font_size:scene().plan.formula.font_size}:title?{text:scene().plan.scene.title,x:+title.getAttribute('x'),y:+title.getAttribute('y'),w:+title.getAttribute('width'),h:+title.getAttribute('height'),font_size:scene().plan.title_font_size}:scene().plan.layout.nodes.find(n=>n.id===id);
 const input=document.createElement('textarea'),scale=canvas.clientWidth/1920;input.className='inline-text';input.value=n.text;
 Object.assign(input.style,{left:n.x/1920*100+'%',top:n.y/1080*100+'%',width:n.w/1920*100+'%',height:Math.max(n.h*scale+20,70)+'px',fontSize:n.font_size*scale+'px'});canvas.append(input);input.focus();input.select();let finished=false;
 const save=()=>{if(finished)return;finished=true;const value=input.value;input.remove();if(value!==n.text)act('edit',{scene_id:sid,patch:formula?{formula:value}:title?{title:value}:{text:{id,value}},expected_revision:project().revision})};
 input.onpointerdown=e=>e.stopPropagation();input.ondblclick=e=>e.stopPropagation();input.onblur=save;input.onkeydown=e=>{if(e.key==='Escape'){finished=true;input.remove()}else if(e.key==='Enter'&&e.ctrlKey){e.preventDefault();save()}};
}
async function saveInstructor(){
 const button=$('save-teacher'),name=$('teacher-name').value.trim();
 const v2=project().workflow_version===2;
 const namebarVerified=!v2&&!!project().shared.namebar&&$('namebar-verified').checked;
 if(!name&&!namebarVerified){
  toast('请填写讲师姓名，或勾选已核对的人名条。也可先进入剪辑。');
  $('teacher-name').focus();
  return;
 }
 button.disabled=true;
 try{
  const saved=await act('instructor',{scope:v2?'lesson':'project',name,unit:$('teacher-unit').value.trim(),title:$('teacher-title').value.trim(),verified:!!name,namebar_verified:namebarVerified});
  if(saved)toast('讲师与人名条资料已保存');
 }finally{button.disabled=false}
}
async function saveSampleFontCheck(){
 const fonts=project().sample_font_status?.fonts||[],local=project().local_font_library||[];
 const missing_fonts=[],replacements={};
 fonts.forEach((font,i)=>{
  if(!document.querySelector(`[data-sample-missing="${i}"]`)?.checked)return;
  missing_fonts.push(font.postscript_name);
  const selected=document.querySelector(`[data-sample-replacement="${i}"]`)?.value||'';
  if(selected.startsWith('uploaded:'))replacements[font.postscript_name]={kind:'uploaded',asset_id:selected.slice(9)};
  if(selected.startsWith('local_library:'))replacements[font.postscript_name]={kind:'local_library',path:local[Number(selected.slice(14))]?.path};
 });
 await act('sample_font_check',{missing_fonts,replacements,expected_revision:project().revision});
}
function wireTeacher(){
 const el=$('teacher-drag');if(!el)return;const canvas=el.closest('.canvas');let moving=null;
 el.onpointerdown=e=>{moving={px:e.clientX,py:e.clientY,x:+el.getAttribute('x'),y:+el.getAttribute('y')};el.setPointerCapture(e.pointerId);e.preventDefault()};
 el.onpointermove=e=>{if(!moving)return;const scale=1920/canvas.clientWidth,x=Math.round(moving.x+(e.clientX-moving.px)*scale),y=Math.round(moving.y+(e.clientY-moving.py)*scale);el.setAttribute('x',x);el.setAttribute('y',y);$('key-x').value=x;$('key-y').value=y};el.onpointerup=()=>moving=null;
}

function layerSessionPrompt(session){
 const title=session.lesson_name?`请先使用 Codex 的会话改名功能（set_thread_title，仅作用于当前会话），将侧边栏会话名称设为 ${JSON.stringify(session.lesson_name)}。\n`:'';
 const task=session.revision_work?'按本次整课修改意见制作并回传完整新版。':'按本项目样片制作并回传设计稿。';
 return `${title}请阅读本课说明文件「${session.instructions}」，先运行其中的 register 命令核对项目归属，再${task}`;
}
function layerSessionUrl(session){
 const params=new URLSearchParams({prompt:layerSessionPrompt(session)});
 if(session.thread_id)params.set('hostId','local');
 else{params.set('path',session.project_folder);params.set('mode','codex')}
 return 'codex://threads/'+(session.thread_id||'new')+'?'+params.toString();
}
function layerSessionMarkup(session){
 if(!session||session.storyboard_job)return '';
 const link=session.legacy_workspace||session.requires_update?
  '<button type="button" class="layer-session-open" data-prepare-codex-workspace>在 Codex 中打开本课</button>':
  `<a class="layer-session-open" href="${esc(layerSessionUrl(session))}">在 Codex 中打开本课</a>`;
 return `<div class="layer-session-location"><strong>课节会话已准备</strong><code>${esc(session.folder)}</code>
  <div class="layer-session-actions">${link}<button type="button" data-copy-layer-session>复制会话指令</button></div>
  <span class="muted">在 Codex 中发送已填好的指令，开始制作本课设计稿。</span></div>`;
}
async function openLegacyLayerSession(button){
 const session=lesson()?.layered_session;
 if(!session||button.disabled)return;
 button.disabled=true;
 try{
  const prepared=await act('prepare_codex_workspace',{expected_session_id:session.id});
  if(prepared)location.assign(layerSessionUrl(prepared));
 }finally{button.disabled=false}
}
kinds.storyboard='生成与审核设计稿';
async function prepareLayerSession(prepareReplacement=false){
 if(!storyboardSkinReady()){toast('生成前请先批准项目皮肤和配图风格，避免浪费 Agent 调用。');return null}
 const l=lesson();
 const according_to_ppt=!!document.querySelector('[data-layer-according-to-ppt]')?.checked;
 return act('confirm_rough_and_design',{expected_rough_signature:l.rough_audio?.signature,
    expected_design_signature:l.review_signature,prepare_replacement:prepareReplacement,according_to_ppt,
    background_storyboard:true});
}
function roughDesignAction(l){
 const job=state.jobs.find(j=>j.project_id===pid&&j.lesson_id===lid&&['storyboard','design'].includes(j.kind)&&!j.options?.review_only&&j.input_version===l.input_version);
 const busy=job&&['queued','running','waiting_resource'].includes(job.status);
 if(busy)return `<span role="status">${esc(job.message)}</span><button type="button" data-rough-design-queue>查看队列</button>`;
 if(l.workflow?.steps.design.open)return '<button type="button" class="primary" data-rough-design-view>查看设计稿</button>';
 const issue=l.design_generation_issue;
 const guidance=job?.kind==='storyboard'&&['failed','blocked','interrupted','budget_paused','needs_fallback_confirm'].includes(job.status)?storyboardFailureGuidance(job):null;
 const error=guidance?.summary||(job&&['failed','blocked','interrupted'].includes(job.status)?(job.error||job.message):null);
 const skinNotice=!storyboardSkinReady()?'<span class="notice">生成前请先批准项目皮肤和配图风格，避免浪费 Agent 调用。</span><button type="button" data-guidance-target="project_skin">前往项目皮肤</button>':'';
 const errorAction=guidance?`<button type="button" data-guidance-target="${guidance.action_target}">${esc(guidance.action_label)}</button>`:'';
 if(state.version==='2.2-agent-layers'){
  const legacy=l.layered_session?.storyboard_job?'':layerSessionMarkup(l.layered_session);
  return '<label class="checkline"><input type="checkbox" data-layer-according-to-ppt '+(l.layered_session?.according_to_ppt?'checked':'')+'>根据 PPT 生成</label><button type="button" class="primary" id="confirm-rough-design" '+(issue&&!skinNotice?'disabled title="'+esc(issue)+'"':'')+'>完成粗剪，生成设计稿</button>'+skinNotice+legacy+(error?`<span role="status">${esc(error)}</span>${errorAction}<button type="button" data-rough-design-queue>查看队列</button>`:'');
 }
 return `<button type="button" class="primary" id="confirm-rough-design" ${issue?'disabled title="'+esc(issue)+'"':''}>确认粗剪并生成设计稿</button>${error?`<span role="status">${esc(error)}</span><button type="button" data-rough-design-queue>查看队列</button>`:''}`;
}
function refreshRoughDesignAction(){
 const slot=$('rough-design-action');
 if(!slot)return;
 const html=roughDesignAction(lesson());
 if(html!==slot.actionHTML){slot.actionHTML=html;slot.innerHTML=html}
}
function roughAudioPanel(l){
 const preview=l.rough_audio;
 const job=currentRoughJob(l,'rough_audio');
 const busy=job&&['queued','running'].includes(job.status);
 const ready=preview?.path_url;
 const next=project().workflow_version===2?`<div class="actions" id="rough-design-action">${roughDesignAction(l)}</div>`:
  l.composition?'<span class="muted">本课已完成人物合成</span>':'<button type="button" class="primary" data-task="compose">继续抠像合成</button>';
 const video=l.rough_video?.path_url;
 const videoJob=currentRoughJob(l,'rough_video');
 const videoBusy=videoJob&&['queued','running'].includes(videoJob.status);
 const videoControls=video?`<video id="rough-video-player" controls playsinline preload="metadata" src="${esc(video)}"></video><div class="cut-mark-actions"><button type="button" id="mark-video-start">标记删剪起点</button><button type="button" id="mark-video-end">标记删剪终点</button><button type="button" id="stage-video-cut" disabled>加入待删清单</button><button type="button" id="add-video-cut" disabled>剪掉所选区间</button><span id="manual-video-status" role="status" class="muted" hidden></span></div>`:
  `${videoBusy?`<p role="status">${esc(videoJob.message||'正在生成剪后画面')}</p>`:videoJob?.error?`<p class="issues">${esc(videoJob.error)} <button type="button" data-task="rough_video">重试生成剪后画面</button></p>`:ready?'<p class="muted">正在准备剪后画面；当前显示原片。</p>':''}`;
 return `<div id="workflow-rough-audio" class="cut-editor-main"><p id="rough-job-status" role="status">${esc(roughJobStatus(l))}</p><div class="cut-editor-preview">${videoControls}</div>${ready?`<audio id="rough-audio-player" ${video?'':'controls'} preload="metadata" src="${esc(ready)}"></audio><div class="cut-editor-controls"><label>播放速度 <select id="rough-audio-rate">${[0.75,1,1.25,1.5,1.75,2].map(rate=>`<option value="${rate}" ${rate===1?'selected':''}>${rate}×</option>`).join('')}</select></label>${next}</div>`:busy?`<p role="status">${esc(statuses[job.status])} · ${esc(job.message)}</p>`:`${job?.error?`<p class="issues">${esc(job.error)}</p>`:''}${l.cut_reviewed?`<button type="button" data-task="rough_audio" ${l.main_audio_ready?'':'disabled'}>生成剪后音轨</button>`:'<p class="muted">在下方核对智能删剪建议，应用后生成剪后音轨和画面。</p>'}`}${cutTimelineMarkup(l,'output')}</div>`;
}

function premiereFeedbackMarkup(l,artifactId){
 const revisions=(l.premiere_revisions||[]).slice().reverse();
 const pending=revisions.find(row=>row.status==='prepared');
 const params=pending&&new URLSearchParams({prompt:`请阅读「${pending.instructions}」，按用户意见修改本课 Premiere 副本并验证、回传。`});
 if(pending?.thread_id)params.set('hostId','local');
 else if(pending){params.set('path',pending.project_folder);params.set('mode','codex')}
 const reviewLink=pending?`codex://threads/${pending.thread_id||'new'}?${params}`:'';
 if(!artifactId&&!revisions.length)return '';
 const body=pending?`<p>V${pending.version} · ${pending.error?'需要处理':'等待 Codex 修改与交付'}</p>
  ${pending.description?`<p>${esc(pending.description)}</p>`:''}${pending.error?`<p class="issues">${esc(pending.error)}</p>`:''}
  <div class="actions"><a href="${esc(reviewLink)}">在 Codex 中打开修改任务</a><button type="button" id="cancel-premiere-feedback" data-session="${esc(pending.id)}">结束本次修改</button></div>
  <p class="muted">点击链接并发送指令，Codex 会按意见在工程副本修改。已发布的成片可继续播放。</p>`:
  artifactId?`<form id="premiere-feedback-form" data-artifact="${esc(artifactId)}"><label>修改意见<textarea id="premiere-feedback-text" rows="4" maxlength="6000" placeholder="例如 02:15 标题提前半秒出场"></textarea></label>
  <label>上传意见文件<input type="file" id="premiere-feedback-file" accept=".txt,.md,.docx,.pdf,.png,.jpg,.jpeg,.webp"></label>
  <p class="muted">文字与文件可任选其一。文件最大 650 KB。</p><button class="primary" type="submit">保存意见并准备 PR 修改</button></form>`:'';
 const history=revisions.filter(row=>row.status!=='prepared').map(row=>`<li>V${row.version} · ${row.status==='published'?'已交付':'已结束'}${row.description?' · '+esc(row.description):''}${row.attachment?' · 有附件':''}</li>`);
 return `<section class="panel"><h2>Premiere 修改意见</h2>${body}${history.length?`<details><summary>修改历史</summary><ul>${history.join('')}</ul></details>`:''}</section>`;
}

function wirePremiereFeedback(){
 const form=$('premiere-feedback-form'),cancel=$('cancel-premiere-feedback');
 if(cancel)cancel.onclick=()=>act('finish_premiere_feedback',{operation:'cancel',session_id:cancel.dataset.session,expected_revision:project().revision});
 if(!form)return;
 form.onsubmit=async event=>{
  event.preventDefault();
  const scope=scopeVersion,revision=project().revision,button=form.querySelector('button');
  const file=$('premiere-feedback-file').files[0],description=$('premiere-feedback-text').value.trim();
  if(!file&&!description)return toast('请输入修改意见或上传文件');
  if(file?.size>650*1024)return toast('请选择 650 KB 以内的意见文件');
  button.disabled=true;
  try{
   let attachment;
   if(file){
    const bytes=new Uint8Array(await file.arrayBuffer());
    let data='';
    for(let offset=0;offset<bytes.length;offset+=8192)data+=String.fromCharCode(...bytes.subarray(offset,offset+8192));
    attachment={name:file.name,base64:btoa(data)};
   }
   if(scope===scopeVersion)await act('prepare_premiere_feedback',{description,attachment,
    artifact_id:form.dataset.artifact,expected_revision:revision});
  }catch(e){toast(e.message)}finally{button.disabled=false}
 };
}

async function downloadDesignHistory(button){
 button.disabled=true;
 try{
  const data=await api('/api/production',{action:'design_history'});
  const url=URL.createObjectURL(new Blob([data.markdown],{type:'text/markdown;charset=utf-8'}));
  const link=document.createElement('a');
  link.href=url;link.download='拾璟工作台-设计返工记录.md';link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
 }catch(e){toast(e.message)}finally{button.disabled=false}
}

function sourceCutPlayer(l){
 return `${l.assets.main_video?`<video id="cut-source-video" controls playsinline preload="metadata" src="${esc(l.assets.main_video.path_url)}"></video><p class="muted">回看原片，核对建议删剪的区间。</p>${l.selected_audio?`<audio id="cut-source-audio" preload="none" src="${l.selected_audio.preview?.path_url||(l.selected_audio.channel==='stereo'&&l.selected_audio.path.toLowerCase().endsWith('.wav')?l.selected_audio.path_url:'')}"></audio>`:''}`:''}`;
}
const stagedCutSets=new Map();
let stagedCuts=[];
function renderStagedCuts(){
 const slot=$('staged-manual-cuts'),track=document.querySelector('.output-track'),duration=lesson()?.rough_audio?.duration;
 if(slot)slot.innerHTML=stagedCuts.length?`<div class="staged-cut-heading"><strong>待删清单 · ${stagedCuts.length} 段</strong><button type="button" data-clear-staged>清空待删</button></div><ol>${stagedCuts.map((r,i)=>`<li><button type="button" data-select-staged="${i}">${preciseCutTime(r.start)} — ${preciseCutTime(r.end)}</button> <button type="button" data-remove-staged="${i}">移除</button></li>`).join('')}</ol>`:'';
 if(slot){slot.querySelector('[data-clear-staged]')?.addEventListener('click',()=>{stagedCuts.length=0;renderStagedCuts()});slot.querySelectorAll('[data-remove-staged]').forEach(button=>button.onclick=()=>{stagedCuts.splice(Number(button.dataset.removeStaged),1);renderStagedCuts()})}
 if(track&&duration>0){track.querySelectorAll('.cut-staged').forEach(node=>node.remove());stagedCuts.forEach(r=>{const node=document.createElement('span');node.className='cut-selection cut-staged';node.style.left=100*r.start/duration+'%';node.style.width=100*(r.end-r.start)/duration+'%';track.append(node)})}
 updateCutWorkspace();
 for(const id of ['add-manual-cut','add-video-cut','add-source-cut']){const button=$(id);if(button){button.textContent=stagedCuts.length?`一次性删剪（${stagedCuts.length} 段）`:'剪掉所选区间';button.disabled=!stagedCuts.length&&button.dataset.valid!=='true'}}
}
function wireManualCut(){
 const undo=$('undo-cut-batch');
 if(undo)undo.onclick=()=>act('undo_cut_batch',{batch_id:undo.dataset.batch,expected_revision:project().revision});
 const preview=lesson()?.rough_audio;
 const key=`${pid}:${lid}:${preview?.signature||lesson()?.input_version}`;
 stagedCuts=stagedCutSets.get(key)||[];
 stagedCutSets.set(key,stagedCuts);
 wireCutMarks('rough-audio-player','mark-cut-start','mark-cut-end','stage-manual-cut','add-manual-cut','manual-cut-status');
 wireCutMarks('rough-video-player','mark-video-start','mark-video-end','stage-video-cut','add-video-cut','manual-video-status');
 renderStagedCuts();
}
function wireCutMarks(playerId,startId,endId,stageId,saveId,statusId,sourceMap=null){
 const player=$(playerId),save=$(saveId),status=$(statusId);
 if(!player||!save||!status)return;
 const stage=$(stageId);
 const video=player.tagName==='VIDEO';
 const preview=lesson().rough_audio||sourceMap;
 const other=$(video?'rough-audio-player':'rough-video-player');
 player.addEventListener('play',()=>other?.pause());
 let start=null,end=null;
 const marker=x=>x===null?'未标记':x.toFixed(3)+' 秒';
 function mark(edge){
  if(player.readyState<1){toast('请等粗剪预览加载后再标记');return}
  const time=Math.min(preview.duration,Math.round((sourceMap?sourceMap.output(player.currentTime):player.currentTime)*30)/30);
  if(edge==='start')start=time;else end=time;
  showRoughCutMarks(start,end,preview.duration);
  if(typeof setCutSelection==='function')setCutSelection(start,end);
  const valid=start!==null&&end!==null&&Math.round(end*30)>Math.round(start*30);
  save.dataset.valid=String(valid);
  if(stage)stage.disabled=!valid;
  renderStagedCuts();
  status.hidden=false;
  status.textContent='起点 '+marker(start)+' · 终点 '+marker(end)+(start!==null&&end!==null&&!valid?'。终点须在起点之后至少一帧。':'');
 }
 $(startId).onclick=()=>mark('start');
 $(endId).onclick=()=>mark('end');
 if(stage)stage.onclick=()=>{
  if(start===null||end===null||Math.round(end*30)<=Math.round(start*30))return;
  const range={start,end};
  if(stagedCuts.length>=100)return toast('待删清单最多 100 段');
  if(!stagedCuts.some(r=>Math.round(r.start*30)===Math.round(start*30)&&Math.round(r.end*30)===Math.round(end*30)))stagedCuts.push(range);
  start=end=null;save.dataset.valid='false';stage.disabled=true;
  showRoughCutMarks(null,null,preview.duration);
  if(typeof setCutSelection==='function')setCutSelection(null,null);
  status.textContent='已加入待删清单，可继续标记下一段';
  renderStagedCuts();
 };
 save.onclick=async()=>{
  const staged=stagedCuts;
  const ranges=stagedCuts.slice();
  if(start!==null&&end!==null&&Math.round(end*30)>Math.round(start*30)&&!ranges.some(r=>Math.round(r.start*30)===Math.round(start*30)&&Math.round(r.end*30)===Math.round(end*30)))ranges.push({start,end});
  if(!ranges.length)return;
  if(ranges.length>100){
   status.hidden=false;
   status.textContent=`含当前选区共 ${ranges.length} 段，单批最多 100 段。清单已保留，请移除部分区间或分批提交。`;
   return toast(status.textContent);
  }
  save.disabled=true;
  if(await act('add_manual_cut',{ranges,timebase:sourceMap&&!preview.signature?'source':'rough',preview_kind:video&&!sourceMap?'video':'audio',preview_signature:preview.signature,expected_revision:project().revision,apply_immediately:true})){
   staged.length=0;renderStagedCuts();
  }else renderStagedCuts();
 };
}

function typographyEvidence(d,measurement){
 if(!measurement){
  return '<p class="muted">当前样片暂无测量记录。</p>';
 }
 return `<details open id="typography-evidence"><summary>样片字号建议和测量截图</summary><p class="muted">${esc(measurement.sample_name)} · 1080p。粉线标出测得的字形边界。建议值按项目字体匹配，供确认。</p><div class="measurement-crops">${measurement.rows.map(row=>`<figure><figcaption><strong>${esc(row.label)} · ${row.size} px</strong>${row.second!=null?`<span>第 ${row.second} 秒 · 字形高约 ${row.ink} px</span>`:`<span>${esc(row.note)}</span>`}</figcaption>${row.image?`<a href="${esc(row.frame)}" target="_blank" rel="noopener" title="打开样片原帧"><img src="${esc(row.image)}" alt="${esc(row.label)}的字形测量截图" loading="lazy"></a>`:''}</figure>`).join('')}</div></details>`;
}

function regionReview(d){
 const labels={x:'左边距',y:'上边距',w:'宽度',h:'高度'};
 return `<section id="workflow-regions"><h3>底板文字安全框</h3><p class="muted">通用能力：所有项目均可在图上拖动方框或拖四角缩放；数字输入同步更新。坐标按 1920×1080 成片画面计算。改完请点「保存区域」。</p><div class="grid-two">${['side','full'].map(role=>{
  const box=d.regions?.[role],asset=d.shared?.[role];
  const frame=role==='side'?[-50,140,1280,720]:[0,0,1920,1080];
  const url='/api/production-region-preview?'+new URLSearchParams({project:pid,role});
  const defaults=role==='side'?{x:1040,y:180,w:780,h:780}:{x:120,y:200,w:1680,h:760};
  const x=box?.x??defaults.x,y=box?.y??defaults.y,w=box?.w??defaults.w,h=box?.h??defaults.h;
  const bg=asset?`<image href="${esc(url)}" x="${frame[0]}" y="${frame[1]}" width="${frame[2]}" height="${frame[3]}" preserveAspectRatio="none"/>`:`<rect class="region-safe-placeholder" x="0" y="0" width="1920" height="1080"/>`;
  return `<section class="region-figure"><h4>${esc(roles[role])} · ${box?.confirmed?'已确认':box?'待确认候选':'未设区域'}</h4><svg class="region-safe-svg" data-region-role="${role}" viewBox="0 0 1920 1080" role="img" aria-label="${esc(roles[role])}及文字安全框">
${bg}
<rect id="region-outline-${role}" class="region-safe-box" x="${x}" y="${y}" width="${w}" height="${h}"/>
<g class="region-handles" data-region-handles="${role}">
 <rect data-handle="nw" x="${x-14}" y="${y-14}" width="28" height="28"/>
 <rect data-handle="ne" x="${x+w-14}" y="${y-14}" width="28" height="28"/>
 <rect data-handle="sw" x="${x-14}" y="${y+h-14}" width="28" height="28"/>
 <rect data-handle="se" x="${x+w-14}" y="${y+h-14}" width="28" height="28"/>
</g>
</svg>${asset?'':'<p class="muted">尚未关联底板素材时仍可先拖安全框；关联底板后预览图会显示在框下。</p>'}<div class="fields">${Object.entries(labels).map(([key,label])=>`<label>${label}（px）<input id="region-${role}-${key}" type="number" step="any" value="${box?.[key]??defaults[key]}"></label>`).join('')}</div><button type="button" data-save-region="${role}">保存区域</button></section>`;
 }).join('')}</div></section>`;
}

function wireRoughAudioAndRegions(){
 const audio=$('rough-video-player')||$('rough-audio-player'),rate=$('rough-audio-rate');
 if(audio&&rate)rate.onchange=()=>{audio.playbackRate=Number(rate.value)};
 function syncOutline(role){
  const outline=$('region-outline-'+role); if(!outline)return;
  const x=+$('region-'+role+'-x').value||0,y=+$('region-'+role+'-y').value||0,w=+$('region-'+role+'-w').value||0,h=+$('region-'+role+'-h').value||0;
  outline.setAttribute('x',x);outline.setAttribute('y',y);outline.setAttribute('width',w);outline.setAttribute('height',h);
  const handles=document.querySelector(`[data-region-handles="${role}"]`);
  if(!handles)return;
  const map={nw:[x-14,y-14],ne:[x+w-14,y-14],sw:[x-14,y+h-14],se:[x+w-14,y+h-14]};
  handles.querySelectorAll('[data-handle]').forEach(node=>{const p=map[node.dataset.handle];if(p){node.setAttribute('x',p[0]);node.setAttribute('y',p[1])}});
 }
 function setBox(role,box){
  const next={x:Math.max(0,Math.min(1920,box.x)),y:Math.max(0,Math.min(1080,box.y)),w:Math.max(40,box.w),h:Math.max(40,box.h)};
  if(next.x+next.w>1920)next.w=1920-next.x; if(next.y+next.h>1080)next.h=1080-next.y;
  for(const key of ['x','y','w','h']){const input=$('region-'+role+'-'+key); if(input)input.value=Math.round(next[key])}
  syncOutline(role);
 }
 for(const role of ['side','full']){
  const outline=$('region-outline-'+role);
  if(!outline)continue;
  for(const key of ['x','y','w','h']){
   const input=$(`region-${role}-${key}`);
   if(!input)continue;
   input.oninput=()=>syncOutline(role);
  }
  const svg=outline.ownerSVGElement; if(!svg)continue;
  let drag=null;
  const point=(event)=>{
   const ctm=svg.getScreenCTM(); if(!ctm)return {x:0,y:0};
   const pt=svg.createSVGPoint(); pt.x=event.clientX; pt.y=event.clientY;
   const local=pt.matrixTransform(ctm.inverse());
   return {x:local.x,y:local.y};
  };
  const onMove=(event)=>{
   if(!drag)return;
   const now=point(event); const dx=now.x-drag.origin.x, dy=now.y-drag.origin.y;
   let {x,y,w,h}=drag.start;
   if(drag.mode==='move'){x+=dx;y+=dy}
   else{
    if(drag.mode.includes('w')){x+=dx;w-=dx} if(drag.mode.includes('e')){w+=dx}
    if(drag.mode.includes('n')){y+=dy;h-=dy} if(drag.mode.includes('s')){h+=dy}
   }
   setBox(role,{x,y,w,h});
  };
  const onUp=()=>{drag=null; window.removeEventListener('pointermove',onMove); window.removeEventListener('pointerup',onUp); window.removeEventListener('pointercancel',onUp)};
  svg.addEventListener('pointerdown',(event)=>{
   const handle=event.target.closest('[data-handle]');
   const onBox=event.target===outline || event.target.classList?.contains('region-safe-box');
   if(!handle && !onBox)return;
   event.preventDefault();
   drag={mode:handle?handle.dataset.handle:'move', origin:point(event), start:{x:+outline.getAttribute('x'),y:+outline.getAttribute('y'),w:+outline.getAttribute('width'),h:+outline.getAttribute('height')}};
   window.addEventListener('pointermove',onMove); window.addEventListener('pointerup',onUp); window.addEventListener('pointercancel',onUp);
  });
  syncOutline(role);
 }
}

function cutPreviewControl(c){
 const label=`试听 ${c.start.toFixed(2)} 至 ${c.end.toFixed(2)} 秒附近的主收音`;

 return `<div data-cut-preview-row><div class="actions"><button type="button" data-cut-preview="${esc(c.id)}" aria-label="${esc(label)}" ${lesson().selected_audio?'':'disabled'}>试听此处</button></div><div data-cut-preview-panel hidden><p class="muted" data-cut-preview-status role="status"></p><audio controls preload="none" data-cut-player aria-label="${esc(label)}"></audio></div></div>`;
}

const cutSuggestionChoices=new Map();
function cutSuggestions(l){
 const recorded=new Set((l.cuts||[]).map(c=>c.start+':'+c.end));
 return [...(l.cut_candidates||[]),...(l.manual_cut_suggestions||[])]
  .filter(c=>!c.reviewed&&!recorded.has(c.start+':'+c.end));
}
function cutSuggestionKey(l,c){return [pid,l.id,c.id,c.start,c.end].join(':')}
function cutSuggestionChecked(l,c){return cutSuggestionChoices.get(cutSuggestionKey(l,c))??(c.source!=='manual'&&c.category!=='crew_cue')}
function cutReviewTable(l){
 const grouped=new Map();
 for(const cut of l.cuts||[]){
  const key=cut.start+':'+cut.end;
  const row=grouped.get(key);
  if(row){
   row.ids.push(cut.id);
   row.enabled ||= cut.enabled;
   if(cut.reason&&!row.reasons.includes(cut.reason))row.reasons.push(cut.reason);
  }else grouped.set(key,{...cut,ids:[cut.id],reasons:cut.reason?[cut.reason]:[]});
 }
 const suggestions=cutSuggestions(l).map(c=>({...c,suggested:true,reasons:[c.reason]}));
 const rows=[...grouped.values(),...suggestions].sort((a,b)=>a.start-b.start||a.end-b.end);
 if(!rows.length)return '<p class="muted">暂无删剪区间。可识别删剪建议，或在粗剪试听中手动添加。</p>';
 const joins=cutTimelineData(l).joins;
 return `<p class="muted">自动建议默认勾选，手动区间需勾选。确认后试听接缝，接点编号与粗剪时间轴一致。</p><div class="table-scroll"><table><thead><tr><th>序号</th><th>保留／删除</th><th>原片范围</th><th>粗剪接点</th><th>理由</th></tr></thead><tbody>
 ${rows.map((c,i)=>{
  const index=c.ids?joins.findIndex(j=>c.ids.some(id=>j.ids.includes(id))):-1;
  const checked=c.suggested?cutSuggestionChecked(l,c):c.enabled;
  const target=c.suggested?`data-cut-suggestion="${esc(c.id)}"`:`data-cut-group="${esc(JSON.stringify(c.ids))}"`;
  return `<tr><td>${i+1}</td><td><label class="checkline"><input type="checkbox" ${target} ${checked?'checked':''}>删除此段</label></td>
   <td>${cutTime(c.start)}–${cutTime(c.end)} <button type="button" data-cut-source="${c.start}">定位原片</button>${cutPreviewControl(c)}</td>
   <td>${index<0?'—':`<button type="button" data-cut-output="${joins[index].output}">接点 ${index+1} · ${cutTime(joins[index].output)}</button>`}</td>
   <td>${esc(c.reasons.filter(Boolean).join('；'))}</td></tr>`;
 }).join('')}</tbody></table></div>`;
}

function wireCutPreviews(){
 document.querySelectorAll('[data-cut-group]').forEach(input=>input.onchange=async()=>{
  input.disabled=true;
  if(!await act('cut',{cut_ids:JSON.parse(input.dataset.cutGroup),enabled:input.checked,expected_revision:project().revision})){
   input.checked=!input.checked;input.disabled=false;
  }
 });
 document.querySelectorAll('[data-cut-suggestion]').forEach(input=>input.onchange=()=>{
  const l=lesson(),candidate=cutSuggestions(l).find(c=>c.id===input.dataset.cutSuggestion);
  if(candidate)cutSuggestionChoices.set(cutSuggestionKey(l,candidate),input.checked);
 });

 const rows=document.querySelectorAll('[data-cut-preview-row]');
 if(!rows.length)return;
 const video=$('cut-source-video'),sourceAudio=$('cut-source-audio');
 const players=Array.from(rows,row=>row.querySelector('[data-cut-player]'));
 video?.addEventListener('play',()=>players.forEach(player=>player.pause()));
 for(const row of rows){
  const button=row.querySelector('[data-cut-preview]');
  const panel=row.querySelector('[data-cut-preview-panel]');
  const player=row.querySelector('[data-cut-player]');
  const status=row.querySelector('[data-cut-preview-status]');
  player.addEventListener('play',()=>{
   video?.pause();sourceAudio?.pause();
   players.filter(other=>other!==player).forEach(other=>other.pause());
  });
  player.addEventListener('canplay',()=>{status.textContent=''});
  player.addEventListener('error',()=>{status.textContent='无法播放这段主收音，请刷新后重试。'});
  button.onclick=()=>{
   panel.hidden=false;
   if(!player.hasAttribute('src')||player.error){
    status.textContent='正在准备试听…';
    const query=new URLSearchParams({project:pid,lesson:lid,cut:button.dataset.cutPreview,input:lesson().input_version});
    player.src='/api/production-cut-preview?'+query;
   }else if(player.readyState){player.currentTime=0;}
   player.play().catch(error=>{
    if(error.name==='NotAllowedError')status.textContent='点击下方播放按钮即可试听。';
   });
  };
 }
}

function wireSource(){const v=$('cut-source-video'),a=$('cut-source-audio');if(!v)return;
 if(lesson().selected_audio)v.muted=true;if(a&&!a.getAttribute('src')&&lesson().selected_audio)v.onplay=()=>{v.pause();toast('请先完成一键处理，准备已选主收音回放')};if(a&&a.getAttribute('src')){const sync=()=>{a.currentTime=Math.max(0,v.currentTime+lesson().av_offset)};v.onplay=()=>{sync();a.play().catch(()=>toast('请允许播放已选主收音'))};v.onpause=()=>a.pause();v.onseeked=sync;v.onratechange=()=>a.playbackRate=v.playbackRate;v.ontimeupdate=()=>{if(!v.paused&&Math.abs(a.currentTime-v.currentTime-lesson().av_offset)>.25)sync()}}
 document.querySelectorAll('[data-seek-source]').forEach(b=>b.onclick=()=>{v.currentTime=+b.dataset.seekSource;v.play().catch(()=>{})});}

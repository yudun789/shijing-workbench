'use strict';

let navigationProject=null;
let managingLessons=false;
let lessonActionPending=false;
let projectFilter='active';
let projectActionPending=false;
const projectStatusLabels={active:'制作列表',archived:'已归档',deleted:'已删除'};

function visibleProjects(snapshot=state){
 return snapshot?.projects.filter(item=>!item.purpose)||[];
}

function projectStatus(item){return item.status||'active';}

function setRailList(element,markup){
 if(element.railMarkup===markup)return;
 const focus=element.contains(document.activeElement)?document.activeElement:null;
 const attributes=['data-project-action','data-lesson','data-rename-lesson','data-delete-lesson','data-restore-lesson'];
 const field=attributes.find(key=>focus?.hasAttribute(key));
 const current=field?focus.getAttribute(field):null;
 const top=element.scrollTop;
 element.innerHTML=markup;
 element.railMarkup=markup;
 element.scrollTop=top;
 if(field){
  const next=[...element.querySelectorAll(`[${field}]`)].find(button=>button.getAttribute(field)===current);
  const fallback=element.id==='project-manager-list'?
   $('project-manager').querySelector('[aria-pressed="true"]'):$('manage-lessons');
  (next||fallback)?.focus({preventScroll:true});
 }
}

function renderProjectNavigation(current){
 const projectId=current?.id||null;
 if(navigationProject!==projectId){
  managingLessons=false;
  $('workspace-deleted-lessons').open=false;
  navigationProject=projectId;
 }
 const projects=visibleProjects().filter(item=>projectStatus(item)==='active');
 const archived=current&&projectStatus(current)==='archived';
 const options=projects.map(item=>`<option value="${esc(item.id)}">${esc(item.name)}</option>`);
 if(current&&!projects.some(item=>item.id===current.id)){
  options.unshift(`<option value="${esc(current.id)}">${archived?'已归档 · ':''}${esc(current.name)}</option>`);
 }
 const select=$('workspace-project-select');
 setRailList(select,options.join('')||'<option value="">暂无制作项目</option>');
 select.value=projectId||'';
 select.title=current?.name||'';
 select.disabled=!options.length;
 $('workspace-rail-current').textContent=current?.name||'';
 $('workspace-lesson-section').hidden=!current;
 $('workspace-archive-note').hidden=!archived;
 if($('project-manager').open)renderProjectManager();
 if(!current)return;
 if(archived)managingLessons=false;
 $('workspace-lesson-count').textContent=current.lessons.length;
 $('manage-lessons').hidden=archived;
 $('add-lesson').hidden=archived;
 $('manage-lessons').setAttribute('aria-pressed',String(managingLessons));
 $('manage-lessons').textContent=managingLessons?'完成管理':'管理课节';
 setRailList($('lessons'),current.lessons.length?current.lessons.map(item=>`
  <li class="workspace-lesson-row">
   <button type="button" class="lesson ${item.id===lid?'active':''}" data-lesson="${esc(item.id)}" ${item.id===lid?'aria-current="page"':''} title="${esc(item.name)}">
    <span>${esc(item.name)}</span><small>${esc(lessonStageText[item.stage]||(item.scenes.length?'待审核':'素材准备'))}</small></button>
   ${managingLessons?`<div class="workspace-lesson-actions"><button type="button" data-rename-lesson="${esc(item.id)}" aria-label="重命名 ${esc(item.name)}">重命名</button><button type="button" data-delete-lesson="${esc(item.id)}" aria-label="删除 ${esc(item.name)}">删除</button></div>`:''}
  </li>`).join(''):'<li class="workspace-list-empty">点击「添加」创建课节</li>');
 const deleted=current.deleted_lessons||[];
 $('workspace-deleted-lessons').hidden=!managingLessons||!deleted.length;
 $('workspace-deleted-count').textContent=deleted.length;
 setRailList($('workspace-deleted-list'),deleted.map(item=>`<li><span title="${esc(item.name)}">${esc(item.name)}</span><button type="button" data-restore-lesson="${esc(item.id)}" aria-label="恢复 ${esc(item.name)}">恢复</button></li>`).join(''));
}

function toggleProjectRail(open){
 $('workspace-rail-toggle').setAttribute('aria-expanded',String(open));
 $('workspace-rail').toggleAttribute('data-open',open);
}

function confirmRailDeletion(name,projectDeletion=false){
 const dialog=$('delete-item-dialog');
 const title=projectDeletion?'删除项目':'删除课节';
 $('delete-item-title').textContent=title;
 $('delete-item-confirm').textContent=title;
 const destination=projectDeletion?'「管理项目 → 已删除」':'「已删除课节」';
 $('delete-item-description').textContent=`删除「${name}」后，可从${destination}恢复素材与制作记录。`;
 dialog.returnValue='';
 dialog.showModal();
 return new Promise(resolve=>dialog.addEventListener('close',()=>resolve(dialog.returnValue==='delete'),{once:true}));
}

function renderProjectManager(){
 const projects=visibleProjects();
 for(const button of $('project-manager').querySelectorAll('[data-project-filter]')){
  const status=button.dataset.projectFilter;
  button.textContent=`${projectStatusLabels[status]} ${projects.filter(item=>projectStatus(item)===status).length}`;
  button.setAttribute('aria-pressed',String(status===projectFilter));
 }
 const rows=projects.filter(item=>projectStatus(item)===projectFilter);
 const empty={active:'暂时没有制作项目',archived:'还没有归档项目',deleted:'还没有删除的项目'};
 const actions={active:[['rename_project','重命名'],['archive_project','归档'],['delete_project','删除']],
  archived:[['view','查看'],['restore_project','恢复制作'],['rename_project','重命名'],['delete_project','删除']],
  deleted:[['restore_project','恢复']]};
 setRailList($('project-manager-list'),rows.length?rows.map(item=>`
  <li class="project-manager-row">
   <div class="project-manager-name"><strong>${esc(item.name)}</strong><small>${item.lesson_count??item.lessons.length} 节课</small></div>
   <div class="project-manager-actions">${actions[projectFilter].map(([action,label])=>
    `<button type="button" data-project-action="${action}:${esc(item.id)}" aria-label="${label} ${esc(item.name)}">${label}</button>`).join('')}</div>
  </li>`).join(''):`<li class="workspace-list-empty">${empty[projectFilter]}</li>`);
}

function projectManagerMessage(message,error=false){
 if(!$('project-manager').open){if(message)toast(message);return;}
 const feedback=$('project-manager-feedback');
 feedback.textContent=message;
 feedback.hidden=!message;
 feedback.classList.toggle('is-error',error);
}

function openProjectManager(){
 projectFilter=project()?.status==='archived'?'archived':'active';
 renderProjectManager();
 $('project-manager').showModal();
 projectManagerMessage('');
}

function selectProject(id,remember=true){
 if(!id||id===pid)return;
 pickLessonStage=true;
 changeScope(id);
 if(remember)localStorage.setItem('shijing-project',id);
 refresh().catch(error=>toast(error.message));
}

async function manageProject(button){
 if(projectActionPending)return;
 const [action,id]=button.dataset.projectAction.split(':');
 const item=visibleProjects().find(project=>project.id===id);
 if(!item)return;
 if(action==='view'){
  $('project-manager').close();
  tab='knowledge';
  if(pid===id)render();
  else{
   pickLessonStage=false;
   changeScope(id);
   refresh().catch(error=>toast(error.message));
  }
  return;
 }
 projectActionPending=true;
 projectManagerMessage('');
 try{
  const payload={action,project_id:id,expected_revision:item.revision};
  if(action==='rename_project'){
   const value=await ask('重命名项目',item.name);
   if(value===null||value.trim()===item.name)return;
   payload.name=value;
  }else if(action==='delete_project'&&!await confirmRailDeletion(item.name,true))return;

  $('project-manager-list').setAttribute('aria-busy','true');
  const result=await api('/api/production',payload);
  if(pid===id&&(action==='archive_project'||action==='delete_project')){
   pickLessonStage=true;
   changeScope(null);
  }
  if(result.status!=='active'&&localStorage.getItem('shijing-project')===id)localStorage.removeItem('shijing-project');
  await refresh();
  const message={rename_project:'项目已重命名',archive_project:result.summary_pending?'项目已归档，可在「项目资料」补生成总结':'项目已归档，可在「已归档」查看总结',
   delete_project:'项目已移到「已删除」',restore_project:result.status==='archived'?'项目已恢复到「已归档」':'项目已恢复到制作列表'};
  projectManagerMessage(message[action]);
 }catch(error){
  projectManagerMessage(error.message,true);
  if(error.message.includes('刷新'))refresh().catch(()=>{});
 }finally{
  projectActionPending=false;
  $('project-manager-list').removeAttribute('aria-busy');
 }
}

async function manageRailLesson(button){
 if(lessonActionPending||!project())return;
 const rev=project().revision,scope=scopeVersion;
 const data=button.dataset;
 const id=data.renameLesson||data.deleteLesson||data.restoreLesson;
 const item=[...project().lessons,...(project().deleted_lessons||[])].find(lesson=>lesson.id===id);
 if(!item)return;
 lessonActionPending=true;
 try{
  let action='restore_lesson';
  const payload={lesson_id:id,expected_revision:rev};
  if(data.renameLesson){
   action='rename_lesson';
   const value=await ask('重命名课节',item.name);
   if(value===null||value.trim()===item.name)return;
   payload.name=value;
  }else if(data.deleteLesson){
   action='delete_lesson';
   if(!await confirmRailDeletion(item.name))return;
  }
  if(scope!==scopeVersion)return;
  $('workspace-lesson-section').setAttribute('aria-busy','true');
  button.disabled=true;
  const result=await act(action,payload,message=>{
   toast(message);
   if(message.includes('刷新'))refresh().catch(()=>{});
  });
  if(!result||scope!==scopeVersion)return;
  if(action==='delete_lesson'){
   $('workspace-deleted-lessons').open=true;
   $('manage-lessons').focus({preventScroll:true});
  }else if(action==='restore_lesson'){
   $('manage-lessons').focus({preventScroll:true});
  }
  toast(({rename_lesson:'已重命名课节',delete_lesson:'已删除课节，可在「已删除课节」中恢复',restore_lesson:'已恢复课节'})[action]);
 }finally{
  lessonActionPending=false;
  button.disabled=false;
  $('workspace-lesson-section').removeAttribute('aria-busy');
 }
}

function initProjectNavigation(){
 const header=$('workspace-header');
 const syncHeaderHeight=()=>{
  document.documentElement.style.setProperty('--workspace-header-height',`${header.offsetHeight}px`);
 };
 syncHeaderHeight();
 new ResizeObserver(syncHeaderHeight).observe(header,{box:'border-box'});

 $('workspace-rail-toggle').onclick=()=>toggleProjectRail(!$('workspace-rail').hasAttribute('data-open'));
 $('workspace-rail').onkeydown=event=>{
  if(event.key==='Escape'&&$('workspace-rail-toggle').offsetWidth&&$('workspace-rail').hasAttribute('data-open')){
   toggleProjectRail(false);
   $('workspace-rail-toggle').focus();
  }
 };
 $('manage-lessons').onclick=()=>{
  managingLessons=!managingLessons;
  renderProjectNavigation(project());
 };
 $('workspace-project-select').onchange=event=>selectProject(event.target.value);
 $('manage-projects').onclick=openProjectManager;
 $('project-manager').onclick=event=>{
  const filter=event.target.closest('[data-project-filter]');
  if(filter){
   projectFilter=filter.dataset.projectFilter;
   projectManagerMessage('');
   renderProjectManager();
  }
  const action=event.target.closest('[data-project-action]');
  if(action)manageProject(action);
 };
 $('workspace-lesson-section').onclick=event=>{
  const manager=event.target.closest('[data-rename-lesson],[data-delete-lesson],[data-restore-lesson]');
  if(manager){manageRailLesson(manager);return;}
  const button=event.target.closest('[data-lesson]');
  if(!button)return;
  if($('workspace-rail-toggle').offsetWidth){
   toggleProjectRail(false);
   $('workspace-rail-toggle').focus({preventScroll:true});
  }
  if(button.dataset.lesson!==lid){
   pickLessonStage=true;
   changeScope(pid,button.dataset.lesson);
   refresh().catch(error=>toast(error.message));
  }
 };
 $('new-project').onclick=async()=>{const name=await ask('项目名称');if(name)act('create',{name});};
 $('add-lesson').onclick=async()=>{if(!pid)return toast('先创建项目');const name=await ask('课节名称');if(name)act('add_lesson',{name});};
}

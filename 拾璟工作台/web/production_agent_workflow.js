'use strict';
function agentWorkflow(){return project()?.workflow_version===2}
kinds.common_rules='分析 Agent 分析公共视频';
const agentOriginalAct=act;
act=async function(action,...args){if(agentWorkflow()&&state.version!=='2.2-agent-layers'){toast('新版代码尚未由服务加载，请先完成服务重启');return null}return agentOriginalAct(action,...args)};
function cutTimelineData(l){
 const duration=Number(l.source_duration||l.assets?.main_video?.probe?.duration||Math.max(0,...(l.source_words||l.words||[]).map(w=>Number(w.end)||0))||l.duration||0);
 const ranges=(l.cuts||[]).filter(c=>c.enabled&&Number.isFinite(c.start)&&Number.isFinite(c.end)&&c.end>c.start).map(c=>({...c,start:Math.max(0,c.start),end:Math.min(duration,c.end)})).filter(c=>c.end>c.start).sort((a,b)=>a.start-b.start);
 const merged=[];for(const c of ranges){const last=merged.at(-1);if(last&&c.start<=last.end){last.end=Math.max(last.end,c.end);last.ids.push(c.id);last.reasons.push(c.reason)}else merged.push({...c,ids:[c.id],reasons:[c.reason]})}
 let removed=0;const joins=merged.map(c=>{const item={...c,output:Math.max(0,c.start-removed)};removed+=c.end-c.start;return item});
 return {duration,outputDuration:Math.max(0,duration-removed),removed,joins,candidates:cutSuggestions(l)};
}
function cutTime(t){return `${Math.floor(t/60)}:${(t%60).toFixed(1).padStart(4,'0')}`}
function preciseCutTime(t){
 const ms=Math.round(t*1000);
 return Math.floor(ms/60000)+':'+(ms%60000/1000).toFixed(3).padStart(6,'0');
}
function parseCutTime(value){
 const text=value.trim();
 if(/^\d+(?:\.\d+)?$/.test(text))return Number(text);
 const parts=text.match(/^(\d+):(\d{1,2}(?:\.\d+)?)$/);
 return parts&&Number(parts[2])<60?Number(parts[1])*60+Number(parts[2]):NaN;
}
function cutSeekControl(axis,manual=false){
 return `<form class="cut-seek" data-cut-seek="${axis}" hidden>
  <label>${axis==='source'?'原片时间':'粗剪时间'}<input value="0:00.000" placeholder="1:23.450 或 83.45"></label>
  <button type="submit">定位</button>
  ${manual?`<button type="button" id="mark-cut-start">标记起点</button>
  <button type="button" id="mark-cut-end">标记终点</button>
  <button type="button" id="stage-manual-cut" disabled>加入待删清单</button>
  <button type="button" id="add-manual-cut" disabled>剪掉所选区间</button>`:''}</form>`;
}
function cutPlayhead(axis){
 return `<button type="button" class="cut-playhead" data-cut-${axis}-playhead role="slider"
  aria-label="${axis==='source'?'原片播放位置':'粗剪播放位置'}" aria-valuemin="0" aria-valuenow="0" hidden></button>`;
}
function cutTimelineMarkup(l,axis){
 const t=cutTimelineData(l);if(!t.duration)return '<p class="muted">完成本地转写后，时间轴会标出删剪位置。</p>';
 const source=t.joins.map((c,i)=>`<button class="cut-range removed" style="left:${c.start/t.duration*100}%;width:${(c.end-c.start)/t.duration*100}%" data-cut-source="${c.start}" aria-label="已删除第${i+1}段，原片 ${cutTime(c.start)} 至 ${cutTime(c.end)}，${esc(c.reasons.join('；'))}"><span>${i+1}</span></button>`).join('');
 const candidates=t.candidates.map(c=>`<button class="cut-range candidate" style="left:${Math.max(0,c.start)/t.duration*100}%;width:${Math.max(0,Math.min(t.duration,c.end)-c.start)/t.duration*100}%" data-cut-source="${c.start}" aria-label="待确认候选，${esc(c.reason)}，${cutTime(c.start)} 至 ${cutTime(c.end)}"></button>`).join('');
 const joins=t.outputDuration?t.joins.map((c,i)=>`<button class="cut-join" style="left:${Math.min(99.5,c.output/t.outputDuration*100)}%" data-cut-output="${c.output}" aria-label="第${i+1}个剪辑接点，粗剪 ${cutTime(c.output)}，删除了原片 ${cutTime(c.start)} 至 ${cutTime(c.end)}"><span>${i+1}</span></button>`).join(''):'';
 if(axis==='source')return `<section class="cut-timeline" aria-label="原片时间轴"><div class="cut-axis-label"><strong>原片 ${cutTime(t.duration)}</strong><span>红色：拟删区间 · 虚线：待确认 · 点击回看</span></div><div class="cut-track source-track">${source}${candidates}${cutPlayhead('source')}</div>${cutSeekControl('source')}<p data-cut-timeline-status="source" role="status" class="muted"></p></section>`;
 const ready=!!l.rough_audio?.path_url;
 return `<section class="cut-timeline" aria-label="粗剪时间轴">
  <div class="cut-axis-label"><strong>粗剪 ${cutTime(l.rough_audio?.duration||t.outputDuration)}</strong>
  <div class="cut-zoom" role="group" aria-label="时间轴缩放"><button type="button" data-zoom="out" aria-label="缩小时间轴" disabled>−</button><button type="button" data-zoom="reset">全览</button><button type="button" data-zoom="in" aria-label="放大时间轴">＋</button><output data-zoom-level>1×</output></div></div>
  <div class="rough-track-shell"><canvas class="rough-waveform" aria-hidden="true"></canvas><div class="rough-track-scroll">
  <div class="cut-track output-track"><span class="cut-selection" data-cut-selection hidden></span><span class="cut-boundary" data-cut-mark-start hidden></span><span class="cut-boundary" data-cut-mark-end hidden></span>${joins}${cutPlayhead('output')}</div>
  </div></div>
  ${cutSeekControl('output',ready&&!l.rough_video?.path_url)}
  <div id="staged-manual-cuts" class="staged-manual-cuts" aria-live="polite"></div>
  ${l.rough_video?.path_url?'<p class="muted">在音波轨道空白处拖动可选中区间，再点“剪掉所选区间”；接点可直接定位。</p>':''}
  <p id="manual-cut-status" class="muted" role="status" hidden></p>
  <p data-cut-timeline-status="output" role="status" class="muted"></p></section>`;
}
function currentRoughJob(l,kind){
 return state.jobs.find(j=>j.project_id===pid&&j.lesson_id===l.id&&j.kind===kind&&
  j.input_version===l.input_version&&j.rough_signature===l.rough_signature);
}
function roughJobStatus(l){
 return [['rough_audio','试听'],['rough_video','粗剪视频']].map(([kind,label])=>{
  const job=currentRoughJob(l,kind);
  const ready=l[kind]?.path_url;
  const status=job&&job.status!=='done'?statuses[job.status]:ready?'已完成':'待生成';
  return `${label} ${status}${job?.error?'（'+job.error+'）':''}`;
 }).join(' · ');
}
let clearRoughViewport=()=>{};
function wireCutTimeline(){
 clearRoughViewport();
 clearRoughViewport=()=>{};
 const l=lesson();if(!l)return;const t=cutTimelineData(l),sourceStatus=document.querySelector('[data-cut-timeline-status=source]'),outputStatus=document.querySelector('[data-cut-timeline-status=output]');
 document.querySelectorAll('[data-cut-source]').forEach(b=>b.onclick=()=>{const v=$('cut-source-video');if(!v){if(sourceStatus)sourceStatus.textContent='请先关联主机位原片';return}v.currentTime=Number(b.dataset.cutSource);v.scrollIntoView({block:'center'});v.play().catch(()=>{});if(sourceStatus)sourceStatus.textContent='正在回看原片 '+cutTime(Number(b.dataset.cutSource))+' 附近'});
 document.querySelectorAll('[data-cut-output]').forEach(b=>b.onclick=()=>{const a=$('rough-video-player')||$('rough-audio-player');if(!a){if(outputStatus)outputStatus.textContent='请先生成剪后画面';return}a.currentTime=Math.max(0,Number(b.dataset.cutOutput)-1);a.play().catch(()=>{});if(outputStatus)outputStatus.textContent='正在查看剪辑接点 '+cutTime(Number(b.dataset.cutOutput))});
 bindCutPlayhead($('cut-source-video'),'source',t.duration,sourceStatus);
 const player=$('rough-video-player')||$('rough-audio-player'),duration=l.rough_audio?.duration||t.outputDuration;
 const viewport=bindRoughViewport(player,duration,l.rough_audio,outputStatus);
 bindCutPlayhead(player,'output',duration,outputStatus,viewport);
 if($('rough-video-player'))bindRoughDragSelection(duration);
 const audio=$('rough-audio-player');if(player&&audio&&player!==audio){
  player.addEventListener('timeupdate',()=>{if(Math.abs(audio.currentTime-player.currentTime)>.15)audio.currentTime=player.currentTime});
  player.addEventListener('ratechange',()=>{audio.playbackRate=player.playbackRate});
 }
 if(agentWorkflow()&&l.cut_reviewed&&l.rough_audio?.signature&&!l.rough_video?.path_url){
  const existing=currentRoughJob(l,'rough_video');
  const key='rough-video-'+pid+'-'+lid+'-'+l.input_version+'-'+l.rough_audio.signature;
  if(!existing&&!sessionStorage.getItem(key)){
   sessionStorage.setItem(key,'queued');
   setTimeout(()=>act('task',{kind:'rough_video',options:{}}).then(result=>{if(!result)sessionStorage.removeItem(key)}),0);
  }
 }
}
function bindRoughDragSelection(duration){
 const track=document.querySelector('.rough-track-scroll .output-track');
 const player=$('rough-video-player');
 if(!track||!player||!(duration>0))return;
 let origin=null,dragging=false;
 const at=event=>{
  const box=track.getBoundingClientRect();
  return Math.max(0,Math.min(duration,(event.clientX-box.left)/box.width*duration));
 };
 track.addEventListener('pointerdown',event=>{
  if(event.button!==0||event.target!==track)return;
  origin=at(event);dragging=false;track.setPointerCapture(event.pointerId);
 });
 track.addEventListener('pointermove',event=>{
  if(origin===null||!track.hasPointerCapture(event.pointerId))return;
  const end=at(event);
  if(Math.abs(end-origin)>=Math.max(1/30,duration/track.clientWidth*4))dragging=true;
  if(dragging)showRoughCutMarks(Math.min(origin,end),Math.max(origin,end),duration);
 });
 track.addEventListener('pointerup',event=>{
  if(origin===null)return;
  const end=at(event),start=Math.min(origin,end),stop=Math.max(origin,end);
  origin=null;
  if(!dragging||stop-start<1/30){dragging=false;return}
  dragging=false;player.pause();
  player.currentTime=start;$('mark-video-start')?.click();
  player.currentTime=stop;$('mark-video-end')?.click();
 });
 track.addEventListener('pointercancel',()=>{origin=null;dragging=false});
}
function bindCutPlayhead(player,axis,fallback,status,viewport){
 const marker=document.querySelector(`[data-cut-${axis}-playhead]`);
 const form=document.querySelector(`[data-cut-seek="${axis}"]`);
 if(!player||!marker||!form)return;
 const track=marker.parentElement,input=form.querySelector('input');
 const duration=()=>axis==='output'&&fallback>0?fallback:
  (Number.isFinite(player.duration)&&player.duration>0?player.duration:fallback);
 function sync(force=false){
  const total=duration();
  if(!(total>0))return;
  marker.hidden=form.hidden=false;
  const time=Math.min(total,Math.max(0,player.currentTime));
  marker.style.left=(100*time/total)+'%';
  marker.setAttribute('aria-valuemax',total);
  marker.setAttribute('aria-valuenow',time.toFixed(3));
  marker.setAttribute('aria-valuetext',preciseCutTime(time));
  if(force||document.activeElement!==input)input.value=preciseCutTime(time);
 }
 function seek(time){
  player.pause();
  player.currentTime=Math.max(0,Math.min(duration(),time));
  sync(true);
 }
 function seekPointer(event){
  const box=track.getBoundingClientRect();
  if(box.width>0)seek((event.clientX-box.left)/box.width*duration());
 }
 marker.addEventListener('pointerdown',event=>{
  if(event.button!==0)return;
  marker.setPointerCapture(event.pointerId);
  player.pause();
 });
 for(const type of ['pointermove','pointerup'])marker.addEventListener(type,event=>{
  if(marker.hasPointerCapture(event.pointerId))seekPointer(event);
 });
 marker.addEventListener('keydown',event=>{
  const nudge={ArrowLeft:-1,ArrowDown:-1,ArrowRight:1,ArrowUp:1}[event.key];
  if(!nudge&&event.key!=='Home'&&event.key!=='End')return;
  event.preventDefault();
  seek(nudge?player.currentTime+nudge*(event.shiftKey?10:1):event.key==='Home'?0:duration());
 });
 track.addEventListener('pointerdown',event=>{
  if(event.target===track&&event.button===0)seekPointer(event);
 });
 form.onsubmit=event=>{
  event.preventDefault();
  const time=parseCutTime(input.value);
  if(!Number.isFinite(time)||time>duration()){
   if(status)status.textContent='请输入 0 到 '+preciseCutTime(duration())+' 之间的时间（秒或 分:秒）。';
   input.focus();return;
  }
  seek(time);
  viewport?.reveal(time);
  if(status)status.textContent='已定位到 '+preciseCutTime(time);
 };
 for(const type of ['loadedmetadata','timeupdate','seeked'])player.addEventListener(type,()=>sync());
 player.addEventListener('seeked',()=>viewport?.reveal(player.currentTime));
 sync(true);
}
function bindRoughViewport(player,duration,preview,status){
 const viewport=document.querySelector('.rough-track-scroll');
 if(!viewport||!player||!(duration>0))return;
 const track=viewport.querySelector('.output-track');
 const timeline=viewport.closest('section');
 const canvas=timeline.querySelector('.rough-waveform');
 const paint=canvas.getContext('2d');
 const zoomOut=timeline.querySelector('[data-zoom=out]'),zoomIn=timeline.querySelector('[data-zoom=in]');
 const zoomReset=timeline.querySelector('[data-zoom=reset]'),level=timeline.querySelector('[data-zoom-level]');
 const maxZoom=Math.max(1,Math.min(256,duration/4));
 let zoom=1,peaks=null,rate=0,frame=0;
 const controller=new AbortController();
 function draw(){
  frame=0;
  const width=viewport.clientWidth,height=track.clientHeight;
  if(!width||!height||!paint)return;
  const dpr=window.devicePixelRatio||1;
  canvas.width=Math.round(width*dpr);
  canvas.height=Math.round(height*dpr);
  paint.setTransform(dpr,0,0,dpr,0,0);
  if(!peaks?.length)return;
  const totalPixels=track.offsetWidth, origin=viewport.scrollLeft;
  if(!totalPixels)return;
  const step=duration/totalPixels*rate, center=height/2;
  paint.fillStyle='#476784';
  for(let x=0;x<width;x++){
   const first=Math.floor((origin+x)*step);
   const end=Math.min(peaks.length,Math.max(first+1,Math.ceil((origin+x+1)*step)));
   let peak=0;
   for(let i=first;i<end;i++)peak=Math.max(peak,peaks[i]);
   const amplitude=Math.max(.5,peak/255*(center-3));
   paint.fillRect(x,center-amplitude,1,2*amplitude);
  }
 }
 function schedule(){if(!frame)frame=requestAnimationFrame(draw)}
 function position(time){return Math.min(1,Math.max(0,time/duration))*track.offsetWidth}
 function reveal(time){
  const px=position(time),left=viewport.scrollLeft;
  if(px<left||px>left+viewport.clientWidth)viewport.scrollLeft=px-viewport.clientWidth/2;
 }
 function resize(next){
  zoom=Math.min(maxZoom,Math.max(1,next));
  track.style.width=(zoom*100)+'%';
  viewport.scrollLeft=position(player.currentTime)-viewport.clientWidth/2;
  zoomOut.disabled=zoomReset.disabled=zoom<=1;
  zoomIn.disabled=zoom>=maxZoom;
  level.value=Number(zoom.toFixed(1))+'×';
  schedule();
 }
 zoomIn.onclick=()=>resize(zoom*2);
 zoomOut.onclick=()=>resize(zoom/2);
 zoomReset.onclick=()=>resize(1);
 viewport.addEventListener('scroll',schedule,{passive:true});
 const observer=new ResizeObserver(schedule);
 observer.observe(viewport);
 clearRoughViewport=()=>{
  controller.abort();observer.disconnect();
  if(frame)cancelAnimationFrame(frame);
 };
 resize(1);
 if(preview?.signature){
  const search=new URLSearchParams({project:pid,lesson:lid,signature:preview.signature});
  fetch('/api/production-rough-waveform?'+search,{signal:controller.signal}).then(response=>{
   if(!response.ok)throw Error('waveform unavailable');
   return response.json();
  }).then(data=>{
   if(controller.signal.aborted)return;
   rate=data.rate;
   peaks=Uint8Array.from(atob(data.peaks),unit=>unit.charCodeAt(0));
   schedule();
  }).catch(()=>{if(!controller.signal.aborted&&status)status.textContent='波形暂不可用，仍可定位和标记。'});
 }
 return {reveal};
}
function showRoughCutMarks(start,end,duration){
 if(!(duration>0))return;
 const position=time=>Math.max(0,Math.min(100,100*time/duration));
 for(const [edge,time] of [['start',start],['end',end]]){
  const mark=document.querySelector(`[data-cut-mark-${edge}]`);
  if(!mark)continue;
  mark.hidden=time===null;
  if(time!==null)mark.style.left=position(time)+'%';
 }
 const range=document.querySelector('[data-cut-selection]');
 if(!range)return;
 range.hidden=start===null||end===null||end<=start;
 if(!range.hidden){
  range.style.left=position(start)+'%';
  range.style.width=(position(end)-position(start))+'%';
 }
}
function commonRulesMarkup(){
 const r=state.common_rules;return `<section class="panel"><h2>通用制作规则</h2><p>${r?.status==='ready'?`${esc(agentRouteLabel('analysis'))} 已分析 ${r.sources.length} 条公共视频，${r.active_rules.length} 条可用规则，${r.pending_rules.length} 条待连续音画核对。`:r?.status==='partial'?`已保存 ${r.sources.length} 条视频的分析，尚未完成整合。继续时复用已完成结果。`:`先由 ${esc(agentRouteLabel('analysis'))} 分析公共参考视频，再分析各项目样片。`}</p><p class="muted">通用规则负责制作方法。字体、颜色、标题与底板始终使用本项目样片。</p><button data-agent-common-rules>${r?.status==='partial'?'继续公共视频分析':`由 ${esc(agentRouteLabel('analysis'))} 重新分析公共视频`}</button>${r?`<details><summary>查看规则与视频证据</summary>${r.active_rules.map(v=>`<article class="common-rule"><p><strong>${esc(v.instruction)}</strong></p><p>${esc(v.condition||'按具体教学内容适用')}${v.exception?' · 例外：'+esc(v.exception):''}</p><p class="muted">${v.evidence.map(e=>esc(e.video)+' '+cutTime(e.second)).join('；')}</p></article>`).join('')}<p class="muted">${esc(r.method)}</p></details>`:''}</section>`;
}
const agentOriginalRules=projectRules;
projectRules=function(){return (agentWorkflow()?commonRulesMarkup():'')+agentOriginalRules()};
const agentOriginalQueue=queue;
queue=function(){
 if(!agentWorkflow())return agentOriginalQueue();
 const holder=document.createElement('div');
 holder.innerHTML=agentOriginalQueue();
 const jobs=holder.querySelector('#queue-jobs-panel');
 const sessions=holder.querySelector('#codex-sessions');
 return `<section class="panel"><h2>制作分工与 AI 模型</h2>
  <p><strong>样片与公共视频分析</strong>　${esc(agentRouteSummary('analysis'))}</p>
  <p><strong>设计稿与制作审核</strong>　${esc(agentRouteSummary('design'))}</p>
  <p><strong>分镜配图生成</strong>　${esc(agentRouteSummary('image_generation'))}</p>
  <button type="button" class="primary" data-open-agent-settings>配置 AI 模型 / 推理强度</button>
  <p class="muted">声音与粗剪由本地模型处理。Agent 失败会停止并保留进度。绿幕抠像、人物构图与成片在 Premiere 完成。</p></section>${sessions?.outerHTML??''}${jobs?.outerHTML||'<p>暂无制作任务</p>'}`;
};
const agentOriginalNotice=productionAINotice;
productionAINotice=function(){return agentWorkflow()?`<p class="notice">本项目使用 ${esc(agentRouteLabel('design'))} 规划分镜与排版，并对实际渲染图复核。设计完成后仍需查看画面质量。</p>`:agentOriginalNotice()};
const agentOriginalSkillsNotice=designSkillsNotice;
designSkillsNotice=function(){return agentWorkflow()?'':agentOriginalSkillsNotice()};
const agentOriginalAIReview=productionAIReviewPanel;
productionAIReviewPanel=function(){return agentWorkflow()?'':agentOriginalAIReview()};
const agentOriginalWire=wire;
wire=function(){agentOriginalWire();wireCutTimeline();document.querySelectorAll('[data-agent-common-rules]').forEach(b=>b.onclick=()=>act('task',{kind:'common_rules'}));if(agentWorkflow()){
 document.querySelectorAll('[data-task="semantic"],[data-kind="semantic"],[data-batch="semantic"]').forEach(b=>b.hidden=true);
 document.querySelectorAll('#ai-instruction-preview,#ai-content-current,#ai-content-all,[data-force-skill]').forEach(b=>b.hidden=true);
 const regenerate=$('regenerate-scene');if(regenerate&&!regenerate.closest('.review-agent'))regenerate.hidden=true;
 const unavailable=state.version!=='2.2-agent-layers';
 if(unavailable){const note=document.createElement('p');note.className='notice warning';note.textContent='新版代码尚未由服务加载，请完成服务重启后再制作。';$('tab-content').prepend(note);document.querySelectorAll('#tab-content button').forEach(b=>b.disabled=true)}
}};

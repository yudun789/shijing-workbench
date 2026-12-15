'use strict';

// The rough preview has its own fixed 30 fps edit grid, independent of delivery fps.
function mergeCutRanges(rows){
 const result=[];
 for(const {start,end} of [...rows].sort((a,b)=>a.start-b.start)){
  if(!(end>start))continue;
  const last=result.at(-1);
  if(last&&last.end>=start)last.end=Math.max(last.end,end);
  else result.push({start,end});
 }
 return result;
}

function cutClock(duration,removed){
 const keep=[],joins=[];
 let cursor=0,out=0;
 for(const {start,end} of mergeCutRanges(removed)){
  if(start>=duration||end<=0)continue;
  if(start>cursor){
   keep.push({start:cursor,end:start,out});
   out+=start-cursor;
  }
  cursor=Math.min(duration,end);
  joins.push({start:Math.max(0,start),end:cursor,out});
 }
 if(cursor<duration)keep.push({start:cursor,end:duration,out});
 const length=out+duration-cursor;
 function output(time){
  const span=keep.find(s=>time<s.end);
  return span?span.out+Math.max(0,time-span.start):length;
 }
 function source(time){
  const span=keep.find(s=>time<s.out+s.end-s.start)||keep.at(-1);
  return span?Math.min(span.end,span.start+Math.max(0,time-span.out)):0;
 }
 return {duration:length,keep,joins,output,source};
}

function cutBatchSummary(l,clock,staged,selected,rough){
 const pieces=[];
 const rows=[...selected,...staged];
 for(const span of clock.keep){
  for(const [i,row] of rows.entries()){
   const shift=rough&&i>=selected.length?span.start-span.out:0;
   const start=Math.max(span.start,row.start+shift),end=Math.min(span.end,row.end+shift);
   if(end>start)pieces.push({start,end});
  }
 }
 const ranges=mergeCutRanges(pieces);
 const affected=(l.scenes||[]).filter(scene=>{
  const t=scene.plan?.scene||scene;
  const spans=t.source_kept_spans?.length?t.source_kept_spans:[{source_start:t.start,source_end:t.end}];
  return spans.some(s=>ranges.some(r=>r.start<s.source_end&&r.end>s.source_start));
 });
 return {ranges,seconds:ranges.reduce((n,r)=>n+r.end-r.start,0),scenes:affected.length};
}

function cutSentences(words){
 const rows=[];
 for(const word of words){
  let row=rows.at(-1);
  if(!row||word.start-row.end>=.55||/[。！？!?；;]$/.test(row.text)||row.text.length>=52){
   row={start:word.start,text:''};
   rows.push(row);
  }
  row.text+=word.display||word.text||'';
  row.end=word.end;
 }
 return rows;
}

function cutsWorkspace(l){
 const words=l.source_words?.length?l.source_words:l.words||[],diff=l.script_differences||[];
 const sentences=cutSentences(words);
 const reviewCount=(l.cuts||[]).length+cutSuggestions(l).length;
 return `<section class="panel cut-editor" id="cuts-workspace">
 <div class="cut-toolbar"><h2 id="workflow-cuts">粗剪时间轴</h2>
 ${l.workflow?.steps.cuts.action?.value==='prepare_editing'?'<button type="button" class="primary" id="prepare-editing">一键处理口播、文稿与删剪</button>':''}
 <details><summary>剪辑快捷键</summary>空格 播放 / 暂停 · J 回退 · K 停止 · L 播放 / 加速 · ← → 逐帧 · I / O 入点 / 出点 · Enter 加入待删 · Delete 移除 · Ctrl+Z 撤销 · Ctrl+Enter 核对并提交</details></div>
 <div class="cut-columns">
 <section class="cut-column cut-copy"><h3>口播与文稿</h3>
 <div class="cut-toolbar"><button data-copy="spoken" aria-pressed="true">口播 ${sentences.length}</button><button data-copy="diff" aria-pressed="false">文稿差异 ${diff.length}</button></div>
 <div id="cut-spoken">${sentences.map(s=>`<button class="cut-line" data-speech="${s.start}"><time>${cutTime(s.start)}</time>${esc(s.text)}</button>`).join('')||'<p>转写后可逐句定位。</p>'}</div>
 <div id="cut-diff" hidden>${scriptDiffBasis(l)}${diff.map(d=>`<button class="cut-line" data-speech="${d.start}"><time>${cutTime(d.start)}</time>口播 · ${esc(d.spoken)}<br>文稿 · ${esc(d.script)}</button>`).join('')||'<p>暂无文稿差异</p>'}</div>
 <details><summary>逐字校订 · ${l.words.length} 项 · ${esc(l.transcript?.source||'尚未转写')}</summary>
 ${l.words.map((w,i)=>`<button class="word-edit" data-word-index="${i}" title="${w.start.toFixed(2)}秒 点击校订识别文字">${esc(w.display||w.text)}</button>`).join('')}</details></section>
 <section class="cut-column cut-monitor">
 <div class="cut-toolbar"><button data-monitor="source" ${l.assets.main_video?'':'disabled'}>原片</button>
 <button data-monitor="rough" ${l.rough_audio?.path_url?'':'disabled'}>粗剪</button>
 <button id="cut-compare" aria-pressed="false">原片 / 粗剪循环对比</button></div>
 <div id="cut-original">${sourceCutPlayer(l)}
 <div class="cut-mark-actions"><button id="mark-source-start">标记起点</button><button id="mark-source-end">标记终点</button>
 <button id="stage-source-cut" disabled>加入待删清单</button><button id="add-source-cut" disabled>剪掉所选区间</button>
 <span id="manual-source-status" role="status" hidden></span></div></div>
 ${roughAudioPanel(l)}</section>
 <section class="cut-column cut-decisions"><h3>删剪确认</h3>
 <div class="cut-summary"><output id="cut-summary" tabindex="-1" aria-live="polite"></output>
 <button class="primary" id="confirm-cuts" ${l.main_audio_ready&&(l.cut_reviewed||Array.isArray(l.cut_candidates)||l.manual_cut_suggestions?.length)?'':'disabled'}>${l.cut_reviewed?'重新应用删剪':'应用删剪并更新剪后画面'}</button></div>
 <div id="cut-staging"></div>${cutReceipt(l)}
 <details id="cut-review-list" open><summary>建议与已删区间 · ${reviewCount} 项</summary>${cutReviewTable(l)}</details></section>
 </div>
 <div class="cut-dual"><output id="cut-clock"></output>${cutTimelineMarkup(l,'source')}
 <div id="cut-projected"></div></div></section>`;
}

let cutDesk=null;
function setCutSelection(start,end){
 if(cutDesk)cutDesk.marks={start,end};
}
function updateCutWorkspace(){
 if(cutDesk&&cutDesk.root===$('cuts-workspace'))cutDesk.update();
}
function cutSummaryText(summary){
 return `合并后 ${summary.ranges.length} 段 · 净删 ${summary.seconds.toFixed(2)} 秒 · 影响 ${summary.scenes} 幕`;
}
function cutRangeText(r){return `${r.start.toFixed(2)}–${r.end.toFixed(2)}s`}

async function submitCutWorkspace(){
 const l=lesson(),staged=stagedCuts,rough=!!l.rough_audio?.path_url;
 const selected=cutSuggestions(l).filter(c=>cutSuggestionChecked(l,c)).map(c=>c.id);
 const button=$('confirm-cuts');
 if(button.disabled)return;
 button.disabled=true;
 try{
  if(await act('cuts_confirm',{workspace_batch:true,ranges:staged.slice(),timebase:rough&&staged.length?'rough':'source',
   preview_signature:l.rough_audio?.signature,preview_kind:l.rough_video?.path_url?'video':'audio',
   selected_suggestions:selected,expected_revision:project().revision})){
   staged.length=0;
   renderStagedCuts();
   flowFocus('workflow-rough-audio');
  }
 }finally{button.disabled=false}
}

function cutShortcut(event,desk){
 const focus=document.activeElement;
 if(!desk||desk.root?.isConnected===false||tab!=='cuts'||document.querySelector('dialog[open]')||event.isComposing||event.altKey||event.metaKey||
    /^(INPUT|TEXTAREA|SELECT)$/i.test(focus?.tagName)||focus?.isContentEditable||focus?.closest?.('[contenteditable]')||
    focus?.matches?.('input,textarea,select,[contenteditable]'))return;
 const key=event.key.toLowerCase(),p=desk.active;
 let run;
 if(event.ctrlKey){
  if(key==='z')run=()=>desk.remove(true);
  if(key==='enter')run=()=>desk.confirm();
 }else if(key==='delete'||key==='backspace')run=()=>desk.remove(false);
 else if(p){
  if(key===' '||key==='space')run=()=>p.paused?desk.play(p):p.pause();
  if(key==='k')run=()=>p.pause();
  if(key==='l')run=()=>{
   p.playbackRate=p.paused?1:p.playbackRate===1?1.5:p.playbackRate===1.5?2:1;
   desk.play(p);
  };
  if(key==='j'||key==='arrowleft'||key==='arrowright')run=()=>{
   p.pause();
   const step=key==='j'?-1:(key==='arrowleft'?-1:1)/desk.fps;
   p.currentTime=Math.max(0,Math.min(p.duration||Infinity,p.currentTime+step));
  };
  if(['i','o','enter'].includes(key))run=()=>desk.mark(key);
 }
 if(!run)return;
 event.preventDefault();
 event.stopImmediatePropagation?.();
 if(!event.repeat||['j','arrowleft','arrowright'].includes(key))run();
}
document.addEventListener('keydown',e=>cutShortcut(e,cutDesk),true);

function wireCutWorkspace(){
 cutDesk=null;
 const root=$('cuts-workspace');
 if(!root)return;
 const l=lesson(),t=cutTimelineData(l),original=$('cut-source-video');
 const rough=$('rough-video-player')||$('rough-audio-player');
 const clock=cutClock(t.duration,t.joins.map(j=>({start:Math.round(j.start*30)/30,end:Math.round(j.end*30)/30})));
 const desk=cutDesk={root,active:rough||original,fps:Number(project().output?.fps||l.fps)||30,
  marks:{},selected:null,loop:null,play:p=>p.play().catch(()=>toast('无法播放，请检查预览素材'))};
 const staging=$('staged-manual-cuts');
 if(staging)$('cut-staging').append(staging);
 if(original)wireCutMarks('cut-source-video','mark-source-start','mark-source-end','stage-source-cut',
  'add-source-cut','manual-source-status',rough?clock:cutClock(t.duration,[]));
 const all=selector=>root.querySelectorAll(selector);
 const sourceTime=()=>desk.active===rough&&rough?clock.source(rough.currentTime):original?.currentTime||0;
 function readTime(time=sourceTime()){
  const after=desk.projected.output(time);
  $('cut-clock').textContent=`原片 ${time.toFixed(2)}s ↔ 剪后 ${after.toFixed(2)}s`;
  const cursor=$('cut-projected-head');
  if(cursor)cursor.style.left=100*after/(desk.projected.duration||1)+'%';
  const marker=root.querySelector('[data-cut-source-playhead]');
  if(marker&&t.duration&&desk.active===rough)marker.style.left=100*time/t.duration+'%';
 }
 function activate(player){
  if(!player)return;
  if(desk.active!==player)desk.active?.pause();
  desk.active=player;
  $('cut-original').hidden=player!==original;
  root.querySelector('.cut-editor-preview').hidden=player===original&&rough?.tagName==='VIDEO';
  if(rough?.tagName==='AUDIO')rough.controls=player===rough;
  all('[data-monitor]').forEach(b=>b.setAttribute('aria-pressed',(b.dataset.monitor==='source')===(player===original)));
 }
 function seek(time,player=desk.active,play=false){
  if(!player)return;
  activate(player);
  for(const p of [original,rough]){
   if(!p)continue;
   const at=p===rough?clock.output(time):time;
   if(Math.abs(p.currentTime-at)>.0001)p.currentTime=at;
  }
  readTime(time);
  if(play)desk.play(player);
 }
 desk.mark=key=>{
  const type=desk.active===original?'source':desk.active.tagName==='VIDEO'?'video':'cut';
  const id=key==='enter'?(type==='cut'?'stage-manual-cut':`stage-${type}-cut`):`mark-${type}-${key==='i'?'start':'end'}`;
  $(id)?.click();
 };
 desk.remove=undo=>{
  if(!stagedCuts.length){if(undo)$('undo-cut-batch')?.click();return}
  const index=undo?-1:stagedCuts.indexOf(desk.selected);
  stagedCuts.splice(index,1);
  desk.selected=null;
  renderStagedCuts();
 };
 desk.confirm=()=>{
  $('cut-summary').focus();
  const button=$('confirm-cuts');
  if(!button.disabled&&confirm([cutSummaryText(desk.summary),...desk.summary.ranges.map(cutRangeText),'确认整批应用删剪？'].join('\n')))button.click();
 };
 function stopLoop(){
  if(desk.loop)cancelAnimationFrame(desk.loop.frame);
  desk.loop=null;
  $('cut-compare').textContent='原片 / 粗剪循环对比';
  $('cut-compare').setAttribute('aria-pressed','false');
 }
 desk.update=()=>{
  const selected=cutSuggestions(l).filter(c=>cutSuggestionChecked(l,c));
  const summary=desk.summary=cutBatchSummary(l,clock,stagedCuts,selected,!!rough);
  const next=desk.projected=cutClock(t.duration,[...clock.joins,...summary.ranges]);
  $('cut-summary').innerHTML=cutSummaryText(summary)+(summary.ranges.length?
   `<details><summary>查看合并后的原片范围</summary>${summary.ranges.map(cutRangeText).join(' · ')}</details>`:'');
  $('confirm-cuts').disabled=!(l.main_audio_ready&&(l.cut_reviewed||Array.isArray(l.cut_candidates)||l.manual_cut_suggestions?.length||stagedCuts.length));
  all('[data-select-staged]').forEach(b=>{
   const row=stagedCuts[+b.dataset.selectStaged];
   b.setAttribute('aria-pressed',desk.selected===row);
   b.onclick=()=>{
    desk.selected=row;
    desk.focus=null;
    all('[data-select-staged]').forEach(el=>el.setAttribute('aria-pressed',b===el));
    stopLoop();
    seek(rough?clock.source(row.start):row.start,rough||original);
   };
  });
  const track=root.querySelector('.source-track');
  if(track){
   track.querySelectorAll('.cut-pending').forEach(el=>el.remove());
   track.insertAdjacentHTML('beforeend',summary.ranges.map(r=>
    `<span class="cut-pending" style="left:${100*r.start/t.duration}%;width:${100*(r.end-r.start)/t.duration}%"></span>`).join(''));
  }
  $('cut-projected').innerHTML=`<div class="cut-axis-label"><strong>剪后 ${next.duration.toFixed(2)}s</strong>含待删 · 接点显示原片时间</div>
   <div class="cut-projected-track">${next.joins.map(j=>`<button data-seam="${j.end}" style="left:${100*j.out/(next.duration||1)}%" title="原片 ${cutRangeText(j)}"><span>${j.end.toFixed(2)}s</span></button>`).join('')}<i id="cut-projected-head"></i></div>`;
  root.querySelector('.cut-projected-track').onclick=e=>{
   const box=e.currentTarget.getBoundingClientRect(),seam=e.target.closest('[data-seam]');
   stopLoop();
   seek(seam?+seam.dataset.seam:next.source((e.clientX-box.left)/box.width*next.duration),rough||original);
  };
  readTime();
 };
 all('[data-copy]').forEach(b=>b.onclick=()=>{
  $('cut-spoken').hidden=b.dataset.copy!=='spoken';
  $('cut-diff').hidden=b.dataset.copy!=='diff';
  all('[data-copy]').forEach(el=>el.setAttribute('aria-pressed',b===el));
 });
 all('[data-speech]').forEach(b=>b.onclick=()=>{
  stopLoop();
  const time=+b.dataset.speech;
  seek(time,clock.joins.some(j=>time>=j.start&&time<j.end)?original:desk.active,true);
 });
 all('[data-monitor]').forEach(b=>b.onclick=()=>{
  stopLoop();
  seek(sourceTime(),b.dataset.monitor==='source'?original:rough,!desk.active.paused);
 });
 all('[data-cut-suggestion]').forEach(input=>input.addEventListener('change',()=>desk.update()));
 root.addEventListener('click',e=>{
  const b=e.target.closest('[data-cut-source],[data-cut-output]');
  if(!b)return;
  stopLoop();
  if(b.dataset.cutSource!=null)activate(original);
  else activate(rough);
  const row=b.dataset.cutSource!=null?[...t.joins,...t.candidates].find(r=>r.start===+b.dataset.cutSource):
   t.joins.find(r=>r.output===+b.dataset.cutOutput);
  desk.focus=row;
  desk.selected=null;
 },true);
 const sourceTrack=root.querySelector('.source-track');
 sourceTrack?.addEventListener('click',e=>{
  if(!original||e.target.closest('[data-cut-source-playhead]')||!e.detail)return;
  const box=sourceTrack.getBoundingClientRect();
  if(!box.width)return;
  e.stopPropagation();
  stopLoop();
  const time=Math.max(0,Math.min(t.duration,(e.clientX-box.left)*t.duration/box.width));
  seek(time,original,!!e.target.closest('[data-cut-source]'));
 },true);
 for(const [axis,p] of [['source',original],['output',rough]]){
  if(!p)continue;
  root.querySelector('.'+axis+'-track')?.addEventListener('pointerdown',()=>{stopLoop();activate(p)});
  root.querySelector(`[data-cut-seek="${axis}"]`)?.addEventListener('submit',()=>activate(p));
  p.addEventListener('play',()=>activate(p));
  p.addEventListener('seeked',()=>{if(p===desk.active&&root.isConnected)readTime()});
  p.addEventListener('timeupdate',()=>{if(p===desk.active&&root.isConnected)readTime()});
 }
 // Alternate the same source window. Skip pending edits on the preview side only.
 function cycle(after){
  const loop=desk.loop;
  loop.after=after;
  seek(loop.start,after&&rough?rough:original,true);
  $('cut-compare').textContent=after?'循环中 · 剪后（停止）':'循环中 · 原片（停止）';
 }
 function tick(){
  const loop=desk.loop;
  if(!loop||desk!==cutDesk||!root.isConnected)return;
  const p=desk.active,time=sourceTime();
  if(!p.seeking&&(p.ended||time>=loop.end-.001))cycle(!loop.after);
  else if(loop.after&&!p.paused&&!p.seeking){
   const skip=loop.preview.joins.find(r=>time>=r.start&&time<r.end);
   if(skip)seek(skip.end,p);
  }
  loop.frame=requestAnimationFrame(tick);
 }
 $('cut-compare').onclick=()=>{
  if(desk.loop){stopLoop();desk.active.pause();return}
  if(!original)return toast('请先关联原片');
  const m=desk.marks;
  const range=m.start!=null&&m.end>m.start?m:stagedCuts.includes(desk.selected)?desk.selected:
   desk.focus?null:stagedCuts.at(-1);
  const at=sourceTime();
  const focus=range?(rough?{start:clock.source(range.start),end:clock.source(range.end)}:range):
   desk.focus||desk.summary.ranges[0]||{start:at,end:at};
  const preview=range?cutClock(t.duration,[...desk.projected.joins,focus]):desk.projected;
  desk.loop={start:Math.max(0,focus.start-1.5),end:Math.min(t.duration,focus.end+1.5),preview};
  $('cut-compare').setAttribute('aria-pressed','true');
  cycle(false);
  desk.loop.frame=requestAnimationFrame(tick);
 };
 activate(desk.active);
 desk.update();
}

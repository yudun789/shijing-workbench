'use strict';
let microphoneInstruction=null,pendingVoiceInstruction=null;
const voiceInstructionDrafts={};
function voiceLabel(text){if($('voice-instruction-state'))$('voice-instruction-state').textContent=text}
function wireVoiceInstruction(){
 document.querySelectorAll('[data-use-voice]').forEach(button=>button.onclick=()=>{
  const job=state.jobs.find(j=>j.id===button.dataset.useVoice);if(!job?.result)return;
  lid=job.lesson_id;sid=job.result.scene_id;tab='design';
  voiceInstructionDrafts[[pid,lid,sid].join(':')]={text:job.result.text,selected_ids:job.result.selected_ids};render();
  if(job.result.selected_ids.length)selectTextIds(job.result.selected_ids);
  voiceLabel('已取回识别文字，请检查后再应用');
 });
 const button=$('record-instruction');if(!button)return;const key=selectionKey();
 if(voiceInstructionDrafts[key]&&!$('instruction').value)$('instruction').value=voiceInstructionDrafts[key].text;
 button.textContent=microphoneInstruction?'结束录音并识别':'语音输入';button.disabled=!!pendingVoiceInstruction||!!scene()?.locked;
 if(pendingVoiceInstruction)voiceLabel('正在本机转写，完成后请检查文字再应用');
 button.onclick=async()=>{
  if(microphoneInstruction){microphoneInstruction.recorder.stop();return}
  if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)return toast('当前浏览器无法录音，可直接在输入框描述修改');
  if(scene().locked)return toast('画面已锁定，请先解锁');
  let stream;
  try{
   stream=await navigator.mediaDevices.getUserMedia({audio:true});
   const mime=['audio/webm;codecs=opus','audio/ogg;codecs=opus','audio/mp4'].find(t=>MediaRecorder.isTypeSupported(t));
   if(!mime)throw Error('当前浏览器录音格式不支持，请直接输入描述');
   const recorder=new MediaRecorder(stream,{mimeType:mime,audioBitsPerSecond:64000}),chunks=[];
   const context={project_id:pid,lesson_id:lid,scene_id:sid,selected_ids:selectedTextNodes().map(n=>n.id),key};
   recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data)};
   recorder.onerror=()=>{stream.getTracks().forEach(t=>t.stop());microphoneInstruction=null;toast('录音未完成，请重新录音或直接输入')};
   recorder.onstop=async()=>{
    clearTimeout(microphoneInstruction?.timer);stream.getTracks().forEach(t=>t.stop());microphoneInstruction=null;
    voiceLabel('录音已结束，准备本地识别');
    try{
     const blob=new Blob(chunks,{type:mime});if(blob.size>512000)throw Error('录音过长，请缩短到三十秒以内');
     const base64=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(blob)});
     const job=await api('/api/production',{action:'task',project_id:context.project_id,lesson_id:context.lesson_id,kind:'voice_instruction',options:{scene_id:context.scene_id,selected_ids:context.selected_ids,audio_base64:base64,mime}});
     pendingVoiceInstruction={id:job.id,...context};voiceLabel('正在本机识别，请稍候');wireVoiceInstruction();
    }catch(error){toast(error.message);wireVoiceInstruction()}
   };
   microphoneInstruction={recorder,stream,timer:setTimeout(()=>{if(recorder.state==='recording')recorder.stop()},30000)};
   recorder.start();button.textContent='结束录音并识别';voiceLabel('录音中，最长三十秒；再次点击结束。声音仅保存在本机');
  }catch(error){stream?.getTracks().forEach(t=>t.stop());toast(error.name==='NotAllowedError'?'未获得麦克风权限，可直接输入修改描述':error.message)}
 };
}
setInterval(async()=>{
 if(!pendingVoiceInstruction)return;
 try{
  const current=pendingVoiceInstruction,fresh=await api('/api/production-state'),job=fresh.jobs.find(j=>j.id===current.id);
  if(!job||['running','queued'].includes(job.status))return;
  if(job.status!=='done'){pendingVoiceInstruction=null;voiceLabel(job.message);toast(job.message);wireVoiceInstruction();return}
  voiceInstructionDrafts[current.key]={text:job.result.text,selected_ids:job.result.selected_ids};pendingVoiceInstruction=null;
  if(selectionKey()===current.key&&$('instruction')){$('instruction').value=job.result.text;$('instruction').dispatchEvent(new Event('input'));if(job.result.selected_ids.length)selectTextIds(job.result.selected_ids);voiceLabel('语音已转成文字，可以先纠正，再点「理解并预览」。')}
  toast('语音已转成文字');wireVoiceInstruction();
 }catch(error){voiceLabel('转写连接暂不可用，可稍后查看队列或直接输入')}
},2000);

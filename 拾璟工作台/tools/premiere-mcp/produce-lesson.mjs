
import path from 'node:path';
import fs from 'node:fs/promises';
import { setTimeout as wait } from 'node:timers/promises';
import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { Client } from './setup/payload/app/node_modules/@modelcontextprotocol/sdk/dist/esm/client/index.js';
import { StdioClientTransport } from './setup/payload/app/node_modules/@modelcontextprotocol/sdk/dist/esm/client/stdio.js';
import { reviewClips } from './review-clips.mjs';

const root=import.meta.dirname;
const app=path.join(root,'setup/payload/app');
const task=JSON.parse(await fs.readFile(process.argv[2],'utf8'));
const { mode, project, xml, movie, timeline, source, keying, progress, result }=task;
const transport=new StdioClientTransport({
    command:path.join(root,'setup/payload/node/node.exe'),
    args:[path.join(app,'server/dist/index.js')],
    cwd:app,stderr:'pipe',
    env:{...process.env,PPMCP_PROFILE:'full',PPMCP_TOKEN_FILE:path.join(root,'runtime/relay-token'),
         PPMCP_PLUGIN_DIR:path.join(app,'plugin')},
});
const client=new Client({name:'shijing-premiere-produce',version:'1.0.0'});
const reviewRun=randomUUID().slice(0,8);
const frameTicks=8467200000n;
const ticks=frame=>String(BigInt(frame)*frameTicks);
const write=(file,record)=>fs.writeFile(file,JSON.stringify(record),'utf8');
const stage=(message,extra={})=>write(progress,{status:'running',message,...extra});
const canonical=value=>path.resolve(value.replace(/^\\\\\?\\/,'')).toLowerCase();

async function call(name,args={}) {
    await wait(300);
    const response=await client.callTool({name,arguments:args},undefined,{timeout:90000});
    if(response.isError) {
        const message=response.content.find(item=>item.type==='text')?.text||'';
        const code=message.match(/\[([A-Z][A-Z_]+)\]/)?.[1];
        throw Error('Premiere 操作失败 '+name+(code?' '+code:''));
    }
    const item=response.content.find(block=>block.type==='text'&&block.text.startsWith('\x60\x60\x60json\n'));
    return item?JSON.parse(item.text.slice(8,-3)):response.structuredContent;
}

async function launchAdobe(executable) {
    await fs.access(executable).catch(()=>{throw Error('未找到所需的 Adobe 软件：'+executable)});
    const child=spawn(executable,[],{detached:true,stdio:'ignore',windowsHide:false});
    await new Promise((resolve,reject)=>{
        child.once('spawn',resolve);
        child.once('error',reject);
    });
    child.unref();
}

async function loadRegisteredPanel() {
    if(!task.python) return '未提供本机 Python 运行环境';
    const helper=path.join(root,'load-uxp-plugin.py');
    return await new Promise(resolve=>{
        const child=spawn(task.python,[helper],{windowsHide:true,stdio:['ignore','pipe','pipe'],timeout:15000});
        let output='';
        child.stdout.on('data',chunk=>output+=chunk.toString());
        child.stderr.on('data',chunk=>output+=chunk.toString());
        child.once('error',error=>resolve(error.message));
        child.once('exit',(code,signal)=>resolve(code===0?null:output.trim().slice(-400)||`自动加载进程未完成：${signal||code}`));
    });
}

async function ensurePremiereConnected() {
    let status=await call('app_get_connection_status').catch(()=>null);
    if(status?.pluginConnected) return;
    if(process.platform!=='win32') throw Error('自动启动 Premiere 当前仅支持 Windows');
    const adobe=path.join(process.env.ProgramFiles||'C:\\Program Files','Adobe');
    await stage('正在自动打开 Premiere Pro 2026 和 UXP Developer Tools');
    await launchAdobe(path.join(adobe,'Adobe Premiere Pro 2026','Adobe Premiere Pro.exe'));
    await launchAdobe(path.join(adobe,'Adobe UXP Developer Tools','Adobe UXP Developer Tools.exe'));
    await stage('Premiere 已打开，正在自动加载已注册的 MCP 面板');
    let loadError;
    for(let attempt=0;attempt<12;attempt++) {
        await wait(2500);
        status=await call('app_get_connection_status').catch(()=>null);
        if(status?.pluginConnected) {
            await stage('Premiere MCP 面板已连接');
            return;
        }
        loadError=await loadRegisteredPanel();
        if(!loadError) break;
        await stage('等待 UXP Developer Tools 就绪：'+loadError);
    }
    const deadline=Date.now()+120000;
    while(Date.now()<deadline) {
        await wait(2500);
        status=await call('app_get_connection_status').catch(()=>null);
        if(status?.pluginConnected) {
            await stage('Premiere MCP 面板已连接');
            return;
        }
    }
    throw Error('Premiere MCP 面板自动加载后仍未连接'+(loadError?'：'+loadError:''));
}

async function assertActive() {
    const active=await call('project_get_active');
    if(!active?.path||canonical(active.path)!==canonical(project)) {
        throw Error('Premiere 已切换到另一个工程，请打开本次任务生成的工程后继续');
    }
}

async function openPreparedProject() {
    const active=await call('project_get_active').catch(()=>null);
    if(active?.path&&canonical(active.path)===canonical(project)) return;
    try {
        await call('project_open',{path:project});
        await assertActive();
        return;
    } catch(error) {
        if(!error.message.includes('project_open PREMIERE_API_ERROR')) throw error;
    }
    const openedDespiteError=await call('project_get_active').catch(()=>null);
    if(openedDespiteError?.path&&canonical(openedDespiteError.path)===canonical(project)) return;
    // Premiere 2026 can reject Project.open() even for a project that opens
    // normally through its File > Open dialog. Use the Windows file association
    // and verify the actual active path before touching the timeline.
    await stage('Premiere 接口打开工程失败，正在通过软件文件关联打开并核对目标工程');
    await new Promise((resolve,reject)=>{
        const child=spawn('powershell.exe',[
            '-NoProfile','-NonInteractive','-Command',
            'Start-Process -FilePath $env:SHIJING_PREMIERE_PROJECT',
        ],{
            windowsHide:true,stdio:'ignore',
            env:{...process.env,SHIJING_PREMIERE_PROJECT:project},
        });
        child.once('error',reject);
        child.once('exit',code=>code===0?resolve():reject(Error('Windows 无法通过文件关联打开课节工程')));
    });
    for(let i=0;i<45;i++) {
        await wait(2000);
        const current=await call('project_get_active').catch(()=>null);
        if(current?.path&&canonical(current.path)===canonical(project)) return;
    }
    throw Error('Premiere 已收到打开课节工程的请求，但目标工程未成为活动工程；请检查软件是否弹出保存或导入提示');
}

function param(effect,paramIndex) {
    if(!effect?.params?.some(p=>p.paramIndex===paramIndex)) throw Error('Premiere 效果参数与本机版本不匹配');
    return effect.effectIndex;
}

function cropGeometry(layerMotion,aspect,settings=keying) {
    const {width,height}=aspect;
    const [cx,cy,cw,ch]=settings.crop;
    const padding=task.crop_guard?.padding??0;
    const left=Math.max(0,cx-padding);
    const outputScale=(layerMotion?.scale??100)/100/Math.min(1920/width,1080/height)*settings.scale;
    const authoredScale=outputScale/settings.scale;
    return {
        edges:[left/width,cy/height,(width-cx-cw)/width,(height-cy-ch)/height],
        projected:[960+(layerMotion?.center?.h??0)*1920+(settings.x-960)*authoredScale,
                   960+(layerMotion?.center?.h??0)*1920+(settings.x-960)*authoredScale-(cx-left)*outputScale],
    };
}

async function setCrop(ref,crop,layerMotion,aspect,settings=keying) {
    const {edges}=cropGeometry(layerMotion,aspect,settings);
    for(const [paramIndex,value] of [...edges.map((edge,i)=>[i,edge*100]),[5,task.crop_guard?.feather??0]]) {
        const changed=await call('effect_set_param',{...ref,effectIndex:param(crop,paramIndex),paramIndex,value});
        if(!changed?.set) throw Error('Premiere 未写入裁切或羽化参数');
    }
}

async function applyKeying(ref,clip,aspect,labels) {
    await assertActive();
    const layerMotion=clip.motion;
    const settings=clip.frame_keying??keying;
    const framed=clip.presenter_frame&&clip.presenter;
    if(!framed) await call('effect_add',{...ref,matchName:'AE.ADBE AECrop'});
    await call('effect_add',{...ref,matchName:'AE.ADBE Ultra Key'});
    if(framed) {
        if(!labels.matte) throw Error('Premiere 缺少轨道遮罩键');
        await call('effect_add',{...ref,matchName:labels.matte.matchName});
    }
    const effects=await call('effect_list_applied',ref);
    const crop=effects.find(e=>e.displayName===labels.crop);
    const ultra=effects.find(e=>e.displayName===labels.ultra);
    const motion=effects.find(e=>['Motion','运动'].includes(e.displayName));
    const set=async (effect,paramIndex,value)=>{
        const saved=await call('effect_set_param',{...ref,effectIndex:param(effect,paramIndex),paramIndex,value});
        if(!saved?.set) throw Error('Premiere 未写入效果参数');
    };
    const color=settings.color.slice(2).match(/../g).map(value=>parseInt(value,16)/255);
    await set(ultra,2,{r:color[0],g:color[1],b:color[2],a:1});
    await tuneMatte(ref,ultra);
    if(framed) {
        const matte=effects.find(effect=>effect.displayName===labels.matte.displayName);
        const track=matte?.params?.find(parameter=>/^(Matte|遮罩|蒙版|遮片)\s*[:：]?$/i.test(parameter.displayName));
        if(!track) throw Error('Premiere 轨道遮罩键的轨道参数不可用');
        await set(matte,track.paramIndex,timeline.presenterMatteTrack);
    } else {
        const {width,height}=aspect;
        const [cx,cy]=settings.crop;
        const scales=layerMotion?.scale??100;
        const authoredScale=scales/100/Math.min(1920/width,1080/height);
        const center=layerMotion?.center??{h:0,v:0};
        const scale=settings.scale;
        const x=settings.x+(width/2-cx)*scale;
        const y=settings.y+(height/2-cy)*scale;
        const position={x:.5+center.h+(x-960)*authoredScale/1920,
                        y:.5+center.v+(y-540)*authoredScale/1080};
        await setCrop(ref,crop,layerMotion,aspect,settings);
        await set(motion,0,position);
        if(Math.abs(scales*scale-100)>.001) await set(motion,1,scales*scale);
    }
    // The source video determines the key color. Premiere may quantize its
    // readback; judge the key against rendered frames instead of a fixed delta.
}

async function tuneMatte(ref,ultra) {
    for(const [index,value] of [[6,task.matte.shadow],[7,task.matte.tolerance],[8,task.matte.pedestal]]) {
        const changed=await call('effect_set_param',{...ref,effectIndex:param(ultra,index),paramIndex:index,value});
        if(!changed?.set) throw Error('Premiere 未写入遮罩参数');
    }
}

async function checkedTracks(sequenceId,tracks,trackType) {
    const result=[];
    for(const [i,track] of tracks.entries()) {
        const actual=await call('clip_list',{sequenceId,trackType,trackIndex:i});
        if(actual.length!==track.clips.length) throw Error(`Premiere 导入后${track.name}片段数不一致`);
        for(const [j,clip] of track.clips.entries()) {
            const item=actual[j];
            if(item.name!==clip.name||item.startTicks!==ticks(clip.start)||item.endTicks!==ticks(clip.end)
                    ||item.inPointTicks!==ticks(clip.in)||item.outPointTicks!==ticks(clip.out)) {
                throw Error(`Premiere 导入后${track.name}第 ${j+1} 个片段与已确认粗剪不一致`);
            }
            result.push({ref:{sequenceId,trackType,trackIndex:i,clipIndex:item.clipIndex},clip});
        }
    }
    return result;
}

async function matchTimeline(sequenceId) {
    const matches=await checkedTracks(sequenceId,timeline.video,'video');
    const presenters=matches.filter(({clip})=>clip.enabled!==false&&(clip.presenter||clip.name.includes(' 正机位 · 未抠像')));
    if(timeline.nestedSequences?.length) {
        await checkedTracks(sequenceId,timeline.audio,'audio');
        const offline=await call('project_find_offline_media');
        if(Array.isArray(offline)&&offline.length) throw Error('Premiere 工程中有离线素材');
        return presenters;
    }
    const audioRef={sequenceId,trackType:'audio',trackIndex:0};
    let audio=await call('clip_list',audioRef);
    if(!audio.length) {
        await assertActive();
        const imported=await call('project_import_media',{paths:[task.audio]});
        if(!imported?.imported) throw Error('Premiere 未导入课程声音');
        const items=await call('project_list_items');
        const item=items.find(value=>value.name===path.basename(task.audio));
        if(!item) throw Error('Premiere 找不到已导入的课程声音');
        await call('clip_overwrite',{...audioRef,projectItemId:item.id,atTicks:'0',fallbackCreateSequence:false});
        audio=await call('clip_list',audioRef);
    }
    if(audio.length!==1||audio[0].startTicks!=='0'||audio[0].endTicks!==ticks(timeline.durationFrames)) {
        throw Error('Premiere 导入后的声音长度与课节不一致');
    }
    const offline=await call('project_find_offline_media');
    if(Array.isArray(offline)&&offline.length) throw Error('Premiere 工程中有离线素材');
    return presenters;
}

async function sample(sequenceId,clip,index) {
    const count=Math.min(30,clip.end-clip.start);
    const start=clip.start+Math.floor((clip.end-clip.start-count)/2);
    const prefix=mode==='repair'?'返工抽检-':'首轮抽检-';
    const file=path.join(path.dirname(project),prefix+reviewRun+'-'+(index+1)+'.mp4');
    await call('sequence_set_in_out',{sequenceId,inTicks:ticks(start),outTicks:ticks(start+count)});
    await call('export_sequence',{sequenceId,outputPath:file,exportFull:false});
    let previous=0;
    for(let tries=0;tries<100;tries++){
        await wait(500);
        const info=await fs.stat(file).catch(()=>null);
        if(info?.size&&info.size===previous) {
            const frame=start+Math.floor(count/2);
            const rough=frame-(timeline.bodyOffset??0);
            const span=timeline.sourceSpans?.find(span=>span.start<=rough&&rough<span.end);
            return {path:file,frame,source_frame:span?span.source+rough-span.start:(clip.source_frame??clip.in)+frame-clip.start,
                sample_offset:Math.floor(count/2)/30,framed_presenter:!!clip.presenter_frame,
                crop_edges:clip.presenter_frame?[]:cropGeometry(clip.motion,source).projected};
        }
        previous=info?.size||0;
    }
    throw Error('Premiere 未完成抽检渲染');
}

async function prepare() {
    await stage('在 Premiere 新建课节工程并导入分层设计稿');
    await call('project_create',{path:project});
    await assertActive();
    const imported=await call('project_import_media',{paths:[xml]});
    if(!imported?.imported) throw Error('Premiere 未导入分层设计');
    const sequences=await call('sequence_list');
    const main=timeline.nestedSequences?.length?sequences.find(item=>item.name===timeline.name):sequences[0];
    if(!main||main.videoTrackCount!==timeline.video.length||sequences.length!==1+(timeline.nestedSequences?.length??0)) {
        throw Error('Premiere 导入的序列轨数与设计稿不一致');
    }
    const {sequenceId}=main;
    if(timeline.nestedSequences?.length) {
        for(const expected of timeline.nestedSequences) {
            const nest=sequences.find(item=>item.name===expected.name);
            if(!nest) throw Error('Premiere 缺少嵌套序列 '+expected.name);
            const contents=await checkedTracks(nest.sequenceId,expected.video,'video');
            for(const {ref,clip} of contents) if(clip.frame_source_motion) {
                const effect=(await call('effect_list_applied',ref)).find(e=>['Motion','运动'].includes(e.displayName));
                const {scale,center}=clip.frame_source_motion;
                for(const [paramIndex,value] of [[0,{x:.5+center.h,y:.5+center.v}],[1,scale]]) {
                    const changed=await call('effect_set_param',{...ref,effectIndex:param(effect,paramIndex),paramIndex,value});
                    if(!changed?.set) throw Error('Premiere 未保留出镜框取景变换');
                }
            }
            if(expected.audio.length) await checkedTracks(nest.sequenceId,expected.audio,'audio');
            await verifyMarkers(nest.sequenceId,expected.markers);
        }
        await verifyMarkers(sequenceId,timeline.markers);
        if(timeline.sourceMedia?.length) await call('project_import_media',{paths:timeline.sourceMedia});
    }
    await call('sequence_set_active',{sequenceId});
    const people=await matchTimeline(sequenceId);
    await editAndReview(sequenceId,people);
}

async function verifyMarkers(sequenceId,markers=[]) {
    if(!markers.length) return;
    const actual=await call('marker_list',{sequenceId});
    const missing=markers.filter(marker=>!actual.some(item=>item.startTicks===ticks(marker.at)&&item.name===marker.name));
    for(const marker of missing) await call('marker_add',{sequenceId,atTicks:ticks(marker.at),name:marker.name,comment:marker.comment});
    const complete=missing.length?await call('marker_list',{sequenceId}):actual;
    if(markers.some(marker=>!complete.some(item=>item.startTicks===ticks(marker.at)&&item.name===marker.name&&item.source!=='virtual'))) {
        throw Error('Premiere 未保留可编辑的序列标记');
    }
}

async function editAndReview(sequenceId,people) {
    if(people.length) {
        if(!keying) throw Error('讲师抠像参数未核对');
        const available=await call('effect_list_available',{kind:'video'});
        const crop=available.find(e=>e.matchName==='AE.ADBE AECrop')?.displayName;
        const ultra=available.find(e=>e.matchName==='AE.ADBE Ultra Key')?.displayName;
        const matte=available.find(e=>/track\s*matte/i.test(e.matchName)||/轨道遮罩键|轨道蒙版键/.test(e.displayName));
        if(!crop||!ultra) throw Error('Premiere 缺少原生裁剪或超级键效果');
        for(const [i,{ref,clip}] of people.entries()){
            await stage('Premiere 正在逐段抠像与定位',{completed:i,total:people.length});
            if(mode==='repair') {
                await assertActive();
                const effects=await call('effect_list_applied',ref);
                if(!clip.presenter_frame) await setCrop(ref,effects.find(effect=>effect.displayName===crop),clip.motion,source,clip.frame_keying??keying);
                await tuneMatte(ref,effects.find(effect=>effect.displayName===ultra));
            } else if(mode==='prepare') {
                await applyKeying(ref,clip,source,{crop,ultra,matte});
            }
        }
    }
    const shots=[];
    const legacyFramed=timeline.video.flatMap(track=>track.clips.filter(clip=>clip.presenter_frame&&!clip.presenter));
    const framed=[...legacyFramed,...people.filter(({clip})=>clip.presenter_frame).map(({clip})=>clip)];
    if((people.length||legacyFramed.length)&&!(mode==='prepare'&&task.deferred_review)) {
        const normal=people.filter(({clip})=>!clip.presenter_frame);
        const longest=items=>items.reduce((best,item)=>item.clip.end-item.clip.start>best.clip.end-best.clip.start?item:best);
        const picks=normal.some(({clip})=>clip.end-clip.start>=120)?reviewClips(normal):normal.length?[longest(normal)]:[];
        if(framed.length) picks.push({clip:framed.reduce((best,clip)=>clip.end-clip.start>best.end-best.start?clip:best)});
        for(const [i,pick] of picks.entries()){
            await stage('Premiere 正在渲染讲师抠像抽检',{completed:i,total:picks.length});
            shots.push(await sample(sequenceId,pick.clip,i));
        }
        await call('sequence_set_in_out',{sequenceId,inTicks:'0',outTicks:ticks(timeline.durationFrames)});
    }
    await assertActive();
    await call('project_save');
    await write(result,{sequenceId,shots,presenterClips:people.length+legacyFramed.length,people});
    if(mode==='prepare'&&task.deferred_review) await call('project_close',{save:true});
}

async function finish() {
    await openPreparedProject();
    await assertActive();
    await stage('Premiere 正在导出整课 MP4');
    const {sequenceId}=JSON.parse(await fs.readFile(result,'utf8'));
    const sequences=await call('sequence_list');
    if(!sequences.some(item=>item.sequenceId===sequenceId)) throw Error('Premiere 找不到已抽检的序列');
    await call('project_save');
    try {
        const exported=await call('export_sequence',{sequenceId,outputPath:movie,exportFull:true});
        if(!exported?.started) throw Error('Premiere 未开始导出成片');
    } catch(error) {
        // The relay can time out while the synchronous Adobe call is still rendering.
        if(!error.message.endsWith('export_sequence TIMEOUT')) throw error;
        await stage('Premiere 已接收导出请求，正在等待成片文件');
    }
}

try {
    await client.connect(transport,{timeout:15000});
    await ensurePremiereConnected();
    if(mode==='prepare') await prepare();
    else if(mode==='review'||mode==='repair') {
        await openPreparedProject();
        await assertActive();
        const {sequenceId,people}=JSON.parse(await fs.readFile(result,'utf8'));
        await call('sequence_set_active',{sequenceId});
        await editAndReview(sequenceId,people??await matchTimeline(sequenceId));
    } else if(mode==='finish') await finish();
    else if(mode!=='check') throw Error('无效的 Premiere 制作阶段');
} catch(error) {
    console.error(error.message);
    process.exitCode=1;
} finally {
    await client.close();
}


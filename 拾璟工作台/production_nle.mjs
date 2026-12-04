// Reuse OpenFilm's pure XML/draft serializers with the already checked local still states.
import {readFileSync,writeFileSync,mkdirSync,existsSync,statSync} from 'node:fs';
import {join,resolve,dirname} from 'node:path';import {pathToFileURL} from 'node:url';
const task=JSON.parse(readFileSync(process.argv[2],'utf8'));
const root=resolve(import.meta.dirname,'..');
const configured=process.env.SHIJING_TOOLS_DIR?.trim();
const candidates=configured?[resolve(configured)]:[join(root,'工具'),join(root,'..','工具')];
if(configured&&(!existsSync(candidates[0])||!statSync(candidates[0]).isDirectory()))
 throw new Error(`SHIJING_TOOLS_DIR 指向的工具目录不存在：${candidates[0]}`);
const searched=candidates.map(path=>join(path,'openfilm-0.2.6/node_modules/openfilm/studio/server'));
const base=searched.find(path=>existsSync(join(path,'nle.mjs'))&&existsSync(join(path,'jianying.mjs')));
if(!base) throw new Error(`OpenFilm server 缺失；已检索：${searched.join('、')}`);
const {xmemlDocument,xmlEscape}=await import(pathToFileURL(join(base,'nle.mjs')).href);
const {jianyingDraft}=await import(pathToFileURL(join(base,'jianying.mjs')).href);
function premiereXml(timeline) {
 const nests=new Map((timeline.nestedSequences??[]).map(sequence=>[sequence.id,sequence]));
 if(!nests.size) return xmemlDocument(timeline);
 const written=new Set();
 const files=[...timeline.files,...Array.from(nests.values(),sequence=>({id:sequence.id,name:sequence.name,
  path:join(task.folder,'sequence-placeholder.mov'),durationFrames:sequence.durationFrames,
  video:{w:sequence.width,h:sequence.height,alpha:sequence.alpha},
  ...(sequence.audio.length?{audio:{channels:2,sampleRate:48000}}:{})}))];
 function serialize(sequence) {
  const clips=new Map([...sequence.video,...sequence.audio].flatMap(track=>track.clips.map(clip=>[clip.id,clip])));
  let xml=xmemlDocument({...sequence,files}).split('<xmeml version="4">')[1].split('</xmeml>')[0].trim();
  xml=xml.replace('<sequence id="sequence-1">',`<sequence id="${xmlEscape(sequence.id)}">`);
  xml=xml.replace(/(<numOutputChannels>2<\/numOutputChannels>\s*<format>[\s\S]*?<\/format>)/,
   '$1\n        <outputs><group><index>1</index><numchannels>2</numchannels><downmix>0</downmix><channel><index>1</index></channel><channel><index>2</index></channel></group></outputs>');
  xml=xml.replace(/<track premiereTrackType="Stereo">([\s\S]*?)<\/track>/g,
   '<track premiereTrackType="Stereo" currentExplodedTrackIndex="0" totalExplodedTrackCount="2">$1<outputchannelindex>1</outputchannelindex></track>');
  if(sequence.markers?.length) {
   const markers=sequence.markers.map(({name,comment,at})=>`    <marker><name>${xmlEscape(name)}</name><comment>${xmlEscape(comment??'')}</comment><in>${at}</in><out>-1</out></marker>`).join('\n');
   xml=xml.replace('    <media>',`${markers}\n    <media>`);
  }
  return xml.replace(/<clipitem id="([^"]+)">[\s\S]*?<\/clipitem>/g,(item,id)=>{
   const clip=clips.get(id);
   if(clip?.sequenceId) {
    const nest=nests.get(clip.sequenceId);
    if(!nest) throw new Error(`Missing Premiere sequence ${clip.sequenceId}`);
    const reference=written.has(nest.id)?`<sequence id="${xmlEscape(nest.id)}"/>`:(()=>{
     written.add(nest.id);
     return serialize(nest);
    })();
    item=item.replace(/<file\b(?:[^>]*\/\s*>|[^>]*>[\s\S]*?<\/file>)/,()=>reference);
   }
   if(typeof clip?.opacity==='number'&&clip.opacity!==1) {
    const opacity=`<filter><effect><name>Opacity</name><effectid>opacity</effectid><effectcategory>motion</effectcategory><effecttype>motion</effecttype><mediatype>video</mediatype><parameter><parameterid>opacity</parameterid><name>Opacity</name><value>${clip.opacity*100}</value></parameter></effect></filter>`;
    item=item.replace(/<\/clipitem>$/,`${opacity}</clipitem>`);
   }
   return item;
  });
 }
 const program=serialize({...timeline,id:'sequence-main'});
 if(written.size!==nests.size) throw new Error('Premiere contains an unreferenced source sequence');
 return `<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">\n${program}\n</xmeml>\n`;
}
writeFileSync(join(task.folder,'Premiere.xml'),premiereXml(task.timeline));
if (!task.premiere_only) {
const draftFolder=join(task.folder,'剪映草稿');mkdirSync(draftFolder,{recursive:true});
const d=jianyingDraft(task.timeline,{app:'jianying',name:task.timeline.name,folder:draftFolder,root:task.folder,cues:[]});
for(const name of ['draft_content.json','draft_info.json'])writeFileSync(join(draftFolder,name),JSON.stringify(d.info));
writeFileSync(join(draftFolder,'draft_meta_info.json'),JSON.stringify(d.meta));
}
writeFileSync(task.result,JSON.stringify({ok:true,xml:true,jianying:!task.premiere_only,actual_editor_import_verified:false,remote_media_uploaded:false}));

"""Build native project objects using structures from a registered Premiere project."""
import copy
import json
import re
import uuid
from pathlib import Path
from statistics import median
from xml.etree import ElementTree as ET

from production_premiere_layers import CHAIN, CLIP_ITEMS, SECOND, Graphics, frame_ticks, index, read_project, ref, resolve_project_fps, validate_fps, write_project
from production_premiere_masks import OPACITY, add_mask
from production_approved_timeline import summarize_known_differences, transition_category, transition_overlay


ULTRA_KEY = 'AE.ADBE Ultra Key'
MISSING_MONO = '已登记样品工程缺少可复核的单声道音频媒体模板，请登记包含单声道轨的样品工程'


def canonical_media_name(name: str) -> str:
    p=Path(name)
    while len(p.suffixes)>=2 and p.suffixes[-1].casefold()==p.suffixes[-2].casefold():
        p=p.with_suffix('')
    return p.name


def media_display_names(records):
    names={}
    groups={}
    for record in records:
        base=canonical_media_name(Path(record['path']).name)
        groups.setdefault(base.casefold(),[]).append((record,base))
    for group in groups.values():
        paths={str(Path(record['path']).resolve()).casefold() for record,_ in group}
        for record,base in group:
            names[record['id']]=base if len(paths)==1 else f"{Path(record['path']).parent.name}/{base}"
        used=set()
        for record,_ in group:
            label=names[record['id']]
            candidate=label
            index_=2
            while candidate.casefold() in used:
                candidate=f'{label} ({index_})'
                index_+=1
            names[record['id']]=candidate
            used.add(candidate.casefold())
    return names


def audio_layout_mode(audio):
    if not audio:
        return None
    channels=audio.get('streamChannels')
    if channels==[2] or channels is None and audio.get('channels')==2:
        return 'stereo'
    if channels and all(value==1 for value in channels):
        return 'mono_tracks'
    raise ValueError(f'未验证的音频声道布局：{channels!r}，请登记对应的 Premiere 样品工程')


def serialized_key_color(color):
    if not isinstance(color,str) or not re.fullmatch(r'0x[\da-fA-F]{6}',color):
        raise ValueError('请先确认本课原片的 Premiere 超级键取色')
    channels=bytes.fromhex('ff'+color[2:])
    return int.from_bytes(b''.join(bytes((channel,0)) for channel in channels),'big')


def offline_presenter_keying(project,lesson,work,progress):
    """Sample the lesson's source video when an enabled presenter lacks keying."""
    from production_agent_keying import grid_times
    from production_background_variants import keying_settings
    from production_layered_design import preview_keying_fallback
    from production_media import probe

    needs_sample=any(
        layer.get('kind')=='person' and layer.get('opacity',1)>0
        and ('frame_keying' if layer.get('frame') else 'keying') not in layer
        for scene in lesson.get('scenes') or []
        for layer in (scene.get('plan') or {}).get('layers') or []
    )
    settings=keying_settings(project,lesson)
    color=settings.get('color') if isinstance(settings,dict) else None
    if not needs_sample or isinstance(color,str) and re.fullmatch(r'0x[\da-fA-F]{6}',color):
        return None
    main=((lesson.get('assets') or {}).get('main_video') or {}).get('path')
    if not main or not Path(main).is_file():
        return None

    progress('premiere_produce','从本课正机位原片采样 Premiere 超级键绿幕颜色')
    duration=probe(main)['duration']
    try:
        seconds=grid_times(duration,lesson.get('cuts') or [])[:3]
    except ValueError:
        seconds=[round(max(0.0,duration*0.5),3)]
    colors=[preview_keying_fallback(main,second,work/'keying-sample')['color'] for second in seconds]
    channels=zip(*(bytes.fromhex(color[2:]) for color in colors))
    sampled_color='0x'+''.join(f'{int(median(channel)):02X}' for channel in channels)
    return {'method':'colorkey','color':sampled_color,'similarity':.12,'blend':.05,
            'despill':.5,'scale':1,'x':0,'y':0,'source':'main_video_sample',
            'sample_seconds':seconds}


def identity(element):
    return element.get('ObjectID') or element.get('ObjectUID')


def uuid_text():
    return str(uuid.uuid4())


def field(node,name,value):
    child=node.find(name)
    if child is None:
        child=ET.SubElement(node,name)
    child.text=str(value)
    return child


def clear(node,path):
    parts=path.rsplit('/',1)
    parent=node if len(parts)==1 else node.find(parts[0])
    if parent is not None and (child:=parent.find(parts[-1])) is not None:
        parent.remove(child)


def references(node):
    for linked in node.iter():
        for key in ('ObjectRef','ObjectURef'):
            if key in linked.attrib:
                yield linked,key,linked.get(key)


def root_items(root):
    return root.find('ProjectItemContainer/Items')


def link(container,tag,node,index_):
    key='ObjectRef' if node.get('ObjectID') is not None else 'ObjectURef'
    ET.SubElement(container,tag,{'Index':str(index_),key:identity(node)})


def mono_channel_objects(master,clip,objects,count):
    """Resolve Premiere 26 mono channel objects, rejecting inline or broken links."""
    def resolve(node,tag):
        target=objects.get(ref(node)) if node is not None else None
        if target is None or target.tag!=tag:
            raise ValueError('单声道音频通道对象引用或类型不符')
        return target

    def entries(container,tag):
        if container is None:
            raise ValueError('单声道音频缺少通道容器')
        rows=container.findall(tag)
        if len(rows)!=count or len(container)!=count or [row.get('Index') for row in rows]!=list(map(str,range(count))):
            raise ValueError('单声道音频通道数量或顺序不符')
        return rows

    secondary=entries(clip.find('SecondaryContents'),'SecondaryContentItem')
    chains=entries(master.find('AudioComponentChains'),'AudioComponentChain')
    group=resolve(master.find('AudioClipChannelGroups'),'ClipChannelGroupVectorSerializer')
    vectors=entries(group.find('ClipChannelVectors'),'ClipChannelVectorItem')
    source_ref=ref(clip.find('Clip/Source'))
    if not source_ref or objects.get(source_ref) is None or objects[source_ref].find('MediaSource/Media') is None:
        raise ValueError('单声道音频缺少媒体来源对象')
    resolved_secondary=[]
    resolved_chains=[]
    resolved_vectors=[]
    resolved_serializers=[]
    for i in range(count):
        content=resolve(secondary[i],'SecondaryContent')
        chain=resolve(chains[i],'AudioComponentChain')
        vector=resolve(vectors[i],'ClipChannelVectorSerializer')
        channel_container=vector.find('ClipChannels')
        channel_rows=channel_container.findall('ClipChannelItem') if channel_container is not None else []
        if (content.findtext('ChannelIndex')!=str(i) or ref(content.find('Content'))!=source_ref or
                vector.findtext('ChannelType')!='0' or len(channel_rows)!=1 or len(channel_container)!=1 or
                channel_rows[0].get('Index')!='0'):
            raise ValueError('单声道音频来源或声道映射不符')
        serializer=resolve(channel_rows[0],'ClipChannelSerializer')
        if serializer.findtext('SourceClipIndex')!='0' or serializer.findtext('mSourceChannelIndex')!=str(i):
            raise ValueError('单声道音频来源索引不符')
        resolved_secondary.append(content)
        resolved_chains.append(chain)
        resolved_vectors.append(vector)
        resolved_serializers.append(serializer)
    for nodes in (resolved_secondary,resolved_chains,resolved_vectors,resolved_serializers):
        if len({identity(node) for node in nodes})!=count:
            raise ValueError('单声道音频通道对象重复引用')
    return secondary,chains,vectors,resolved_secondary,resolved_chains,resolved_vectors,resolved_serializers


class NativeTimeline:
    def __init__(self,donor,*,fps=30):
        self.fps=validate_fps(fps)
        self.frame=frame_ticks(self.fps)
        source=read_project(donor)
        self.donors=index(source)
        self.root=ET.Element(source.tag,source.attrib)
        self.writer=Graphics(self.root,fps=self.fps)
        root_ref=source.find('Project')
        project=copy.deepcopy(self.donors[ref(root_ref)])
        bin_ref=project.find('RootProjectItem')
        root_bin=copy.deepcopy(self.donors[bin_ref.get('ObjectURef')])
        root_items(root_bin).clear()
        root_items(root_bin).set('Version','1')
        clear(root_bin,'ProjectItem/Node/Properties')
        properties=project.find('Node/Properties')
        if properties is not None:
            for item in list(properties):
                if item.tag not in {'MZ.Project.GUID','MZ.BuildVersion.Created','MZ.BuildVersion.Modified',
                                    'MZ.Project.ApplicationID','Project.Metadata.Schema'}:
                    properties.remove(item)
            field(properties,'MZ.Project.GUID',uuid_text())
        memo={}
        self.bin=self.writer.clone(root_bin,memo,self.donors)
        self.project=self.writer.clone(project,memo,self.donors)
        self.root.insert(0,ET.Element('Project',{'ObjectRef':identity(self.project)}))
        self.clip_types={}
        self.master_types={}
        self.mono_master_types=[]
        self.source_masters={}
        self.sequence_donor=None
        for item in source.findall('ClipProjectItem'):
            master=self.donors[item.find('MasterClip').get('ObjectURef')]
            clips={self.donors[ref(cl)].tag:self.donors[ref(cl)] for cl in master.findall('Clips/Clip')}
            if not clips:
                continue
            content=self.donors[ref(next(iter(clips.values())).find('Clip/Source'))]
            sequence=content.find('SequenceSource/Sequence')
            if sequence is not None and {'VideoClip','AudioClip'}<=clips.keys():
                sequence=self.donors[sequence.get('ObjectURef')]
                if self.sequence_donor is None:
                    self.sequence_donor=(item,master,clips,sequence)
                continue
            media_link=content.find('MediaSource/Media')
            if media_link is None:
                continue
            media=self.donors[media_link.get('ObjectURef')]
            path=media.findtext('FilePath','')
            suffix=Path(path).suffix.casefold()
            if suffix:
                original=(item,master,clips,media)
                self.source_masters.setdefault(Path(path).name.casefold(),[]).append(original)
                self.source_masters.setdefault(canonical_media_name(path).casefold(),[]).append(original)
                video_stream=media.find('VideoStream')
                alpha=video_stream is not None and self.donors[ref(video_stream)].findtext('AlphaType') in {'1','2'}
                audio_stream=media.find('AudioStream')
                if audio_stream is not None:
                    layout=self.audio_layout(media)
                    if layout and all(channel=={'channellabel':0} for channel in layout):
                        if self.is_mono_master(master,clips,media):
                            self.mono_master_types.append(original)
                            continue
                    if len(layout)!=2:
                        continue
                key=('still' if suffix in {'.png','.jpg','.jpeg','.webp','.tif','.bmp'} else 'movie',
                     'VideoClip' in clips,'AudioClip' in clips,alpha)
                self.master_types.setdefault(key,original)
        for kind in ('Video','Audio'):
            items=source.findall(kind+'ClipTrackItem')
            candidate=next((item for item in items if not self.donors[ref(item.find(CHAIN))]
                            .findall('ComponentChain/Components/Component')),None)
            if candidate is None:
                raise ValueError(f'样品工程未提供可复核的空 {kind} 片段组件链')
            self.clip_types[kind]=candidate
        self.track_types={name:source.find(name+'ClipTrack') for name in ('Video','Audio')}
        self.marker_types=(source.find('Markers'),source.find('Marker'))
        self.link_type=source.find('Link')
        self.effects={}
        for node in [*source.findall('VideoFilterComponent'),*source.findall('AudioFilterComponent')]:
            name=node.findtext('MatchName') or node.findtext('FilterMatchName')
            if not name or node.findall('.//SubComponent'):
                continue
            if any(self.donors[ref(param)].find('Keyframes') is not None for param in node.findall('.//Param')
                   if ref(param) in self.donors):
                continue
            self.effects.setdefault(name,node)
        self.assets={}
        self.sequences={}

    def is_mono_master(self,master,clips,media):
        audio=clips.get('AudioClip')
        if audio is None:
            return False
        layout=self.audio_layout(media)
        if not layout or any(channel!={'channellabel':0} for channel in layout):
            return False
        try:
            if json.loads(audio.findtext('AudioChannelLayout','[]'))!=layout:
                return False
            mono_channel_objects(master,audio,self.donors,len(layout))
            return True
        except (ValueError,TypeError):
            return False

    def add_bin_item(self,item):
        items=root_items(self.bin)
        link(items,'Item',item,len(items))

    def audio_layout(self,media):
        entry=media.find('AudioStream')
        if entry is None:
            return []
        try:
            return json.loads(self.donors[ref(entry)].findtext('AudioChannelLayout','[]'))
        except (ValueError,TypeError) as error:
            raise ValueError('样品工程音频通道布局无法解析，请重新登记样品工程') from error

    def original_master(self,path,record):
        audio=record['audio']
        video=record.get('video')
        seen=set()
        for original in self.source_masters.get(canonical_media_name(path.name).casefold(),[]):
            _,master,_,media=original
            if identity(master) in seen:
                continue
            seen.add(identity(master))
            stream=media.find('VideoStream')
            rate=media.findtext('ConformedAudioRate')
            channels=self.audio_layout(media)
            if (audio.get('streamChannels')!=[1]*len(channels) or not self.is_mono_master(master,original[2],media)
                    or rate!=str(round(SECOND/audio['sampleRate'])) or bool(video)!=bool(stream)
                    or canonical_media_name(media.findtext('FilePath','')).casefold()!=canonical_media_name(path.name).casefold()
                    or int(self.donors[ref(media.find('AudioStream'))].findtext('Duration','0'))!=record.get('sourceDurationTicks')):
                continue
            if video is None:
                return original
            video_stream=self.donors[ref(stream)]
            if (video_stream.findtext('FrameRect')==f"0,0,{video['w']},{video['h']}"
                    and video_stream.findtext('FrameRate')==str(round(SECOND/video['fps']))
                    and int(video_stream.findtext('Duration','0'))==record.get('sourceDurationTicks')):
                return original
        return None

    def append_remapped(self,node):
        if 'ObjectID' in node.attrib:
            self.writer.next_id+=1
            node.set('ObjectID',str(self.writer.next_id))
        if 'ObjectUID' in node.attrib:
            node.set('ObjectUID',uuid_text())
        self.root.append(node)
        return node

    def prune_unreferenced(self,identifiers):
        pending=list(identifiers)
        while pending:
            identifier=pending.pop()
            objects=index(self.root)
            node=objects.get(identifier)
            if node is None or any(target==identifier for parent in self.root if parent is not node
                                   for _,_,target in references(parent)):
                continue
            pending.extend(target for _,_,target in references(node))
            self.root.remove(node)

    def adapt_mono(self,master,clip,stream,count):
        objects=index(self.root)
        old_count=len(clip.findall('SecondaryContents/SecondaryContentItem'))
        secondary,chains,vectors,_,_,_,_=mono_channel_objects(master,clip,objects,old_count)
        group=objects[ref(master.find('AudioClipChannelGroups'))]
        layout=json.dumps([{'channellabel':0}]*count)
        field(stream,'AudioChannelLayout',layout)
        field(clip,'AudioChannelLayout',layout)
        containers=(clip.find('SecondaryContents'),master.find('AudioComponentChains'),group.find('ClipChannelVectors'))
        removed=[]
        for container,rows in zip(containers,(secondary,chains,vectors),strict=True):
            for entry in rows[count:]:
                removed.append(ref(entry))
                container.remove(entry)
        self.prune_unreferenced(removed)
        for i in range(old_count,count):
            objects=index(self.root)
            base_secondary=objects[ref(secondary[0])]
            new_secondary=self.append_remapped(copy.deepcopy(base_secondary))
            new_secondary.find('Content').set('ObjectRef',ref(clip.find('Clip/Source')))
            field(new_secondary,'ChannelIndex',i)
            link(containers[0],'SecondaryContentItem',new_secondary,i)
            new_chain=self.writer.clone(objects[ref(chains[0])],{},objects)
            link(containers[1],'AudioComponentChain',new_chain,i)
            new_vector=self.writer.clone(objects[ref(vectors[0])],{},objects)
            field(new_vector,'ChannelType',0)
            serializer=index(self.root)[ref(new_vector.find('ClipChannels/ClipChannelItem'))]
            field(serializer,'SourceClipIndex',0)
            field(serializer,'mSourceChannelIndex',i)
            link(containers[2],'ClipChannelVectorItem',new_vector,i)
        mono_channel_objects(master,clip,index(self.root),count)

    def asset(self,record):
        path=Path(record['path']).resolve(strict=True)
        video,audio=record.get('video'),record.get('audio')
        kind='still' if video and video.get('still') else 'movie'
        alpha=bool((video or {}).get('alpha'))
        key=(kind,bool(video),bool(audio),alpha)
        mode=audio_layout_mode(audio)
        exact=self.original_master(path,record) if mode=='mono_tracks' else None
        original=exact if exact else self.master_types.get(key) if mode!='mono_tracks' else None
        if original is None and mode=='mono_tracks':
            if not self.mono_master_types:
                raise ValueError(MISSING_MONO)
            wanted=len(audio['streamChannels'])
            original=next((row for row in self.mono_master_types if bool(video)==('VideoClip' in row[2])
                           and len(self.audio_layout(row[3]))==wanted),None)
            if original is None:
                original=next((row for row in self.mono_master_types if bool(video)==('VideoClip' in row[2])),None)
            if original is None and not video:
                original=self.mono_master_types[0]
        if original is None and not alpha and mode!='mono_tracks':
            original=self.master_types.get((kind,True,True,False))
        if original is None:
            raise ValueError(f'样品缺可复核的媒体对象结构：{path.name}')
        item,master,clips,media=original
        if not all(not present or k in clips for k,present in (('VideoClip',video),('AudioClip',audio))):
            raise ValueError(f'样品缺对应音视频流结构：{path.name}')
        m=copy.deepcopy(master)
        chosen={'VideoClip':video,'AudioClip':audio}
        clip_list=m.find('Clips')
        for entry in list(clip_list):
            if not chosen[self.donors[ref(entry)].tag]:
                clip_list.remove(entry)
        for i,entry in enumerate(clip_list):
            entry.set('Index',str(i))
        if not audio:
            clear(m,'AudioComponentChains')
            clear(m,'DefMappingID')
        display=self.display_names[record['id']]
        m.find('Name').text=display
        source_media=copy.deepcopy(media)
        duration=record.get('sourceDurationTicks',record['durationFrames']*self.frame)
        for entry in list(source_media):
            if (entry.tag.startswith('MediaFileHistory') or entry.tag in {'ModificationState',
                    'ContentAndMetadataState','ActualMediaFilePath','RelativePath'} or
                     entry.tag=='ImplementationID' and not exact):
                source_media.remove(entry)
        field(source_media,'FilePath',str(path))
        field(source_media,'Title',display)
        field(source_media,'FileKey',uuid_text())
        memo={}
        for tag,stream in (('VideoStream',video),('AudioStream',audio)):
            if not stream:
                clear(source_media,tag)
                continue
            parent=source_media.find(tag)
            document=copy.deepcopy(self.donors[ref(parent)])
            field(document,'Duration',duration)
            if tag=='VideoStream':
                field(document,'FrameRect',f"0,0,{stream['w']},{stream['h']}")
                field(document,'IgnoreAlpha',str(not stream.get('alpha')).lower())
                field(document,'FrameRate',round(SECOND/stream.get('fps',self.fps)))
            else:
                rate=round(SECOND/stream['sampleRate'])
                field(document,'FrameRate',rate)
                field(source_media,'ConformedAudioRate',rate)
                for stale in ('ConformedAudioPath','PeakFilePath'):
                    clear(document,stale)
                if mode=='mono_tracks':
                    field(document,'AudioChannelLayout',json.dumps([{'channellabel':0}]*len(audio['streamChannels'])))
            self.writer.clone(document,memo,self.donors)
        self.writer.clone(source_media,memo,self.donors)
        for name,node in clips.items():
            if not chosen[name]:
                continue
            donor=self.donors[ref(node.find('Clip/Source'))]
            new=copy.deepcopy(donor)
            field(new,'OriginalDuration',duration)
            self.writer.clone(new,memo,self.donors)
        obj=self.writer.clone(m,memo,self.donors)
        if mode=='mono_tracks' and not exact:
            self.adapt_mono(obj,memo[identity(clips['AudioClip'])],
                            memo[ref(media.find('AudioStream'))],len(audio['streamChannels']))
        node=copy.deepcopy(item)
        node.find('ProjectItem/Name').text=display
        result=self.writer.clone(node,memo,self.donors)
        self.add_bin_item(result)
        self.assets[record['id']]=(obj,{name:memo[identity(node)] for name,node in clips.items() if chosen[name]},video)

    def sequence_shell(self,record):
        if self.sequence_donor is None:
            raise ValueError('样品工程没有可复用的主序列和声音结构')
        item,master,clips,original=self.sequence_donor
        sequence=copy.deepcopy(original)
        for path in ('Node/Properties','PersistentGroupContainer','LinkContainer','MarkerOwner'):
            clear(sequence,path)
        sequence.find('Name').text=record['name']
        field(sequence,'ID',len(self.sequences)+1)
        sources={}
        for block in sequence.findall('TrackGroups/TrackGroup'):
            group=self.donors[ref(block.find('Second'))]
            new=copy.deepcopy(group)
            track_settings=new.find('TrackGroup')
            clear(track_settings,'Tracks')
            field(track_settings,'NextTrackID',2)
            if group.tag!='AudioTrackGroup':
                field(track_settings,'FrameRate',self.frame)
            if group.tag=='VideoTrackGroup':
                field(new,'FrameRect',f"0,0,{record['width']},{record['height']}")
            if group.tag=='AudioTrackGroup':
                field(new,'ID',uuid_text())
                mix=copy.deepcopy(self.donors[ref(new.find('MasterTrack'))])
                field(mix.find('AudioTrack'),'ID',uuid_text())
                inlet=copy.deepcopy(self.donors[ref(mix.find('Inlet'))])
                clear(inlet,'Sources')
                self.writer.clone(inlet,sources,self.donors)
                self.writer.clone(mix,sources,self.donors)
            self.writer.clone(new,sources,self.donors)
        built=self.writer.clone(sequence,sources,self.donors)
        duration=record['durationFrames']*self.frame
        for clip in clips.values():
            media=copy.deepcopy(self.donors[ref(clip.find('Clip/Source'))])
            field(media,'OriginalDuration',duration)
            self.writer.clone(media,sources,self.donors)
        m=copy.deepcopy(master)
        m.find('Name').text=record['name']
        master_node=self.writer.clone(m,sources,self.donors)
        project_item=copy.deepcopy(item)
        project_item.find('ProjectItem/Name').text=record['name']
        self.add_bin_item(self.writer.clone(project_item,sources,self.donors))
        groups={node.tag:node for node in sources.values() if node.tag in
                {'VideoTrackGroup','AudioTrackGroup','AudioTrackInlet'}}
        self.assets[record['id']]=(master_node,{name:sources[identity(clip)] for name,clip in clips.items()},
                                   {'w':record['width'],'h':record['height']})
        self.sequences[record['id']]=(built,groups)

    def timeline_clip(self,row,kind):
        master,media,video=self.assets[row['fileId']]
        donor=self.clip_types[kind]
        item=copy.deepcopy(donor)
        for field_name in ('HeadTransition','TailTransition','Link'):
            clear(item,'ClipTrackItem/'+field_name)
        clear(item,'ClipTrackItem/IsMuted')
        clear(item,'ClipTrackItem/TrackItem/Enabled')
        timing=item.find('ClipTrackItem/TrackItem')
        field(timing,'Start',row['start']*self.frame)
        field(timing,'End',row['end']*self.frame)
        if not row.get('enabled',True):
            field(item.find('ClipTrackItem'),'IsMuted','true')
        if kind=='Audio':
            field(item,'ID',uuid_text())
        else:
            field(item,'FrameRect',f"0,0,{video['w']},{video['h']}")
        sub=copy.deepcopy(self.donors[ref(item.find('ClipTrackItem/SubClip'))])
        field(sub,'Name',row['name'])
        clip=copy.deepcopy(media[kind+'Clip'])
        clip_timing=clip.find('Clip')
        field(clip_timing,'InPoint',row['in']*self.frame)
        field(clip_timing,'OutPoint',row['out']*self.frame)
        field(clip_timing,'InUse','true')
        clip_timing.find('ClipID').text=uuid_text()
        clip_node=self.append_remapped(clip)
        sub.find('Clip').set('ObjectRef',identity(clip_node))
        sub.find('MasterClip').set('ObjectURef',identity(master))
        item.find('ClipTrackItem/SubClip').set('ObjectRef',identity(self.append_remapped(sub)))
        chain=self.writer.clone(self.donors[ref(item.find(CHAIN))],{},self.donors)
        item.find(CHAIN).set('ObjectRef',identity(chain))
        if kind=='Video':
            motion=row.get('motion')
            if motion:
                pos=motion['center']
                self.apply_static(chain,'AE.ADBE Motion',{'位置':f"{.5+pos['h']}:{.5+pos['v']}",
                                                          '缩放':motion['scale']})
            if 'offline_key_color' in row:
                self.apply_static(chain,ULTRA_KEY,{3:serialized_key_color(row['offline_key_color'])})
            opacity=row.get('opacity',1)
            if box:=row.get('native_mask'):
                add_mask(self.writer,chain,box,opacity)
            elif opacity!=1:
                self.apply_static(chain,OPACITY,{'不透明度':opacity*100})
        elif row.get('gain',1)!=1:
            self.apply_static(chain,'Internal Volume Stereo',{'级别':row['gain']})
        return self.append_remapped(item)

    def apply_static(self,chain,name,settings):
        if name not in self.effects:
            raise ValueError(f'样品缺可复核的 Premiere 组件：{name}')
        donor=self.effects[name]
        memo={}
        node=self.writer.clone(donor,memo,self.donors)
        params={}
        for param in (memo[ref(link)] for link in donor.findall('Component/Params/Param')):
            params[param.findtext('Name')]=param
            params[int(param.findtext('ParameterID'))]=param
        for key,value in settings.items():
            target=params.get(key)
            tag=target.find('StartKeyframe') if target is not None else None
            if tag is None or len(tag.text.split(','))<3:
                raise ValueError(f'样品组件 {name} 缺可复核参数：{key}')
            pieces=tag.text.split(',')
            pieces[1]=str(value)
            tag.text=','.join(pieces)
        intrinsic={'AE.ADBE Motion':'DefaultMotion',OPACITY:'DefaultOpacity'}.get(name)
        if intrinsic:
            clear(chain,intrinsic)
            clear(chain,intrinsic+'ComponentID')
        parent=chain.find('ComponentChain')
        components=parent.find('Components')
        if components is None:
            components=ET.SubElement(parent,'Components',{'Version':'1'})
        link(components,'Component',node,len(components))
        return node

    def populate(self,record):
        sequence,groups=self.sequences[record['id']]
        linked={}
        for kind in ('Video','Audio'):
            group=groups[kind+'TrackGroup'].find('TrackGroup')
            tracks=ET.SubElement(group,'Tracks',{'Version':'1'})
            if kind=='Audio':
                inlet=groups['AudioTrackInlet']
                inputs=ET.SubElement(inlet,'Sources',{'Version':'1'})
            for i,source in enumerate(record[kind.lower()]):
                track=copy.deepcopy(self.track_types[kind])
                for path in ('ClipTrack/ClipItems/TrackItems','ClipTrack/TransitionItems/TrackItems'):
                    clear(track,path)
                clip_track=track.find('ClipTrack')
                settings=clip_track.find('Track')
                field(settings,'Index',i)
                field(settings,'ID',i+(2 if kind=='Audio' else 1))
                properties=settings.find('Node/Properties')
                if properties is None:
                    properties=ET.SubElement(settings.find('Node'),'Properties',{'Version':'1'})
                for option in list(properties):
                    if option.tag.startswith(('TL.SQTrackShy','MZ.')):
                        properties.remove(option)
                field(properties,'TL.SQTrackName',source['name'])
                for tag in ('ClipItems','TransitionItems'):
                    field(clip_track.find(tag),'Index',i)
                if kind=='Audio':
                    field(track.find('AudioTrack'),'ID',uuid_text())
                result=self.writer.clone(track,{},self.donors)
                if kind=='Audio':
                    link(inputs,'Source',result,i)
                link(tracks,'Track',result,i)
                items=ET.Element('TrackItems',{'Version':'1'})
                result.find('ClipTrack/ClipItems').insert(0,items)
                for number,row in enumerate(source['clips']):
                    node=self.timeline_clip(row,kind)
                    link(items,'TrackItem',node,number)
                    if row.get('linkGroup'):
                        linked.setdefault(row['linkGroup'],[]).append(node)
            field(group,'NextTrackID',len(tracks)+(2 if kind=='Audio' else 1))
        self.add_links(sequence,linked)
        self.add_markers(sequence,record.get('markers',[]))

    def add_links(self,sequence,linked):
        groups=[items for items in linked.values() if len(items)>1]
        if not groups:
            return
        if self.link_type is None:
            raise ValueError('样品缺可复核的音画链接对象')
        block=ET.SubElement(sequence,'LinkContainer',{'Version':'1'})
        links=ET.SubElement(block,'Links',{'Version':'1'})
        for i,items in enumerate(groups):
            node=copy.deepcopy(self.link_type)
            tree=node.find('TrackItemGroup/TrackItems')
            for child in list(tree):
                tree.remove(child)
            for j,item in enumerate(items):
                link(tree,'TrackItem',item,j)
            result=self.append_remapped(node)
            link(links,'Link',result,i)

    def add_markers(self,sequence,records):
        if not records:
            return
        container,marker=self.marker_types
        if container is None or marker is None:
            raise ValueError('样品缺可复核的课程标记对象')
        node=copy.deepcopy(container)
        clear(node,'Markers')
        entries=ET.Element('Markers',{'Version':'1'})
        node.insert(0,entries)
        for i,row in enumerate(records):
            marker_id=uuid_text()
            item=copy.deepcopy(marker)
            object_=json.loads(item.findtext('DVAMarker'))['DVAMarker']
            object_.update(mMarkerID=marker_id,mStartTime={'ticks':row['at']*self.frame},
                           mName=row['name'],mComment=row['comment'])
            field(item,'DVAMarker',json.dumps({'DVAMarker':object_},ensure_ascii=False))
            result=self.writer.clone(item,{},self.donors)
            relation=ET.SubElement(entries,'Marker',{'Version':'1','Index':str(i)})
            ET.SubElement(relation,'First').text=marker_id
            ET.SubElement(relation,'Second',{'ObjectRef':identity(result)})
        result=self.append_remapped(node)
        owner=ET.SubElement(sequence,'MarkerOwner',{'Version':'1'})
        ET.SubElement(owner,'Markers',{'ObjectRef':identity(result)})

    def write(self,path,timeline):
        rate=(timeline.get('rate') or {}).get('fps')
        if rate is not None and validate_fps(rate)!=self.fps:
            raise ValueError('时间线帧率与离线工程写入器目标帧率不一致')
        self.display_names=media_display_names(timeline['files'])
        for item in timeline['files']:
            self.asset(item)
        main={**timeline,'id':'main'}
        records=[main,*timeline.get('nestedSequences',[])]
        for record in records:
            self.sequence_shell(record)
        for record in records:
            self.populate(record)
        field(self.project,'NextSequenceID',len(records)+1)
        field(self.project,'NextID',self.writer.next_id+1_000_000)
        verify_references(self.root)
        write_project(path,self.root)


def verify_references(root):
    objects=index(root)
    actual=[identity(item) for item in root if identity(item)]
    if len(set(actual))!=len(actual):
        raise ValueError('Premiere 工程出现重复对象 ID')
    broken=[key for _,_,key in references(root) if key not in objects]
    if broken:
        raise ValueError('Premiere 工程有断引用：'+', '.join(broken[:10]))
    return objects


def verify_source_audio_media(root,objects,files):
    source_items={}
    for item in root.findall('ClipProjectItem'):
        master_link=item.find('MasterClip')
        if master_link is None:
            continue
        master=objects[ref(master_link)]
        clips={objects[ref(link)].tag:objects[ref(link)] for link in master.findall('Clips/Clip')}
        audio_clip=clips.get('AudioClip')
        if audio_clip is None:
            continue
        source=objects[ref(audio_clip.find('Clip/Source'))]
        media_link=source.find('MediaSource/Media')
        if media_link is None:
            continue
        media=objects[ref(media_link)]
        source_items.setdefault(str(Path(media.findtext('FilePath','')).resolve()).casefold(),[]).append((item,master,audio_clip,media))
    evidence=[]
    display_names=media_display_names(files)
    for record in files:
        audio=record.get('audio')
        if not audio:
            continue
        mode=audio_layout_mode(audio)
        path=str(Path(record['path']).resolve()).casefold()
        matches=source_items.get(path,[])
        if len(matches)!=1:
            raise ValueError(f'源媒体音频项目或真实文件路径不符：{record["path"]}')
        item,master,clip,media=matches[0]
        display=display_names[record['id']]
        if (item.findtext('ProjectItem/Name')!=display or master.findtext('Name')!=display or
                media.findtext('Title')!=display):
            raise ValueError(f'源媒体显示名与规范化命名不符：{record["path"]}')
        stream=objects[ref(media.find('AudioStream'))]
        channels=json.loads(stream.findtext('AudioChannelLayout','[]'))
        if mode=='mono_tracks':
            count=len(audio['streamChannels'])
            wanted=[{'channellabel':0}]*count
            clip_channels=json.loads(clip.findtext('AudioChannelLayout','[]'))
            if channels!=wanted or clip_channels!=wanted:
                raise ValueError(f'源媒体单声道通道数量或布局不符：{record["path"]}')
            try:
                mono_channel_objects(master,clip,objects,count)
            except ValueError as error:
                raise ValueError(f'源媒体单声道通道结构不符：{record["path"]}：{error}') from error
        evidence.append({'path':str(Path(record['path']).resolve()),'display_name':display,
                         'stream_channels':audio.get('streamChannels',[audio['channels']]),
                         'audio_layout_mode':mode,'audio_channel_layout':channels})
    return evidence


def verify_native_timeline(path,timeline):
    expected_fps=validate_fps((timeline.get('rate') or {}).get('fps',30))
    expected_step=frame_ticks(expected_fps)
    root=read_project(path)
    objects=verify_references(root)
    by_name={node.findtext('Name'):node for node in root.findall('Sequence')}
    records=[timeline,*timeline.get('nestedSequences',[])]
    by_id={node['id']:node['name'] for node in timeline.get('nestedSequences',[])}
    files={entry['id']:Path(entry['path']).resolve() for entry in timeline['files']}
    source_audio=verify_source_audio_media(root,objects,timeline['files'])
    if len(by_name)!=len(records) or set(by_name)!={entry['name'] for entry in records}:
        raise ValueError('原生工程中的主序列及嵌套序列与任务清单不符')
    result=[]
    for expected in records:
        name=expected['name']
        sequence=by_name[name]
        row={'id':identity(sequence),'name':name,'markers':0}
        try:
            nodes=[objects[ref(entry.find('Second'))] for entry in sequence.findall('TrackGroups/TrackGroup')]
            video_group=next(node for node in nodes if node.tag=='VideoTrackGroup')
            actual_ticks=int(video_group.findtext('TrackGroup/FrameRate','0'))
            if actual_ticks!=expected_step:
                raise ValueError('序列帧率与目标帧率不一致')
            row.update(frame_rate_ticks=actual_ticks,fps=SECOND/actual_ticks)
            for capital in ('Video','Audio'):
                nodes=[objects[ref(entry.find('Second'))] for entry in sequence.findall('TrackGroups/TrackGroup')]
                group=next(node for node in nodes if node.tag==capital+'TrackGroup')
                track_nodes=group.findall('TrackGroup/Tracks/Track')
                authored=expected[capital.lower()]
                count=0
                for track,authored_track in zip(track_nodes,authored,strict=True):
                    clips=objects[track.get('ObjectURef')].findall(CLIP_ITEMS)
                    for entry,authored_clip in zip(clips,authored_track['clips'],strict=True):
                        current=objects[ref(entry)].find('ClipTrackItem')
                        sub=objects[ref(current.find('SubClip'))]
                        fields=(current.findtext('TrackItem/Start'),current.findtext('TrackItem/End'))
                        clip=objects[ref(sub.find('Clip'))].find('Clip')
                        fields+=clip.findtext('InPoint'),clip.findtext('OutPoint')
                        if any(int(x)%expected_step for x in fields):
                            raise ValueError('片段时间点未对齐目标帧率网格')
                        if tuple(int(x) for x in fields)!=tuple(authored_clip[k]*expected_step for k in ('start','end','in','out')):
                            raise ValueError('发生片段或源素材时码偏移')
                        source=objects[ref(clip.find('Source'))]
                        key=authored_clip['fileId']
                        if key in by_id:
                            node=source.find('SequenceSource/Sequence')
                            if node.get('ObjectURef')!=identity(by_name[by_id[key]]):
                                raise ValueError('嵌套片段绑定到其他序列')
                        else:
                            node=source.find('MediaSource/Media')
                            media=objects[node.get('ObjectURef')]
                            if Path(media.findtext('FilePath')).resolve()!=files[key]:
                                raise ValueError('片段绑定到其他源媒体')
                        count+=1
                row[capital.lower()]={'tracks':len(track_nodes),'clips':count}
            original=expected.get('markers',[])
            marker_ref=sequence.find('MarkerOwner/Markers')
            actual=[]
            if marker_ref is not None:
                markers=objects[ref(marker_ref)]
                for marker in markers.findall('Markers/Marker/Second'):
                    params=json.loads(objects[ref(marker)].findtext('DVAMarker'))['DVAMarker']
                    actual.append((params['mStartTime']['ticks'],params['mName'],params['mComment']))
            if any(at%expected_step for at,_,_ in actual):
                raise ValueError('标记时间点未对齐目标帧率网格')
            if actual!=[(m['at']*expected_step,m['name'],m['comment']) for m in original]:
                raise ValueError('课程标记与确认的时间线不一致')
            row['markers']=len(actual)
        except (KeyError,AttributeError,StopIteration,ValueError) as error:
            raise ValueError(f'原生序列「{name}」回读失败：{error}') from error
        result.append(row)
    if result:
        result[0]['source_audio_media']=source_audio
    return result


def extract_transition_overlays(final_root, final_objects, timeline, fps):
    """Bind packaging clips to the final XML after graphics and effects have been written."""
    from functools import lru_cache
    from production_media import sha
    from production_premiere_layers import main_video_tracks

    step = frame_ticks(fps)
    files = {entry['id']: Path(entry['path']) for entry in timeline['files']}
    fingerprint = lru_cache(maxsize=None)(sha)
    overlays = []
    tracks = main_video_tracks(final_root, final_objects, timeline)
    for track, authored in zip(tracks, timeline['video'], strict=True):
        for link, row in zip(track.findall(CLIP_ITEMS), authored['clips'], strict=True):
            if row.get('production_transition') is not True or not row.get('enabled', True):
                continue
            try:
                node = final_objects[ref(link)]
                item = node.find('ClipTrackItem')
                if (node.tag != 'VideoClipTrackItem' or not node.get('ObjectID')
                        or item.findtext('IsMuted') == 'true' or item.findtext('TrackItem/Enabled') == 'false'):
                    raise ValueError('转场素材未绑定到启用的视频片段')
                sub = final_objects[ref(item.find('SubClip'))]
                clip = final_objects[ref(sub.find('Clip'))].find('Clip')
                ticks = (item.findtext('TrackItem/Start'), item.findtext('TrackItem/End'),
                         clip.findtext('InPoint'), clip.findtext('OutPoint'))
                if tuple(map(int, ticks)) != tuple(row[k]*step for k in ('start', 'end', 'in', 'out')):
                    raise ValueError('转场素材起止帧或源入出点偏移')
                source = final_objects[ref(clip.find('Source'))]
                media = final_objects[ref(source.find('MediaSource/Media'))]
                path = files[row['fileId']].resolve()
                if not path.is_file() or Path(media.findtext('FilePath')).resolve() != path:
                    raise ValueError('转场素材文件缺失或媒体路径不一致')
                overlays.append(transition_overlay(row, node.get('ObjectID'), path, fingerprint(path)))
            except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
                raise ValueError(f"转场素材「{row.get('name')}」回读失败：{exc}") from exc
    return sorted(overlays, key=lambda row: row['start_frame'])


def extract_project_dependencies(final_root, report, cases):
    """Count written XML objects once, enriching them with case and scene evidence."""
    intrinsic = {'AE.ADBE Motion', 'AE.ADBE Opacity', 'AE.ADBE Volume', 'ADBE Volume',
                 'AE.ADBE Channel Volume', 'AE.ADBE Panner'}
    builtins = {'Cross Dissolve', 'AE.ADBE Cross Dissolve New', 'ADBE Cross Dissolve',
                'Dip to Black', 'AE.ADBE Dip to Black', 'Constant Power', 'Constant Gain',
                'Exponential Fade', 'ADBE Push', ULTRA_KEY, 'AE.ADBE Text', 'AE.ADBE Shape',
                'AE.ADBE Graphic Group', 'AE.ADBE AEMask', 'AE.ADBE Vector Motion',
                'AE.ADBE Gaussian Blur 2', 'AE.ADBE Crop', 'AE.ADBE Lumetri'}
    evidence = {str(e['output_id']): e for e in report.get('transition_evidence', []) if e.get('output_id')}
    entries = [e for e in report.get('animation_entries', []) if e.get('case_id')]
    for entry in entries:
        for effect in (entry.get('output') or {}).get('effect_objects', []):
            evidence[str(effect['id'])] = entry
    objects = index(final_root)
    # Donor XML can retain unused components. Follow sequence references to
    # distinguish those from filters and transitions on actual tracks.
    pending = list(final_root.findall('Sequence'))
    reachable = set()
    while pending:
        node = pending.pop()
        if node in reachable:
            continue
        reachable.add(node)
        if node.findtext('ClipTrackItem/IsMuted') == 'true':
            continue
        pending.extend(objects[key] for _, _, key in references(node) if key in objects)
    scenes = {}
    for layer in report.get('layers', []):
        item = objects.get(str(layer.get('clip')))
        if item is None or not layer.get('scene'):
            continue
        chain = objects.get(ref(item.find(CHAIN))) if item.find(CHAIN) is not None else None
        for node in (item, chain):
            if node is not None:
                for _, _, target in references(node):
                    scenes.setdefault(target, set()).add(layer['scene'])

    grouped = {}
    def dependency(kind, name, source):
        category = 'builtin' if name in builtins or name in intrinsic else 'third_party'
        if kind == 'transition':
            category = transition_category(name)
        return grouped.setdefault((kind, name), {
            'kind': kind, 'match_name': name, 'category': category, 'source': source,
            'count': 0, 'scenes': set(), 'requires_host_check': category == 'third_party'})

    tags = {'VideoTransitionTrackItem':'transition', 'AudioTransitionTrackItem':'transition',
            'VideoFilterComponent':'layer', 'AudioFilterComponent':'layer'}
    # Transition parameter containers are filters in the XML. Follow component
    # links only, so a reference to a clip cannot claim its independent effects.
    pending = [node for node in final_root.iter() if tags.get(node.tag) == 'transition']
    transition_nodes = set()
    while pending:
        node = pending.pop()
        if node in transition_nodes:
            continue
        transition_nodes.add(node)
        pending.extend(node)
        target = objects.get(ref(node))
        if target is not None and (node.tag == 'Component' or target.tag.endswith(('Component', 'ComponentChain'))):
            pending.append(target)

    for node in final_root.iter():
        kind = tags.get(node.tag)
        if kind == 'layer' and node in transition_nodes:
            continue
        if not kind or node.findtext('.//Bypass') == 'true' or node.findtext('.//Enabled') == 'false':
            continue
        if reachable and identity(node) and node not in reachable:
            continue
        name = (node.findtext('.//MatchName') or node.findtext('.//FilterMatchName') or '').strip()
        if not name or name in intrinsic:
            continue
        key = identity(node)
        detail = evidence.get(key, {})
        source = 'sample_transition' if kind == 'transition' else 'project_filter'
        row = dependency(kind, name, 'animation_case' if detail.get('case_id') else source)
        row['count'] += 1
        row['scenes'].update(scenes.get(key, ()))
        if sid := detail.get('scene') or detail.get('scene_id'):
            row['scenes'].add(sid)
        if detail.get('source') in {'fallback', 'borrowed_transitions', 'borrowed'}:
            row['source_type'] = 'fallback' if detail['source']=='fallback' else 'borrowed'

    declared = {}
    for entry in entries:
        requirements = [*cases.get(entry['case_id'], {}).get('requires', []), *entry.get('requires', [])]
        for key in dict.fromkeys((dep['kind'], dep['match_name']) for dep in requirements):
            declared[key] = declared.get(key, 0)+1
            row = dependency(*key, 'animation_case')
            row['requires_host_check'] = True
            row['count'] = max(row['count'], declared[key])
            if entry.get('scene_id'):
                row['scenes'].add(entry['scene_id'])
    report['project_dependencies'] = [{**row, 'scenes': sorted(row['scenes'])} for row in grouped.values()]
    return [{**row, 'status':'unknown', 'reason':'待人工打开目标宿主核对'}
            for row in report['project_dependencies'] if row['requires_host_check']]


def next_offline_version(project,lesson,work_root,jobs):
    from production_premiere import next_premiere_version
    versions=[row['pr_project']['path'] for row in lesson.get('premiere_revisions',[]) if row.get('pr_project')]
    for row in jobs:
        if (row['kind'],row['project_id'],row.get('lesson_id'))==('premiere_produce',project['id'],lesson['id']):
            versions.extend((work_root/row['id']).glob('课节-V*.prproj'))
    recorded=[(row.get('pr_project') or {}).get('version',0) for row in lesson.get('artifacts',[])]
    highest=max((n for n in recorded if type(n) is int),default=0)
    return max(next_premiere_version(lesson,versions),highest+1)


def produce_offline(service,project,lesson,work,progress,*,fps=None,fps_confirmed=None,
                    target_version=None,on_pr_ready=None):
    from course_fonts import require_sample_fonts_resolved
    require_sample_fonts_resolved(project)
    from atomic_json import write
    from decision_engine import digest
    from production_animation_cases import resolve_plan
    from production_media import fingerprint,probe,sha
    from production_premiere import build_timeline
    from production_premiere_compatibility import inspect
    from production_premiere_layers import finish_graphics
    from production_store import current_design_signature,now,uid

    # Standalone callers can still use the explicitly confirmed project setting.
    output=project.get('output') or {}
    if on_pr_ready is None and fps_confirmed is None and fps==output.get('fps'):
        fps_confirmed=output.get('fps_confirmed')
    if on_pr_ready is not None and fps is None:
        raise ValueError('生成 Premiere 工程前请明确确认本次目标帧率（25 或 30 fps）')
    target_fps=resolve_project_fps(project,explicit_fps=fps,require_confirmed=True,
                                   explicit_confirmed=fps_confirmed)
    source=project.get('shared',{}).get('sample_project')
    if not source:
        raise ValueError('请先登记用于离线工程写入的 Premiere 样品工程')
    donor=service.store.owned_path(project['id'],source['path'])
    if not donor.is_file() or fingerprint(donor)!=source['fingerprint']:
        raise ValueError('样品 Premiere 工程的文件指纹已变化')
    if not lesson.get('layered_design'):
        raise ValueError('离线原生工程需要已通过审核的分层设计稿')
    signature=current_design_signature(lesson)
    if (lesson.get('design_approval') or {}).get('signature')!=signature:
        raise ValueError('当前设计版本须确认后再生成工程')
    compatibility=inspect(donor)
    compatibility_path=work/'Premiere母版兼容性.json'
    write(compatibility_path,compatibility)
    if compatibility['status']=='blocked':
        failed='；'.join(f"{name}: {row['error']}" for name,row in compatibility['templates'].items()
                        if row['status']=='blocked')
        raise ValueError(f'Premiere 母版离线兼容检查未通过：{failed}')
    plan,cases=resolve_plan(service.store,project,lesson,fps=target_fps)
    animation=(plan,cases) if plan else None
    version_source = lesson
    if on_pr_ready:
        from production_delivery_index import merged_lesson_deliveries
        version_source = dict(lesson, artifacts=merged_lesson_deliveries(service.store, project, lesson))
    version=next_offline_version(project,version_source,work.parent,service.jobs())
    if target_version is not None and target_version!=version:
        raise ValueError('工程版本已变化，请重新确认本次交付')
    progress('premiere_produce','准备已确认的素材、序列、轨道和课程标记')
    sampled_keying=offline_presenter_keying(project,lesson,work,progress)
    timeline_lesson={**lesson,'_premiere_keying':sampled_keying} if sampled_keying else lesson
    folder,timeline=build_timeline(service,project,timeline_lesson,work,progress,version,
                                   offline_native=True,fps=target_fps)
    if not timeline.get('nestedSequences'):
        raise ValueError('离线工程缺少已确认的讲师粗剪及嵌套结构')
    original_sources=[]
    known={Path(row['path']).resolve() for row in timeline['files']}
    for path in timeline.get('sourceMedia',[]):
        file=service.store.owned_path(project['id'],path).resolve(strict=True)
        original_sources.append({'path':str(file),'sha256':sha(file)})
        if file in known:
            continue
        info=probe(file)
        video=next((stream for stream in info['streams'] if stream['codec_type']=='video'),None)
        audio=[stream for stream in info['streams'] if stream['codec_type']=='audio']
        item={'id':'original-'+str(len(timeline['files'])),'name':file.name,'path':str(file),
              'durationFrames':round(info['duration']*target_fps),'sourceDurationTicks':round(info['duration']*SECOND)}
        if video:
            from fractions import Fraction
            native_rate=video.get('avg_frame_rate') or video.get('r_frame_rate')
            if not native_rate or (fps:=float(Fraction(native_rate)))<=0:
                raise ValueError(f'原始视频帧率不可复核：{file.name}')
            item['video']={'w':video['width'],'h':video['height'],'fps':fps}
        if audio:
            rates={int(stream['sample_rate']) for stream in audio}
            if len(rates)!=1:
                raise ValueError(f'原始媒体包含不同采样率的音轨：{file.name}')
            channels=[stream['channels'] for stream in audio]
            item['audio']={'channels':sum(channels),'sampleRate':next(iter(rates)),'streamChannels':channels}
        timeline['files'].append(item)
        known.add(file)
    display_names=media_display_names(timeline['files'])
    by_path={str(Path(row['path']).resolve()).casefold():row for row in timeline['files']}
    for source_row in original_sources:
        item=by_path[str(Path(source_row['path']).resolve()).casefold()]
        audio=item.get('audio')
        source_row.update(stream_channels=audio.get('streamChannels',[audio['channels']]) if audio else None,
                          audio_layout_mode=audio_layout_mode(audio),
                          display_name=display_names[item['id']])
    filename=work/f'课节-V{version}.prproj'
    pending=work/f'课节-V{version}-校验中.prproj'
    raster=[]
    from production_asset_registry import pr_bitmap_reason
    for scene in lesson['scenes']:
        for layer in scene['plan']['layers']:
            if layer['kind']!='image' or layer.get('moving_asset'):
                continue
            category=pr_bitmap_reason(layer.get('source'))
            if not category:
                raise ValueError(f"分镜 {scene['id']}／图层 {layer['id']}：位图白名单未注册素材角色 {layer.get('source')!r}")
            raster.append({'scene':scene['id'],'layer':layer['id'],'source':layer.get('source'),
                           'path':layer['path'],'reason':category})
    progress('premiere_produce','后台写入 Premiere 原生序列和源媒体关联')
    if filename.exists():
        raise ValueError('本版工程已存在，禁止覆盖')
    NativeTimeline(donor,fps=target_fps).write(pending,timeline)
    written_at=now()
    timeline_result=verify_native_timeline(pending,timeline)
    progress('premiere_produce','写入并回读原生文字、形状和批准动画')
    report=finish_graphics(pending,project,lesson,timeline,animation=animation,strict_native=True,fps=target_fps)
    final_root=read_project(pending)
    final_objects=verify_references(final_root)
    if timeline_result:
        timeline_result[0]['source_audio_media']=verify_source_audio_media(final_root,final_objects,timeline['files'])
    final_sequences=[]
    for sequence in final_root.findall('Sequence'):
        groups=[final_objects[ref(link)] for link in sequence.findall('TrackGroups/TrackGroup/Second')]
        video_group=next(node for node in groups if node.tag=='VideoTrackGroup')
        actual_ticks=int(video_group.findtext('TrackGroup/FrameRate','0'))
        if actual_ticks!=frame_ticks(target_fps):
            raise ValueError('最终 Premiere 工程序列帧率与已确认目标帧率不一致')
        final_sequences.append({'id':sequence.get('ObjectUID'),'name':sequence.findtext('Name'),
                                'fps':SECOND/actual_ticks,'frame_rate_ticks':actual_ticks})
    if len(final_sequences)!=len(timeline_result):
        raise ValueError('最终 Premiere 工程序列数量发生异常变化')
    graphic_clips={row['clip'] for row in report.get('layers',[])
                   if row.get('representation') in {'native_text','native_shape'}}
    for clip_id in graphic_clips:
        clip=final_objects[clip_id]
        sub=final_objects[ref(clip.find('ClipTrackItem/SubClip'))]
        master=final_objects[ref(sub.find('MasterClip'))]
        logging=final_objects[ref(master.find('LoggingInfo'))]
        source_clip=final_objects[ref(sub.find('Clip'))]
        source=final_objects[ref(source_clip.find('Clip/Source'))]
        media=final_objects[ref(source.find('MediaSource/Media'))]
        stream=final_objects[ref(media.find('VideoStream'))]
        for label,node in (('FrameRate',stream),('MediaFrameRate',logging)):
            if int(node.findtext(label,'0'))!=frame_ticks(target_fps):
                raise ValueError(f'原生图形媒体流 {label} 与已确认目标帧率不一致')
    main=next(row for row in final_sequences if row['name']==timeline['name'])
    report.update(raster_layers=raster,design_signature=signature,source_fingerprint=fingerprint(donor),
                  source_sha256=sha(donor),project_sha256=sha(pending),version=version,
                  target_fps=target_fps,project_output_fps=(project.get('output') or {}).get('fps'),
                  main_sequence_fps=main['fps'],main_sequence_frame_rate_ticks=main['frame_rate_ticks'],
                  original_sources=original_sources,timeline_readback=timeline_result,
                  compatibility_report={'path':str(compatibility_path),'sha256':sha(compatibility_path)},
                  sequences=final_sequences,**({'offline_keying':sampled_keying} if sampled_keying else {}))
    requirements=extract_project_dependencies(final_root,report,cases)
    report_path=work/f'课节-V{version}-工程回读.json'
    keying=sampled_keying or lesson.get('keying') or project.get('keying') or {}
    transitions=report['timeline_transitions']
    animations=report['timeline_animations']
    transition_overlays=extract_transition_overlays(final_root,final_objects,timeline,target_fps)
    report['transition_overlays']=transition_overlays
    applied=[dict(row['stinger_pacing'],start=row['start'],end=row['end'])
             for track in timeline['video'] for row in track['clips'] if row.get('stinger_pacing')]
    report['stinger_pacing']={'applied':bool(applied),'clips':applied,
                              'confirmed':(project.get('stinger_pacing') or {}).get('confirmed') is True}
    preview=dict(timeline,transitions=transitions,animations=animations,layer_windows=report['layer_windows'],
                 transition_overlays=transition_overlays,
                 known_differences=summarize_known_differences(transitions,animations))
    report.update(fps_confirmed=True,movie_inputs={'folder':str(folder),'timeline':preview,'keying':keying})
    write(report_path,report)
    pending.replace(filename)
    verified_at=now()
    artifact={'id':uid(),'kind':'premiere_project','path':str(filename),'fps':target_fps,'fps_confirmed':True,
              'project_sha256':report['project_sha256'],
              'pr_project':{'path':str(filename),'sha256':report['project_sha256'],'version':version},
              'subtitle_file':{'path':str(folder/'字幕.srt')},
              'structure_report':{'path':str(report_path),'sha256':sha(report_path)},
              'created':verified_at,'design_signature':signature,'input_version':lesson['input_version'],
              'style_version':project['style_version'],'output_signature':digest(project['output']),
              'project_dependencies':report['project_dependencies'],
              'host_review':{'status':'pending','dependencies':requirements},
              'delivery_status':'pr_only','delivery_stages':{
                  'pr_written':{'status':'passed','at':written_at},
                  'pr_verified':{'status':'passed','at':verified_at},
                  'movie_rendered':{'status':'running','at':verified_at},
                  'movie_verified':{'status':'pending','at':verified_at}}}
    from production_delivery_index import freeze_delivery_names
    freeze_delivery_names(lesson.get('name') or '课节', version, artifact)
    if not on_pr_ready:
        # Standalone engineering checks may have no prepared movie media.
        main=((lesson.get('assets') or {}).get('main_video') or {}).get('path')
        audio=(lesson.get('selected_audio') or {}).get('path')
        if not (lesson.get('kept_spans') and main and audio and Path(main).is_file() and Path(audio).is_file()
                and any((folder/name).exists() for name in ('图层','正机位-未抠像.mp4','讲师完整收音.wav'))):
            artifact['delivery_stages']['movie_rendered']['status']='pending'
            return artifact
    _render_delivery(service,project,lesson,artifact,report['movie_inputs'],work,progress,
                     require_receipt=on_pr_ready is not None,on_pr_ready=on_pr_ready)
    if not on_pr_ready:
        report['movie']=artifact['movie']
        write(report_path,report)
        artifact['structure_report']['sha256']=sha(report_path)
        artifact['download_files']['structure_report']['sha256']=artifact['structure_report']['sha256']
    freeze_delivery_names(lesson.get('name') or '课节', version, artifact)
    return artifact


def _render_delivery(service,project,lesson,artifact,inputs,work,progress,*,require_receipt=True,on_pr_ready=None):
    from atomic_json import read,write
    from production_media import sha
    from production_offline_movie import render_offline_movie
    from production_store import now

    version=artifact['pr_project']['version']
    fps=artifact['fps']
    stages=artifact['delivery_stages']
    report_path=work/f'课节-V{version}-成片回读.json'
    previous=report_path.stat().st_mtime_ns if report_path.exists() else None
    artifact.pop('movie_failure_report',None)
    artifact.pop('movie',None)

    def register_project():
        nonlocal on_pr_ready
        # The queue persists all fields only at PR registration, before encoding.
        # Later merges deliberately update just movie status and receipts.
        if on_pr_ready:
            register,on_pr_ready=on_pr_ready,None
            from production_delivery_index import freeze_delivery_names
            freeze_delivery_names(lesson.get('name') or '课节', version, artifact)
            register(artifact)

    def freeze(snapshot):
        for field in ('transitions','animations','known_differences','layer_windows','transition_overlays'):
            if field in inputs['timeline'] and snapshot[field]!=inputs['timeline'][field]:
                raise ValueError('离线预览与工程回读不一致：'+field)
        path=work/f'课节-V{version}-已批准时间线.json'
        record=artifact.get('approved_timeline')
        if record:
            if Path(record['path'])!=path or not path.is_file() or sha(path)!=record['sha256']:
                raise ValueError('已批准时间线缺失或指纹已变化')
            saved=read(path)
            # A retry can select a different encoder, but cannot change the approved cuts.
            if saved!={**snapshot,'encoder':saved['encoder']}:
                raise ValueError('重试内容与已批准时间线不一致')
            return
        write(path,snapshot)
        artifact['approved_timeline']={'path':str(path),'sha256':sha(path)}
        register_project()

    try:
        # The renderer returns only after verify_offline_movie has read the encoded MP4.
        movie=render_offline_movie(service,project,lesson,inputs['timeline'],inputs['keying'],
                                   Path(inputs['folder']),work,progress,version=version,fps=fps,on_approved=freeze)
        if require_receipt and not movie.get('report'):
            raise ValueError('成片缺少独立回读报告')
        if movie.get('report'):
            if (movie['report'].get('status')!='passed' or Path(movie['report']['path'])!=report_path
                    or sha(report_path)!=movie['report']['sha256'] or Path(movie['path'])!=work/f'课节-V{version}.mp4'
                    or not Path(movie['path']).is_file()):
                raise ValueError('成片或回读报告与本版登记不一致')
            receipt=read(report_path)
            if (receipt.get('status')!='passed' or receipt.get('version')!=version
                    or receipt.get('target_fps')!=fps or receipt.get('movie_sha256')!=movie['sha256']
                    or not receipt.get('checks',{}).get('frame_rate')):
                raise ValueError('成片回读与本版工程不一致')
        if sha(artifact['pr_project']['path'])!=artifact['pr_project']['sha256']:
            raise ValueError('渲染期间工程指纹已变化')
    except Exception as exc:
        # Preserve the verified PR even if preparation failed before freezing.
        register_project()
        artifact['delivery_status']='movie_failed'
        failure={'status':'failed','at':now(),'error':str(exc)}
        stages['movie_rendered']=failure
        if report_path.is_file() and report_path.stat().st_mtime_ns!=previous:
            artifact['movie_failure_report']={'path':str(report_path),'sha256':sha(report_path)}
            stages['movie_verified']=failure.copy()
        raise
    stages['movie_rendered']={'status':'passed','at':now()}
    stages['movie_verified']={'status':'passed','at':now()}
    movie.update(delivery_role='offline_preview',
                 known_differences=inputs['timeline'].get('known_differences',movie.get('known_differences',[])))
    artifact.update(movie=movie,delivery_status='ready_for_host_review')


def retry_artifact(store,project,lesson,options):
    from production_media import sha
    from production_store import current_design_signature

    artifact_id=options.get('artifact_id')
    artifact=next((a for a in lesson['artifacts'] if a.get('kind')=='premiere_project'
                   and a.get('id')==artifact_id),None)
    if not artifact_id or not artifact:
        raise ValueError('请选择本课已登记的工程版本')
    pr=artifact['pr_project']
    signature=current_design_signature(lesson)
    if (artifact.get('design_signature')!=signature or (lesson.get('design_approval') or {}).get('signature')!=signature
            or artifact.get('input_version')!=lesson['input_version'] or artifact.get('style_version')!=project['style_version']):
        raise ValueError('设计或素材已变化，无法重试本版成片')
    path=store.owned_path(project['id'],pr['path'])
    if (not path.is_file() or path.suffix.lower()!='.prproj' or not pr.get('sha256')
            or type(pr.get('version')) is not int or pr['version']<1 or artifact.get('path')!=pr['path']
            or options.get('project_sha256')!=pr['sha256'] or sha(path)!=pr['sha256']
            or artifact.get('project_sha256',pr['sha256'])!=pr['sha256']):
        raise ValueError('工程指纹已变化，请核对原版工程')
    stages=artifact.get('delivery_stages')
    if stages is not None and any(stages.get(k,{}).get('status')!='passed' for k in ('pr_written','pr_verified')):
        raise ValueError('原工程尚未通过回读')
    if artifact.get('delivery_status')!='movie_failed' and Path((artifact.get('movie') or {}).get('path') or '').is_file():
        raise ValueError('本版已有成片，无需重试')
    validate_fps(artifact.get('fps'))
    return artifact


def retry_offline_movie(service,project,lesson,artifact,progress):
    from atomic_json import read
    from production_media import sha
    from production_store import now

    pr=artifact['pr_project']
    saved=retry_artifact(service.store,project,lesson,{'artifact_id':artifact['id'],'project_sha256':pr['sha256']})
    if saved!=artifact:
        raise ValueError('工程登记已变化')
    work=Path(pr['path']).parent
    record=artifact['structure_report']
    path=service.store.owned_path(project['id'],record['path'])
    if not path.is_file() or (record.get('sha256') and sha(path)!=record['sha256']):
        raise ValueError('原工程回读报告缺失或已变化')
    report=read(path)
    if (report.get('project_sha256')!=pr['sha256'] or report.get('version')!=pr['version']
            or report.get('target_fps')!=artifact['fps'] or report.get('design_signature')!=artifact['design_signature']):
        raise ValueError('原工程回读报告与本版登记不一致')
    inputs=report.get('movie_inputs')
    if not inputs:
        folder=work/'timeline'
        inputs={'folder':str(folder),'timeline':read(folder/'nle-task.json')['timeline'],
                'keying':report.get('offline_keying') or lesson.get('keying') or project.get('keying') or {}}
    timeline=inputs['timeline']
    if (timeline['rate']['fps']!=artifact['fps'] or timeline.get('sequenceVersion',pr['version'])!=pr['version']):
        raise ValueError('原时间线版本或帧率与本版登记不一致')
    stages=artifact.setdefault('delivery_stages',{key:{'status':'passed','at':artifact['created']}
                                                  for key in ('pr_written','pr_verified')})
    stages.update(movie_rendered={'status':'running','at':now()},movie_verified={'status':'pending','at':now()})
    from production_delivery_index import freeze_delivery_names
    try:
        _render_delivery(service,project,lesson,artifact,inputs,work,progress)
    finally:
        freeze_delivery_names(lesson.get('name') or '课节', pr['version'], artifact)
    return artifact


def record_host_review(store,project,lesson,request):
    from production_media import probe,sha
    from production_store import now
    from production_workflow import current_artifact

    artifact=current_artifact(project,lesson,'premiere_project')
    if not artifact or artifact['id']!=request.get('artifact_id'):
        raise ValueError('请用当前分层设计对应的 Premiere 工程登记验收')
    file=store.owned_path(project['id'],artifact['pr_project']['path'])
    digest=artifact['pr_project']['sha256']
    if request.get('project_sha256')!=digest or not file.is_file() or sha(file)!=digest:
        raise ValueError('工程指纹已变化。请核对实际打开的独立验收副本与已生成版本')
    status=request.get('status')
    if status not in {'passed','failed'}:
        raise ValueError('请登记通过或未通过')
    checks=request.get('checks')
    keys={'media','editability','animation'}
    if not isinstance(checks,dict) or set(checks)!=keys or any(type(item) is not bool for item in checks.values()):
        raise ValueError('请逐项登记媒体、原生编辑和动画核验结果')
    previous=artifact['host_review']['dependencies']
    observations=request.get('dependencies')
    if not isinstance(observations,list) or len(observations)!=len(previous):
        raise ValueError('请逐项核验工程中的实际效果与插件')
    dependencies=[]
    for old,new in zip(previous,observations,strict=True):
        if not isinstance(new,dict) or any(new.get(k)!=old.get(k) for k in
                ('kind','match_name','category','count','scenes','source','source_type',
                 'case_id','scene_id','layer_id','phase')):
            raise ValueError('效果清单已变化，请重新打开本版核验表')
        state=new.get('status')
        reason=str(new.get('reason') or '').strip()
        if state not in {'installed','missing','unknown'} or state!='installed' and not reason:
            raise ValueError('缺失或未知项必须说明宿主观察')
        dependencies.append({**old,'status':state,'reason':reason})
    preview=request.get('preview_path')
    preview_path=store.owned_path(project['id'],preview) if preview else None
    if preview_path and (not preview_path.is_file() or preview_path.suffix.lower() not in {'.mp4','.mov'}):
        raise ValueError('无法复核此工程的人工导出预览')
    if preview_path:
        from fractions import Fraction
        from production_offline_movie import measure_audio
        preview_path=preview_path.resolve()
        if (not preview_path.is_relative_to(store.folder(project['id']).resolve())
                or not preview_path.is_relative_to(file.resolve().parent)):
            raise ValueError('人工导出预览必须放在当前项目本版工程同目录或其子目录')
        movie=artifact.get('movie') or {}
        preview_sha=sha(preview_path)
        if ((movie.get('path') and preview_path==Path(movie['path']).resolve())
                or preview_sha==movie.get('sha256')):
            raise ValueError('不可复用离线 MP4 作为 Premiere 人工导出预览')
        metadata=probe(preview_path)
        video=next((s for s in metadata['streams'] if s['codec_type']=='video'), None)
        audio=next((s for s in metadata['streams'] if s['codec_type']=='audio'), None)
        duration=(video or {}).get('duration')
        duration=metadata['duration'] if duration in (None,'N/A') else float(duration)
        if (not video or (video.get('width') or 0)<=0 or (video.get('height') or 0)<=0
                or metadata['duration']<=0 or duration<=0):
            raise ValueError('人工导出文件没有有效的画面')
        levels=measure_audio(preview_path)[0] if audio else {}
        if levels.get('max_volume_db',-100)<=-60:
            raise ValueError('人工导出预览无有效声音，请在 Premiere 检查音轨后重新导出')
        try:
            rate=float(Fraction(video['r_frame_rate']))
        except (TypeError,ValueError,ZeroDivisionError) as exc:
            raise ValueError('无法复核人工导出预览帧率') from exc
        preview_record={'path':str(preview_path),'sha256':preview_sha,'duration':duration,
                        'width':video['width'],'height':video['height'],'fps':rate,
                        'audio_codec':audio['codec_name'],'sample_rate':int(audio['sample_rate']),
                        'channels':audio['channels'],'max_volume_db':levels['max_volume_db'],
                        'artifact_version':artifact['pr_project']['version'],'project_sha256':digest}
    if status=='passed' and (not all(checks.values()) or preview_path is None
                             or any(row['status']!='installed' for row in dependencies)):
        raise ValueError('通过须有可读的核验短段，且媒体、原生编辑、动画和所需效果均已通过核对')
    record={'status':status,'checked_at':now(),'project_sha256':digest,'checks':checks,
            'dependencies':dependencies,'notes':str(request.get('notes') or '').strip()[:4000]}
    if preview_path:
        record['preview']=preview_record
    artifact['host_review']=record
    if artifact.get('movie'):
        artifact['delivery_status']='host_passed' if status=='passed' else 'host_failed'
    from production_delivery_index import DeliveryStore, record_delivery
    store.save(project,'record_premiere_host_review',expected=project['revision'])
    if not isinstance(store, DeliveryStore):
        record_delivery(store,project,lesson,artifact)
    return record

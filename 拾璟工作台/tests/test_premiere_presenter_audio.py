"""Self-contained Premiere donor and file readback for presenter/audio output."""
import copy
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET

from production_media import fingerprint
from production_nle import layered_video_tracks
from production_premiere_layers import CHAIN, CLIP_ITEMS, frame_ticks, index, read_project, ref, write_project
from production_premiere_offline import (NativeTimeline, canonical_media_name, media_display_names,
                                         offline_presenter_keying, produce_offline,
                                         serialized_key_color, verify_native_timeline)
from production_premiere_layers import verify_unframed_presenters
from production_premiere_masks import frame_geometry
from production_store import current_design_signature


def synthetic_donor(path, *, mono=True, mono_channels=2):
    root=ET.fromstring('''<PremiereData><Project ObjectRef="100"/>
      <Project ObjectID="100"><RootProjectItem ObjectURef="root-bin"/><Node><Properties/></Node></Project>
      <ProjectItemContainer ObjectUID="root-bin"><ProjectItem><Node><Properties/></Node></ProjectItem><ProjectItemContainer><Items/></ProjectItemContainer></ProjectItemContainer>
      <ClipProjectItem ObjectID="101"><ProjectItem><Name>Sequence</Name></ProjectItem><MasterClip ObjectURef="sequence-master"/></ClipProjectItem>
      <MasterClip ObjectUID="sequence-master"><Name>Sequence</Name><Clips><Clip Index="0" ObjectRef="102"/><Clip Index="1" ObjectRef="103"/></Clips></MasterClip>
      <VideoClip ObjectID="102"><Clip><Source ObjectRef="sequence-source"/><ClipID>sequence-video</ClipID><InPoint>0</InPoint><OutPoint>0</OutPoint></Clip></VideoClip>
      <AudioClip ObjectID="103"><Clip><Source ObjectRef="sequence-source"/><ClipID>sequence-audio</ClipID><InPoint>0</InPoint><OutPoint>0</OutPoint></Clip></AudioClip>
      <SequenceSource ObjectID="sequence-source"><SequenceSource><Sequence ObjectURef="sequence"/></SequenceSource></SequenceSource>
      <Sequence ObjectUID="sequence"><Name>Sequence</Name><TrackGroups><TrackGroup><Second ObjectURef="video-group"/></TrackGroup><TrackGroup><Second ObjectURef="audio-group"/></TrackGroup></TrackGroups></Sequence>
      <VideoTrackGroup ObjectUID="video-group"><TrackGroup><FrameRate>8467200000</FrameRate></TrackGroup><FrameRect>0,0,1920,1080</FrameRect></VideoTrackGroup>
      <AudioTrackGroup ObjectUID="audio-group"><TrackGroup/><MasterTrack ObjectURef="audio-master-track"/></AudioTrackGroup>
      <AudioMasterTrack ObjectUID="audio-master-track"><AudioTrack><ID>master</ID></AudioTrack><Inlet ObjectURef="audio-inlet"/></AudioMasterTrack>
      <AudioTrackInlet ObjectUID="audio-inlet"/>
      <VideoClipTrackItem ObjectID="120"><ClipTrackItem><ComponentOwner><Components ObjectRef="video-chain"/></ComponentOwner><SubClip ObjectRef="video-sub"/><TrackItem><Start>0</Start><End>0</End></TrackItem></ClipTrackItem><FrameRect>0,0,1920,1080</FrameRect></VideoClipTrackItem>
      <AudioClipTrackItem ObjectID="121"><ClipTrackItem><ComponentOwner><Components ObjectRef="audio-chain"/></ComponentOwner><SubClip ObjectRef="audio-sub"/><TrackItem><Start>0</Start><End>0</End></TrackItem></ClipTrackItem><ID>audio</ID></AudioClipTrackItem>
      <VideoComponentChain ObjectID="video-chain"><ComponentChain><Components/></ComponentChain></VideoComponentChain>
      <AudioComponentChain ObjectID="audio-chain"><ComponentChain><Components/></ComponentChain></AudioComponentChain>
      <SubClip ObjectID="video-sub"><Name>Video</Name><Clip ObjectRef="stereo-video"/><MasterClip ObjectURef="stereo-master"/></SubClip>
      <SubClip ObjectID="audio-sub"><Name>Audio</Name><Clip ObjectRef="stereo-audio"/><MasterClip ObjectURef="stereo-master"/></SubClip>
      <VideoClipTrack ObjectUID="video-track"><ClipTrack><Track><Node/></Track><ClipItems><Index>0</Index></ClipItems><TransitionItems><Index>0</Index></TransitionItems></ClipTrack></VideoClipTrack>
      <AudioClipTrack ObjectUID="audio-track"><ClipTrack><Track><Node/></Track><ClipItems><Index>0</Index></ClipItems><TransitionItems><Index>0</Index></TransitionItems></ClipTrack><AudioTrack><ID>audio-track</ID></AudioTrack></AudioClipTrack>
      <Markers ObjectID="marker-container"><Markers/></Markers><Marker ObjectID="marker"><DVAMarker>{"DVAMarker":{}}</DVAMarker></Marker>
      <Link ObjectID="link"><TrackItemGroup><TrackItems/></TrackItemGroup></Link>
    </PremiereData>''')

    def media(stem,has_audio=False,mono_channels=0):
        name=stem+'.mp4'
        item=ET.SubElement(root,'ClipProjectItem',ObjectID=stem+'-item')
        ET.SubElement(ET.SubElement(item,'ProjectItem'),'Name').text=name
        ET.SubElement(item,'MasterClip',ObjectURef=stem+'-master')
        master=ET.SubElement(root,'MasterClip',ObjectUID=stem+'-master')
        ET.SubElement(master,'Name').text=name
        clips=ET.SubElement(master,'Clips')
        for kind in (('Video','Audio') if has_audio else ('Video',)):
            ET.SubElement(clips,'Clip',Index=str(len(clips)),ObjectRef=f'{stem}-{kind.lower()}')
            clip=ET.SubElement(root,kind+'Clip',ObjectID=f'{stem}-{kind.lower()}')
            body=ET.SubElement(clip,'Clip')
            ET.SubElement(body,'Source',ObjectRef=stem+'-'+kind.lower()+'-source')
            ET.SubElement(body,'ClipID').text=stem+'-'+kind.lower()+'-id'
            ET.SubElement(body,'InPoint').text='0'
            ET.SubElement(body,'OutPoint').text='0'
            if kind=='Audio' and mono_channels:
                ET.SubElement(clip,'AudioChannelLayout').text=json.dumps([{'channellabel':0}]*mono_channels)
                secondary=ET.SubElement(clip,'SecondaryContents',Version='1')
                for i in range(mono_channels):
                    identifier=f'{stem}-secondary-{i}'
                    ET.SubElement(secondary,'SecondaryContentItem',Index=str(i),ObjectRef=identifier)
                    entry=ET.SubElement(root,'SecondaryContent',ObjectID=identifier,
                                        ClassID='f9d004b5-cb04-4e2f-af6f-64fadc2c4be9',Version='1')
                    ET.SubElement(entry,'Content',ObjectRef=stem+'-audio-source')
                    ET.SubElement(entry,'ChannelIndex').text=str(i)
        for kind in (('Video','Audio') if has_audio else ('Video',)):
            source=ET.SubElement(root,kind+'MediaSource',ObjectID=stem+'-'+kind.lower()+'-source')
            ET.SubElement(ET.SubElement(source,'MediaSource'),'Media',ObjectURef=stem+'-media')
        record=ET.SubElement(root,'Media',ObjectUID=stem+'-media')
        ET.SubElement(record,'FilePath').text=name
        ET.SubElement(record,'Title').text=name
        ET.SubElement(record,'VideoStream',ObjectRef=stem+'-video-stream')
        stream=ET.SubElement(root,'VideoStream',ObjectID=stem+'-video-stream')
        ET.SubElement(stream,'AlphaType').text='0'
        ET.SubElement(stream,'FrameRect').text='0,0,64,36'
        ET.SubElement(stream,'FrameRate').text=str(frame_ticks(30))
        ET.SubElement(stream,'Duration').text=str(2*254016000000)
        if has_audio:
            ET.SubElement(record,'AudioStream',ObjectRef=stem+'-audio-stream')
            ET.SubElement(record,'ConformedAudioRate').text=str(254016000000//48000)
            audio=ET.SubElement(root,'AudioStream',ObjectID=stem+'-audio-stream')
            ET.SubElement(audio,'AudioChannelLayout').text=json.dumps([{'channellabel':0}]*mono_channels if mono_channels else [{'channellabel':100}]*2)
            if mono_channels:
                chains=ET.SubElement(master,'AudioComponentChains',Version='1')
                group_id=f'{stem}-channel-groups'
                ET.SubElement(master,'AudioClipChannelGroups',ObjectRef=group_id)
                groups=ET.SubElement(root,'ClipChannelGroupVectorSerializer',ObjectID=group_id,
                                     ClassID='a3127a8c-95d4-456e-a7f5-171b3f922426',Version='1')
                vectors=ET.SubElement(groups,'ClipChannelVectors',Version='1')
                for i in range(mono_channels):
                    chain=ET.SubElement(root,'AudioComponentChain',ObjectID=f'{stem}-component-{i}')
                    ET.SubElement(ET.SubElement(chain,'ComponentChain'),'Components')
                    ET.SubElement(chains,'AudioComponentChain',Index=str(i),ObjectRef=f'{stem}-component-{i}')
                    vector_id=f'{stem}-vector-{i}'
                    ET.SubElement(vectors,'ClipChannelVectorItem',Index=str(i),ObjectRef=vector_id)
                    vector=ET.SubElement(root,'ClipChannelVectorSerializer',ObjectID=vector_id,
                                         ClassID='333d203b-3a53-4195-8894-fc7523ff3dc7',Version='1')
                    channels=ET.SubElement(vector,'ClipChannels',Version='1')
                    serializer_id=f'{stem}-serializer-{i}'
                    ET.SubElement(channels,'ClipChannelItem',Index='0',ObjectRef=serializer_id)
                    ET.SubElement(vector,'ChannelType').text='0'
                    serializer=ET.SubElement(root,'ClipChannelSerializer',ObjectID=serializer_id,
                                             ClassID='5c89aa7a-89a6-4483-becd-f2b1def42316',Version='1')
                    ET.SubElement(serializer,'SourceClipIndex').text='0'
                    ET.SubElement(serializer,'mSourceChannelIndex').text=str(i)
    media('stereo',True)
    media('mono',True,mono_channels) if mono else None
    media('still')
    for name,params in [('AE.ADBE Motion',[(1,'位置','0.5:0.5'),(2,'缩放','100')]),
                        ('AE.ADBE Ultra Key',[(3,'主要颜色','0')]),
                        ('AE.ADBE Opacity',[(1,'不透明度','100')])]:
        identifier='effect-'+str(len(root))
        effect=ET.SubElement(root,'VideoFilterComponent',ObjectID=identifier)
        ET.SubElement(effect,'MatchName').text=name
        entries=ET.SubElement(ET.SubElement(effect,'Component'),'Params')
        for i,(pid,label,default) in enumerate(params):
            param_id=identifier+'-'+str(i)
            ET.SubElement(entries,'Param',Index=str(i),ObjectRef=param_id)
            param=ET.SubElement(root,'Param',ObjectID=param_id)
            ET.SubElement(param,'ParameterID').text=str(pid)
            ET.SubElement(param,'Name').text=label
            ET.SubElement(param,'StartKeyframe').text=f'0,{default},0'
    write_project(path,root)


def media_record(path,channels,*,video=True):
    record={'id':path.stem+str(channels),'name':path.name,'path':str(path),'durationFrames':90,
            'sourceDurationTicks':3*254016000000}
    if video:
        record['video']={'w':64,'h':36,'fps':25}
    record['audio']={'channels':sum(channels),'sampleRate':48000,'streamChannels':channels}
    return record


def timeline(files,rows=None):
    rows=rows or []
    return {'name':'主合成','rate':{'fps':30},'width':1920,'height':1080,'durationFrames':90,
            'files':files,'video':[{'name':'讲师','clips':rows}], 'audio':[], 'markers':[],
            'nestedSequences':[{'id':'lecturer-rough','name':'讲师 · 整课粗剪','width':1920,'height':1080,
                                'durationFrames':90,'video':[],'audio':[],'markers':[]}]}


class PresenterAudioTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temporary.cleanup)
        self.folder=Path(temporary.name)
        self.donor=self.folder/'donor.prproj'
        synthetic_donor(self.donor)

    def source(self,name):
        path=self.folder/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(b'synthetic media')
        return path

    def test_media_names_and_directory_collisions(self):
        a=self.source('a/841_0136.MXF.mxf')
        b=self.source('b/841_0136.MXF.mxf')
        self.assertEqual(canonical_media_name(a.name),'841_0136.MXF')
        names=media_display_names([{'id':'a','path':str(a)},{'id':'b','path':str(b)}])
        self.assertEqual(names,{'a':'a/841_0136.MXF','b':'b/841_0136.MXF'})
        files=[media_record(a,[1]),media_record(b,[1])]
        for identifier,record in zip(('a','b'),files,strict=True):
            record['id']=identifier
        plan=timeline(files)
        path=self.folder/'collision.prproj'
        NativeTimeline(self.donor).write(path,plan)
        readback=verify_native_timeline(path,plan)[0]['source_audio_media']
        self.assertEqual([row['display_name'] for row in readback],[names['a'],names['b']])

    def test_mono_video_and_audio_layouts_read_back(self):
        files=[media_record(self.source('two.mp4'),[1,1]),
               media_record(self.source('one.mp4'),[1]),
               media_record(self.source('four.mp4'),[1,1,1,1]),
               media_record(self.source('voice.wav'),[1],video=False)]
        for i,row in enumerate(files):
            row['id']='media-'+str(i)
        plan=timeline(files)
        path=self.folder/'mono-output.prproj'
        NativeTimeline(self.donor).write(path,plan)
        readback=verify_native_timeline(path,plan)
        self.assertEqual([row['stream_channels'] for row in readback[0]['source_audio_media']],
                         [[1,1],[1],[1,1,1,1],[1]])
        root=read_project(path)
        self.assertEqual(len({node.get('ObjectID') or node.get('ObjectUID') for node in root if node.get('ObjectID') or node.get('ObjectUID')}),
                         sum(bool(node.get('ObjectID') or node.get('ObjectUID')) for node in root))

    def test_four_channel_donor_shrinks_without_orphans(self):
        donor=self.folder/'four-donor.prproj'
        synthetic_donor(donor,mono_channels=4)
        files=[media_record(self.source('two.mp4'),[1,1]),
               media_record(self.source('voice.wav'),[1],video=False)]
        for i,row in enumerate(files):
            row['id']=f'shrink-{i}'
        plan=timeline(files)
        output=self.folder/'shrunk.prproj'
        NativeTimeline(donor).write(output,plan)
        verify_native_timeline(output,plan)
        root=read_project(output)
        objects=index(root)
        for record in files:
            media=next(node for node in root.findall('Media') if node.findtext('FilePath')==str(record['path']))
            master=next(node for node in root.findall('MasterClip') if node.findtext('Name')==Path(record['path']).name)
            clip=objects[ref(next(link for link in master.findall('Clips/Clip') if objects[ref(link)].tag=='AudioClip'))]
            count=len(record['audio']['streamChannels'])
            self.assertEqual(len(clip.findall('SecondaryContents/SecondaryContentItem')),count)
        for tag in ('SecondaryContent','AudioComponentChain','ClipChannelVectorSerializer','ClipChannelSerializer'):
            for node in root.findall(tag):
                if node.get('ObjectID','').isdigit():
                    self.assertTrue(any(ref(link)==node.get('ObjectID') for parent in root if parent is not node
                                        for link in parent.iter() if link.get('ObjectRef') or link.get('ObjectURef')),
                                    (tag,node.get('ObjectID')))

    def test_missing_mono_donor_is_rejected(self):
        donor=self.folder/'stereo-only.prproj'
        synthetic_donor(donor,mono=False)
        plan=timeline([media_record(self.source('one.mp4'),[1])])
        with self.assertRaisesRegex(ValueError,'已登记样品工程缺少可复核的单声道音频媒体模板'):
            NativeTimeline(donor).write(self.folder/'fail.prproj',plan)

    def test_unverified_channel_layout_is_rejected(self):
        for channels in ([2,2],[6],[1,2]):
            with self.subTest(channels=channels),self.assertRaisesRegex(ValueError,'未验证的音频声道布局'):
                NativeTimeline(self.donor).write(self.folder/'fail.prproj',timeline([media_record(self.source('mix.mp4'),channels)]))

    def test_corrupted_mono_structure_is_rejected(self):
        plan=timeline([media_record(self.source('one.mp4'),[1])])
        for mutation in ('channel_type','missing_channel','stereo_label','secondary_index','serializer_index'):
            with self.subTest(mutation=mutation):
                path=self.folder/(mutation+'.prproj')
                NativeTimeline(self.donor).write(path,plan)
                root=read_project(path)
                if mutation=='channel_type':
                    root.find('ClipChannelVectorSerializer/ChannelType').text='1'
                elif mutation=='missing_channel':
                    clip=next(node for node in root.findall('AudioClip') if node.find('SecondaryContents') is not None)
                    clip.find('SecondaryContents').remove(clip.find('SecondaryContents/SecondaryContentItem'))
                elif mutation=='secondary_index':
                    root.find('SecondaryContent/ChannelIndex').text='9'
                elif mutation=='serializer_index':
                    root.find('ClipChannelSerializer/mSourceChannelIndex').text='9'
                else:
                    stream=next(node for node in root.findall('AudioStream') if node.findtext('AudioChannelLayout')=='[{"channellabel": 0}]')
                    stream.find('AudioChannelLayout').text='[{"channellabel": 100}]'
                write_project(path,root)
                with self.assertRaisesRegex(ValueError,'源媒体单声道'):
                    verify_native_timeline(path,plan)

    def presenter_case(self):
        layer={'id':'P1','kind':'person','x':100,'y':100,'w':800,'h':800,'opacity':.7,
               'keying':{'color':'0x12AB34'}}
        lesson={'id':'lesson','input_version':1,'duration':3,'layered_design':{'id':'synthetic'},
                'scenes':[{'id':'S1','plan':{'mode':'layered','scene':{'start':0,'end':3},'layers':[layer]}}]}
        lesson['design_approval']={'signature':current_design_signature(lesson)}
        video=self.source('original.mp4')
        nested_clip={'fileId':'lecturer-rough','name':'S1 讲师粗剪','start':0,'end':90,'in':0,'out':90,
                     'sequenceId':'lecturer-rough','presenter':True,'enabled':True,
                     'motion':{'center':{'h':0,'v':0},'scale':70},
                     'offline_key_color':'0x12AB34','opacity':.7,
                     'presenter_segments':[{'scene':'S1','layer':'P1','start':0,'end':90,
                                            'in':0,'out':90,'opacity':.7,'color':'0x12AB34'}]}
        hidden={'fileId':'lecturer-rough','name':'讲师粗剪 · 不出镜','start':90,'end':91,'in':90,'out':91,
                'sequenceId':'lecturer-rough','enabled':False}
        plan=timeline([{'id':'original','name':video.name,'path':str(video),'durationFrames':90,
                        'video':{'w':64,'h':36,'fps':30},'audio':{'channels':2,'sampleRate':48000}}],
                      [nested_clip,hidden])
        plan['durationFrames']=91
        plan['nestedSequences'][0]['video']=[{'name':'原片','clips':[{'fileId':'original','name':'原片',
            'start':0,'end':90,'in':0,'out':90}]}]
        return lesson,plan

    def test_unframed_presenter_xml_readback(self):
        lesson,plan=self.presenter_case()
        path=self.folder/'presenter.prproj'
        NativeTimeline(self.donor).write(path,plan)
        rows=verify_unframed_presenters(path,lesson,plan,fps=30)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['key']['color'],'0x12AB34')
        self.assertEqual(rows[0]['segments'][0]['layer'],'P1')
        root=read_project(path)
        muted=[node for node in root.findall('VideoClipTrackItem')
               if node.findtext('ClipTrackItem/IsMuted')=='true']
        self.assertTrue(muted)
        self.assertTrue(all(node.find('ClipTrackItem/TrackItem/Enabled') is None for node in muted))
        objects=index(root)
        visible=next(node for node in root.findall('VideoClipTrackItem') if any(
            objects[ref(link)].findtext('MatchName')=='AE.ADBE Ultra Key'
            for link in objects[ref(node.find(CHAIN))].findall('ComponentChain/Components/Component')))
        self.assertNotEqual(visible.findtext('ClipTrackItem/IsMuted'),'true')

    def test_unframed_presenter_fault_injection(self):
        lesson,plan=self.presenter_case()
        for change in ('color','start','end','in','out','remove_key','hidden_key','hidden_unmute','muted_visible','default_opacity'):
            with self.subTest(change=change):
                path=self.folder/(change+'.prproj')
                NativeTimeline(self.donor).write(path,plan)
                root=read_project(path)
                objects=index(root)
                tracks=[node for node in root.findall('VideoClipTrackItem') if node.findtext('ClipTrackItem/TrackItem/End')==str(90*frame_ticks(30))]
                target=next(node for node in tracks if node.findtext('ClipTrackItem/TrackItem/Start')=='0' and any(
                    objects[ref(link)].findtext('MatchName')=='AE.ADBE Ultra Key' for link in objects[ref(node.find(CHAIN))].findall('ComponentChain/Components/Component')))
                if change=='start':
                    target.find('ClipTrackItem/TrackItem/Start').text='1'
                elif change=='end':
                    target.find('ClipTrackItem/TrackItem/End').text='1'
                elif change in ('in','out'):
                    sub=objects[ref(target.find('ClipTrackItem/SubClip'))]
                    objects[ref(sub.find('Clip'))].find('Clip/'+('InPoint' if change=='in' else 'OutPoint')).text='1'
                elif change in ('color','remove_key'):
                    chain=objects[ref(target.find(CHAIN))]
                    entry=next(link for link in chain.findall('ComponentChain/Components/Component') if objects[ref(link)].findtext('MatchName')=='AE.ADBE Ultra Key')
                    if change=='remove_key':
                        chain.find('ComponentChain/Components').remove(entry)
                    else:
                        param=objects[ref(objects[ref(entry)].find('Component/Params/Param'))]
                        param.find('StartKeyframe').text='0,1,0'
                elif change=='default_opacity':
                    chain=objects[ref(target.find(CHAIN))]
                    ET.SubElement(chain,'DefaultOpacity').text='100'
                elif change=='muted_visible':
                    ET.SubElement(target.find('ClipTrackItem'),'IsMuted').text='true'
                else:
                    hidden=next(node for node in root.findall('VideoClipTrackItem') if node.findtext('ClipTrackItem/IsMuted')=='true')
                    if change=='hidden_unmute':
                        hidden.find('ClipTrackItem').remove(hidden.find('ClipTrackItem/IsMuted'))
                    else:
                        chain=objects[ref(hidden.find(CHAIN))]
                        key=next(node for node in root.findall('VideoFilterComponent') if node.findtext('MatchName')=='AE.ADBE Ultra Key')
                        ET.SubElement(chain.find('ComponentChain/Components'),'Component',Index='0',ObjectRef=key.get('ObjectID'))
                write_project(path,root)
                with self.assertRaises(ValueError):
                    verify_unframed_presenters(path,lesson,plan,fps=30)

    def test_missing_or_invalid_key_color_is_rejected_early(self):
        for color in (None,'green','#00ff00'):
            with self.subTest(color=color),self.assertRaisesRegex(ValueError,'请先确认本课原片'):
                serialized_key_color(color)
        scenes=[{'id':f'S{i}','plan':{'mode':'layered','scene':{'start':i-1,'end':i},
                 'layers':[{'id':f'P{i}','kind':'person','x':0,'y':0,'w':640,'h':720,
                            'opacity':1,'keying':{'color':'0x12AB34'}}]}}
                for i in (1,2)]
        lesson={'scenes':scenes,'duration':2}
        nested={'source':{'width':64,'height':36},'lecturer':'lecturer','register':lambda *_:None}
        def clip(file_id,name,start,duration,source=0):
            return {'fileId':file_id,'name':name,'start':round(start*30),'end':round((start+duration)*30),
                    'in':round(source*30),'out':round((source+duration)*30)}
        def build():
            return layered_video_tracks(None,{},lesson,self.folder,lambda *_:None,0,
                                        lambda *_:None,clip,nested=nested,offline_native=True,fps=30)
        with patch('production_nle.layered_art',return_value={}),\
             patch('production_animation_cases.animated_targets',return_value=set()),\
             patch('production_premiere_timeline.board_tracks',return_value=[]):
            track=build()[0]
            self.assertEqual(len(track['clips']),1)
            self.assertEqual(len(track['clips'][0]['presenter_segments']),2)
            scenes[1]['plan']['layers'][0]['keying']['color']='0xABCDEF'
            self.assertEqual(len(build()[0]['clips']),2)
            scenes[1]['plan']['layers'][0]['opacity']=0
            hidden=build()[0]['clips'][-1]
            self.assertFalse(hidden['enabled'])
            self.assertNotIn('offline_key_color',hidden)
            scenes[0]['plan']['layers'][0]['keying']={'color':'green'}
            with self.assertRaisesRegex(ValueError,'请先确认本课原片'):
                build()

    def test_produce_offline_unframed_presenter(self):
        lesson,plan=self.presenter_case()
        project={'id':'fixture','style_version':1,'output':{'fps':30,'fps_confirmed':True},
                 'shared':{'sample_project':{'path':str(self.donor),'fingerprint':fingerprint(self.donor)}}}
        service=SimpleNamespace(store=SimpleNamespace(owned_path=lambda _id,path:Path(path)),jobs=lambda:[])
        work=self.folder/'output'
        work.mkdir()
        with patch('production_animation_cases.resolve_plan',return_value=(None,{})),\
             patch('production_premiere.build_timeline',return_value=(work,plan)),\
             patch('production_premiere_compatibility.inspect',return_value={'status':'ok','templates':{}}):
            artifact=produce_offline(service,project,lesson,work,lambda *_:None)
        report=json.loads(Path(artifact['structure_report']['path']).read_text(encoding='utf-8'))
        self.assertEqual(len(report['unframed_presenters']),1)
        self.assertEqual(report['unframed_presenters'][0]['key']['color'],'0x12AB34')
        self.assertTrue(Path(artifact['path']).is_file())

    def test_produce_offline_attaches_movie_when_prepared_media_exists(self):
        lesson,plan=self.presenter_case()
        source=Path(plan['files'][0]['path'])
        lesson['assets']={'main_video':{'path':str(source)}}
        lesson['selected_audio']={'path':str(self.source('voice.wav'))}
        lesson['kept_spans']=[{'source_start':0,'output_start':0,'output_end':3}]
        lesson['design_approval']={'signature':current_design_signature(lesson)}
        project={'id':'fixture','style_version':1,'output':{'fps':30,'fps_confirmed':True},
                 'shared':{'sample_project':{'path':str(self.donor),'fingerprint':fingerprint(self.donor)}}}
        service=SimpleNamespace(store=SimpleNamespace(owned_path=lambda _id,path:Path(path)),jobs=lambda:[])
        work=self.folder/'with-movie'
        work.mkdir()
        (work/'图层').mkdir()
        expected={'path':str(work/'课节-V1.mp4'),'sha256':'abc','duration':3.0}
        with patch('production_animation_cases.resolve_plan',return_value=(None,{})),\
             patch('production_premiere.build_timeline',return_value=(work,plan)),\
             patch('production_premiere_compatibility.inspect',return_value={'status':'ok','templates':{}}),\
             patch('production_offline_movie.render_offline_movie',return_value=expected) as renderer:
            artifact=produce_offline(service,project,lesson,work,lambda *_:None)
        renderer.assert_called_once()
        self.assertEqual(artifact['movie'],expected)
        report=json.loads(Path(artifact['structure_report']['path']).read_text(encoding='utf-8'))
        self.assertEqual(report['movie'],expected)

    def test_produce_without_animation_plan_writes_sample_edges_on_all_groups(self):
        from production_premiere_layers import MOTION_TEMPLATE

        lesson,plan=self.presenter_case()
        source=self.source('board.mp4')
        layer_defs=[
            {'id':'side','kind':'image','source':'side','path':str(source),'x':0,'y':0,'w':600,'h':900,'opacity':1},
            {'id':'graphic','kind':'rect','x':100,'y':100,'w':200,'h':80,'color':'#ffffff','opacity':1},
            {'id':'picture','kind':'image','source':'illustration','path':str(source),'x':200,'y':200,'w':200,'h':200,'opacity':1},
            {'id':'bar','kind':'image','source':'namebar','path':str(source),'x':200,'y':900,'w':300,'h':60,'opacity':1},
        ]
        lesson['scenes'][0]['plan']['layers'].extend(layer_defs)
        lesson['design_approval']={'signature':current_design_signature(lesson)}
        for layer in layer_defs:
            key=layer['id']
            plan['files'].append({'id':key,'name':source.name,'path':str(source),'durationFrames':90,
                                  'video':{'w':64,'h':36,'fps':30}})
            row={'fileId':key,'name':'S1 '+key,'start':0,'end':90,'in':0,'out':90,
                 'scene_id':'S1','layer_id':key}
            if key=='side':
                row.pop('scene_id');row.pop('layer_id');row['board_role']='side'
            plan['video'].append({'name':key,'clips':[row]})
        donor_root=read_project(MOTION_TEMPLATE)
        donors=index(donor_root)
        edges={(group,edge):(donors[donor_root.get('overlay_'+edge)],8)
               for group in ('graphic','side','namebar') for edge in ('head','tail')}
        project={'id':'fixture','style_version':1,'output':{'fps':30,'fps_confirmed':True},
                 'shared':{'sample_project':{'path':str(self.donor),'fingerprint':fingerprint(self.donor)}}}
        service=SimpleNamespace(store=SimpleNamespace(owned_path=lambda _id,path:Path(path)),jobs=lambda:[])
        work=self.folder/'edges-output';work.mkdir()
        with patch('production_animation_cases.resolve_plan',return_value=(None,{})),\
             patch('production_premiere.build_timeline',return_value=(work,plan)),\
             patch('production_premiere_compatibility.inspect',return_value={'status':'ok','templates':{}}),\
             patch('production_premiere_layers.sample_motion',return_value=(donors,edges,[])):
            artifact=produce_offline(service,project,lesson,work,lambda *_:None)
        report=json.loads(Path(artifact['structure_report']['path']).read_text(encoding='utf-8'))
        self.assertGreater(report['sample_transitions']+report['borrowed_transitions'],0)
        groups={row['group'] for row in report['transition_evidence']}
        self.assertTrue({'graphic','side','picture','namebar'}<=groups)
        self.assertTrue(any(row['group']=='picture' and row['source']=='fallback'
                            for row in report['transition_evidence']))

    def test_offline_samples_median_and_writes_keying_report(self):
        lesson,plan=self.presenter_case()
        layer=lesson['scenes'][0]['plan']['layers'][0]
        del layer['keying']
        lesson['assets']={'main_video':{'path':plan['files'][0]['path']}}
        lesson['design_approval']={'signature':current_design_signature(lesson)}
        expected_color='0x12A220'
        presenter=plan['video'][0]['clips'][0]
        presenter['offline_key_color']=expected_color
        presenter['presenter_segments'][0]['color']=expected_color
        project={'id':'fixture','style_version':1,'output':{'fps':30,'fps_confirmed':True},
                 'shared':{'sample_project':{'path':str(self.donor),'fingerprint':fingerprint(self.donor)}}}
        service=SimpleNamespace(store=SimpleNamespace(owned_path=lambda _id,path:Path(path)),jobs=lambda:[])
        work=self.folder/'sampled-output'
        work.mkdir()
        samples={'0.36':'0x10A020','1.5':'0xF0A421','2.55':'0x12A220'}
        def sample(path,second,folder):
            self.assertEqual(Path(path),Path(lesson['assets']['main_video']['path']))
            self.assertEqual(folder,work/'keying-sample')
            return {'color':samples[str(second)]}
        with patch('production_media.probe',return_value={'duration':3}),\
             patch('production_layered_design.preview_keying_fallback',side_effect=sample) as fallback:
            keying=offline_presenter_keying(project,lesson,work,lambda *_:None)
            self.assertEqual(keying['color'],expected_color)
            self.assertEqual(keying['sample_seconds'],[.36,1.5,2.55])
            self.assertEqual(keying['source'],'main_video_sample')
            self.assertEqual(len(fallback.call_args_list),3)
            with patch('production_animation_cases.resolve_plan',return_value=(None,{})),\
                 patch('production_premiere.build_timeline',return_value=(work,plan)) as builder,\
                 patch('production_premiere_compatibility.inspect',return_value={'status':'ok','templates':{}}):
                artifact=produce_offline(service,project,lesson,work,lambda *_:None)
        passed_lesson=builder.call_args.args[2]
        self.assertEqual(passed_lesson['_premiere_keying'],keying)
        self.assertNotIn('_premiere_keying',lesson)
        report=json.loads(Path(artifact['structure_report']['path']).read_text(encoding='utf-8'))
        self.assertEqual(report['offline_keying'],keying)
        self.assertEqual(report['unframed_presenters'][0]['key']['color'],expected_color)
        self.assertTrue(Path(artifact['path']).is_file())

    def test_offline_keeps_confirmed_or_explicit_keying(self):
        lesson,plan=self.presenter_case()
        layer=lesson['scenes'][0]['plan']['layers'][0]
        main=plan['files'][0]['path']
        lesson['assets']={'main_video':{'path':main}}
        with patch('production_media.probe') as probe,\
             patch('production_layered_design.preview_keying_fallback') as fallback:
            del layer['keying']
            lesson['keying']={'color':'0x123456'}
            self.assertIsNone(offline_presenter_keying({},lesson,self.folder,lambda *_:None))
            del lesson['keying']
            layer['keying']={'color':'green'}
            self.assertIsNone(offline_presenter_keying({},lesson,self.folder,lambda *_:None))
            del layer['keying']
            layer['frame']={'crop':[0,0,64,36]}
            layer['frame_keying']={'color':'green'}
            self.assertIsNone(offline_presenter_keying({},lesson,self.folder,lambda *_:None))
            probe.assert_not_called()
            fallback.assert_not_called()

    def test_offline_missing_main_does_not_invent_key_color(self):
        lesson,_=self.presenter_case()
        del lesson['scenes'][0]['plan']['layers'][0]['keying']
        with patch('production_media.probe') as probe,\
             patch('production_layered_design.preview_keying_fallback') as fallback:
            self.assertIsNone(offline_presenter_keying({},lesson,self.folder,lambda *_:None))
            probe.assert_not_called()
            fallback.assert_not_called()
        with self.assertRaisesRegex(ValueError,'请先确认本课原片'):
            serialized_key_color(None)

    def test_25_fps_body_offset_and_absolute_segment_frames(self):
        lesson,plan=self.presenter_case()
        plan['rate']['fps']=25
        plan['bodyOffset']=75
        scene=lesson['scenes'][0]['plan']['scene']
        scene.update(start=.02,end=1.02)
        lesson['duration']=1.02
        lesson['design_approval']={'signature':current_design_signature(lesson)}
        clip=plan['video'][0]['clips'][0]
        clip.update({'start':round((3+.02)*25),'end':round((3+1.02)*25),
                     'in':0,'out':24})
        clip['presenter_segments'][0].update({'start':clip['start'],'end':clip['end'],'in':0,'out':24})
        plan['video'][0]['clips'][1].update({'start':clip['end'],'end':clip['end']+1,'in':24,'out':25})
        plan['durationFrames']=clip['end']+1
        plan['nestedSequences'][0]['video'][0]['clips'][0].update({'end':90,'out':90})
        project={'id':'fixture','style_version':1,'output':{'fps':25,'fps_confirmed':True},
                 'shared':{'sample_project':{'path':str(self.donor),'fingerprint':fingerprint(self.donor)}}}
        service=SimpleNamespace(store=SimpleNamespace(owned_path=lambda _id,path:Path(path)),jobs=lambda:[])
        work=self.folder/'offset-output'
        work.mkdir()
        with patch('production_animation_cases.resolve_plan',return_value=(None,{})),\
             patch('production_premiere.build_timeline',return_value=(work,plan)),\
             patch('production_premiere_compatibility.inspect',return_value={'status':'ok','templates':{}}):
            artifact=produce_offline(service,project,lesson,work,lambda *_:None)
        path=Path(artifact['path'])
        self.assertEqual(len(verify_unframed_presenters(path,lesson,plan,fps=25)),1)
        shifted=plan['video'][0]['clips'][0]
        original_start=shifted['start']
        original_end=shifted['end']
        shifted['start']+=1
        shifted['end']+=1
        shifted['presenter_segments'][0]['start']+=1
        shifted['presenter_segments'][0]['end']+=1
        root=read_project(path)
        clip=next(node for node in root.findall('VideoClipTrackItem')
                  if node.findtext('ClipTrackItem/TrackItem/Start')==str(original_start*frame_ticks(25))
                  and node.findtext('ClipTrackItem/TrackItem/End')==str(original_end*frame_ticks(25)))
        clip.find('ClipTrackItem/TrackItem/Start').text=str(shifted['start']*frame_ticks(25))
        clip.find('ClipTrackItem/TrackItem/End').text=str(shifted['end']*frame_ticks(25))
        write_project(path,root)
        with self.assertRaisesRegex(ValueError,'分镜片段覆盖'):
            verify_unframed_presenters(path,lesson,plan,fps=25)

    def test_mixed_unframed_and_framed_presenters_read_back(self):
        lesson,plan=self.presenter_case()
        lesson['scenes'][0]['plan']['scene']['end']=1.5
        framed={'id':'P2','kind':'person','x':100,'y':100,'w':800,'h':600,'opacity':1,
                'keying':{'color':'0x12AB34'},
                'frame':{'shape':'rect','stroke_width':0,'stroke':'#000000','fill':'#FFFFFF'}}
        lesson['scenes'].append({'id':'S2','plan':{'mode':'layered','scene':{'start':1.5,'end':3},'layers':[framed]}})
        lesson['design_approval']={'signature':current_design_signature(lesson)}
        unframed_row=plan['video'][0]['clips'][0]
        unframed_row['end']=45
        unframed_row['out']=45
        unframed_row['presenter_segments'][0].update({'end':45,'out':45})
        plan['video'][0]['clips'].pop()
        framed_row={'fileId':'presenter-S2','name':'S2 讲师','start':45,'end':90,'in':0,'out':45,
                    'sequenceId':'presenter-S2','presenter':True,'frame_binding':['S2','P2'],
                    'native_mask':frame_geometry(framed)['mask'],'frame_keying':{'color':'0x12AB34'}}
        backing={'fileId':'lecturer-rough','name':'S2 底框','start':45,'end':90,'in':0,'out':45,
                 'native_frame_backing':True,'frame_binding':['S2','P2']}
        plan['video']=[{'name':'底框','clips':[backing]},
                       {'name':'讲师','clips':[unframed_row,framed_row]}]
        plan['nestedSequences'].append({'id':'presenter-S2','name':'S2 讲师取景','width':1920,'height':1080,
                                        'durationFrames':90,'video':[{'name':'取景','clips':[
                                            {'fileId':'original','name':'S2 原片','start':0,'end':45,'in':45,'out':90,
                                             'motion':{'center':{'h':0,'v':0},'scale':70},
                                             'offline_key_color':'0x12AB34'}]}],
                                        'audio':[],'markers':[]})
        project={'id':'fixture','style_version':1,'output':{'fps':30,'fps_confirmed':True},
                 'shared':{'sample_project':{'path':str(self.donor),'fingerprint':fingerprint(self.donor)}}}
        service=SimpleNamespace(store=SimpleNamespace(owned_path=lambda _id,path:Path(path)),jobs=lambda:[])
        work=self.folder/'mixed-output'
        work.mkdir()
        with patch('production_animation_cases.resolve_plan',return_value=(None,{})),\
             patch('production_premiere.build_timeline',return_value=(work,plan)),\
             patch('production_premiere_compatibility.inspect',return_value={'status':'ok','templates':{}}):
            artifact=produce_offline(service,project,lesson,work,lambda *_:None)
        report=json.loads(Path(artifact['structure_report']['path']).read_text(encoding='utf-8'))
        self.assertEqual(len(report['unframed_presenters']),1)
        self.assertEqual(len(report['presenter_frames']),1)
        self.assertEqual(len(verify_unframed_presenters(artifact['path'],lesson,plan,fps=30)),1)

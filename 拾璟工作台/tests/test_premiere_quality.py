import base64
import copy
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from production_premiere import seam_score
from production_premiere_layers import (
    CHAIN, FRAME, Graphics, MOTION_TEMPLATE, SHAPE_TEMPLATE, TEMPLATE, YELLOW_LABEL,
    bind_shape_cues, compatible_sample_edge, cue_layers, index, label_image, media_clip, motion_edges,
    read_project, ref, reveal_offset_frames,
)


class UploadedSampleTests(unittest.TestCase):
    def test_transparent_board_repeats_only_the_stable_interval(self):
        import numpy as np
        from production_premiere_timeline import visible_board_range

        coverage=np.array([0,25,151,203,225,225,225,225,225,225,190,50])
        self.assertEqual(visible_board_range(coverage,36),(9,30))
        self.assertEqual(visible_board_range(np.array([120]*12),35),(0,35))

    def test_keying_review_uses_the_actual_frame_inside_the_board_nest(self):
        from production_premiere import background_at

        timeline={'video':[{'clips':[{'board_role':'background','start':100,'end':500,'in':0,'sequenceId':'board'}]}],
                  'nestedSequences':[{'id':'board','video':[{'clips':[{'start':0,'end':180,'in':9,'fileId':'bg'},
                                                                     {'start':180,'end':400,'in':9,'fileId':'bg'}]}]}],
                  'files':[{'id':'bg','path':'plate.mov'}]}
        self.assertEqual(background_at(timeline,284),('plate.mov',13/30))
        self.assertIsNone(background_at(timeline,80))

    def test_video_namebar_is_placed_near_the_end_of_the_closing_scene(self):
        from production_nle import layered_video_tracks
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            work=Path(folder)
            layers=[{'id':1,'kind':'person','x':0,'y':0,'w':1920,'h':1080},
                    {'id':2,'kind':'image','source':'namebar','moving_asset':{'once':True}}]
            scenes=[{'id':str(i),'plan':{'mode':'layered','layers':layers,'scene':{'start':i*15,'end':(i+1)*15}}}
                    for i in range(2)]
            lesson={'scenes':scenes,'kept_spans':[{'output_start':0,'output_end':30,'source_start':0}]}
            def clip(key,name,at,length,*args):
                return {'name':name,'start':at,'end':at+length}
            with patch('production_nle.unkeyed_source',return_value=work/'person.mp4'),patch(
                    'production_nle.probe',return_value={'streams':[{'codec_type':'video','width':1920,'height':1080}]}),patch(
                    'production_nle.layered_art',return_value={}),patch(
                    'production_nle.motion_packaging',return_value=(work/'namebar.mov',5,True)):
                tracks=layered_video_tracks(None,{},lesson,work,lambda *args:None,0,
                                            lambda path,**opts:str(path),clip)
        bars=[clip for track in tracks for clip in track['clips'] if 'namebar' in clip['name']]
        self.assertEqual([(row['start'],row['end']) for row in bars],[(0,5),(25,30)])

    def test_production_transition_is_separate_and_used_only_at_visual_changes(self):
        from production_background_variants import add
        from production_nle import production_transition_track
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            work=Path(folder)
            transition=work/'普通转场.png'
            Image.new('RGBA',(60,32),'white').save(transition)
            project={'id':'test','shared':{}}
            add(project,'transition',[str(transition)],'test')
            lesson={'scenes':[{'id':str(i),'plan':{'visual_mode':mode,'scene':{'start':i*10,'end':(i+1)*10}}}
                              for i,mode in enumerate(['full','full','presenter','side'])]}
            captured=[]
            def media(path,**kwargs):
                captured.append(path)
                return str(path)
            def clip(key,name,at,length):
                return {'fileId':key,'name':name,'start':at,'length':length}
            track=production_transition_track(None,project,lesson,work,2,media,clip)
            self.assertEqual(track['name'],'出片转场素材')
            self.assertEqual(len(track['clips']),2)
            self.assertEqual([r['start'] for r in track['clips']],[21.7,31.7])
            self.assertTrue(all(r['production_transition'] for r in track['clips']))
            self.assertEqual(len(captured),1)

    def test_reads_side_and_namebar_transitions_from_sample_project(self):
        from xml.etree import ElementTree as ET
        from production_premiere_layers import SECOND, inspect_sample_motion, write_project

        frame_ticks = SECOND // 25
        root = ET.fromstring(f"""<PremiereData>
          <Sequence ObjectUID="fixture-sequence"><TrackGroups><TrackGroup>
            <Second ObjectRef="11" />
          </TrackGroup></TrackGroups></Sequence>
          <VideoTrackGroup ObjectID="11"><TrackGroup><FrameRate>{frame_ticks}</FrameRate>
            <Tracks><Track ObjectRef="12" Index="3" /></Tracks>
          </TrackGroup></VideoTrackGroup>
          <VideoClipTrack ObjectID="12"><ClipTrack>
            <ClipItems><TrackItems /></ClipItems>
          </ClipTrack></VideoClipTrack>
        </PremiereData>""")
        links = root.find('VideoClipTrack/ClipTrack/ClipItems/TrackItems')
        cases = [('侧板.mov', 'head', 7), ('人名条.mov', 'tail', 17), ('孤立.mov', 'head', 8)]
        for i, (name, edge, frames) in enumerate(cases):
            clip_id, sub_id, transition_id = str(100+i), str(200+i), str(300+i)
            if i < 2:
                ET.SubElement(links, 'TrackItem', ObjectRef=clip_id, Index=str(i))
            item = ET.SubElement(root, 'VideoClipTrackItem', ObjectID=clip_id)
            info = ET.SubElement(item, 'ClipTrackItem')
            sub = ET.SubElement(root, 'SubClip', ObjectID=sub_id)
            ET.SubElement(sub, 'Name').text = name
            ET.SubElement(info, 'SubClip', ObjectRef=sub_id)
            ET.SubElement(info, 'HeadTransition' if edge=='head' else 'TailTransition',
                          ObjectRef=transition_id)
            transition = ET.SubElement(root, 'VideoTransitionTrackItem', ObjectID=transition_id)
            details = ET.SubElement(transition, 'TransitionTrackItem')
            ET.SubElement(details, 'HasIncomingClip').text = 'true' if edge=='head' else 'false'
            ET.SubElement(details, 'HasOutgoingClip').text = 'true' if edge=='tail' else 'false'
            ET.SubElement(details, 'MatchName').text = 'Fixture.Wipe'
            timing = ET.SubElement(details, 'TrackItem')
            ET.SubElement(timing, 'Start').text = '0'
            ET.SubElement(timing, 'End').text = str(frames * frame_ticks)
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            path=Path(folder)/'sample.prproj'
            write_project(path,root)
            result=inspect_sample_motion(path)
        self.assertEqual([(r['material'], r['edge']) for r in result], [(name, edge) for name, edge, _ in cases])
        self.assertEqual([r['effect'] for r in result], ['Fixture.Wipe'] * 3)
        self.assertEqual([r['frames'] for r in result], [7, 17, None])
        self.assertEqual([r['output_frames'] for r in result], [8, 20, 10])
        self.assertEqual([r['sequence'] for r in result], ['fixture-sequence', 'fixture-sequence', None])
        self.assertEqual([r['track_index'] for r in result], ['3', '3', None])
        self.assertEqual([r['selected'] for r in result], [True, True, False])
from production_store import current_design_signature, scene_signature
from production_workflow import lesson_stage


def lesson_fixture():
    scene = {'id':'first','plan':{'mode':'layered','scene':{'start':0,'end':10},'layers':[]}}
    lesson = {'stage':'design_review','input_version':1,'layered_design':{'id':'draft'},
              'scenes':[scene],'artifacts':[]}
    return lesson, scene


class PremiereQualityTests(unittest.TestCase):
    def test_sample_wipe_pairs_missing_graphic_exit_and_finishes_before_speech(self):
        from xml.etree import ElementTree as ET
        head=ET.fromstring('<VideoTransitionTrackItem><MatchName>sample.wipe</MatchName></VideoTransitionTrackItem>')
        tail=ET.fromstring('<VideoTransitionTrackItem><MatchName>sample.wipe</MatchName></VideoTransitionTrackItem>')
        edges={('graphic','head'):(head,30),('picture','tail'):(tail,30)}
        self.assertIs(compatible_sample_edge(edges,'graphic','tail')[0],tail)
        self.assertEqual(reveal_offset_frames(90,edges[('graphic','head')]),60)
        tail.find('MatchName').text='different.wipe'
        self.assertIsNone(compatible_sample_edge(edges,'graphic','tail'))

    def test_picture_borrows_graphic_only_without_picture_observations(self):
        from xml.etree import ElementTree as ET
        item=ET.fromstring('<VideoTransitionTrackItem><MatchName>sample.wipe</MatchName></VideoTransitionTrackItem>')
        edges={('graphic','head'):(item,12),('graphic','tail'):(item,12)}
        self.assertIs(compatible_sample_edge(edges,'picture','head')[0],item)
        edges[('picture','head')]=(item,8)
        self.assertIsNone(compatible_sample_edge(edges,'picture','tail'))

    def test_stage_reflects_current_design_and_published_asset(self):
        lesson, scene = lesson_fixture()
        project = {'style_version':1,'output':{}}
        self.assertEqual(lesson_stage(project,lesson),'design_review')
        scene['approval'] = scene_signature(scene)
        self.assertEqual(lesson_stage(project,lesson),'confirm_design')
        signature = current_design_signature(lesson)
        lesson['design_approval'] = {'signature':signature}
        self.assertEqual(lesson_stage(project,lesson),'premiere')
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            video=Path(folder)/'成片.mp4'
            video.touch()
            lesson['artifacts'].append({'kind':'premiere_video','design_signature':signature,'path':str(video)})
            self.assertEqual(lesson_stage(project,lesson),'completed')

    def test_caption_and_manual_reveal_share_the_scene_timebase(self):
        lesson, scene = lesson_fixture()
        lesson['words'] = [{'start':2,'end':2.5,'text':'试验设备'}]
        scene['plan']['layers'] = [
            {'id':1,'kind':'image','source':'full'},
            {'id':2,'kind':'text','role':'label','text':'试验设备','x':500,'y':700,'w':400},
            {'id':3,'kind':'image','source':'ppt:1:1','x':500,'y':300,'w':400,'h':365},
            {'id':4,'kind':'text','role':'body','text':'另一项','reveal_at':3.5},
        ]
        with patch('rule_execution.anchor_layout_nodes',return_value={'items':[
            {'point_id':2,'reveal_at':2,'status':'lexically_anchored'}]}):
            result=cue_layers(lesson)['first']
        self.assertNotIn(1,result)
        self.assertEqual(result,{2:(60,'lexically_anchored'),3:(60,'caption'),4:(105,'explicit')})

    def test_full_size_seam_compares_against_background(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            clean=Path(folder)/'clean.png'
            rendered=Path(folder)/'rendered.png'
            bg=Image.new('RGB',(1920,1080),(120,120,120))
            draw=ImageDraw.Draw(bg)
            draw.rectangle((400,0,405,1080),fill=(180,180,180))
            bg.save(clean)
            bg.save(rendered)
            self.assertEqual(seam_score(rendered,clean,400),0)
            draw.rectangle((910,864,1919,1048),fill=(130,130,130))
            bg.save(rendered)
            self.assertGreaterEqual(seam_score(rendered,clean,910),5)

    def test_native_template_has_independent_text_and_two_transitions(self):
        template=read_project(TEMPLATE)
        graphics=Graphics(template)
        for edge in ('HeadTransition','TailTransition'):
            self.assertIsNotNone(graphics.donor.find('ClipTrackItem/'+edge))
        components=[graphics.source[r.get('ObjectRef')].findtext('MatchName') for r in graphics.names]
        self.assertEqual(components,['AE.ADBE Graphic Group','AE.ADBE Text','AE.ADBE Text'])

    def test_cards_and_separators_follow_their_own_text(self):
        def layer(id,kind,x,y,w,h,**extra):
            return dict(id=id,kind=kind,x=x,y=y,w=w,h=h,**extra)

        layers=[
            layer(1,'rect',210,280,450,150),
            layer(2,'rect',700,280,450,150),
            layer(3,'text',234,300,46,48),
            layer(4,'text',300,300,330,68),
            layer(5,'text',732,309,400,62),
            layer(6,'rect',232,460,406,3),
            layer(7,'text',230,491,406,56),
            layer(8,'rect',238,584,406,3),
            layer(9,'text',230,610,406,58),
            layer(10,'rect',199,603,5,90),
            layer(11,'rect',0,0,60,40,cue_with=[5]),
            layer(12,'image',0,0,60,40,decoration=True,cue_with=[5]),
            layer(13,'image',700,280,450,150,decoration=True),
        ]
        cues={3:(70,'anchor'),4:(70,'anchor'),5:(132,'anchor'),7:(206,'anchor'),9:(311,'anchor')}
        bind_shape_cues(layers,cues)
        self.assertEqual([cues[k][0] for k in (1,3,4)],[70,70,70])
        self.assertEqual([cues[k][0] for k in (2,5,11,12)],[132,132,132,132])
        self.assertNotIn(13,cues)
        self.assertEqual(cues[6],(206,'following_text'))
        self.assertEqual(cues[8],(311,'following_text'))
        self.assertEqual(cues[10],(311,'following_text'))

    def test_shape_uses_native_path_fill_dimensions_and_own_graphic_source(self):
        root=read_project(TEMPLATE)
        graphics=Graphics(root)
        clip=copy.deepcopy(graphics.donor)
        layer={'kind':'rect','x':216,'y':291,'w':698,'h':172,'color':'#deeffb','opacity':.8}
        graphics.shape(clip,layer,FRAME,91*FRAME)
        objects=index(root)
        chain=objects[ref(clip.find(CHAIN))]
        component=objects[ref(chain.find('.//Component'))]
        self.assertEqual(component.findtext('MatchName'),'AE.ADBE Shape')
        params=[objects[ref(p)] for p in component.findall('Component/Params/Param')]
        appearance=base64.b64decode(params[1].findtext('StartKeyframeValue'))
        self.assertEqual(struct.unpack_from('<ff',appearance,152),(172,698))
        self.assertEqual(appearance[227:230],bytes.fromhex('deeffb'))
        self.assertEqual(float(params[8].findtext('StartKeyframe').split(',')[1]),80)
        part=media_clip(objects,clip)
        self.assertEqual(int(part.findtext('OutPoint'))-int(part.findtext('InPoint')),90*FRAME)
        self.assertIsNone(part.find('Node/Properties/asl.clip.label.name'))
        self.assertTrue(SHAPE_TEMPLATE.is_file())

    def test_rounded_shape_has_editable_radius_and_curved_handles(self):
        from sample_pr_graphics import shape_appearance,shape_path

        root=read_project(TEMPLATE)
        graphics=Graphics(root)
        clip=copy.deepcopy(graphics.donor)
        layer={'kind':'rect','x':216,'y':291,'w':280,'h':92,'radius':60,'color':'#2f6590','opacity':.75}
        component_id=graphics.shape(clip,layer,0,60*FRAME)
        objects=index(root)
        component=objects[component_id]
        self.assertEqual(component.findtext('MatchName'),'AE.ADBE Shape')
        params=[objects[ref(p)] for p in component.findall('Component/Params/Param')]
        path=shape_path(base64.b64decode(params[0].findtext('StartKeyframeValue')))
        self.assertTrue(path['closed'])
        self.assertEqual(len(path['vertices']),8)
        self.assertEqual(path['vertices'][0]['point'],[0,46])
        self.assertGreater(path['vertices'][0]['handles'][0][1],46)
        appearance=shape_appearance(base64.b64decode(params[1].findtext('StartKeyframeValue')))
        self.assertEqual(appearance['corner_radii'],[60,60,60,60])
        self.assertEqual(appearance['fill_color'],'#2F6590')

    def test_image_label_is_timeline_only_and_preserves_other_properties(self):
        from xml.etree import ElementTree as ET

        clip=ET.fromstring('<Clip><Node><Properties><other>1</other>'
                           '<asl.clip.label.color>7</asl.clip.label.color></Properties></Node></Clip>')
        label_image(clip)
        label_image(clip)
        props=clip.find('Node/Properties')
        self.assertEqual(props.findtext('asl.clip.label.name'),YELLOW_LABEL)
        self.assertEqual(len(props.findall('asl.clip.label.name')),1)
        self.assertIsNone(props.find('asl.clip.label.color'))
        self.assertEqual(props.findtext('other'),'1')

    def test_other_visual_layers_get_transitions_without_flashing_a_continuous_plate(self):
        before={'start':0,'end':100,'fileId':'board'}
        current={'start':100,'end':200,'fileId':'board'}
        after={'start':200,'end':300,'fileId':'next'}
        self.assertEqual(motion_edges(before,current,after,{'kind':'image','source':'full'},False),{'tail':'surface'})
        self.assertEqual(motion_edges(before,current,after,{'kind':'text'},False),{'head':'overlay','tail':'overlay'})
        self.assertEqual(motion_edges(None,after,None,{'kind':'image','source':'ppt:1:0'},False),{'head':'overlay','tail':'overlay'})
        self.assertEqual(motion_edges(None,before,None,None,True),{'head':'program','tail':'surface'})

    def test_host_authored_transition_templates_have_both_single_sided_edges(self):
        template=read_project(MOTION_TEMPLATE)
        items={e.get('ObjectID'):e for e in template}
        for kind in ('overlay','surface','program'):
            for edge in ('head','tail'):
                rule=items[template.get(f'{kind}_{edge}')].find('TransitionTrackItem')
                self.assertEqual(rule.findtext('HasIncomingClip'),str(edge=='head').lower())
                self.assertEqual(rule.findtext('HasOutgoingClip'),str(edge=='tail').lower())

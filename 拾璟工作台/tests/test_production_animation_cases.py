from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET

from core import ROOT
from decision_engine import digest
from production_animation_cases import (MOVEMENT, apply_case, current_plan, extract, output_duration_frames,
                                        preflight, prepare_plan, ticks, verify_application)
from production_premiere_layers import FRAME, Graphics, index, write_project


class AnimationCasesTest(unittest.TestCase):
    def lesson(self):
        return {'scenes':[{'id':'scene','plan':{'mode':'layered','scene':{'start':0,'end':5},
                                               'layers':[{'id':'graphic','kind':'text'}]}}]}

    def intents(self):
        return [{'scene_id':'scene','layer_id':'graphic','phase':'entry','source':'sample_case',
                 'role':'graphic','layout':'full','trigger':'同屏分项逐入'},
                {'scene_id':'scene','layer_id':'graphic','phase':'exit','source':'fallback','reason':'批准保留直接剪切'}]

    def sample_keys(self):
        return [{'ticks':ticks(i),'value':value,'interpolation_code':'0','curve_fields':['0','0']}
                for i,value in ((2,'0.1:0.5'),(3,'0.15:0.5'))]

    def study(self):
        loc={'sequence_id':'seq','track':'V1','object_id':'clip'}
        motion={'match_name':MOVEMENT,'display_name':'运动','instance_name':None,'intrinsic':True,
                'parameters':[{'id':'param','parameter_id':'1','keyframes':self.sample_keys()}]}
        shadow={'match_name':'AE.ADBE Drop Shadow','display_name':'投影','instance_name':None,
                'intrinsic':False,'parameters':[]}
        text={'match_name':'AE.ADBE Text','display_name':'文本','instance_name':None,'intrinsic':False,'parameters':[]}
        key={'location':loc,'component_id':'motion','match_name':MOVEMENT,'media_in_seconds':2.0,
             'span':[5.0,9.0],'parameters':motion['parameters']}
        track={'source_ref':{**loc,'object_id':'transition'},'id':'transition','name':'真实转场样式',
               'match_name':'ADBE Push','owners':[{'edge':'head','object_id':'clip'}],
               'phase':'entry','span':[5.0,6.0]}
        analysis={'sequences':[{'id':'seq','name':'主序列','fps':25.0,
                               'layers':[{'id':'clip','track':'V1','span':[5.0,9.0],'source_ref':loc,'name':'图形',
                                          'components':['motion','shadow','text']}]}],
                  'components':{'motion':motion,'shadow':shadow,'text':text},'dependencies':[],
                  'instances':{'transitions':[track],'keyframed_components':[key],
                               'effect_with_keys_candidates':[{'location':loc,'attached_effects':['shadow']}]}}
        sample={'sample_id':'sample','video_sha256':'video-fingerprint','project_sha256':'pr-fingerprint',
                'project_file':'donor.prproj','sequence_uid':'seq'}
        return extract(analysis,sample)

    def approved(self):
        row=next(row for row in self.study()['cases'].values() if row['kind']=='effect_and_keyframes')
        row['status']='approved'
        row['context'].update(layout='full',trigger='同屏分项逐入')
        return row

    def test_preserves_structural_mechanisms_and_source_time(self):
        result=self.study()
        by_kind={row['kind']:row for row in result['cases'].values()}
        self.assertEqual(set(by_kind),{'track_transition','keyframes','effect_and_keyframes'})
        combination=by_kind['effect_and_keyframes']
        self.assertEqual(combination['span_seconds'],[5,6])
        self.assertEqual(combination['payload']['timing']['local_ticks'],[0,ticks(1)])
        self.assertEqual(combination['payload']['attached_effect']['object_id'],'shadow')
        self.assertEqual(by_kind['track_transition']['payload']['id'],'transition')
        self.assertEqual(output_duration_frames(ticks(1)),30)

    def test_approved_intents_and_explicit_static_fallback(self):
        case=self.approved()
        lesson=self.lesson()
        selected=prepare_plan(lesson,self.intents(),{case['id']:case})
        self.assertFalse(selected['issues'])
        self.assertEqual([r['source'] for r in selected['entries']],['sample_case','fallback'])
        self.assertEqual(selected['entries'][0]['case_token'],digest(case))
        ambiguous={case['id']:case,'another':{**case,'id':'another'}}
        self.assertTrue(prepare_plan(lesson,self.intents(),ambiguous)['issues'])
        intents=self.intents()
        intents[0]['layout']='side'
        self.assertIn('没有匹配',prepare_plan(lesson,intents,{case['id']:case})['issues'][0]['reason'])
        lesson['animation_plan']=selected
        lesson['scenes'][0]['plan']['layers'][0]['x']=100
        with self.assertRaisesRegex(ValueError,'设计版本已变化'):
            current_plan(lesson)

    def test_host_check_requires_correct_kind_and_reports_unknown(self):
        case=self.approved()
        plan=prepare_plan(self.lesson(),self.intents(),{case['id']:case})
        for catalog,expected in (({},'unknown'),({'complete':True,'names':['ADBE Push']},'missing'),
                                 ({'complete':True,'names':['AE.ADBE Drop Shadow']},'installed')):
            result=preflight(plan,{case['id']:case},{'status':'fixture','catalogs':{'layer':catalog}})
            self.assertEqual(result['dependencies'][0]['status'],expected)
            self.assertEqual(bool(result['blocked']),expected!='installed')
            self.assertEqual(result['dependencies'][0]['layer_id'],'graphic')

    def test_native_static_effect_and_rebased_position_roundtrip(self):
        root=ET.fromstring('''<PremiereData>
          <VideoClipTrackItem ObjectID="1"><ClipTrackItem><ComponentOwner><Components ObjectRef="2"/>
          </ComponentOwner><SubClip ObjectRef="3"/></ClipTrackItem></VideoClipTrackItem>
          <VideoComponentChain ObjectID="2"><ComponentChain><Components><Component Index="0" ObjectRef="4"/>
          </Components></ComponentChain></VideoComponentChain>
          <SubClip ObjectID="3"><Clip ObjectRef="5"/></SubClip>
          <VideoFilterComponent ObjectID="4"><Component><Params><Param ObjectRef="6"/></Params></Component>
          <MatchName>AE.ADBE Motion</MatchName></VideoFilterComponent>
          <VideoClip ObjectID="5"><Clip><InPoint>0</InPoint></Clip></VideoClip>
          <PointComponentParam ObjectID="6"><ParameterID>1</ParameterID>
          <StartKeyframe>-91445760000000000,0.25:0.5,0</StartKeyframe></PointComponentParam>
        </PremiereData>''')
        shadow=ET.fromstring('''<VideoFilterComponent ObjectID="shadow"><Component/>
          <MatchName>AE.ADBE Drop Shadow</MatchName></VideoFilterComponent>''')
        case=self.approved()
        action=prepare_plan(self.lesson(),self.intents(),{case['id']:case})['entries'][0]
        cr=Graphics(root)
        output=apply_case(cr,index(root)['1'],action,case,0,150*FRAME,{'donor.prproj':{'shadow':shadow}})
        self.assertEqual(output['effect_objects'][0]['match_name'],'AE.ADBE Drop Shadow')
        keys=output['curves'][0]['keyframes']
        self.assertEqual([r['ticks'] for r in keys],[0,ticks(1)])
        self.assertAlmostEqual(float(keys[-1]['value'].split(':')[0]),.30)
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            path=Path(folder)/'fixture-V1.prproj'
            write_project(path,root)
            application=[{**action,'output_clip':'1','output':output}]
            self.assertEqual(verify_application(path,application)['sample_written'],1)
            root.find('.//Keyframes').text='0,0.7:0.5,0;'
            write_project(path,root)
            with self.assertRaisesRegex(ValueError,'关键帧回读'):
                verify_application(path,application)

    def test_cross_transition_keeps_two_clip_references(self):
        root=ET.fromstring(f'''<PremiereData>
          <VideoClipTrackItem ObjectID="1"><ClipTrackItem><TrackItem><Start>0</Start>
          <End>{ticks(2)}</End></TrackItem></ClipTrackItem></VideoClipTrackItem>
          <VideoClipTrackItem ObjectID="2"><ClipTrackItem><TrackItem><Start>{ticks(2)}</Start>
          <End>{ticks(4)}</End></TrackItem></ClipTrackItem></VideoClipTrackItem>
        </PremiereData>''')
        transition=ET.fromstring('''<VideoTransitionTrackItem ObjectID="30"><TransitionTrackItem>
          <TrackItem><Start>11</Start><End>22</End></TrackItem><Alignment>0</Alignment>
          <MatchName>ADBE Push</MatchName></TransitionTrackItem></VideoTransitionTrackItem>''')
        case={'kind':'track_transition','source':{'project_file':'track.prproj'},'span_seconds':[1.5,2.5],
              'payload':{'id':'30','duration_ticks':ticks(1),'match_name':'ADBE Push',
                         'owners':[{'edge':'head','span':[2,4]}]}}
        action={'source':'sample_case','phase':'cross_clip','frames':30}
        graphics=Graphics(root)
        before,after=(index(root)[key] for key in ('1','2'))
        applied=apply_case(graphics,after,action,case,ticks(2),ticks(4),{'track.prproj':{'30':transition}},previous=before)
        self.assertEqual(applied['start_ticks'],ticks(1.5))
        self.assertEqual(applied['end_ticks'],ticks(2.5))
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            path=Path(folder)/'two-edges-V1.prproj'
            write_project(path,root)
            self.assertEqual(verify_application(path,[{**action,'output':applied,'output_clip':'2'}])['sample_written'],1)
            before.find('ClipTrackItem/TailTransition').set('ObjectRef','not-the-case')
            write_project(path,root)
            with self.assertRaisesRegex(ValueError,'未绑定前一片段'):
                verify_application(path,[{**action,'output':applied,'output_clip':'2'}])

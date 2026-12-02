import base64
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from production_premiere_layers import SECOND, TEMPLATE, SHAPE_TEMPLATE, read_project
from production_visual_profile import adopt_sample_geometry
from project_sample_rules import analyze, check_report_source, current, representative_times
from sample_analysis_report import align_visible_text, save_evidence
from sample_pr_evidence import inspect_project
from sample_pr_graphics import shape_path, text_style
from sample_video_evidence import measured_fields, summarize


class SampleEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / '核验记录')
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.video = self.folder / 'sample.mp4'
        self.video.write_bytes(b'test sample identity')
        self.project = {'name':'测试', 'shared':{'sample':{'path':str(self.video)}}, 'lessons':[], 'regions':{}}

    def project_file(self):
        path = self.folder / 'sample.prproj'
        xml = f'''<PremiereData>
        <Sequence ObjectUID="q"><Name>课</Name><TrackGroups><TrackGroup><Second ObjectRef="1"/></TrackGroup></TrackGroups></Sequence>
        <VideoTrackGroup ObjectID="1"><TrackGroup><FrameRate>{SECOND//25}</FrameRate><Tracks><Track Index="1" ObjectURef="v"/></Tracks></TrackGroup></VideoTrackGroup>
        <VideoClipTrack ObjectUID="v"><ClipTrack><ClipItems><TrackItems><TrackItem ObjectRef="4"/></TrackItems></ClipItems>
        <TransitionItems><TrackItems><TrackItem ObjectRef="8"/></TrackItems></TransitionItems></ClipTrack></VideoClipTrack>
        <VideoClipTrackItem ObjectID="4"><ClipTrackItem><TrackItem><End>{SECOND*10}</End></TrackItem><SubClip ObjectRef="5"/>
        <ComponentOwner><Components ObjectRef="6"/></ComponentOwner></ClipTrackItem></VideoClipTrackItem>
        <SubClip ObjectID="5"><Name>小标题</Name></SubClip>
        <VideoComponentChain ObjectID="6"><ComponentChain><Components><Component ObjectRef="7"/></Components></ComponentChain></VideoComponentChain>
        <VideoFilterComponent ObjectID="7"><MatchName>AE.ADBE Opacity</MatchName><Component><Params><Param ObjectRef="9"/></Params></Component></VideoFilterComponent>
        <VideoTransitionTrackItem ObjectID="8"><TransitionTrackItem><MatchName>AE.AE_Impact_Test</MatchName><TrackItem><End>{SECOND}</End></TrackItem></TransitionTrackItem></VideoTransitionTrackItem>
        <VideoComponentParam ObjectID="9"><Name>不透明度</Name><StartKeyframe>-100,50,0</StartKeyframe><Keyframes>0,20,5,2;{SECOND},100,0,1;</Keyframes></VideoComponentParam>
        <VideoFilterComponent ObjectID="999"><MatchName>UnusedEffect</MatchName></VideoFilterComponent></PremiereData>'''
        path.write_bytes(gzip.compress(xml.encode()))
        self.project['shared']['sample_project'] = {'path':str(path)}
        return path

    def test_sequence_ownership_separates_transition_and_keyframes(self):
        report = inspect_project(self.project_file())
        seq, = report['sequences']
        self.assertEqual((seq['duration'], seq['fps']), (10, 25))
        self.assertEqual(seq['layers'][0]['source_ref']['track'], 'V2')
        self.assertEqual(seq['transitions'][0]['id'], '8')
        self.assertNotIn('999', report['components'])
        p = report['components']['7']['parameters'][0]
        self.assertEqual(p['initial_value'], '50')
        self.assertEqual([(f['media_seconds'], f['value'], f['interpolation_code']) for f in p['keyframes']],
                         [(0, '20', '5'), (1, '100', '0')])
        deps = {d['match_name']:d for d in report['dependencies']}
        self.assertEqual(deps['AE.AE_Impact_Test']['used_as'], ['transition'])
        self.assertEqual(deps['AE.ADBE Opacity']['used_as'], ['layer'])

    def test_binary_graphics_are_read_from_real_template_fields(self):
        def parameter(path, match, name):
            root = read_project(path)
            component = next(c for c in root.findall('VideoFilterComponent') if c.findtext('MatchName') == match)
            for link in component.findall('Component/Params/Param'):
                param = root.find(f"*[@ObjectID='{link.get('ObjectRef')}']")
                if param.findtext('Name') == name:
                    return base64.b64decode(param.findtext('StartKeyframeValue'))
            self.fail(name)
        text = text_style(parameter(TEMPLATE, 'AE.ADBE Text', '源文本'))
        self.assertIn('YouSheBiaoTiHei', text['font_table'])
        self.assertTrue(text['runs'][0]['text'])
        self.assertGreater(text['runs'][0]['size'], 0)
        shape = shape_path(parameter(SHAPE_TEMPLATE, 'AE.ADBE Shape', '路径'))
        self.assertEqual(len(shape['vertices']), 4)
        self.assertTrue(shape['closed'])

    def test_normal_entry_writes_reports_and_rejects_changed_project(self):
        self.project_file()
        frame = {'second':2, 'frame':{'path':'a.png'}}
        obs = {'mode':'side', 'align':'center', 'observation':'讲师与一幅配图', 'image_boxes':[[10,20,400,300]]}
        with patch('production_media.probe',return_value={'duration':10}), \
             patch('project_sample_rules.extract_sample_frames',return_value=[frame]), \
             patch('local_agent.invoke',return_value={'rules':{},'frame_observations':[obs]}):
            report = analyze(self.project,self.folder,lambda *args: None)
        artifact = report['sample_evidence']
        self.assertTrue(Path(artifact['report']).is_file())
        data = json.loads(Path(artifact['details']).read_text('utf-8'))
        self.assertEqual(data['video']['groups']['side']['metrics']['image_width']['median'],400)
        self.assertEqual(data['premiere']['sequences'][0]['layers'][0]['components'], ['7'])
        self.project['sample_design_rules'] = report
        self.assertIs(current(self.project), report)
        self.project['shared'].pop('sample_project')
        self.assertIsNone(current(self.project))
        with self.assertRaisesRegex(ValueError,'样品工程'):
            check_report_source(self.project, report)

    def test_missing_or_unreadable_project_does_not_fabricate_observations(self):
        frames = [{'mode':'presenter','second':1,'observation':'讲师','sampling':'fallback_temporal_sampling'}]
        report = {'frames':frames,'source':{'path':str(self.video)},'method':'测试'}
        for corrupt in (False,True):
            if corrupt:
                self.project_file().write_bytes(b'bad')
            files = save_evidence(self.project,report,3,self.folder)
            data = json.loads(Path(files['details']).read_text('utf-8'))
            self.assertIsNone(data['premiere'])
            self.assertTrue(data['notes'])
            self.assertEqual(data['fallbacks'][0]['source'],'fallback')
            self.assertIn('image_count',data['video']['groups']['presenter']['unobserved'])

    def test_statistics_and_geometry_use_all_frames(self):
        rows = [{'mode':'side','second':s,'body':[v,200,500,200], 'title':{'box':[v,80,500,80],
                 'color':'#123456','align':'left','weight':700},'image_boxes':[]}
                for s,v in [(1,100),(2,300),(3,320)]]
        groups = summarize(rows)
        m = groups['side']['metrics']['body_box']
        self.assertEqual((m['median'][0],m['min'][0],m['max'][0],m['source_seconds']), (300,100,320,[1,2,3]))
        report = {'frames':rows,'generated_at':1,'source':{'path':str(self.video)},
                  'sample_evidence':{'groups':groups,'project_source':None}}
        self.project['sample_design_rules'] = report
        adopt_sample_geometry(self.project,report)
        self.assertEqual(self.project['regions']['side']['x'],300)
        self.assertEqual(self.project['visual_profile']['titles']['side']['x'],300)
        self.assertEqual(measured_fields({'image_boxes':[[2000,0,99,99]]}),{})

    def test_text_alignment_requires_same_text_active_time_and_unique_sequence(self):
        seq = {'fps':25, 'duration':10, 'name':'课', 'layers':[
            {'source_ref':{'track':'V2'}, 'span':[2,4], 'components':['7']}]}
        graph = {'sequences':[seq], 'components':{'7':{'text':{'runs':[{'text':'标题'}]}}}}
        observations = [{'second':1,'observation':'标题'}, {'second':2,'observation':'这时出现标题'},
                        {'second':3,'observation':'另一段文字'}, {'second':4,'observation':'标题'}]
        pairs = align_visible_text(observations,graph,10)
        self.assertEqual([(p['second'],p['component']) for p in pairs], [(2,'7')])
        self.assertEqual(align_visible_text(observations,graph,20),[])
        graph['sequences'].append(seq)
        self.assertEqual(align_visible_text(observations,graph,10),[])

    def test_sampling_uses_both_sides_of_scene_changes(self):
        moments = representative_times([2,5],9)
        self.assertEqual([m[1] for m in moments], [[0,2],[2,5],[5,9]])
        self.assertTrue(all(start<t<end for t,(start,end) in moments))
        self.assertGreater(len(representative_times([],120)), 4)


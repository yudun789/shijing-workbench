"""File-level frame-rate checks using a self-contained Premiere XML donor."""
import copy
import gzip
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image

from core import MEDIA_BIN
from production_media import fingerprint, probe, run
from production_premiere_layers import SECOND, cue_layers, finish_graphics, frame_ticks, index, read_project, ref, resolve_project_fps, validate_fps, write_project
from production_premiere_offline import NativeTimeline, produce_offline, verify_native_timeline
from production_premiere_timeline import visible_board_range


def synthetic_donor(path):
    """Build only the Premiere object shapes exercised by the offline writer."""
    root = ET.fromstring('''<PremiereData><Project ObjectRef="100"/>
      <Project ObjectID="100"><RootProjectItem ObjectURef="root-bin"/>
        <Node><Properties/></Node></Project>
      <ProjectItemContainer ObjectUID="root-bin"><ProjectItem><Node><Properties/>
        </Node></ProjectItem><ProjectItemContainer><Items/></ProjectItemContainer></ProjectItemContainer>
      <ClipProjectItem ObjectID="101"><ProjectItem><Name>Sequence</Name></ProjectItem>
        <MasterClip ObjectURef="sequence-master"/></ClipProjectItem>
      <MasterClip ObjectUID="sequence-master"><Name>Sequence</Name><Clips>
        <Clip Index="0" ObjectRef="102"/><Clip Index="1" ObjectRef="103"/>
      </Clips></MasterClip>
      <VideoClip ObjectID="102"><Clip><Source ObjectRef="sequence-source"/>
        <ClipID>video-sequence</ClipID><InPoint>0</InPoint><OutPoint>0</OutPoint></Clip></VideoClip>
      <AudioClip ObjectID="103"><Clip><Source ObjectRef="sequence-source"/>
        <ClipID>audio-sequence</ClipID><InPoint>0</InPoint><OutPoint>0</OutPoint></Clip></AudioClip>
      <SequenceSource ObjectID="sequence-source"><SequenceSource>
        <Sequence ObjectURef="sequence"/></SequenceSource></SequenceSource>
      <Sequence ObjectUID="sequence"><Name>Sequence</Name><TrackGroups>
        <TrackGroup><Second ObjectURef="video-group"/></TrackGroup>
        <TrackGroup><Second ObjectURef="audio-group"/></TrackGroup>
      </TrackGroups></Sequence>
      <VideoTrackGroup ObjectUID="video-group"><TrackGroup><FrameRate>8467200000</FrameRate>
        </TrackGroup><FrameRect>0,0,1920,1080</FrameRect></VideoTrackGroup>
      <AudioTrackGroup ObjectUID="audio-group"><TrackGroup/>
        <MasterTrack ObjectURef="audio-master-track"/></AudioTrackGroup>
      <AudioMasterTrack ObjectUID="audio-master-track"><AudioTrack><ID>master</ID>
        </AudioTrack><Inlet ObjectURef="audio-inlet"/></AudioMasterTrack>
      <AudioTrackInlet ObjectUID="audio-inlet"/>
      <VideoClipTrackItem ObjectID="120"><ClipTrackItem><ComponentOwner>
        <Components ObjectRef="video-chain"/></ComponentOwner><SubClip ObjectRef="video-sub"/>
        <TrackItem><Start>0</Start><End>0</End></TrackItem></ClipTrackItem>
        <FrameRect>0,0,1920,1080</FrameRect></VideoClipTrackItem>
      <AudioClipTrackItem ObjectID="121"><ClipTrackItem><ComponentOwner>
        <Components ObjectRef="audio-chain"/></ComponentOwner><SubClip ObjectRef="audio-sub"/>
        <TrackItem><Start>0</Start><End>0</End></TrackItem></ClipTrackItem><ID>audio</ID>
      </AudioClipTrackItem>
      <VideoComponentChain ObjectID="video-chain"><ComponentChain><Components/>
        </ComponentChain></VideoComponentChain>
      <AudioComponentChain ObjectID="audio-chain"><ComponentChain><Components/>
        </ComponentChain></AudioComponentChain>
      <SubClip ObjectID="video-sub"><Name>Video</Name><Clip ObjectRef="movie-video"/>
        <MasterClip ObjectURef="movie-master"/></SubClip>
      <SubClip ObjectID="audio-sub"><Name>Audio</Name><Clip ObjectRef="movie-audio"/>
        <MasterClip ObjectURef="movie-master"/></SubClip>
      <VideoClipTrack ObjectUID="video-track"><ClipTrack><Track><Node/></Track>
        <ClipItems><Index>0</Index></ClipItems><TransitionItems><Index>0</Index>
        </TransitionItems></ClipTrack></VideoClipTrack>
      <AudioClipTrack ObjectUID="audio-track"><ClipTrack><Track><Node/></Track>
        <ClipItems><Index>0</Index></ClipItems><TransitionItems><Index>0</Index>
        </TransitionItems></ClipTrack><AudioTrack><ID>audio-track</ID></AudioTrack></AudioClipTrack>
      <Markers ObjectID="marker-container"><Markers/></Markers>
      <Marker ObjectID="marker"><DVAMarker>{"DVAMarker":{}}</DVAMarker></Marker>
      <Link ObjectID="link"><TrackItemGroup><TrackItems/></TrackItemGroup></Link>
    </PremiereData>''')

    def media(name, has_audio=False, alpha=False):
        stem = name.split('.')[0]
        item = ET.SubElement(root, 'ClipProjectItem', ObjectID=f'{stem}-item')
        ET.SubElement(ET.SubElement(item, 'ProjectItem'), 'Name').text = name
        ET.SubElement(item, 'MasterClip', ObjectURef=f'{stem}-master')
        master = ET.SubElement(root, 'MasterClip', ObjectUID=f'{stem}-master')
        ET.SubElement(master, 'Name').text = name
        clips = ET.SubElement(master, 'Clips')
        for kind in (('Video', 'Audio') if has_audio else ('Video',)):
            ET.SubElement(clips, 'Clip', Index=str(len(clips)), ObjectRef=f'{stem}-{kind.lower()}')
            source_clip = ET.SubElement(root, kind + 'Clip', ObjectID=f'{stem}-{kind.lower()}')
            clip_node = ET.SubElement(source_clip, 'Clip')
            ET.SubElement(clip_node, 'Source', ObjectRef=f'{stem}-source')
            ET.SubElement(clip_node, 'ClipID').text = f'{stem}-{kind.lower()}-id'
            ET.SubElement(clip_node, 'InPoint').text = '0'
            ET.SubElement(clip_node, 'OutPoint').text = '0'
        source = ET.SubElement(root, 'MediaSource', ObjectID=f'{stem}-source')
        media_source = ET.SubElement(source, 'MediaSource')
        ET.SubElement(media_source, 'Media', ObjectURef=f'{stem}-media')
        record = ET.SubElement(root, 'Media', ObjectUID=f'{stem}-media')
        ET.SubElement(record, 'FilePath').text = name
        ET.SubElement(record, 'VideoStream', ObjectRef=f'{stem}-video-stream')
        stream = ET.SubElement(root, 'VideoStream', ObjectID=f'{stem}-video-stream')
        ET.SubElement(stream, 'AlphaType').text = '1' if alpha else '0'
        if has_audio:
            ET.SubElement(record, 'AudioStream', ObjectRef=f'{stem}-audio-stream')
            audio = ET.SubElement(root, 'AudioStream', ObjectID=f'{stem}-audio-stream')
            ET.SubElement(audio, 'AudioChannelLayout').text = json.dumps(
                [{'channellabel': 0}, {'channellabel': 0}])
            for channel in range(2):
                ET.SubElement(master, 'AudioComponentChains', Index=str(channel))

    media('movie.mp4', has_audio=True)
    media('still.png')
    media('alpha.png', alpha=True)
    object_ids = {node.get('ObjectID'): str(1000 + number)
                  for number, node in enumerate(root) if node.get('ObjectID')}
    for node in root.iter():
        if node.get('ObjectID') in object_ids:
            node.set('ObjectID', object_ids[node.get('ObjectID')])
        if node.get('ObjectRef') in object_ids:
            node.set('ObjectRef', object_ids[node.get('ObjectRef')])
    write_project(path, root)


def clip(file_id, start, end):
    return {'fileId': file_id, 'name': file_id, 'start': start, 'end': end,
            'in': 0, 'out': end - start}


class PremiereFpsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.donor = self.folder / 'donor.prproj'
        synthetic_donor(self.donor)
        self.movie = self.folder / 'fixture.mp4'
        self.still = self.folder / 'fixture.png'
        Image.new('RGB', (64, 36), 'blue').save(self.still)
        run([MEDIA_BIN / 'ffmpeg.exe', '-v', 'error', '-y', '-f', 'lavfi', '-i',
             'color=red:s=64x36:r=30:d=2', '-f', 'lavfi', '-i',
             'sine=frequency=440:duration=2', '-ac', '2', '-c:v', 'libx264',
             '-c:a', 'aac', '-shortest', self.movie], 30)

    def timeline(self, fps):
        return {'name': 'Main', 'rate': {'fps': fps}, 'width': 1920, 'height': 1080,
                'durationFrames': fps * 2,
                'files': [
                    {'id': 'movie', 'name': 'fixture.mp4', 'path': str(self.movie),
                     'durationFrames': fps * 2,
                     'video': {'w': 64, 'h': 36, 'fps': 30},
                     'audio': {'channels': 2, 'sampleRate': 44100}},
                    {'id': 'still', 'name': 'fixture.png', 'path': str(self.still),
                     'durationFrames': fps * 10,
                     'video': {'w': 64, 'h': 36, 'fps': fps, 'still': True}}],
                'video': [{'name': 'V1', 'clips': [clip('nest', 0, fps),
                                                 clip('still', fps, fps * 2)]}],
                'audio': [{'name': 'A1', 'clips': [clip('nest', 0, fps)]}],
                'markers': [{'at': 0, 'name': 'Start', 'comment': 'fixture'}],
                'nestedSequences': [
                    {'id': 'nest', 'name': 'Nest', 'durationFrames': fps,
                     'width': 1920, 'height': 1080,
                     'video': [{'name': 'NV', 'clips': [clip('movie', 0, fps)]}],
                     'audio': [{'name': 'NA', 'clips': [clip('movie', 0, fps)]}],
                     'markers': [{'at': 0, 'name': 'Nested', 'comment': 'fixture'}]}]}

    def generate(self, fps):
        timeline = self.timeline(fps)
        path = self.folder / f'fixture-{fps}.prproj'
        NativeTimeline(self.donor, fps=fps).write(path, timeline)
        return path, timeline

    def delivery_service(self):
        from production_service import ProductionService
        from production_store import current_design_signature, scene_signature
        from production_workflow import rough_audio_signature
        from test_project_layout_rules import fixture

        for target, value in [('production_service.ProductionService._start', None),
                              ('production_pipeline.material_issues', []),
                              ('production_pipeline.validate_scene', []),
                              ('production_animation_cases.resolve_plan', (None, {})),
                              ('production_premiere_compatibility.inspect', {'status':'ok','templates':{}})]:
            self.enterContext(patch(target, return_value=value))
        self.enterContext(patch('production_premiere.build_timeline',
                                side_effect=lambda *args, fps, **kw: (args[3], self.timeline(fps))))
        service = ProductionService(SimpleNamespace(), SimpleNamespace(), SimpleNamespace(), self.folder/'data')
        project = fixture()
        project['workflow_version'] = 2
        project['output'].update(fps=30, fps_confirmed=True)
        project['shared'].update(sample_project={'path':str(self.donor),'fingerprint':fingerprint(self.donor)},
                                 sample={'path':str(self.movie)})
        lesson = project['lessons'][0]
        scene = {'id':'A','plan':{'mode':'layered','scene':{'start':0,'end':2,'title':'Fixture'},
                 'layers':[dict(id=1,kind='image',source='illustration',path=str(self.still),
                                x=0,y=0,w=1920,h=1080)]}}
        scene['approval'] = scene_signature(scene)
        lesson.update(scenes=[scene],duration=2,composition=None,cut_reviewed=True,sync_confirmed=True,
                      assets={'main_video':{'path':str(self.movie)}},
                      selected_audio={'path':str(self.movie),'stream_index':1,'channel':'stereo'},
                      kept_spans=[{'source_start':0,'output_start':0,'output_end':2}],
                      layered_design={'id':'draft','sample':{'path':str(self.movie)}})
        lesson['design_rough_signature'] = rough_audio_signature(lesson)
        lesson['rough_audio'] = {'path':str(self.movie),'signature':rough_audio_signature(lesson)}
        lesson['design_approval'] = {'signature':current_design_signature(lesson)}
        service.store.save(project, 'fixture')
        return service, project['id'], lesson['id']

    def test_t07_workflow_requires_a_fresh_confirmation_before_creating_a_job(self):
        from production_workflow import REQUIRED_MATERIALS
        service, pid, lid = self.delivery_service()
        service.store.mutate(pid, 'fixture', lambda d:d['shared'].update(
            {key:{'path':str(self.still)} for key in REQUIRED_MATERIALS}))
        request = dict(action='workflow_task',project_id=pid,lesson_id=lid,step='output',kind='premiere_produce')
        self.assertEqual(service.action(request)['status'], 'confirmation_required')
        with self.assertRaisesRegex(ValueError,'确认'):
            service.action(dict(request,options={'fps':30}))
        self.assertEqual(service.jobs(), [])
        options = {'fps':25,'fps_confirmed':True,'target_version':1}
        job = service.action(dict(request,options=options))
        self.assertEqual(job['options'], options)
        self.assertEqual(job['status'], 'queued')

    def test_t07_each_job_freezes_confirmation_through_movie_readback(self):
        from atomic_json import read
        from production_workflow import current_artifact
        service, pid, lid = self.delivery_service()
        for version, fps in enumerate((25, 30), 1):
            for invalid in (None, {'fps':fps}, {'fps':fps,'fps_confirmed':1},
                            {'fps':fps,'fps_confirmed':True,'target_version':version+1}):
                with self.assertRaises(ValueError):
                    service.queue(pid, lid, 'premiere_produce', invalid)
            self.assertEqual(len(service.jobs()), version-1)
            options = {'fps':fps,'fps_confirmed':True,'target_version':version}
            job = service.queue(pid, lid, 'premiere_produce', options)
            queued = read(service.jobdir/(job['id']+'.json'))
            self.assertEqual(queued['options'], options)
            self.assertEqual(queued['target_fps'], fps)
            self.assertIs(queued['fps_confirmed'], True)
            self.assertGreater(queued['fps_confirmation']['confirmed_at'], 0)
            self.assertEqual(queued['fps_confirmation']['lesson_id'], lid)
            self.assertEqual(queued['fps_confirmation']['target_version'], version)
            self.assertEqual(queued['fps_confirmation']['fps'], fps)
            self.assertEqual(service.store.load(pid)['output']['fps'], fps)
            service.store.mutate(pid, 'settings', lambda d:d['output'].update(fps=55-fps,fps_confirmed=False))
            service._loop()
            completed = read(service.jobdir/(job['id']+'.json'))
            self.assertEqual(completed['status'], 'done', completed.get('error'))
            latest = service.store.load(pid)
            artifact = latest['lessons'][0]['artifacts'][-1]
            self.assertIs(current_artifact(latest, latest['lessons'][0], 'premiere_project'), artifact)
            self.assertEqual(artifact['fps_confirmation'], queued['fps_confirmation'])
            self.assertEqual(artifact['pr_project']['version'], version)
            report = read(artifact['structure_report']['path'])
            self.assertEqual(report['main_sequence_fps'], fps)
            self.assertEqual({s['fps'] for s in report['sequences']}, {fps})
            movie = read(artifact['movie']['report']['path'])
            self.assertEqual(movie['video']['fps'], fps)
            self.assertEqual(movie['target_fps'], fps)
            self.assertEqual(movie['status'], 'passed')

    def test_native_projects_read_back_25_and_30(self):
        for fps, step in ((25, 10160640000), (30, 8467200000)):
            with self.subTest(fps=fps):
                path, timeline = self.generate(fps)
                root = ET.fromstring(gzip.decompress(path.read_bytes()))
                objects = index(root)
                self.assertEqual(len(root.findall('Sequence')), 2)
                for sequence in root.findall('Sequence'):
                    groups = [objects[ref(link)] for link in sequence.findall('TrackGroups/TrackGroup/Second')]
                    video = next(node for node in groups if node.tag == 'VideoTrackGroup')
                    self.assertEqual(int(video.findtext('TrackGroup/FrameRate')), step)
                receipt = verify_native_timeline(path, timeline)
                self.assertEqual({row['frame_rate_ticks'] for row in receipt}, {step})
                self.assertEqual({row['fps'] for row in receipt}, {float(fps)})
                self.assertEqual({row['markers'] for row in receipt}, {1})

    def test_tampered_main_or_nested_rate_is_rejected(self):
        for name in ('Main', 'Nest'):
            with self.subTest(name=name):
                path, timeline = self.generate(25)
                root = read_project(path)
                objects = index(root)
                sequence = next(s for s in root.findall('Sequence') if s.findtext('Name') == name)
                groups = [objects[ref(link)] for link in sequence.findall('TrackGroups/TrackGroup/Second')]
                video = next(node for node in groups if node.tag == 'VideoTrackGroup')
                video.find('TrackGroup/FrameRate').text = str(frame_ticks(30))
                write_project(path, root)
                with self.assertRaisesRegex(ValueError, '序列帧率与目标帧率不一致'):
                    verify_native_timeline(path, timeline)

    def test_invalid_fps_and_unconfirmed_project_are_rejected(self):
        for value in (24, 60, 29.97, '25', True):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_fps(value)
                with self.assertRaises(ValueError):
                    NativeTimeline(self.donor, fps=value)
        for output in ({}, {'fps': 25, 'fps_confirmed': False}):
            with self.assertRaises(ValueError):
                resolve_project_fps({'output': output}, require_confirmed=True)
        self.assertEqual(resolve_project_fps({'output': {'fps': 25, 'fps_confirmed': True}},
                                             require_confirmed=True), 25)
        unconfirmed = {'output': {'fps': 30, 'fps_confirmed': False}}
        for confirmed in (None, False, 1, 'true'):
            with self.subTest(confirmed=confirmed), self.assertRaisesRegex(ValueError, '确认'):
                resolve_project_fps(unconfirmed, explicit_fps=25, require_confirmed=True,
                                    explicit_confirmed=confirmed)
        with self.assertRaisesRegex(ValueError, '确认'):
            resolve_project_fps(unconfirmed, explicit_fps=25, require_confirmed=True)
        self.assertEqual(resolve_project_fps(unconfirmed, explicit_fps=25,
                                             require_confirmed=True, explicit_confirmed=True), 25)
        with self.assertRaisesRegex(ValueError, '仅支持 25 或 30 fps'):
            resolve_project_fps(unconfirmed, explicit_fps=24, require_confirmed=True)

    def test_writer_rejects_rate_mismatch(self):
        timeline = self.timeline(25)
        with self.assertRaisesRegex(ValueError, '时间线帧率与离线工程写入器目标帧率不一致'):
            NativeTimeline(self.donor, fps=30).write(self.folder / 'bad.prproj', timeline)

    def test_cue_layers_uses_25_fps_before_quantization(self):
        from rule_execution import anchor_layout_nodes

        lesson = {'words': [{'text': '时点', 'start': 0.05, 'end': 0.15}],
                  'scenes': [{'id': 'S1', 'plan': {
                      'scene': {'start': 0, 'end': 2},
                      'layers': [{'id': 'T1', 'kind': 'text', 'role': 'body',
                                  'text': '时点', 'x': 0, 'y': 0}]}}]}
        with patch('rule_execution.anchor_layout_nodes', wraps=anchor_layout_nodes) as anchored:
            cues = cue_layers(lesson, fps=25)
        self.assertEqual(anchored.call_args.kwargs['fps'], 25)
        self.assertEqual(cues['S1']['T1'][0], 1)
        self.assertEqual(cue_layers(lesson, fps=30)['S1']['T1'][0], 2)

    def test_native_text_and_shape_streams_follow_target_rate(self):
        from decision_engine import FONT

        for fps in (25, 30):
            with self.subTest(fps=fps):
                text_png = self.folder / f'text-{fps}.png'
                Image.new('RGBA', (1920, 1080), (255, 255, 255, 255)).save(text_png)
                timeline = self.timeline(fps)
                timeline['files'].append({'id': 'text', 'name': text_png.name,
                                          'path': str(text_png), 'durationFrames': fps * 5,
                                          'video': {'w': 1920, 'h': 1080, 'fps': fps, 'still': True, 'alpha': True}})
                text_row = clip('text', fps, fps * 2)
                text_row.update(scene_id='S1', layer_id='T1')
                shape_row = clip('still', fps, fps * 2)
                shape_row.update(scene_id='S1', layer_id='R1')
                timeline['video'] = [timeline['video'][0],
                                     {'name': 'Text', 'clips': [text_row]},
                                     {'name': 'Shape', 'clips': [shape_row]}]
                project = {'shared': {'font': {'path': str(FONT)}}}
                lesson = {'scenes': [{'id': 'S1', 'plan': {
                    'scene': {'start': 0, 'end': 1, 'title': 'Fixture'},
                    'layers': [
                        {'id': 'T1', 'kind': 'text', 'text': 'Fixture', 'role': 'body',
                         'x': 100, 'y': 100, 'w': 500, 'h': 80, 'size': 40,
                         'weight': 500, 'align': 'left', 'opacity': 1, 'color': '#ffffff'},
                        {'id': 'R1', 'kind': 'rect', 'x': 100, 'y': 200,
                         'w': 300, 'h': 50, 'radius': 10, 'opacity': 1,
                         'color': '#224466'}]}}]}
                path = self.folder / f'graphics-{fps}.prproj'
                NativeTimeline(self.donor, fps=fps).write(path, timeline)
                result = finish_graphics(path, project, lesson, timeline,
                                         animation=({'entries': []}, {}), strict_native=True, fps=fps)
                self.assertEqual(result['native_readback'], {'text': 1, 'rect': 1})
                root = read_project(path)
                objects = index(root)
                graphics = [row for row in result['layers'] if row['representation'] in
                            {'native_text', 'native_shape'}]
                self.assertEqual(len(graphics), 2)
                for row in graphics:
                    item = objects[row['clip']]
                    sub = objects[ref(item.find('ClipTrackItem/SubClip'))]
                    master = objects[ref(sub.find('MasterClip'))]
                    logging = objects[ref(master.find('LoggingInfo'))]
                    source_clip = objects[ref(sub.find('Clip'))]
                    source = objects[ref(source_clip.find('Clip/Source'))]
                    media = objects[ref(source.find('MediaSource/Media'))]
                    stream = objects[ref(media.find('VideoStream'))]
                    self.assertEqual(int(stream.findtext('FrameRate')), frame_ticks(fps))
                    self.assertEqual(int(logging.findtext('MediaFrameRate')), frame_ticks(fps))

    def test_produce_offline_uses_confirmed_project_fps_and_reports_final_readback(self):
        from production_store import current_design_signature

        signatures = []
        for fps, output_fps, explicit in ((25, 25, None), (30, 30, None),
                                          (25, 30, 25)):
            with self.subTest(fps=fps, output_fps=output_fps, explicit=explicit):
                label = f'{fps}-from-{output_fps}' if explicit else str(fps)
                timeline = self.timeline(fps)
                donor = self.folder / f'donor-{label}.prproj'
                shutil.copy2(self.donor, donor)
                text_png = self.folder / f'caption-{fps}.png'
                Image.new('RGBA', (1920, 1080), (255, 255, 255, 255)).save(text_png)
                timeline['files'].append({'id': 'caption', 'name': text_png.name,
                                          'path': str(text_png), 'durationFrames': fps * 5,
                                          'video': {'w': 1920, 'h': 1080, 'fps': fps,
                                                    'still': True, 'alpha': True}})
                timeline['nestedSequences'].append({
                    'id': 'plate', 'name': 'Plate', 'durationFrames': fps,
                    'width': 1920, 'height': 1080,
                    'video': [{'name': 'Plate Video', 'clips': [clip('still', 0, fps)]}],
                    'audio': [], 'markers': []})
                timeline['video'].append({'name': 'Plate', 'clips': [clip('plate', 0, fps)]})
                shape_row = clip('still', 0, fps * 2)
                shape_row.update(scene_id='S1', layer_id='R1', visual_overlay=True)
                timeline['video'].append({'name': 'Shape', 'clips': [shape_row]})
                text_row = clip('caption', fps, fps * 2)
                text_row.update(scene_id='S1', layer_id='T1')
                timeline['video'].append({'name': 'Text', 'clips': [text_row]})
                from decision_engine import FONT
                project = {'id': 'fixture-project', 'style_version': 1,
                           'output': {'fps': output_fps, 'fps_confirmed': True},
                           'shared': {'sample_project': {'path': str(donor),
                                                         'fingerprint': fingerprint(donor)},
                                      'font': {'path': str(FONT)}}}
                lesson = {'id': 'fixture-lesson', 'input_version': 1,
                          'layered_design': {'id': 'fixture'},
                          'scenes': [{'id': 'S1', 'plan': {'mode': 'layered',
                              'scene': {'start': 0, 'end': 1, 'title': 'Fixture'},
                              'layers': [{'id': 'R1', 'kind': 'rect', 'x': 100, 'y': 200,
                                          'w': 300, 'h': 50, 'radius': 10, 'opacity': 1,
                                          'color': '#224466'},
                                         {'id': 'T1', 'kind': 'text', 'text': 'Fixture',
                                          'role': 'body', 'x': 100, 'y': 100, 'w': 500,
                                          'h': 80, 'size': 40, 'weight': 500,
                                          'align': 'left', 'opacity': 1,
                                          'color': '#ffffff'}]}}]}
                lesson['design_approval'] = {'signature': current_design_signature(lesson)}
                transition_donor = self.folder / f'transition-{fps}.prproj'
                write_project(transition_donor, ET.fromstring('''<PremiereData>
                  <VideoTransitionTrackItem ObjectID="30"><TransitionTrackItem>
                  <TrackItem><Start>0</Start><End>1</End></TrackItem><Alignment>0</Alignment>
                  <MatchName>ADBE Push</MatchName></TransitionTrackItem></VideoTransitionTrackItem>
                </PremiereData>'''))
                case = {'id': 'transition', 'kind': 'track_transition',
                        'source': {'project_file': str(transition_donor)},
                        'source_frames': [], 'requires': [],
                        'payload': {'id': '30', 'duration_ticks': SECOND,
                                    'match_name': 'ADBE Push'}}
                plan = {'entries': [{'source': 'sample_case', 'case_id': 'transition',
                                     'scene_id': 'S1', 'layer_id': 'R1',
                                     'phase': 'entry', 'frames': fps}]}
                store = SimpleNamespace(owned_path=lambda pid, path: Path(path))
                service = SimpleNamespace(store=store, jobs=lambda: [])
                work = self.folder / f'output-{label}'
                work.mkdir()
                with patch('production_animation_cases.resolve_plan',
                           return_value=(plan, {'transition': case})), \
                     patch('production_premiere.build_timeline', return_value=(work, timeline)), \
                     patch('production_premiere_compatibility.inspect',
                           return_value={'status': 'ok', 'templates': {}}):
                    artifact = produce_offline(service, project, lesson, work,
                                               lambda *_: None, fps=explicit, fps_confirmed=True)
                self.assertEqual(artifact['fps'], fps)
                receipt = json.loads(Path(artifact['structure_report']['path']).read_text(encoding='utf-8'))
                self.assertEqual(receipt['target_fps'], fps)
                self.assertEqual(receipt['project_output_fps'], output_fps)
                self.assertEqual(project['output']['fps'], output_fps)
                self.assertEqual(receipt['main_sequence_fps'], float(fps))
                self.assertEqual(receipt['main_sequence_frame_rate_ticks'], frame_ticks(fps))
                self.assertEqual({row['frame_rate_ticks'] for row in receipt['sequences']},
                                 {frame_ticks(fps)})
                self.assertEqual(len(receipt['sequences']), 3)
                self.assertEqual(receipt['text_layers'], 1)
                self.assertEqual(receipt['shape_layers'], 1)
                self.assertEqual(receipt['animation_readback']['sample_written'], 1)
                self.assertEqual(receipt['animation_entries'][0]['output']['end_ticks'] -
                                 receipt['animation_entries'][0]['output']['start_ticks'], SECOND)
                self.assertTrue(Path(artifact['path']).is_file())
                if explicit is None:
                    signatures.append(artifact['output_signature'])
        self.assertNotEqual(*signatures)

    def test_produce_offline_rejects_unconfirmed_fps_before_any_file_work(self):
        project = {'output': {'fps': 25, 'fps_confirmed': False}}
        with self.assertRaisesRegex(ValueError, '确认'):
            produce_offline(None, project, {}, self.folder, lambda *_: None)

    def test_visible_board_sample_grid_follows_fps(self):
        coverage = np.array([0, 10, 10, 10, 0])
        self.assertEqual(visible_board_range(coverage, 100, fps=25), (2, 10))
        self.assertEqual(visible_board_range(coverage, 100, fps=30), (3, 12))

    def test_audio_exact_samples_for_one_output_frame(self):
        import wave
        from production_audio import master_timeline

        project = {'shared': {key: {'path': str(self.movie)}
                              for key in ('intro', 'outro')},
                   'output': {'denoise': False, 'loudness': -16}}
        lesson = {'composition': {'path': str(self.movie)}}
        for fps, samples_per_frame in ((25, 1920), (30, 1600)):
            with self.subTest(fps=fps):
                work = self.folder / f'audio-{fps}'
                work.mkdir()
                audio, _ = master_timeline(project, lesson, work, lambda *_: None,
                                           durations=[1 / fps] * 3, fps=fps)
                with wave.open(str(audio), 'rb') as sound:
                    self.assertEqual(sound.getframerate(), 48000)
                    self.assertEqual(sound.getnframes(), samples_per_frame * 3)

    def test_motion_cache_isolated_and_stream_rate_matches(self):
        from production_nle import motion_packaging

        layer = {'x': 0, 'y': 0, 'w': 1920, 'h': 1080, 'opacity': 1,
                 'moving_asset': {'path': str(self.movie),
                                  'fingerprint': fingerprint(self.movie), 'once': True}}
        service = SimpleNamespace(store=SimpleNamespace(owned_path=lambda *_: self.movie))
        paths = []
        for fps in (25, 30):
            path, duration, alpha = motion_packaging(service, {'id': 'fixture'}, layer,
                                                     self.folder, 1, fps=fps)
            self.assertEqual(duration, 1)
            self.assertFalse(alpha)
            stream = next(row for row in probe(path)['streams'] if row['codec_type'] == 'video')
            self.assertEqual(stream['r_frame_rate'], f'{fps}/1')
            paths.append(path)
        self.assertNotEqual(*paths)

    def test_actual_layered_timeline_export_uses_both_rates(self):
        from production_agent_flow import rough_timing
        from production_nle import export_nle
        from test_review_layout_pptimg import side_fixture

        for fps in (25, 30):
            with self.subTest(fps=fps):
                project, lesson, _ = side_fixture()
                project['workflow_version'] = 2
                project['output'] = {'fps': fps, 'fps_confirmed': True,
                                     'denoise': False, 'loudness': -16}
                project['shared'].update({key: {'path': str(self.movie)}
                                          for key in ('intro', 'outro')})
                lesson.update(assets={'main_video': {'path': str(self.movie)}},
                              selected_audio={'path': str(self.movie), 'stream_index': 1,
                                              'channel': 'stereo'},
                              cuts=[], source_words=[{'text': 'fixture', 'start': 0, 'end': 1}],
                              composition=None,
                              layered_design={'id': 'fixture'})
                lesson.update(rough_timing(lesson, 2))
                lesson['scenes'] = [{'id': 'S1', 'plan': {
                    'mode': 'layered', 'scene': {'start': 0, 'end': 2, 'title': 'Fixture'},
                    'layers': []}}]
                work = self.folder / f'timeline-{fps}'
                work.mkdir()
                export_nle(None, project, lesson, work, lambda *_: None,
                           sequence_version=1, offline_native=True, fps=fps)
                task = json.loads((work / 'nle-task.json').read_text(encoding='utf-8'))
                timeline = task['timeline']
                self.assertEqual(timeline['rate']['fps'], fps)
                self.assertTrue(timeline['nestedSequences'])
                self.assertEqual({row['rate']['fps'] for row in timeline['nestedSequences']}, {fps})
                project_file = work / f'actual-{fps}.prproj'
                NativeTimeline(self.donor, fps=fps).write(project_file, timeline)
                receipt = verify_native_timeline(project_file, timeline)
                self.assertEqual({row['fps'] for row in receipt}, {float(fps)})

    def test_namebar_and_presenter_cache_keys_include_fps(self):
        from production_namebars import prepare_overlay
        from production_presenter_frame import render_video

        source_fp = fingerprint(self.movie)
        bar = {'video': {'path': str(self.movie), 'fingerprint': source_fp,
                         'duration': 2, 'codec': 'h264', 'stream_index': 0},
               'full_canvas': True}
        def fake_run(args, *unused, **kwargs):
            Path(args[-1]).write_bytes(b'fixture')
        with patch('production_namebars.run', side_effect=fake_run), \
             patch('production_namebars.probe', return_value={'duration': 1}):
            names = [prepare_overlay(bar, self.folder, 1, 'mov', fps=fps)['file']
                     for fps in (25, 30)]
        self.assertNotEqual(*names)
        layer = {'x': 100, 'y': 100, 'w': 200, 'h': 120, 'opacity': 1,
                 'frame': {'shape': 'rect', 'stroke_width': 4, 'stroke': '#ffffff',
                           'fill': '#223344', 'crop': [0, 0, 64, 36]}}
        with patch('production_media.run', side_effect=fake_run), \
             patch('production_background_variants.keying_filters', return_value=[]):
            paths = [render_video(self.movie, 0, fps, layer, {}, self.folder, fps=fps)
                     for fps in (25, 30)]
        self.assertNotEqual(*paths)

    def test_real_namebar_and_presenter_media_rates(self):
        from production_namebars import prepare_overlay
        from production_presenter_frame import render_video

        source_fp = fingerprint(self.movie)
        bar = {'video': {'path': str(self.movie), 'fingerprint': source_fp,
                         'duration': 2, 'codec': 'h264', 'stream_index': 0},
               'full_canvas': True}
        layer = {'x': 100, 'y': 100, 'w': 200, 'h': 120, 'opacity': 1,
                 'frame': {'shape': 'rect', 'stroke_width': 4, 'stroke': '#ffffff',
                           'fill': '#223344', 'crop': [0, 0, 64, 36]}}
        settings = {'color': '0xff0000', 'similarity': 0.1, 'blend': 0.1,
                    'crop': [0, 0, 64, 36], 'scale': 1, 'x': 0, 'y': 0}
        for fps in (25, 30):
            with self.subTest(fps=fps):
                bar_result = prepare_overlay(bar, self.folder, 0.2, 'mov', fps=fps)
                presenter = render_video(self.movie, 0, round(0.2 * fps), layer,
                                         settings, self.folder, fps=fps)
                for path in (self.folder / bar_result['file'], presenter):
                    stream = next(row for row in probe(path)['streams']
                                  if row['codec_type'] == 'video')
                    self.assertEqual(stream['r_frame_rate'], f'{fps}/1')

    def test_animation_plan_retimes_copy_without_mutating_approval(self):
        from test_production_animation_cases import AnimationCasesTest
        from production_animation_cases import prepare_plan, resolve_plan, ticks

        fixture = AnimationCasesTest('test_preserves_structural_mechanisms_and_source_time')
        case = fixture.approved()
        lesson = fixture.lesson()
        plan = prepare_plan(lesson, fixture.intents(), {case['id']: case}, fps=30)
        lesson['animation_plan'] = plan
        store = SimpleNamespace(owned_path=lambda *_: self.movie)
        with patch('production_animation_cases.catalogue',
                   return_value={'cases': {case['id']: case}}), \
             patch('production_animation_cases.verified_file'):
            applied, _ = resolve_plan(store, {'id': 'fixture'}, lesson, fps=25)
        self.assertEqual(plan['entries'][0]['frames'], 30)
        self.assertEqual(applied['entries'][0]['frames'], 25)
        self.assertEqual(applied['fps'], 25)
        self.assertEqual(applied['entries'][0]['frames'] * frame_ticks(25), ticks(1))

    def test_queue_gate_rejects_unconfirmed_fps(self):
        from production_service import ProductionService

        service = ProductionService.__new__(ProductionService)
        with self.assertRaisesRegex(ValueError, '确认'):
            service.check_gate({'output': {'fps': 25, 'fps_confirmed': False}},
                               {'id': 'fixture'}, 'premiere_produce')

    def test_settings_save_and_queue_reject_invalid_or_unconfirmed_rate(self):
        from production_service import ProductionService
        from test_project_layout_rules import fixture

        with patch.object(ProductionService, '_start'):
            service = ProductionService(SimpleNamespace(), SimpleNamespace(),
                                        SimpleNamespace(), self.folder / 'store')
        project = fixture()
        project['workflow_version'] = 2
        project['output'].update(fps=30, fps_confirmed=False, subtitle_y=1030)
        project = service.store.save(project, 'fixture')
        pid, lid = project['id'], project['lessons'][0]['id']
        for invalid in (24, 60, 29.97, '25', True):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                service.action({'action': 'settings', 'project_id': pid,
                                'lesson_id': lid, 'fps': invalid})
        with patch('production_agent_policy.require_task'), \
             patch('production_agent_policy.active', return_value=True):
            with self.assertRaisesRegex(ValueError, '确认'):
                service.queue(pid, lid, 'premiere_produce')
        service.action({'action': 'settings', 'project_id': pid, 'lesson_id': lid, 'fps': 25})
        self.assertEqual(service.store.load(pid)['output']['fps'], 25)
        self.assertIs(service.store.load(pid)['output']['fps_confirmed'], True)
        service.action({'action': 'settings', 'project_id': pid, 'lesson_id': lid,
                        'fps': 30, 'fps_confirmed': False})
        self.assertIs(service.store.load(pid)['output']['fps_confirmed'], False)

    def test_one_second_transition_and_keyframes_on_both_grids(self):
        from production_animation_cases import apply_case, prepare_plan, ticks, verify_application
        from production_premiere_layers import Graphics
        from test_production_animation_cases import AnimationCasesTest

        for fps in (25, 30):
            with self.subTest(fps=fps):
                fixture = AnimationCasesTest('test_preserves_structural_mechanisms_and_source_time')
                case = fixture.approved()
                action = prepare_plan(fixture.lesson(), fixture.intents(),
                                      {case['id']: case}, fps=fps)['entries'][0]
                root = ET.fromstring('''<PremiereData>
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
                shadow = ET.fromstring('''<VideoFilterComponent ObjectID="shadow"><Component/>
                  <MatchName>AE.ADBE Drop Shadow</MatchName></VideoFilterComponent>''')
                graphics = Graphics(root, fps=fps)
                output = apply_case(graphics, index(root)['1'], action, case, 0, 125 * frame_ticks(fps),
                                    {'donor.prproj': {'shadow': shadow}}, fps=fps)
                keyframes = output['curves'][0]['keyframes']
                self.assertEqual([key['ticks'] for key in keyframes], [0, SECOND])
                path = self.folder / f'keys-{fps}.prproj'
                write_project(path, root)
                receipt = [{**action, 'output_clip': '1', 'output': output}]
                self.assertEqual(verify_application(path, receipt)['sample_written'], 1)
                root.find('.//Keyframes').text = root.find('.//Keyframes').text.replace('0,', '1,', 1)
                write_project(path, root)
                with self.assertRaisesRegex(ValueError, '关键帧回读'):
                    verify_application(path, receipt)

                transition_root = ET.fromstring(f'''<PremiereData><VideoClipTrackItem ObjectID="1">
                  <ClipTrackItem><TrackItem><Start>0</Start><End>{5 * SECOND}</End></TrackItem>
                  </ClipTrackItem></VideoClipTrackItem></PremiereData>''')
                transition = ET.fromstring('''<VideoTransitionTrackItem ObjectID="30"><TransitionTrackItem>
                  <TrackItem><Start>0</Start><End>1</End></TrackItem><Alignment>0</Alignment>
                  <MatchName>ADBE Push</MatchName></TransitionTrackItem></VideoTransitionTrackItem>''')
                case = {'kind': 'track_transition', 'source': {'project_file': 'transition.prproj'},
                        'payload': {'id': '30', 'duration_ticks': SECOND, 'match_name': 'ADBE Push'}}
                action = {'source': 'sample_case', 'phase': 'entry', 'frames': fps}
                applied = apply_case(Graphics(transition_root, fps=fps), index(transition_root)['1'],
                                     action, case, 0, 5 * SECOND,
                                     {'transition.prproj': {'30': transition}}, fps=fps)
                self.assertEqual(applied['end_ticks'] - applied['start_ticks'], SECOND)
                self.assertEqual((applied['end_ticks'] - applied['start_ticks']) // frame_ticks(fps), fps)


if __name__ == '__main__':
    unittest.main()

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from PIL import Image

from codex_agent_adapter import build_command
from core import MEDIA_BIN
from production_agent_flow import rough_timing
from production_media import fingerprint, run
from production_nle import export_nle
from production_service import ProductionService
from test_project_layout_rules import fixture
from test_review_layout_pptimg import side_fixture


class PremiereAgentFlowTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def test_retry_reuses_identical_media_when_premiere_locks_destination(self):
        target=self.folder/'frame.png'
        def render(color):
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi','-i',
                 f'color=c={color}:s=16x16:d=1','-frames:v','1',target],30)
        render('green')
        original=target.read_bytes()
        replace=Path.replace
        def locked(source,destination):
            if Path(destination)==target:
                raise PermissionError(5,'Access denied',str(destination))
            return replace(source,destination)
        with patch.object(Path,'replace',locked):
            render('green')
            self.assertEqual(target.read_bytes(),original)
            self.assertFalse(list(self.folder.glob('frame.partial-*.png')))
            with self.assertRaisesRegex(ValueError,'内容不同'):
                render('red')
        self.assertEqual(target.read_bytes(),original)
        self.assertEqual(len(list(self.folder.glob('frame.partial-*.png'))),1)

    def test_cli_arguments_follow_configured_model_and_effort(self):
        from agent_routing import required_route, save_settings
        saved = {'backend': 'codex', 'model': 'fixture-vision', 'reasoning_effort': 'xhigh'}
        save_settings(self.folder, {'routes': {'analysis': saved, 'design': None}, 'expected_revision': 0})
        selection = required_route('first_sample', self.folder)
        command = build_command('codex.exe', 'answer.txt', ['reference.png'], selection=selection)
        self.assertEqual(command[command.index('--model') + 1], saved['model'])
        self.assertIn('model_reasoning_effort="' + saved['reasoning_effort'] + '"', command)

    def test_retry_reuses_only_matching_preliminary_keying(self):
        from production_premiere import calibrated_keying

        project={'shared':{'sample':{'path':'sample.mp4'},'person_background':{'path':'plate.png'}}}
        lesson={'assets':{'main_video':{'path':'original.mov'}},'cuts':[]}
        video={'width':1920,'height':1080}
        settings={'method':'chromakey','color':'0x21a434','crop':[600,0,760,1080],
                  'scale':1,'x':1000,'y':0}
        progress=lambda *args:None
        with patch('production_agent_keying.calibrate',return_value=(settings,{'approved':True})) as run_keying:
            first=calibrated_keying(project,lesson,video,self.folder,progress)
            self.assertEqual(calibrated_keying(project,lesson,video,self.folder,progress),first)
            run_keying.assert_called_once()
            lesson['assets']['main_video']['path']='reshoot.mov'
            calibrated_keying(project,lesson,video,self.folder,progress)
            self.assertEqual(run_keying.call_count,2)

    def test_new_agent_draft_cannot_use_the_old_background_design_job(self):
        with patch.object(ProductionService, '_start'):
            service = ProductionService(SimpleNamespace(), SimpleNamespace(), SimpleNamespace(), self.folder / 'data')
        project = fixture()
        project['workflow_version'] = 2
        project = service.store.save(project, 'fixture')
        with self.assertRaisesRegex(ValueError, '准备本课 Codex 会话'):
            service.queue(project['id'], project['lessons'][0]['id'], 'design')
        self.assertFalse(service.jobs())

    def test_premiere_export_has_unkeyed_source_and_separate_art(self):
        project, lesson, side = side_fixture()
        from decision_engine import FONT
        project['shared']['font'] = {'path': str(FONT)}
        project['workflow_version'] = 2
        project['output'] = {'denoise': False, 'loudness': -16}
        lesson['composition'] = None
        work = self.folder / 'export'
        work.mkdir()
        source = self.folder / 'source-25fps.mp4'
        raw_args = [MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi']
        run([*raw_args,'-i','color=lime:size=320x180:rate=25:duration=4','-c:v','libx264',source],30)
        bumper = self.folder / 'bumper.mp4'
        run([*raw_args,'-i','color=black:size=320x180:rate=24:duration=1','-c:v','libx264',bumper],30)
        sound = self.folder / 'rough.wav'
        run([*raw_args,'-i','sine=frequency=350:duration=3','-c:a','pcm_s16le',sound],30)
        background = self.folder / 'board.png'
        Image.new('RGB',(1920,1080),'white').save(background)
        project['shared'].update({r:{'path':str(background)} for r in ('person_background','side','full')})
        project['shared'].update({r:{'path':str(bumper)} for r in ('intro','outro')})
        lesson.update(assets={'main_video':{'path':str(source)}}, rough_audio={'path':str(sound)},
                      cuts=[{'enabled':True,'start':1,'end':2}], source_words=[{'text':'测试','start':0,'end':.8}])
        lesson.update(rough_timing(lesson,4))
        side['plan']['scene'].update(start=0,end=2)
        full = fixture()['lessons'][0]['scenes'][0]
        full['id']='T-full'
        full['plan']['scene'].update(id=full['id'],start=2,end=3)
        lesson['scenes']=[side,full]
        with patch('production_background_variants.person_clip',side_effect=AssertionError('old keying path')):
            artifact = export_nle(None,project,lesson,work,lambda *args:None)
        self.assertTrue(artifact['premiere_finishing'])
        with ZipFile(artifact['path']) as package:
            names = package.namelist()
            self.assertIn('正机位-未抠像.mp4',names)
            self.assertIn('program-audio.wav',names)
            self.assertIn('字幕.srt', names)
            xml = ElementTree.fromstring(package.read('Premiere.xml'))
        tracks=xml.findall('./sequence/media/video/track')
        self.assertEqual(len(tracks),4)
        self.assertEqual(len(tracks[1].findall('clipitem')),2)
        raw_clips=tracks[2].findall('clipitem')
        self.assertEqual([(clip.findtext('start'),clip.findtext('in'),clip.findtext('out')) for clip in raw_clips],
                         [('30','0','30'),('60','60','90')])
        self.assertEqual(len(tracks[3].findall('clipitem')),2)
        self.assertTrue(all(c.findtext('alphatype')=='straight' for c in tracks[3].findall('clipitem')))
        ffmpeg = MEDIA_BIN/'ffmpeg.exe'
        rgba=run([ffmpeg,'-v','error','-i',work/'正机位-未抠像.mp4','-vf','scale=1:1','-frames:v','1',
                  '-pix_fmt','rgb24','-f','rawvideo','pipe:1'],30)
        self.assertGreater(rgba[1],180)
        self.assertLess(rgba[0],60)
        self.assertLess(rgba[2],60)

    def test_layered_premiere_export_preserves_stacking_and_raw_cuts(self):
        project, lesson, _ = side_fixture()
        project['workflow_version'] = 2
        project['output'] = {'denoise': False, 'loudness': -16}
        work = self.folder / 'layered-export'
        work.mkdir()
        ffmpeg=MEDIA_BIN/'ffmpeg.exe'
        source=self.folder/'camera.mp4'
        bumper=self.folder/'bumper.mp4'
        sound=self.folder/'rough.wav'
        run([ffmpeg,'-v','error','-y','-f','lavfi','-i','color=lime:size=320x180:rate=25:duration=4',
             '-c:v','libx264',source],30)
        run([ffmpeg,'-v','error','-y','-f','lavfi','-i','color=black:size=320x180:rate=24:duration=1',
             '-c:v','libx264',bumper],30)
        run([ffmpeg,'-v','error','-y','-f','lavfi','-i','sine=frequency=350:duration=4',sound],30)
        picture=self.folder/'board.png'
        Image.new('RGB',(64,36),'blue').save(picture)
        project['shared'].update({r:{'path':str(bumper)} for r in ('intro','outro')})
        lesson.update(assets={'main_video':{'path':str(source)}},rough_audio={'path':str(sound)},
                      cuts=[{'enabled':True,'start':1,'end':2}],source_words=[{'text':'试验','start':0,'end':.8}],
                      selected_audio={'path':str(sound),'stream_index':0,'channel':'stereo'},
                      composition=None,layered_design={'id':'test-layered'})
        lesson.update(rough_timing(lesson,4))
        plate={'id':1,'kind':'image','source':'background','path':str(picture),'fingerprint':fingerprint(picture),
               'x':0,'y':0,'w':1920,'h':1080,'opacity':1}
        person={'id':2,'kind':'person','source':'person','x':960,'y':0,'w':960,'h':1080,'opacity':1}
        title={'id':3,'kind':'text','text':'独立文字层','role':'title','x':10,'y':10,'w':600,'h':70,'opacity':1,
               'size':42,'line_height':1.1,'color':'#ffffff','align':'left','weight':500}
        decoration={'id':4,'kind':'rect','x':80,'y':85,'w':40,'h':20,'opacity':1,'color':'#ff0000','radius':0}
        lesson['scenes']=[
            {'id':'L01','plan':{'mode':'layered','scene':{'start':0,'end':2,'title':'讲师'},'layers':[plate,person,decoration,title]}},
            {'id':'L02','plan':{'mode':'layered','scene':{'start':2,'end':3,'title':'内容'},'layers':[plate,decoration,title]}},
        ]
        with patch('production_render.prepare_pages',side_effect=AssertionError('legacy renderer')),patch(
             'production_layered_design.presenter_png',side_effect=AssertionError('export must retain the green screen')):
            artifact=export_nle(None,project,lesson,work,lambda *args:None,sequence_version=2)
        self.assertTrue(artifact['layered_timeline'])
        from production_media import probe
        self.assertAlmostEqual(probe(work/'讲师完整收音.wav')['duration'],4,places=3)
        with ZipFile(artifact['path']) as package:
            names=package.namelist()
            self.assertEqual(len([n for n in names if n.startswith('图层/')]),2)
            self.assertIn('字幕.srt',names)
            self.assertIn('正机位-未抠像.mp4',names)
            xml=ElementTree.fromstring(package.read('Premiere.xml'))
        tracks=xml.findall('./sequence/media/video/track')
        self.assertEqual(len(tracks),4)
        self.assertEqual(len(tracks[1].findall('clipitem')),1)
        raw=tracks[2].findall('clipitem')
        self.assertEqual([(c.findtext('start'),c.findtext('in'),c.findtext('out')) for c in raw],
                         [('30','0','60'),('90','60','90')])
        self.assertEqual(raw[1].findtext('enabled'),'FALSE')
        self.assertIsNotNone(raw[0].find('filter/effect/parameter/value/horiz'))
        nest=raw[0].find('sequence')
        self.assertEqual(xml.findtext('./sequence/name'),f'{project["name"]} · {lesson["name"]}-V2')
        self.assertEqual(nest.findtext('name'),'讲师 · 整课粗剪-V2')
        self.assertEqual([(c.findtext('in'),c.findtext('out')) for c in nest.findall('./media/video/track/clipitem')],
                         [('0','30'),('60','120')])
        self.assertEqual([c.findtext('in') for c in nest.findall('./media/audio/track/clipitem')],['0','60'])
        self.assertEqual(nest.findall('marker')[1].findtext('in'),'30')
        self.assertEqual([c.findtext('alphatype') for c in tracks[3].findall('clipitem')],['straight','straight'])
        from atomic_json import read
        manifest=read(work/'nle-task.json')['timeline']
        self.assertEqual(manifest['sequenceVersion'],2)
        self.assertTrue(all(s['name'].endswith('-V2') for s in manifest['nestedSequences']))
        self.assertEqual([c['layer_ids'] for c in manifest['video'][3]['clips']],[[4,3],[4,3]])
        with Image.open(next(p for p in (work/'图层').glob('*.png')
                             if p.name in tracks[3].findtext('clipitem/file/name'))) as overlay:
            self.assertEqual(overlay.mode,'RGBA')
            self.assertEqual(overlay.getpixel((0,0))[3],0)
            self.assertEqual(overlay.getpixel((100,90)),(255,0,0,255))

    def test_workbench_delivery_keeps_native_video_and_wraps_pcm_audio_for_browser(self):
        from production_premiere import browser_movie

        source=self.folder/'native.mov'
        output=self.folder/'delivery.mp4'
        ffmpeg=MEDIA_BIN/'ffmpeg.exe'
        run([ffmpeg,'-v','error','-y','-f','lavfi','-i','color=blue:size=64x36:rate=30:duration=1',
             '-f','lavfi','-i','sine=frequency=330:duration=1',
             '-c:v','libx264','-c:a','pcm_s24le',source],30)
        info=browser_movie(source,output,1)
        self.assertEqual({item['codec_name'] for item in info['streams']},{'h264','aac'})
        def bitstream(path):
            return run([ffmpeg,'-v','error','-i',path,'-map','0:v:0','-c:v','copy','-f','h264','pipe:1'],10)
        self.assertEqual(bitstream(source),bitstream(output))

    def test_premiere_project_versions_are_per_lesson_and_include_legacy_deliveries(self):
        from production_premiere import next_premiere_version

        lesson={'artifacts':[]}
        self.assertEqual(next_premiere_version(lesson),1)
        lesson['artifacts']=[
            {'kind':'premiere_video','pr_project':{'path':str(self.folder/'课节.prproj')}},
            {'kind':'premiere_video','pr_project':{'path':str(self.folder/'课节-V2.prproj')}},
            {'kind':'nle_project','path':'unrelated'},
        ]
        self.assertEqual(next_premiere_version(lesson),3)
        lesson['artifacts'].append({'kind':'premiere_video','pr_project':{'path':str(self.folder/'课节-V7.prproj')}})
        self.assertEqual(next_premiere_version(lesson),8)
        self.assertEqual(next_premiere_version(lesson,['课节-V9.prproj','未编号.prproj']),10)

    def test_resuming_approved_native_render_does_not_reopen_premiere(self):
        from decision_service import write_json
        from production_premiere import produce
        from production_store import current_design_signature

        project,lesson,_=side_fixture()
        work=self.folder/'resume'
        saved=work/'premiere-saved'
        saved.mkdir(parents=True)
        movie=saved/'Premiere原生渲染.mp4'
        movie.write_bytes(b'already written by Premiere')
        (saved/'课节.prproj').write_bytes(b'already saved')
        srt=self.folder/'source.srt'
        srt.write_text('字幕',encoding='utf-8')
        write_json(saved/'premiere-task.json',{'timeline':{'durationFrames':90},'matte':{'pedestal':45}})
        write_json(saved/'premiere-ready.json',{
            'design_signature':current_design_signature(lesson),'presenter_clips':1,
            'review':{'model':'fixture','checks':[]},'subtitle_path':str(srt),
        })
        with patch('production_premiere.run') as mcp,patch('production_premiere.await_movie') as ready,patch(
             'production_premiere.browser_movie',return_value={'duration':3}) as delivery:
            result=produce(None,project,lesson,work,lambda *args:None)
        mcp.assert_not_called()
        self.assertEqual(ready.call_args.args[:2],(movie,3))
        delivery.assert_called_once_with(movie,saved/'成片.mp4',3)
        self.assertEqual(result['kind'],'premiere_video')
        self.assertEqual(result['presenter_clips'],1)
        self.assertEqual((saved/'字幕.srt').read_text(encoding='utf-8'),'字幕')

    def test_t09_written_transition_becomes_pending_host_dependency(self):
        from atomic_json import read
        from production_premiere_layers import SECOND, read_project, write_project
        from production_premiere_offline import produce_offline
        from production_store import current_design_signature
        from test_premiere_fps import synthetic_donor, clip

        donor = self.folder/'donor.prproj'
        synthetic_donor(donor)
        name = 'AE.AE_Impact_Plateau_Wipe'
        transition = self.folder/'transition.prproj'
        write_project(transition,ElementTree.fromstring(f"""<PremiereData>
          <VideoTransitionTrackItem ObjectID="30"><TransitionTrackItem>
          <TrackItem><Start>0</Start><End>1</End></TrackItem><Alignment>0</Alignment>
          <MatchName>{name}</MatchName></TransitionTrackItem>
          <VideoFilterComponent ObjectRef="31"/></VideoTransitionTrackItem>
          <VideoFilterComponent ObjectID="31"><MatchName>{name}</MatchName></VideoFilterComponent>
        </PremiereData>"""))
        case = {'id':'wipe','kind':'track_transition','source':{'project_file':str(transition)},
                'source_frames':[],'requires':[],
                'payload':{'id':'30','duration_ticks':SECOND,'match_name':name}}
        plan = {'entries':[{'source':'sample_case','case_id':'wipe','scene_id':'A',
                            'layer_id':1,'phase':'entry','frames':25}]}
        project = fixture()
        project['output'].update(fps=25,fps_confirmed=True)
        project['shared']['sample_project'] = {'path':str(donor),'fingerprint':fingerprint(donor)}
        lesson = project['lessons'][0]
        still = self.folder/'still.png'
        Image.new('RGB',(64,36),'blue').save(still)
        layer = dict(id=1,kind='image',source='illustration',path=str(still),x=0,y=0,w=64,h=36)
        lesson.update(layered_design={'id':'draft'},scenes=[{'id':'A','plan':{
            'mode':'layered','scene':{'start':0,'end':2},'layers':[layer]}}])
        lesson['design_approval'] = {'signature':current_design_signature(lesson)}
        movie = self.folder/'source.mp4'
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-f','lavfi','-i','color=red:s=64x36:r=25:d=2',
             '-f','lavfi','-i','sine=duration=2','-ac',2,'-c:v','libx264','-c:a','aac',movie])
        timeline = {'name':'Main','rate':{'fps':25},'width':1920,'height':1080,'durationFrames':50,
            'files':[{'id':'still','name':still.name,'path':str(still),'durationFrames':250,
                      'video':{'w':64,'h':36,'fps':25,'still':True}},
                     {'id':'movie','name':movie.name,'path':str(movie),'durationFrames':50,
                      'video':{'w':64,'h':36,'fps':25},'audio':{'channels':2,'sampleRate':44100}}],
            'video':[{'name':'V1','clips':[clip('nest',0,25)]},
                     {'name':'V2','clips':[dict(clip('still',0,50),scene_id='A',layer_id=1)]}],
            'audio':[{'name':'A1','clips':[clip('nest',0,25)]}],'markers':[],
            'nestedSequences':[{'id':'nest','name':'Nest','durationFrames':25,'width':1920,'height':1080,
                'video':[{'name':'NV','clips':[clip('movie',0,25)]}],
                'audio':[{'name':'NA','clips':[clip('movie',0,25)]}],'markers':[]}]}
        service = SimpleNamespace(store=SimpleNamespace(owned_path=lambda pid,path:Path(path)),jobs=lambda:[])
        with patch('production_animation_cases.resolve_plan',return_value=(plan,{'wipe':case})), \
             patch('production_premiere.build_timeline',return_value=(self.folder,timeline)), \
             patch('production_premiere_compatibility.inspect',return_value={'status':'ok','templates':{}}):
            artifact = produce_offline(service,project,lesson,self.folder,lambda *_:None)
        root = read_project(artifact['pr_project']['path'])
        self.assertEqual(root.findtext('VideoTransitionTrackItem//MatchName'),name)
        component_id = root.find('VideoTransitionTrackItem/VideoFilterComponent').get('ObjectRef')
        self.assertEqual(root.findtext(f"VideoFilterComponent[@ObjectID='{component_id}']/MatchName"),name)
        report = read(artifact['structure_report']['path'])
        transition_row, = report['timeline_transitions']
        self.assertEqual(transition_row['source'], 'animation_case')
        self.assertEqual(transition_row['transition_id'], root.find('VideoTransitionTrackItem').get('ObjectID'))
        self.assertEqual((transition_row['start_frame'],transition_row['end_frame']), (0,25))
        self.assertEqual(artifact['project_dependencies'],report['project_dependencies'])
        for rows in (artifact['project_dependencies'], artifact['host_review']['dependencies']):
            self.assertEqual([d['kind'] for d in rows if d['match_name']==name], ['transition'])
        row = next(d for d in artifact['host_review']['dependencies'] if d['match_name']==name)
        self.assertEqual((row['kind'],row['category'],row['status']),('transition','third_party','unknown'))
        self.assertEqual((row['count'],row['scenes']),(1,['A']))

    def test_namebar_xml_media_ticks_become_global_animation_frames(self):
        from atomic_json import read
        from test_namebar_rules import NamebarRulesTests, build_sample_project_with_namebar, AssetImports
        case = NamebarRulesTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        donor = build_sample_project_with_namebar(case.root/'curves.prproj', motion_mode='keyframes')
        project = case._make_project(donor)
        uploads = AssetImports(case.service)
        data = case.teacher_bar_a.read_bytes()
        token = uploads.start(dict(project_id=project['id'], lesson_id='lesson', role='teacher_namebar',
                                   files=[dict(name=case.teacher_bar_a.name,size=len(data))]))['upload_id']
        uploads.chunk(token,0,0,data)
        self.assertTrue(uploads.finish(token)['associated'])
        layers = [dict(kind='image',source='background',x=0,y=0,w=1920,h=1080),
                  dict(kind='person',x=0,y=0,w=1920,h=1080),
                  dict(kind='image',source='teacher_namebar',namebar_role='bar',x=180,y=804,w=600,h=120)]
        artifact, _ = case._run_design_and_offline(case.store.load(project['id']),'lesson',layers,'curve-test')
        snapshot = read(artifact['approved_timeline']['path'])
        self.assertEqual(snapshot['animations'],read(artifact['structure_report']['path'])['timeline_animations'])
        self.assertEqual([(r['match_name'],r['edge'],[(k['frame'],k['value']) for k in r['keyframes']])
                          for r in snapshot['animations']],
                         [('AE.ADBE Opacity','head',[(180,0),(190,100)]),
                          ('AE.ADBE Opacity','tail',[(290,100),(300,0)])])

    def test_pr_effect_windows_match_frozen_xml_and_retry(self):
        from atomic_json import read
        from production_premiere_layers import frame_ticks, read_project
        from test_premiere_fps import PremiereFpsTests, clip

        case = PremiereFpsTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        service, pid, lid = case.delivery_service()
        timeline = case.timeline(25)
        timeline['video'].append(dict(name='art',clips=[dict(clip('still',0,50),scene_id='A',layer_id=1)]))
        donors, edges = {}, {}
        for i, (edge, name) in enumerate([('head','Cross Dissolve'),('tail','AE.AE_Impact_Plateau_Wipe')]):
            node = ElementTree.fromstring(f"""<VideoTransitionTrackItem ObjectID="{i+1}">
                <TransitionTrackItem><TrackItem><Start>0</Start><End>1</End></TrackItem>
                <Alignment>0</Alignment><MatchName>{name}</MatchName></TransitionTrackItem>
                </VideoTransitionTrackItem>""")
            donors[str(i+1)] = node
            edges['picture',edge] = (node,10)
        service.queue(pid,lid,'premiere_produce',dict(fps=25,fps_confirmed=True))
        with patch('production_premiere.build_timeline',return_value=(case.folder,timeline)), \
             patch('production_premiere_layers.sample_motion',return_value=(donors,edges,[])), \
             patch('production_premiere_layers.cue_layers',return_value={'A':{1:(15,'explicit')}}), \
             patch('production_offline_movie._encode', side_effect=RuntimeError('编码故障注入')):
            service._loop()
        def artifact():
            return service.store.load(pid)['lessons'][0]['artifacts'][0]
        failed = artifact()
        self.assertEqual(failed['delivery_status'],'movie_failed')
        snapshot = read(failed['approved_timeline']['path'])
        report = read(failed['structure_report']['path'])
        self.assertEqual(snapshot['layer_windows'][0]['start_frame'],5)
        self.assertEqual(snapshot['transitions'],report['timeline_transitions'])
        root = read_project(failed['path'])
        xml = root.findall('VideoTransitionTrackItem')
        self.assertEqual(len(xml),2)
        step = frame_ticks(25)
        self.assertCountEqual([(node.get('ObjectID'),node.findtext('.//MatchName'),
                                int(node.findtext('TransitionTrackItem/TrackItem/Start','0')),
                                int(node.findtext('TransitionTrackItem/TrackItem/End'))) for node in xml],
                              [(t['transition_id'],t['match_name'],t['start_frame']*step,t['end_frame']*step)
                               for t in snapshot['transitions']])
        service.queue(pid,lid,'premiere_movie_retry',dict(artifact_id=failed['id'],project_sha256=failed['project_sha256']))
        service._loop()
        done = artifact()
        self.assertEqual(done['delivery_status'],'ready_for_host_review',done['delivery_stages'])
        self.assertEqual(done['approved_timeline'],failed['approved_timeline'])
        self.assertEqual(done['movie']['known_differences'],snapshot['known_differences'])
        self.assertEqual(done['movie']['delivery_role'],'offline_preview')
        samples = read(done['movie']['report']['path'])['transition_samples']
        self.assertEqual({s['category'] for s in samples if s['passed']},{'builtin','third_party'})

    def test_top_track_transition_survives_project_readback_and_movie_retry(self):
        from atomic_json import read
        from production_media import sha
        from production_offline_movie import _rgb_frame
        from production_premiere import build_timeline
        from production_premiere_layers import (CLIP_ITEMS, frame_ticks, index, main_video_tracks,
                                                read_project, ref, write_project)
        from production_premiere_offline import extract_transition_overlays
        from production_store import current_design_signature, scene_signature
        from test_premiere_fps import PremiereFpsTests

        case = PremiereFpsTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        # This synthetic donor needs both an alpha movie and an alpha board.
        donor = read_project(case.donor)
        donor.find("Media[FilePath='alpha.png']/FilePath").text = 'alpha.mov'
        still = donor.find("Media[FilePath='still.png']/VideoStream")
        index(donor)[ref(still)].find('AlphaType').text = '1'
        write_project(case.donor, donor)
        service, pid, lid = case.delivery_service()
        stinger = case.folder/'侧板.mov'
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-f','lavfi','-i',
             'color=lime:s=160x90:r=25,format=rgba,fade=in:0:5:alpha=1,fade=out:5:4:alpha=1',
             '-frames:v',10,'-c:v','qtrle','-pix_fmt','argb',stinger])
        project = service.store.load(pid)
        project['background_variants'] = {'transition':[dict(path=str(stinger),fingerprint=fingerprint(stinger))]}
        project['shared'].update({role:dict(path=str(case.movie)) for role in ('intro','outro')})
        lesson = project['lessons'][0]
        lesson['scenes'] = []
        for i, role in enumerate(('full','side')):
            layer = dict(id=1,kind='image',source=role,path=str(case.still),fingerprint=fingerprint(case.still),
                         x=0,y=0,w=1920 if not i else 960,h=1080,opacity=1)
            scene = dict(id=role,plan=dict(mode='layered',visual_mode=role,layers=[layer],
                                          scene=dict(start=i,end=i+1,title=role)))
            scene['approval'] = scene_signature(scene)
            lesson['scenes'].append(scene)
        lesson['design_approval'] = {'signature':current_design_signature(lesson)}
        service.store.save(project,'layout change')

        def artifact():
            result, = service.store.load(pid)['lessons'][0]['artifacts']
            return result

        job = service.queue(pid,lid,'premiere_produce',dict(fps=25,fps_confirmed=True))
        with patch('production_premiere.build_timeline',build_timeline), \
             patch('production_offline_movie._encode',side_effect=RuntimeError('编码故障注入')):
            service._loop()
        self.assertIn('编码故障注入',read(service.jobdir/(job['id']+'.json'))['error'])
        failed = artifact()
        self.assertEqual(failed['delivery_status'],'movie_failed')
        snapshot = read(failed['approved_timeline']['path'])
        report = read(failed['structure_report']['path'])
        timeline = report['movie_inputs']['timeline']
        self.assertEqual(timeline['video'][-1]['name'],'出片转场素材')
        self.assertEqual(snapshot['transition_overlays'],report['transition_overlays'])
        self.assertEqual(snapshot['transition_overlays'],timeline['transition_overlays'])
        overlay, = snapshot['transition_overlays']
        self.assertEqual(snapshot['known_differences'],[])
        root = read_project(failed['path'])
        objects = index(root)
        link, = main_video_tracks(root,objects,timeline)[-1].findall(CLIP_ITEMS)
        node = objects[ref(link)]
        self.assertEqual(node.tag,'VideoClipTrackItem')
        self.assertEqual(node.get('ObjectID'),overlay['clip_id'])
        item = node.find('ClipTrackItem')
        sub = objects[ref(item.find('SubClip'))]
        clip = objects[ref(sub.find('Clip'))].find('Clip')
        ticks = [item.findtext('TrackItem/Start'),item.findtext('TrackItem/End'),
                 clip.findtext('InPoint'),clip.findtext('OutPoint')]
        step = frame_ticks(25)
        self.assertEqual(list(map(int,ticks)),[overlay[k]*step for k in
                         ('start_frame','end_frame','in_frame','out_frame')])
        cut = snapshot['body_offset_frames']+25
        self.assertEqual((overlay['start_frame'],overlay['end_frame'],overlay['frames']),(cut-5,cut+5,10))
        source = objects[ref(clip.find('Source'))]
        media = objects[ref(source.find('MediaSource/Media'))]
        self.assertEqual(media.findtext('FilePath'),overlay['path'])
        self.assertEqual(sha(overlay['path']),overlay['sha256'])
        for field, bad in [(clip.find('InPoint'),str(step)),(item.find('TrackItem/End'),str(step)),
                           (media.find('FilePath'),str(case.movie))]:
            original = field.text
            field.text = bad
            with self.assertRaisesRegex(ValueError,'转场素材'):
                extract_transition_overlays(root,objects,timeline,25)
            field.text = original

        options = dict(artifact_id=failed['id'],project_sha256=failed['project_sha256'])
        service.queue(pid,lid,'premiere_movie_retry',options)
        with patch('production_offline_movie._transition_overlays',return_value=[]):
            service._loop()
        self.assertIn('工程回读不一致：transition_overlays',artifact()['delivery_stages']['movie_rendered']['error'])
        service.queue(pid,lid,'premiere_movie_retry',options)
        with patch('production_premiere_offline.NativeTimeline.write',side_effect=AssertionError('重写工程')):
            service._loop()
        done = artifact()
        self.assertEqual(done['delivery_status'],'ready_for_host_review',done['delivery_stages'])
        self.assertEqual(done['approved_timeline'],failed['approved_timeline'])
        self.assertEqual(sha(done['path']),failed['project_sha256'])
        receipt = read(done['movie']['report']['path'])
        self.assertTrue(receipt['checks']['transition_overlays'])
        sample, = receipt['transition_overlay_samples']
        self.assertEqual((sample['clip_id'],sample['peak_frame']),(overlay['clip_id'],cut))
        self.assertLess(sample['opaque_pixel_diff'],10)
        self.assertGreater(_rgb_frame(done['movie']['path'],cut/25)[540,960,1],220)

    def test_t11_retry_rechecks_disk_bytes_after_queue(self):
        from atomic_json import read
        from test_premiere_fps import PremiereFpsTests

        case = PremiereFpsTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        service, pid, lid = case.delivery_service()
        service.queue(pid,lid,'premiere_produce',{'fps':30,'fps_confirmed':True})
        with patch('production_offline_movie._encode',side_effect=RuntimeError('编码失败')):
            service._loop()
        original = service.store.load(pid)['lessons'][0]['artifacts'][0]
        options = {'artifact_id':original['id'],'project_sha256':original['project_sha256']}
        retry = service.queue(pid,lid,'premiere_movie_retry',options)
        Path(original['path']).write_bytes(b'tampered')
        with patch('production_offline_movie.render_offline_movie') as render:
            service._loop()
            render.assert_not_called()
        blocked = read(service.jobdir/(retry['id']+'.json'))
        self.assertEqual(blocked['status'], 'blocked')
        self.assertIn('工程指纹', blocked['error'])
        self.assertEqual(service.store.load(pid)['lessons'][0]['artifacts'], [original])

    def test_t11_encoding_failure_retains_verified_project_and_retries_only_movie(self):
        from atomic_json import read
        from production_media import sha
        from test_premiere_fps import PremiereFpsTests

        case = PremiereFpsTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        service, pid, lid = case.delivery_service()
        def artifact():
            rows = service.store.load(pid)['lessons'][0]['artifacts']
            self.assertEqual(len(rows), 1)
            return rows[0]

        job = service.queue(pid,lid,'premiere_produce',{'fps':25,'fps_confirmed':True})
        snapshots = []
        def fail_encode(*args, **kwargs):
            snapshots.append(artifact())
            raise RuntimeError('编码故障注入')
        with patch('production_offline_movie._encode',side_effect=fail_encode):
            service._loop()
        failed = read(service.jobdir/(job['id']+'.json'))
        self.assertEqual(failed['status'], 'failed', failed.get('error'))
        self.assertEqual(snapshots[0]['delivery_stages']['movie_rendered']['status'], 'running')
        original = artifact()
        self.assertEqual(original['delivery_status'], 'movie_failed')
        self.assertIn('编码故障注入', original['delivery_stages']['movie_rendered']['error'])
        pr = original['pr_project']
        self.assertEqual(pr['version'], 1)
        self.assertEqual(sha(pr['path']), pr['sha256'])
        report = original['structure_report']
        self.assertEqual(read(report['path'])['project_sha256'], pr['sha256'])
        self.assertEqual(sha(report['path']), report['sha256'])
        stamp = Path(pr['path']).stat().st_mtime_ns
        options = {'artifact_id':original['id'],'project_sha256':pr['sha256']}
        for invalid in (dict(options,artifact_id='wrong'),dict(options,project_sha256='wrong')):
            with self.assertRaises(ValueError):
                service.queue(pid,lid,'premiere_movie_retry',invalid)
        retry = service.queue(pid,lid,'premiere_movie_retry',options)
        with patch('production_premiere_offline.NativeTimeline.write',side_effect=AssertionError('重写工程')):
            service._loop()
        completed = read(service.jobdir/(retry['id']+'.json'))
        self.assertEqual(completed['status'], 'done', completed.get('error'))
        result = artifact()
        for key in ('id','job_id','project_sha256','pr_project','structure_report','project_dependencies'):
            self.assertEqual(result[key], original[key])
        self.assertEqual(Path(pr['path']).stat().st_mtime_ns, stamp)
        self.assertEqual(sha(pr['path']), pr['sha256'])
        self.assertEqual(sha(report['path']), report['sha256'])
        self.assertEqual(result['delivery_status'], 'ready_for_host_review')
        self.assertEqual({k:v['status'] for k,v in result['delivery_stages'].items()},
                         dict.fromkeys(('pr_written','pr_verified','movie_rendered','movie_verified'),'passed'))
        self.assertEqual(sha(result['movie']['path']), result['movie']['sha256'])
        self.assertEqual(read(result['movie']['report']['path'])['status'], 'passed')
        self.assertFalse(list(service.store.folder(pid).rglob('*-V2.prproj')))
        with self.assertRaises(ValueError):
            service.queue(pid,lid,'premiere_movie_retry',options)

    def test_t10_host_preview_requires_owned_audible_independent_export(self):
        from production_premiere_offline import record_host_review
        from production_store import ProjectStore, current_design_signature
        from production_media import sha

        store = ProjectStore(self.folder/'data')
        project = fixture()
        lesson = project['lessons'][0]
        folder = store.folder(project['id'])/'work'/'version'
        folder.mkdir(parents=True)
        pr = folder/'project.prproj'
        pr.write_bytes(b'isolated project')
        def make(path, audio):
            inputs = ['-f','lavfi','-i',audio,'-c:a','aac'] if audio else []
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-f','lavfi','-i','color=red:s=64x36:r=25',
                 *inputs,'-t',.5,'-c:v','libx264',path])
            return path
        offline = make(folder/'offline.mp4','sine=frequency=440')
        clone = folder/'renamed.mp4'
        clone.write_bytes(offline.read_bytes())
        dep = dict(kind='transition',match_name='Example',category='third_party',count=2,scenes=['A'])
        artifact = {'id':'a','kind':'premiere_project','design_signature':current_design_signature(lesson),
                    'pr_project':{'path':str(pr),'sha256':sha(pr),'version':4},
                    'movie':{'path':str(offline),'sha256':sha(offline)},'host_review':{'dependencies':[dep]}}
        lesson['artifacts'].append(artifact)
        store.save(project,'fixture')
        request = dict(artifact_id='a',project_sha256=sha(pr),status='passed',
                       checks=dict(media=True,editability=True,animation=True),
                       dependencies=[dict(dep,status='installed')])
        for path,reason in [(make(folder/'silent.mp4','anullsrc'),'无有效声音'),
                            (make(folder/'mute.mp4',None),'无有效声音'),
                            (offline,'不可复用'),(clone,'不可复用'),
                            (make(folder.parent/'other.mp4','sine=frequency=600'),'工程同目录')]:
            with self.subTest(path=path), self.assertRaisesRegex(ValueError,reason):
                record_host_review(store,project,lesson,dict(request,preview_path=str(path)))
        good = make(folder/'preview.mp4','sine=frequency=880')
        request['preview_path'] = str(good)
        with self.assertRaisesRegex(ValueError,'清单已变化'):
            record_host_review(store,project,lesson,dict(request,dependencies=[dict(dep,category='builtin')]))
        record = record_host_review(store,project,lesson,request)
        self.assertEqual(record['status'],'passed')
        preview = record['preview']
        self.assertEqual((preview['artifact_version'],preview['project_sha256'],preview['sha256']),(4,sha(pr),sha(good)))
        self.assertGreater(preview['max_volume_db'],-60)
        self.assertEqual((preview['width'],preview['height'],preview['fps'],preview['audio_codec']),(64,36,25,'aac'))

    def test_dependency_excludes_only_transition_owned_filters(self):
        from production_premiere_offline import extract_project_dependencies
        root = ElementTree.fromstring("""<PremiereData>
          <VideoFilterComponent ObjectID="1"><MatchName>AE.ADBE Cross Dissolve New</MatchName></VideoFilterComponent>
          <VideoTransitionTrackItem ObjectID="2"><TransitionTrackItem>
            <MatchName>AE.ADBE Cross Dissolve New</MatchName><Component ObjectRef="1"/>
          </TransitionTrackItem></VideoTransitionTrackItem>
          <AudioTransitionTrackItem ObjectID="3"><TransitionTrackItem>
            <MatchName>Custom Fade</MatchName><Component ObjectRef="4"/>
          </TransitionTrackItem></AudioTransitionTrackItem>
          <Component ObjectID="4"><AudioFilterComponent ObjectRef="5"/></Component>
          <AudioFilterComponent ObjectID="5"><MatchName>Custom Fade</MatchName></AudioFilterComponent>
          <AudioFilterComponent ObjectID="6"><MatchName>Custom Fade</MatchName></AudioFilterComponent>
        </PremiereData>""")
        report = {}
        host = extract_project_dependencies(root,report,{})
        expected = [('transition','Custom Fade',1), ('layer','Custom Fade',1)]
        self.assertCountEqual([(d['kind'],d['match_name'],d['count']) for d in host], expected)
        self.assertCountEqual([(d['kind'],d['match_name'],d['count']) for d in report['project_dependencies']],
                              expected + [('transition','AE.ADBE Cross Dissolve New',1)])

    def test_dependency_counts_merge_cases_without_double_counting_xml(self):
        from production_premiere_offline import extract_project_dependencies
        root = ElementTree.fromstring("""<PremiereData>
          <AudioTransitionTrackItem ObjectID="1"><MatchName>Constant Power</MatchName></AudioTransitionTrackItem>
          <VideoFilterComponent ObjectID="2"><MatchName>AE.ADBE Motion</MatchName></VideoFilterComponent>
          <VideoFilterComponent ObjectID="3"><MatchName>AE.ADBE Ultra Key</MatchName></VideoFilterComponent>
          <AudioFilterComponent ObjectID="4"><MatchName>Custom EQ</MatchName></AudioFilterComponent>
          <VideoTransitionTrackItem ObjectID="5"><MatchName>FilmImpact Wipe</MatchName></VideoTransitionTrackItem>
          <VideoTransitionTrackItem ObjectID="6"><MatchName>FilmImpact Wipe</MatchName></VideoTransitionTrackItem>
        </PremiereData>""")
        report = {'transition_evidence':[dict(output_id='5',scene='B',source='fallback'),
                                         dict(output_id='6',scene='A',source='pr_project')],
                  'animation_entries':[dict(case_id='wipe',scene_id='A')]}
        cases = {'wipe':{'requires':[dict(kind='transition',match_name='FilmImpact Wipe'),
                                     dict(kind='layer',match_name='Declared only')]}}
        host = extract_project_dependencies(root,report,cases)
        rows = {d['match_name']:d for d in report['project_dependencies']}
        self.assertNotIn('AE.ADBE Motion',rows)
        self.assertEqual(rows['AE.ADBE Ultra Key']['category'],'builtin')
        self.assertEqual(rows['Constant Power']['category'],'builtin')
        self.assertEqual({d['match_name'] for d in host},{'FilmImpact Wipe','Custom EQ','Declared only'})
        wipe = rows['FilmImpact Wipe']
        self.assertEqual((wipe['count'],wipe['scenes'],wipe['source_type']),(2,['A','B'],'fallback'))

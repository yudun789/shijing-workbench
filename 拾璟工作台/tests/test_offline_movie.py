import tempfile
import unittest
from pathlib import Path

from PIL import Image

from core import MEDIA_BIN
from production_media import probe, run, sha
from production_offline_movie import render_offline_movie


class OfflineMovieTests(unittest.TestCase):
    def test_green_screen_presenter_and_layer_render_h264_aac(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            work = Path(temporary)
            video = work/'source.mp4'
            audio = work/'voice.wav'
            background = work/'background.png'
            Image.new('RGBA', (1920,1080), (12,25,48,255)).save(background)
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi','-i',
                 'color=c=green:s=64x36:r=30:d=1','-frames:v','30','-c:v','libx264',video])
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi','-i',
                 'sine=frequency=440:duration=1','-c:a','pcm_s16le',audio])
            layers = [
                {'id':'bg','kind':'image','source':'figure','path':str(background),
                 'x':0,'y':0,'w':1920,'h':1080,'opacity':1},
                {'id':'person','kind':'person','x':100,'y':100,'w':480,'h':270,'opacity':1,
                 'keying':{'method':'colorkey','color':'0x008000','similarity':.2,'blend':.05,'despill':0}},
            ]
            lesson = {'assets':{'main_video':{'path':str(video)}},
                      'selected_audio':{'path':str(audio)},'duration':1,
                      'kept_spans':[{'source_start':0,'output_start':0,'output_end':1}],
                      'scenes':[{'id':'scene','plan':{'mode':'layered','scene':{'start':0,'end':1},
                                                   'layers':layers}}]}
            movie = render_offline_movie(None,{'shared':{},'output':{}},lesson,
                                         {'files':[],'video':[]},layers[1]['keying'],work,work,
                                         lambda *_:None,fps=30)
            info = probe(movie['path'])
            self.assertEqual(movie['sha256'], sha(movie['path']))
            self.assertGreater(movie['duration'], 0)
            self.assertTrue(any(s['codec_type']=='video' and s['codec_name']=='h264' and
                                (s['width'],s['height'])==(1920,1080) for s in info['streams']))
            self.assertTrue(any(s['codec_type']=='audio' and s['codec_name']=='aac' for s in info['streams']))

    def test_moving_full_board_keeps_static_foreground_visible(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            work = Path(temporary)
            moving = work/'board.mp4'
            audio = work/'voice.wav'
            foreground = work/'foreground.png'
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi','-i',
                 'color=c=red:s=64x36:r=25:d=1','-frames:v','25','-c:v','libx264',moving])
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi','-i',
                 'sine=frequency=440:duration=1','-c:a','pcm_s16le',audio])
            image=Image.new('RGBA',(1920,1080),(0,0,0,0))
            image.paste((0,0,255,255),(0,0,300,300))
            image.save(foreground)
            layers=[{'id':'board','kind':'image','source':'full','path':str(moving),
                     'moving_asset':{'path':str(moving)},'x':0,'y':0,'w':1920,'h':1080,'opacity':1},
                    {'id':'front','kind':'image','source':'illustration','path':str(foreground),
                     'x':0,'y':0,'w':1920,'h':1080,'opacity':1}]
            lesson={'assets':{'main_video':{'path':str(moving)}},
                    'selected_audio':{'path':str(audio)},'duration':1,
                    'kept_spans':[{'source_start':0,'output_start':0,'output_end':1}],
                    'scenes':[{'id':'scene','plan':{'mode':'layered','scene':{'start':0,'end':1},
                                                 'layers':layers}}]}
            movie=render_offline_movie(None,{'shared':{},'output':{}},lesson,
                                       {'files':[],'video':[]},None,work,work,lambda *_:None,fps=25)
            frame=work/'frame.png'
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-i',movie['path'],
                 '-frames:v','1',frame])
            with Image.open(frame) as result:
                near=result.convert('RGB').getpixel((100,100))
                far=result.convert('RGB').getpixel((1000,500))
            self.assertGreater(near[2],near[0])
            self.assertGreater(far[0],far[2])

    def test_prepositioned_namebar_keeps_canvas_coordinates(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            work = Path(temporary)
            artwork = work/'namebar.png'
            moving = work/'packaged.mov'
            audio = work/'voice.wav'
            image = Image.new('RGBA', (1920,1080), (0,0,0,0))
            image.paste((255,40,20,255), (1200,800,1500,880))
            image.save(artwork)
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-loop','1','-framerate','25',
                 '-i',artwork,'-frames:v','25','-c:v','qtrle','-pix_fmt','argb',moving])
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-f','lavfi','-i',
                 'sine=frequency=440:duration=1','-c:a','pcm_s16le',audio])
            layer = {'id':'bar','kind':'image','source':'teacher_namebar','path':str(moving),
                     'moving_asset':{'path':str(moving),'once':True},
                     'x':1200,'y':800,'w':300,'h':80,'opacity':1}
            lesson = {'assets':{'main_video':{'path':str(moving)}},
                      'selected_audio':{'path':str(audio)},'duration':1,
                      'kept_spans':[{'source_start':0,'output_start':0,'output_end':1}],
                      'scenes':[{'id':'scene','plan':{'mode':'layered',
                                                   'scene':{'start':0,'end':1},
                                                   'layers':[layer]}}]}
            timeline = {'files':[{'id':'packaged','path':str(moving)}],
                        'video':[{'clips':[{'fileId':'packaged','layer_id':'bar',
                                            'start':0,'end':25}]}]}
            movie = render_offline_movie(None,{'shared':{},'output':{}},lesson,timeline,
                                         None,work,work,lambda *_:None,fps=25)
            frame = work/'frame.png'
            run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y','-ss','0.4','-i',movie['path'],
                 '-frames:v','1',frame])
            with Image.open(frame) as result:
                red = result.convert('RGB').getpixel((1350,840))
            self.assertGreater(red[0], 180)
            self.assertLess(red[1], 100)
            self.assertLess(red[2], 100)


class DeliveryMovieTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.sound = self.work/'voice.wav'
        self.background = self.work/'background.png'
        Image.new('RGB', (1920,1080), 'navy').save(self.background)
        self.bg = self.layer('background', self.background, 0, 0, 1920, 1080)
        self.ffmpeg('-f','lavfi','-i','sine=frequency=440:duration=4',self.sound)

    def ffmpeg(self, *args):
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-y',*args])

    def layer(self, role, path, x, y, w, h, moving=False):
        layer = dict(kind='image', source=role, id=role, path=str(path), x=x, y=y, w=w, h=h)
        if moving:
            layer['moving_asset'] = {'path':str(path), 'once':role=='namebar'}
        return layer

    def lesson(self, *scenes):
        return {'assets':{'main_video':{'path':str(self.source)}}, 'duration':len(scenes),
                'selected_audio':{'path':str(self.sound)},
                'kept_spans':[{'source_start':0, 'output_start':0, 'output_end':len(scenes)}],
                'scenes':[{'id':f'S{i}', 'plan':{'mode':'layered','layers':layers,
                           'scene':{'start':i,'end':i+1}}} for i,layers in enumerate(scenes)]}

    def render(self, lesson, timeline=None):
        from atomic_json import read
        movie = render_offline_movie(None,{},lesson,timeline or {},None,self.work,self.work,lambda *_:None,fps=25)
        report = movie['report']
        self.assertEqual(report['sha256'], sha(report['path']))
        self.report = read(report['path'])
        self.assertEqual(self.report['movie_sha256'], sha(movie['path']))
        self.assertEqual(self.report['status'],'passed')
        return movie['path']

    def pixel(self, movie, frame, x, y):
        path = self.work/'frame.png'
        self.ffmpeg('-ss',frame/25,'-i',movie,'-frames:v',1,path)
        with Image.open(path) as image:
            return image.convert('RGB').getpixel((x,y))

    def side_scene(self):
        self.source = self.work/'source.mp4'
        self.ffmpeg('-f','lavfi','-i','color=red:s=160x90:r=25:d=1',self.source)
        return [self.bg, self.layer('side',self.source,0,0,960,540,True)]

    def preview_layer(self, role='illustration'):
        self.source = self.work/'red.png'
        Image.new('RGB', (400,100), 'red').save(self.source)
        return self.layer(role, self.source, 100, 200, 400, 100)

    def test_overlay_frame_validation_and_detached_snapshot(self):
        from production_approved_timeline import build_approved_timeline
        timing = dict(fps=25, body_frames=10, body_offset_frames=0, total_frames=10)
        def freeze(overlays):
            return build_approved_timeline({'kept_spans':[]}, version=1, audio_plan=timing,
                                           encoder={}, objects=[], transition_overlays=overlays)
        row = dict(start_frame=0, end_frame=1, in_frame=0, out_frame=1, path='test.png')
        snapshot = freeze(iter([row]))
        self.assertEqual(snapshot['transition_overlays'], [row])
        self.assertEqual(snapshot['known_differences'], [])
        for key, value in [('start_frame',False), ('end_frame',True), ('in_frame',False),
                           ('out_frame',True), ('frames',True), ('frames',1.0), ('frames',2),
                           ('start_frame',-1), ('end_frame',0), ('end_frame',11), ('in_frame',-1),
                           ('out_frame',2), ('path',' '), ('path',None)]:
            with self.subTest(key=key,value=value), self.assertRaises(ValueError):
                freeze([dict(row, **{key:value})])
        row['path'] = 'changed.png'
        self.assertEqual(snapshot['transition_overlays'][0]['path'], 'test.png')

    def test_top_track_alpha_continuity_peak_and_missing_overlay(self):
        from atomic_json import read
        from production_offline_movie import _transition_overlay_samples, verify_offline_movie

        self.source = self.background
        second = self.work/'green.png'
        Image.new('RGB',(1920,1080),(0,120,0)).save(second)
        lesson = self.lesson([self.bg], [dict(self.bg,path=str(second))])
        # Outside the source in/out there are brighter frames. Inside, the unique
        # peak is the first frame of S1, between two different opaque colours.
        for i, color in enumerate(['white', None, 'red', 'yellow', 'magenta', 'cyan', 'red', None, 'white']):
            art = Image.new('RGBA',(160,90))
            if color:
                w = 160 if i in (0,8) else 120 if i == 4 else 80
                art.paste(color,(80-w//2,0,80+w//2,90))
            art.save(self.work/f'frame{i}.png')
        row = {'name':'layout', 'id':'top', 'production_transition':True, 'fileId':'asset',
               'start':22, 'end':29, 'in':1, 'out':8}
        for codec, ext, options in [('qtrle','mov',['-pix_fmt','argb']),
                                    ('prores_ks','mov',['-profile:v','4','-pix_fmt','yuva444p10le']),
                                    ('libvpx-vp9','webm',['-pix_fmt','yuva420p','-lossless','1','-g','30'])]:
            with self.subTest(codec=codec):
                source = self.work/f'{codec}.{ext}'
                self.ffmpeg('-framerate',25,'-i',self.work/'frame%d.png','-c:v',codec,*options,source)
                timeline = dict(files=[dict(id='asset',path=str(source))],
                                video=[dict(clips=[dict(row,enabled=False),row])])
                movie = self.render(lesson, timeline)
                approved = read(self.work/'课节-V1-已批准时间线.json')
                self.assertEqual(approved['transition_overlays'], [dict(name='layout',clip_id='top',
                    path=str(source),sha256=sha(source),start_frame=22,end_frame=29,
                    in_frame=1,out_frame=8,frames=7,motion_asset=True)])
                self.assertEqual(approved['known_differences'], [])
                self.assertTrue(self.report['checks']['transition_overlays'])
                sample, = self.report['transition_overlay_samples']
                self.assertTrue(sample['passed'])
                self.assertEqual(sample['peak_frame'], 25)
                self.assertAlmostEqual(sample['peak_alpha_coverage'], .75, delta=.02)
                self.assertLess(sample['opaque_pixel_diff'], 10)
                if codec != 'qtrle':
                    self.assertEqual(self.report['cache_stats']['segment_hits'], 2)
                    self.assertEqual(self.report['cache_stats']['segment_misses'], 2)
                for frame, expected in [(22,(0,0,128)), (24,(255,255,0)), (25,(255,0,255)),
                                        (26,(0,255,255)), (28,(0,120,0))]:
                    for actual, target in zip(self.pixel(movie,frame,960,540), expected):
                        self.assertAlmostEqual(actual,target,delta=10,msg=(codec,frame))
                self.assertGreater(self.pixel(movie,24,50,540)[2], 110)
                self.assertGreater(self.pixel(movie,25,50,540)[1], 105)
        plain = self.render(lesson, dict(timeline, transition_overlays=[]))
        self.assertTrue(self.report['checks']['transition_overlays'])
        self.assertEqual(self.report['transition_overlay_samples'], [])
        missing, = _transition_overlay_samples(plain, 25, approved)
        self.assertFalse(missing['passed'])
        self.assertGreater(missing['opaque_pixel_diff'], 100)
        with self.assertRaisesRegex(ValueError, '顶轨转场素材'):
            verify_offline_movie(plain, 25, 50, timeline=approved)
        self.assertFalse(read(self.work/'课节-V1-成片回读.json')['checks']['transition_overlays'])

    def test_still_overlay_is_centered_and_visibility_uses_uncovered_frame(self):
        layers = self.side_scene()
        source = self.work/'square.png'
        Image.new('RGBA',(90,90),'lime').save(source)
        overlay = dict(name='square',clip_id='png',path=str(source),start_frame=5,end_frame=20,
                       in_frame=0,out_frame=15,motion_asset=False)
        movie = self.render(self.lesson(layers),dict(transition_overlays=[overlay]))
        self.assertGreater(self.pixel(movie,19,960,540)[1], 220)
        self.assertGreater(self.pixel(movie,19,200,200)[0], 220)
        self.assertLess(self.pixel(movie,20,960,540)[1], 20)
        self.assertTrue(self.report['checks']['transition_overlays'])
        self.assertNotIn(round(self.report['keyframe_samples'][0]['at_seconds']*25), range(5,20))

    def test_dissolve_progress_survives_window_split_and_tail(self):
        from atomic_json import read
        from production_offline_movie import _transition_samples
        layer = dict(self.preview_layer(), reveal_at=.48)
        split = dict(layer, id='other', x=800, reveal_at=.28)
        effect = dict(scene_id='S0', layer_id=layer['id'], clip_id='clip',
                      match_name='Cross Dissolve', category='builtin', frames=10)
        timeline = dict(layer_windows=[dict(scene_id='S0', layer_id=layer['id'], clip_id='clip',
                                             start_frame=2, end_frame=25)],
                        transitions=[dict(effect, edge='head', start_frame=2, end_frame=12),
                                     dict(effect, edge='tail', start_frame=15, end_frame=25)])
        lesson = self.lesson([self.bg, layer, split])
        movie = self.render(lesson, timeline)
        self.assertEqual(self.report['known_differences'], [])
        self.assertTrue(self.report['checks']['transitions'])
        self.assertTrue(self.report['transition_samples'][0]['passed'])
        approved = read(self.work/'课节-V1-已批准时间线.json')
        self.assertEqual(approved['transitions'], timeline['transitions'])
        self.assertEqual(approved['objects'][1]['start_frame'], 2)
        for frame, expected in [(2,0),(6,102),(7,128),(11,230),(12,255),(15,255),(20,128),(24,26)]:
            self.assertAlmostEqual(self.pixel(movie,frame,250,250)[0], expected, delta=8)
        cut = self.render(lesson, dict(layer_windows=[dict(timeline['layer_windows'][0], start_frame=7)]))
        self.assertFalse(next(_transition_samples(cut, 25, approved, lesson))['passed'])

    def test_dip_to_black_preserves_alpha_and_progress_across_split(self):
        layer = self.preview_layer()
        other = dict(layer, id='other', x=800, reveal_at=.2)
        row = dict(scene_id='S0', layer_id=layer['id'], match_name='AE.ADBE Dip to Black',
                   category='builtin', frames=10)
        movie = self.render(self.lesson([self.bg,layer,other]), dict(transitions=[
            dict(row,edge='head',start_frame=0,end_frame=10),
            dict(row,edge='tail',start_frame=15,end_frame=25)]))
        for frame, expected in [(0,0),(5,128),(9,230),(15,255),(20,128),(24,26)]:
            red, _, blue = self.pixel(movie,frame,200,250)
            self.assertAlmostEqual(red, expected, delta=8)
            self.assertLess(blue, 8)

    def test_directional_wipe_on_continuous_side_and_differences(self):
        layers = self.side_scene()
        effect = dict(scene_id='board', layer_id='board:side', board_role='side', edge='head',
                      match_name='AE.AE_Impact_Plateau_Wipe', category='third_party',
                      start_frame=0, end_frame=21, frames=21)
        movie = self.render(self.lesson(layers), dict(transitions=[effect]))
        self.assertEqual(self.report['delivery_role'], 'offline_preview')
        self.assertEqual(self.report['known_differences'], [dict(kind='transition',
            match_name=effect['match_name'], category='third_party', count=1, scenes=['board'],
            approximation='directional_soft_wipe_fade', preview_only=True, host_authoritative=True,
            note='离线预览使用平滑方向擦除与渐隐近似，最终效果以 Premiere 宿主渲染为准')])
        self.assertTrue(self.report['transition_samples'][0]['passed'])
        self.assertGreaterEqual(self.report['keyframe_samples'][0]['at_seconds'], 21/25)
        self.assertLess(self.pixel(movie,0,100,100)[0], 10)
        self.assertAlmostEqual(self.pixel(movie,10,100,100)[0], 128, delta=8)
        self.assertLess(self.pixel(movie,10,800,100)[0], 10)
        self.assertGreater(self.pixel(movie,20,800,100)[0], 240)

    def test_namebar_position_scale_and_opacity_keyframes(self):
        from atomic_json import read
        bar = self.preview_layer('namebar')
        def curve(name, key, a, b):
            return dict(scene_id='S0', layer_id='namebar', edge='head', parameter_id=key,
                        match_name='AE.ADBE '+name, start_frame=0, end_frame=20,
                        keyframes=[dict(frame=0,value=a),dict(frame=20,value=b)])
        curves = [curve('Opacity','1',0,100), curve('Motion','1',[0,0],[.2,0]),
                  curve('Graphic Group','2',50,100)]
        movie = self.render(self.lesson([self.bg,bar]), dict(animations=curves))
        approved = read(self.work/'课节-V1-已批准时间线.json')
        self.assertEqual(approved['animations'],curves)
        self.assertLess(self.pixel(movie,0,300,250)[0],10)
        self.assertLess(self.pixel(movie,10,310,250)[0],10)
        self.assertAlmostEqual(self.pixel(movie,10,490,250)[0],128,delta=8)
        self.assertGreater(self.pixel(movie,19,750,250)[0],225)
        self.assertGreater(self.pixel(movie,23,750,250)[0],240)

    def test_t01_side_between_opaque_background_text_and_person(self):
        layers = self.side_scene()
        person = dict(id='person',kind='person',x=0,y=0,w=320,h=180,
                      keying={'method':'colorkey','color':'0x008000','similarity':.2,'blend':.05,'despill':0})
        layers.append(person)
        self.source = self.work/'teacher.mp4'
        self.ffmpeg('-f','lavfi','-i','color=yellow:s=160x90:r=25:d=1',self.source)
        for role,y in [('title',20),('body',100)]:
            png = self.work/(role+'.png')
            Image.new('RGB',(400,40),'white').save(png)
            layers.append({**self.layer(role,png,0,y,400,40),'kind':'text','role':role})
        movie = self.render(self.lesson(layers))
        self.assertGreater(self.pixel(movie,10,800,400)[0],200)
        self.assertGreater(self.pixel(movie,10,1200,400)[2],90)
        self.assertGreater(self.pixel(movie,10,140,80)[1],200)
        for y in (40,120):
            self.assertGreater(min(self.pixel(movie,10,140,y)),200)
        self.assertEqual(self.report['keyframe_samples'][0]['role'],'side_board')

    def test_t02_same_id_namebars_use_their_own_scene(self):
        files,clips,scenes = [],[],[]
        for i,x in enumerate((100,1200)):
            png = self.work/f'bar{i}.png'
            art = Image.new('RGBA',(1920,1080))
            art.paste('red',(x,600,x+300,700))
            art.save(png)
            self.source = self.work/f'bar{i}.mov'
            self.ffmpeg('-loop','1','-framerate','25','-i',png,'-frames:v',25,'-c:v','qtrle','-pix_fmt','argb',self.source)
            files.append(dict(id=i,path=str(self.source)))
            clips.append(dict(fileId=i,scene_id=f'S{i}',layer_id='namebar',start=i*25,end=(i+1)*25))
            scenes.append([self.bg,self.layer('namebar',Path(files[0]['path']),x,600,300,100,True)])
        movie = self.render(self.lesson(*scenes),{'files':files,'video':[{'clips':clips}]})
        self.assertEqual(len(self.report['keyframe_samples']),2)
        for frame,here,other in [(10,200,1300),(35,1300,200)]:
            self.assertGreater(self.pixel(movie,frame,here,650)[0],200)
            self.assertLess(self.pixel(movie,frame,other,650)[0],40)

    def test_t03_letter_cues_keep_stable_loop_phase(self):
        self.source = self.work/'cycle.mp4'
        self.ffmpeg('-f','lavfi','-i','color=red:s=160x90:r=25:d=0.48,drawbox=color=blue:t=fill:enable=gte(n\\,6)',
                    self.source)
        layers = [self.layer('full',self.source,0,0,1920,1080,True)]
        for i,frame in enumerate((4,9,13,18)):
            layers.append({**self.layer(str(i),self.background,0,0,160,90),'kind':'text','role':'body','reveal_at':frame/25})
        span = dict(first=2,end=10,cycle=8,origin_frame=0)
        clip = dict(board_role='full',fileId='board',start=0,end=25,loop_span=span)
        timeline = {'files':[dict(id='board',path=str(self.source))],'video':[{'clips':[clip]}]}
        for prepared in (True,False):
            with self.subTest(prepared=prepared):
                movie = self.render(self.lesson(layers),timeline if prepared else {})
                for frame in (3,4,7,8,10,13,18,20,24):
                    red,_,blue = self.pixel(movie,frame,700,500)
                    self.assertEqual(red>blue,frame%8<4 if prepared else frame%12<6, frame)

    def test_movie_readback_rejects_damaged_deliveries_and_writes_report(self):
        from atomic_json import read
        from production_offline_movie import verify_offline_movie
        lesson = self.lesson(self.side_scene())
        for fault,check in [('no_audio','stream_format'),('silent','audio_audible'),
                            ('short','frame_count'),('covered','keyframe_visibility'),('black','black_screen')]:
            with self.subTest(fault=fault):
                movie = self.work/(fault+'.mp4')
                duration = 3 if fault=='black' else 1
                sound = 'anullsrc=r=48000:cl=stereo' if fault=='silent' else 'sine=frequency=440'
                audio = [] if fault=='no_audio' else ['-f','lavfi','-i',sound,'-ar',48000,'-ac',2,'-c:a','aac']
                color = 'black' if fault=='black' else 'navy'
                self.ffmpeg('-f','lavfi','-i',f'color={color}:s=1920x1080:r=25',*audio,'-t',duration,
                            '-c:v','libx264','-preset','ultrafast',movie)
                with self.assertRaisesRegex(ValueError,'成片回读未通过'):
                    verify_offline_movie(movie,25,50 if fault=='short' else duration*25,
                                         lesson=lesson if fault=='covered' else None,version=3)
                report = read(self.work/'课节-V3-成片回读.json')
                self.assertEqual(report['movie_sha256'],sha(movie))
                self.assertEqual(report['status'],'failed')
                self.assertTrue(report['issues'])
                self.assertFalse(report['checks'][check])
                if fault=='covered':
                    self.assertFalse(report['keyframe_samples'][0]['passed'])

    def test_board_clock_tracks_intro_and_merged_scene_origin(self):
        from production_media import fingerprint
        from production_premiere_timeline import board_tracks
        layers = self.side_scene()[1:]
        layers[0]['moving_asset']['fingerprint'] = fingerprint(self.source)
        scenes = self.lesson(layers,layers,[{**layers[0],'x':10}])['scenes']
        def clip(key,name,at,length,start=0):
            return dict(fileId=key,start=round(at*25),end=round((at+length)*25))
        tracks = board_tracks(None,{},scenes,{},self.work,2,lambda *args,**kw:'source',clip,
                              lambda *args,**kw:'nest',fps=25)
        merged,single = tracks[0]['clips']
        self.assertNotIn('scene_id',merged)
        self.assertEqual(merged['board_role'],'side')
        self.assertEqual(merged['loop_span'],dict(first=0,end=25,cycle=25,origin_frame=50))
        self.assertEqual((single['scene_id'],single['layer_id']),('S2','side'))
        self.assertEqual(single['loop_span']['origin_frame'],100)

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

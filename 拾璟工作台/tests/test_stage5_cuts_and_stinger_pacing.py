import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from core import MEDIA_BIN
from production_media import fingerprint, run
from production_nle import learn_stinger_pacing, production_transition_track
from production_premiere_layers import SECOND, index, read_project
from production_premiere_offline import extract_transition_overlays
from production_service import ProductionService


BASE = Path(__file__).resolve().parents[1]


def sample(path, media, *, gap=0, speed=3, source_gap=0):
    refs, items = [], []
    for i, (a, b) in enumerate(((0, .56), (.56, 1))):
        refs.append(f'<TrackItem ObjectRef="v{i}"/>')
        items.append(f"""
        <VideoClipTrackItem ObjectID="v{i}"><ClipTrackItem><TrackItem>
        <Start>{round((5+a+i*gap)*SECOND)}</Start><End>{round((5+b+i*gap)*SECOND)}</End>
        </TrackItem><SubClip ObjectRef="s{i}"/></ClipTrackItem></VideoClipTrackItem>
        <SubClip ObjectID="s{i}"><Clip ObjectRef="c{i}"/></SubClip>
        <VideoClip ObjectID="c{i}"><Clip><Source ObjectRef="source"/>
        <InPoint>{round((a*speed+i*source_gap)*SECOND)}</InPoint>
        <OutPoint>{round((b*speed+i*source_gap)*SECOND)}</OutPoint></Clip></VideoClip>""")
    xml = f"""<PremiereData>
    <Sequence><Timebase>{SECOND//25}</Timebase><TrackGroups><TrackGroup>
    <Second ObjectRef="g"/></TrackGroup></TrackGroups></Sequence>
    <VideoTrackGroup ObjectID="g"><Track ObjectURef="video"/></VideoTrackGroup>
    <VideoClipTrack ObjectUID="video"><ClipTrack><ClipItems><TrackItems>
    {''.join(reversed(refs))}</TrackItems></ClipItems></ClipTrack></VideoClipTrack>
    {''.join(items)}
    <VideoMediaSource ObjectID="source"><MediaSource><Media ObjectURef="asset"/></MediaSource></VideoMediaSource>
    <Media ObjectUID="asset"><FilePath>/archive/{media.name}</FilePath></Media>
    </PremiereData>"""
    path.write_bytes(gzip.compress(xml.encode(), mtime=0))


class StageFiveCutsAndPacing(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=BASE/'tests')
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.path = self.work/'sample.prproj'
        self.media = self.work/'overlay.mov'
        sample(self.path, self.media)

    def service(self):
        with patch.object(ProductionService, '_start'):
            service = ProductionService(None, None, None, self.work/'projects')
        project = service.store.create('测试')
        return service, service.store.add_lesson(project['id'], '测试')

    def test_sample_links_continuity_and_no_evidence(self):
        p = learn_stinger_pacing(self.path, transition_assets=[{'path':str(self.media)}])
        self.assertEqual(p['sample_sha256'], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(p['observation_count'], 1)
        self.assertEqual(p['observations'][0]['clip_ids'], ['v0','v1'])
        self.assertEqual((p['source_duration_sec'], p['target_duration_sec'],
                          p['speed_ratio'], p['pre_cut_ratio']), (3, 1, 3, .56))
        self.assertIs(p['confirmed'], False)
        self.assertIsNone(learn_stinger_pacing(self.path, transition_assets=['different.mov']))
        for gap, source_gap, count in ((.04, .08, 1), (.041, 0, 2), (0, .081, 2)):
            sample(self.path, self.media, gap=gap, source_gap=source_gap)
            self.assertEqual(learn_stinger_pacing(self.path)['observation_count'], count)
        sample(self.path, self.media, speed=1)
        self.assertIsNone(learn_stinger_pacing(self.path))
        self.assertIsNone(learn_stinger_pacing(self.path, transition_assets=[self.media]))
        self.path.write_bytes(gzip.compress(b'<PremiereData/>'))
        self.assertIsNone(learn_stinger_pacing(self.path))

    def check_overlay(self, row, fps, frames):
        # Rebind the same MOV through native ObjectRef links and verify the movie input.
        root = read_project(self.path)
        objects = index(root)
        objects['asset'].find('FilePath').text = str(row['path'])
        track = objects['video'].find('.//TrackItems')
        track.remove(track[0])
        start = round(row['start']*fps)
        end = start+frames
        step = SECOND//fps
        item = objects['v0'].find('ClipTrackItem/TrackItem')
        item.find('Start').text = str(start*step)
        item.find('End').text = str(end*step)
        objects['c0'].find('Clip/OutPoint').text = str(frames*step)
        clip = {**row,'name':'test','fileId':'f','start':start,'end':end,'in':0,'out':frames}
        timeline = dict(files=[dict(id='f',path=str(row['path']))],video=[dict(clips=[clip])])
        overlay, = extract_transition_overlays(root,objects,timeline,fps)
        self.assertEqual((overlay['start_frame'],overlay['end_frame'],overlay['frames']),(start,end,frames))
        self.assertEqual(overlay['path'],str(row['path']))
        self.assertEqual(overlay['sha256'],hashlib.sha256(row['path'].read_bytes()).hexdigest())
        item.find('End').text = str((end+1)*step)
        with self.assertRaisesRegex(ValueError,'起止帧'):
            extract_transition_overlays(root,objects,timeline,fps)

    def test_alpha_timing_confirmation_cache_and_invalidated_sample(self):
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-f','lavfi','-i',
             'color=red@0.5:size=96x54:rate=30:duration=3,format=rgba',
             '-c:v','prores_ks','-profile:v','4','-pix_fmt','yuva444p10le',self.media])
        service, project = self.service()
        project['shared']['sample_project'] = {'path':str(self.path),'fingerprint':fingerprint(self.path)}
        project['background_variants'] = {'transition':[{'path':str(self.media)}]}
        service.store.save(project,'fixture')
        pid = project['id']
        lesson = {'scenes':[{'id':str(i),'plan':{'visual_mode':mode,'scene':{'start':i*5,'end':i*5+5}}}
                            for i, mode in enumerate(('full','side'))]}

        def action(**args):
            service.action(dict(project_id=pid,action='confirm_stinger_pacing',**args))
            return service.store.load(pid)['stinger_pacing']

        def render(fps, expected, at):
            track = production_transition_track(service, service.store.load(pid), lesson, self.work, 0,
                lambda p,**kw:p, lambda p,name,start,length:dict(path=p,start=start,length=length), fps=fps)
            row, = track['clips']
            self.assertAlmostEqual(row['start'],at)
            self.assertEqual(row['length'],expected/fps)
            stream = json.loads(run([MEDIA_BIN/'ffprobe.exe','-v','error','-count_frames','-select_streams','v:0',
                '-show_entries','stream=nb_read_frames,pix_fmt','-of','json',row['path']]))['streams'][0]
            self.assertEqual(int(stream['nb_read_frames']),expected)
            self.assertTrue(stream['pix_fmt'].startswith('yuva'))
            self.assertEqual('stinger_pacing' in row,expected==fps)
            if expected==fps:
                self.check_overlay(row,fps,expected)
            return row['path']

        self.assertFalse(action(refresh=True,confirmed=True)['confirmed'])
        original = render(30,90,3.5)
        self.assertTrue(action(confirmed=True)['confirmed_at'])
        self.assertNotEqual(render(30,30,4.44),original)
        render(25,25,4.44)
        self.assertFalse(action(confirmed=False)['confirmed'])
        self.assertEqual(render(30,90,3.5),original)
        action(confirmed=True)
        sample(self.path,self.media,speed=2)
        self.assertEqual(render(30,90,3.5),original)
        self.assertFalse(service.state(pid)['project']['stinger_pacing']['confirmed'])
        with self.assertRaisesRegex(ValueError,'重新学习'):
            action(confirmed=True)
        self.assertFalse(action(refresh=True)['confirmed'])

    def test_combined_batch_and_undo(self):
        service, project = self.service()
        lesson = project['lessons'][0]
        self.media.write_bytes(b'test')
        lesson.update(assets={'main_video':{'path':str(self.media)}},sync_confirmed=True,
                      selected_audio={'path':str(self.media),'channel':'stereo','stream_index':0},
                      cut_candidates=[dict(id='a',start=2,end=4,reason='silence')],
                      artifacts=[{'id':'old'}])
        rev = service.store.save(project,'fixture')['revision']
        ids = dict(project_id=project['id'],lesson_id=lesson['id'])
        with patch('production_media.probe',return_value={'duration':10}), patch.object(service,'_complete_rough_queue'):
            service.action(dict(ids,action='cuts_confirm',workspace_batch=True,expected_revision=rev,
                                selected_suggestions=['a'],ranges=[dict(start=1,end=3)]))
            current = service.store.load(project['id'])['lessons'][0]
            receipt = current['last_cut_receipt']
            self.assertEqual(receipt['net_deleted_seconds'],3)
            service.action(dict(ids,action='undo_cut_batch',batch_id=receipt['batch_id']))
            restored = service.store.load(project['id'])['lessons'][0]
            self.assertEqual(restored['cuts'],[])
            self.assertEqual(restored['cut_candidates'],lesson['cut_candidates'])
            self.assertEqual(restored['artifacts'],lesson['artifacts'])

    def test_workspace_and_keyboard_in_node_vm(self):
        script = r"""
const vm=require('node:vm'),assert=require('node:assert/strict'),fs=require('node:fs');
let keydown,dialog=false;
const document={activeElement:null,querySelector:s=>s==='dialog[open]'&&dialog,
 addEventListener:(type,fn)=>{if(type==='keydown')keydown=fn}};
const ctx=vm.createContext({assert,document,tab:'cuts',esc:String,cutTime:String,scriptDiffBasis:()=>'',cutSuggestions:()=>[],
 sourceCutPlayer:()=>'<video id="cut-source-video"></video>',roughAudioPanel:()=>'<canvas></canvas>',
 cutTimelineMarkup:()=>'<div class="source-track"></div>',cutReviewTable:()=>'',cutReceipt:()=>''});
vm.runInContext(fs.readFileSync('web/production_cuts_workspace.js','utf8'),ctx);
vm.runInContext(`
 const l={assets:{main_video:{}},words:[{text:'a',start:0,end:.2},{text:'b',start:.3,end:.5},{text:'c',start:2,end:3}],
  script_differences:[{spoken:'abc',script:'xyz',start:2}],scenes:[{plan:{scene:{start:0,end:2}}},
  {plan:{scene:{source_kept_spans:[{source_start:6,source_end:9}]}}},{plan:{scene:{start:8,end:10}}}]};
 const html=cutsWorkspace(l);
 for(const part of ['cut-column cut-copy','cut-column cut-monitor','cut-column cut-decisions','cut-dual','source-track',
  'cut-projected','cut-summary','abc','xyz','data-speech="2"','confirm-cuts'])assert.ok(html.includes(part),part);
 assert.equal(cutSentences(l.words).length,2);
 const clock=cutClock(12,[{start:4,end:6}]);
 assert.equal(clock.output(5),4);assert.equal(clock.source(4),6);assert.equal(clock.source(7),9);
 const summary=cutBatchSummary(l,clock,[{start:1,end:4},{start:3,end:5}],[{start:2,end:7}],true);
 assert.deepEqual(summary.ranges,[{start:1,end:4},{start:6,end:7}]);
 assert.equal(cutSummaryText(summary),'合并后 2 段 · 净删 4.00 秒 · 影响 2 幕');
 const events=[];
 const p={paused:true,currentTime:2,playbackRate:1,pause(){this.paused=true}};
 cutDesk={active:p,fps:25,play(){p.paused=false},remove:undo=>events.push(undo?'undo':'delete'),
  mark:key=>events.push(key),confirm:()=>events.push('confirm')};
 globalThis.p=p;globalThis.events=events;
`,ctx);
function press(key,ctrlKey=false,blocked=false){
 let handled=false;
 keydown({key,ctrlKey,preventDefault(){handled=true}});
 assert.equal(handled,!blocked,key);
}
const p=ctx.p;
press(' ');assert.equal(p.paused,false);press(' ');assert.equal(p.paused,true);
for(const rate of [1,1.5,2,1]){press('L');assert.equal(p.playbackRate,rate);assert.equal(p.paused,false)}
press('K');assert.equal(p.paused,true);
press('J');assert.equal(p.currentTime,1);
press('ArrowLeft');assert.equal(p.currentTime,.96);press('ArrowRight');assert.equal(p.currentTime,1);
for(const k of ['I','O','Enter','Delete','Backspace'])press(k);
press('z',true);press('Enter',true);
assert.deepEqual(Array.from(ctx.events),['i','o','enter','delete','delete','undo','confirm']);
function blocked(){
 for(const k of [' ','j','k','l','i','o','Enter','Delete','Backspace','ArrowLeft','ArrowRight'])press(k,false,true);
 press('z',true,true);press('Enter',true,true);
}
for(const tagName of ['INPUT','TEXTAREA','SELECT']){document.activeElement={tagName};blocked()}
document.activeElement={isContentEditable:true};blocked();
document.activeElement={closest:s=>s==='[contenteditable]'};blocked();
document.activeElement=null;dialog=true;blocked();dialog=false;ctx.tab='materials';blocked();
assert.equal(ctx.events.length,7);assert.equal(p.currentTime,1);
"""
        subprocess.run(['node','-'], cwd=BASE, input=script, text=True, encoding='utf8', check=True)

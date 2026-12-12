import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from atomic_json import read
from decision_engine import digest
from production_pipeline import execute_job
from production_service import JobStopped, ProductionService
from production_workflow import rough_audio_signature
from test_project_layout_rules import fixture


class StageTwoTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        with patch.object(ProductionService, '_start'):
            self.service = ProductionService(None, None, None, self.root / 'projects')
        self.service._start = lambda: None
        self.project = fixture()
        self.lesson = self.project['lessons'][0]
        self.pid, self.lid = self.project['id'], self.lesson['id']
        self.media = self.root / 'main.mp4'
        self.media.write_bytes(b'media')
        self.lesson.update(assets={'main_video': {'path': str(self.media)}}, cut_reviewed=True,
                           cuts=[], composition=None, sync_confirmed=True, artifacts=[{'id': 'delivered'}],
                           selected_audio={'path': str(self.media), 'stream_index': 1, 'channel': 'stereo'})

    def save(self):
        return self.service.store.save(self.project, 'fixture')['revision']

    def live(self):
        return self.service.store.load(self.pid)['lessons'][0]

    def act(self, action, **fields):
        return self.service.action(dict(action=action, project_id=self.pid, lesson_id=self.lid, **fields))

    def job(self, job):
        return read(self.service.jobdir / (job['id'] + '.json'))

    def preview(self, lesson):
        return {'signature': rough_audio_signature(lesson), 'path': str(self.media)}

    def test_t12_cancel_during_render_and_reject_late_progress(self):
        self.save()
        job = self.act('task', kind='rough_audio')
        entered, release = threading.Event(), threading.Event()

        def render(lesson, work, progress):
            entered.set()
            release.wait(10)
            return self.preview(lesson)

        with patch('production_render.build_rough_audio', side_effect=render):
            worker = threading.Thread(target=self.service._loop)
            worker.start()
            try:
                self.assertTrue(entered.wait(5))
                running = self.job(job)
                self.assertEqual(running['status'], 'running')
                cancelled = self.act('job', job_id=job['id'], operation='cancel')
                self.assertEqual(cancelled['status'], 'cancelling')
                with self.assertRaises(JobStopped):
                    self.service.progress(running, 'late', 'too late')
            finally:
                release.set()
                worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.job(job)['status'], 'cancelled')
        self.assertEqual(self.job(job)['state_version'], running['state_version'] + 2)
        self.assertNotIn('rough_audio', self.live())
        self.assertEqual(len(self.service.jobs()), 1)
        queued = self.act('task', kind='rough_audio')
        self.assertEqual(self.act('job', job_id=queued['id'], operation='cancel')['status'], 'cancelled')

    def test_t12_pause_resume_rejects_previous_run(self):
        self.save()
        job = self.act('task', kind='rough_audio')
        seen = []

        def execute(service, current):
            seen.append(current['run_id'])
            if len(seen) == 1:
                self.act('job', job_id=job['id'], operation='pause')
                with self.assertRaises(JobStopped):
                    service.save_progress(current)
                resumed = self.act('job', job_id=job['id'], operation='resume')
                self.assertNotEqual(resumed['run_id'], current['run_id'])
                with self.assertRaises(JobStopped):
                    service.progress(current, 'late', 'late')
                return
            self.assertEqual(self.job(job)['status'], 'running')
            self.assertNotIn('rough_audio', self.live())
            execute_job(service, current)

        with patch('production_pipeline.execute_job', side_effect=execute), \
             patch('production_render.build_rough_audio', return_value=self.preview(self.lesson)):
            self.service._loop()
        self.assertEqual(len(set(seen)), 2)
        self.assertEqual(self.job(job)['status'], 'done')
        self.assertEqual(self.job(job)['run_id'], seen[1])

    def test_t12_supersede_and_fill_latest_audio_and_video(self):
        self.lesson['rough_audio'] = self.preview(self.lesson)
        self.save()
        old = self.act('task', kind='rough_video')
        with self.assertRaisesRegex(ValueError, '同类'):
            self.act('task', kind='rough_video')
        self.service.store.mutate(self.pid, 'input', lambda d: d['lessons'][0].update(input_version=2))
        queued = self.act('task', kind='rough_audio')
        self.assertEqual(self.job(old)['status'], 'superseded')
        seen = []

        def render(lesson, work, progress):
            seen.append(lesson['input_version'])
            if len(seen) == 1:
                self.service.store.mutate(self.pid, 'new_cut', lambda d: d['lessons'][0].update(
                    input_version=3, cuts=[dict(id='new', start=2, end=3, enabled=True)]))
                self.act('task', kind='rough_audio')
            return self.preview(lesson)

        with patch('production_render.build_rough_audio', side_effect=render), \
             patch('production_render.build_rough_video', side_effect=render):
            self.service._loop()
        self.assertEqual(seen, [2, 3, 3])
        self.assertNotEqual(self.job(queued)['status'], 'done')
        for kind in ('rough_audio', 'rough_video'):
            self.assertEqual(self.live()[kind], self.preview(self.live()))

    def test_t12_same_version_changed_signature_requeues_on_exit(self):
        self.save()
        stale = self.act('task', kind='rough_audio')
        self.service.store.mutate(self.pid, 'changed', lambda d: d['lessons'][0].update(
            cuts=[dict(id='x', start=1, end=2, enabled=True)]))
        with patch('production_render.build_rough_audio', return_value=self.preview(self.live())) as render:
            self.service._loop()
        self.assertEqual(render.call_count, 1)
        self.assertEqual(self.job(stale)['status'], 'blocked')
        self.assertEqual(self.live()['rough_audio'], self.preview(self.live()))

    def test_t13_cut_receipt_union_and_undo(self):
        self.lesson.update(cuts=[dict(id='used', start=1, end=4, enabled=True),
                                 dict(id='off', start=6, end=7, enabled=False)],
                           cut_candidates=[dict(id='candidate', start=8, end=10)],
                           manual_cut_suggestions=[dict(id='pending', start=12, end=13)])
        revision = self.save()
        before = self.live()
        ranges = [dict(start=a, end=b) for a,b in
                  [(2, 3), (3, 5), (6, 7), (8, 10), (12, 13), (14, 16), (15, 17), (14, 17)]]
        with patch('production_media.probe', return_value={'duration': 20}):
            saved = self.act('add_manual_cut', ranges=ranges, expected_revision=revision, apply_immediately=True)
        lesson = self.live()
        receipt = lesson['last_cut_receipt']
        self.assertEqual([receipt[k] for k in ('selected_count', 'added_count', 'enabled_count', 'merged_count',
                                               'duplicate_skipped_count')], [8, 1, 3, 2, 2])
        self.assertEqual([receipt[k] for k in ('net_deleted_seconds', 'expected_body_duration', 'join_count')], [8, 9, 5])
        self.assertEqual(receipt['preview_signature'], rough_audio_signature(lesson))
        self.assertIn('T01', receipt['affected_scene_ids'])
        self.assertEqual(lesson['input_version'], before['input_version'] + 1)
        self.assertTrue(all(c['enabled'] and c['batch_id'] == receipt['batch_id'] for c in lesson['cuts']))
        self.assertTrue(lesson['cut_candidates'][0]['reviewed'])
        self.assertTrue(lesson['manual_cut_suggestions'][0]['reviewed'])
        self.act('undo_cut_batch', batch_id=receipt['batch_id'], expected_revision=saved['revision'])
        for key in ('cuts', 'cut_candidates', 'manual_cut_suggestions', 'artifacts'):
            self.assertEqual(self.live()[key], before[key])
        with self.assertRaises(ValueError):
            self.act('undo_cut_batch', batch_id=receipt['batch_id'])

    def test_t13_final_101_keeps_staged_ranges(self):
        revision = self.save()
        with patch('production_media.probe', return_value={'duration': 300}), self.assertRaisesRegex(ValueError, '100'):
            self.act('add_manual_cut', expected_revision=revision, apply_immediately=True,
                     ranges=[dict(start=i, end=i+1) for i in range(101)])
        self.assertEqual(self.live()['cuts'], [])
        source = (Path(__file__).parents[1]/'web'/'production.js').read_text(encoding='utf-8')
        marks = source[source.index('function wireCutMarks('):]
        marks = marks[:marks.index('\n}')+2]
        script = """
const assert=require('node:assert/strict');
const stagedCuts=Array.from({length:100},(_,start)=>({start,end:start+1}));
const before=JSON.stringify(stagedCuts);
const elements={player:{readyState:1,currentTime:120,addEventListener(){}},save:{dataset:{}},status:{},a:{},b:{}};
const $=id=>elements[id], lesson=()=>({rough_audio:{duration:300}}), project=()=>({revision:1});
let sent=null,warning='';
function showRoughCutMarks(){} function renderStagedCuts(){} function toast(s){warning=s}
async function act(name,data){sent=data;return true}
""" + marks + """
(async()=>{
 wireCutMarks('player','a','b','stage','save','status');
 elements.a.onclick();elements.player.currentTime=122;elements.b.onclick();
 await elements.save.onclick();
 assert.equal(sent,null);assert.match(warning,/101.*分批/);assert.equal(JSON.stringify(stagedCuts),before);
 stagedCuts.pop();await elements.save.onclick();
 assert.equal(sent.ranges.length,100);assert.equal(sent.ranges.at(-1).end,122);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
        subprocess.run(['node', '-'], input=script, text=True, encoding='utf-8', cwd=self.root, check=True)

    def test_t14_audio_offset_reuses_documents_and_refreshes_basis(self):
        script = self.root/'script.txt'
        script.write_text('A', encoding='utf-8')
        self.lesson['assets'].update(script={'path': str(script)}, ppt={'path': str(self.media)})
        self.lesson.update(source_words=[dict(text='B', start=0, end=1)], scenes=[])
        self.save()
        def parse(path, folder):
            return {'text': script.read_text(encoding='utf-8')} if path == str(script) else {'pages': []}
        with patch('production_pipeline.document', side_effect=parse) as parser:
            self.act('task', kind='documents')
            self.service._loop()
            original = self.live()
            self.assertTrue(original['script_differences'])
            with patch('production_media.probe', return_value={'streams':[{'codec_type':'audio','index':2}]}):
                self.act('audio', path=str(self.media), stream_index=2, channel='left')
            self.assertTrue(self.live()['script_diff_dirty'])
            self.assertEqual(self.live()['script_differences'], [])
            self.assertIsNone(self.live()['script_diff_basis'])
            self.act('sync_confirm', offset=.5)
            with patch('production_pipeline.run'), patch('production_models.run_worker',
                    return_value={'words':[dict(text='A', start=1, end=2)]}):
                self.act('task', kind='prepare_editing')
                self.service._loop()
            current = self.live()
            self.assertFalse(current['script_diff_dirty'])
            self.assertEqual(current['script_differences'], [])
            self.assertEqual(current['script_diff_basis']['transcript_signature'], digest(current['source_words']))
            self.assertEqual(current['script_diff_basis']['av_offset'], .5)
            self.assertEqual(current['script_diff_basis']['stream_index'], 2)
            self.assertEqual(current['source_words'][0]['start'], .5)
            self.assertEqual(original['documents_cache_signature'], current['documents_cache_signature'])
            self.act('sync_confirm', offset=1)
            self.assertIsNone(self.live()['script_diff_basis'])
            self.act('task', kind='documents')
            self.service._loop()
            self.assertEqual(parser.call_count, 2)
            self.assertTrue(self.live()['script_diff_dirty'])
            script.write_text('changed', encoding='utf-8')
            self.act('task', kind='documents')
            self.service._loop()
            self.assertEqual(parser.call_count, 3)
            self.assertEqual(self.live()['documents']['script']['text'], 'changed')

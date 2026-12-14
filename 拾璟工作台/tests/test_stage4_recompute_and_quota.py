"""Stage four • recoverable storyboard dispatch and local readiness checks."""
from contextlib import ExitStack
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from atomic_json import read, write
from decision_engine import digest
from production_media import fingerprint
from production_quota import check_codex_quota, quota_thresholds, QuotaGuardPaused
from production_service import ProductionService
from production_storyboard_images import full_image_prompt, generate, image_cache_key
from production_storyboard_job import attach_images, execute, STORYBOARD_STEPS
from production_workflow import lesson_readiness_preflight, record_audio_confirmation, REQUIRED_MATERIALS
from test_project_layout_rules import fixture


class Stage4Tests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir=Path(__file__).parent)))
        self.stack.enter_context(patch.dict(os.environ, CODEX_HOME=str(self.root)))
        self.stack.enter_context(patch.object(ProductionService, '_start'))
        self.service = ProductionService(None, None, None, self.root / 'data')
        self.store = self.service.store
        self.project = self.store.save(fixture(), 'fixture')
        self.lesson = self.project['lessons'][0]
        self.folder = self.root / 'session'
        self.folder.mkdir()
        self.route = dict(model='model-one', reasoning_effort='high')
        self.mock('production_storyboard_job.image_route', return_value=self.route)
        self.item = dict(origin='generated', layer_id=1, slot=[0, 0, 600, 400], composition='正视',
                         prompt='红色教学模型', prompt_sha256='locked')
        self.locked = dict(digest='locked', style=dict(token='skin', version=1, mode='统一插画'),
                           scenes=[dict(start_frame=0, images=[self.item])])
        self.draft = dict(scenes=[dict(layers=[dict(kind='image')])])
        self.context = {'storyboard_p1': {'joins': []}, 'sample_frames': []}
        self.log = self.root / 'sessions/date/latest.jsonl'
        self.quota()

    def mock(self, name, **kwargs):
        return self.stack.enter_context(patch(name, **kwargs))

    def quota(self, five=80, week=75, reset=4102444800):
        windows = dict(primary=dict(used_percent=100 - five, resets_at=reset),
                       secondary=dict(used_percent=100 - week, resets_at=reset))
        event = dict(timestamp='event', payload=dict(type='token_count', rate_limits=windows))
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.log.write_text('noise\n' + json.dumps(event) + '\n{}\n', encoding='utf8')

    def attach(self, **kwargs):
        return attach_images(self.store, self.locked, deepcopy(self.draft), self.folder, None, lambda *_: None,
                             project=self.project, lesson_id=self.lesson['id'], job_id='job', **kwargs)

    def generated(self, item, route, work, output, *, cache_meta):
        work.mkdir(parents=True)
        data = cache_meta['cache_key'].encode()
        (work / '原图.png').write_bytes(data)
        output.write_bytes(data)
        receipt = dict(cache_meta, status='passed', prompt_sha256=item['prompt_sha256'],
                       image_sha256=sha256(data).hexdigest(), execution_ref='test')
        write(work / '生图回执.json', receipt)
        return receipt

    def test_windows_boundary_reset_and_invalid_config(self):
        self.quota(20, 10, reset=100)
        self.assertTrue(check_codex_quota(now=99)['ok'])
        self.quota(1, 0, reset=100)
        result = check_codex_quota(now=100)
        self.assertEqual(result['event_timestamp'], 'event')
        for key in ('five_hour', 'weekly'):
            self.assertTrue(result[key]['reset_elapsed'])
            self.assertEqual(result[key]['remaining_percent'], 100)
        write(self.root / 'quota_guard.json', {'min_5h_percent': 35})
        self.assertEqual(quota_thresholds(settings_dir=self.root), {'min_5h_percent': 35, 'min_weekly_percent': 10})
        for invalid in (-1, 101, None, True, 'NaN', 'inf', 'bad'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                quota_thresholds({'quota_guard': {'min_5h_percent': invalid}})

    def test_pauses_both_windows_and_unreadable_without_dispatch(self):
        generate_mock = self.mock('production_storyboard_images.generate')
        for five, week, category in [(15, 90, 'low_quota'), (80, 8, 'low_quota'),
                                     (None, None, 'quota_unreadable'), ('broken', None, 'quota_unreadable')]:
            if five is None:
                self.log.unlink()
            elif five == 'broken':
                self.log.write_text('{', encoding='utf8')
            else:
                self.quota(five, week)
            with self.assertRaisesRegex(QuotaGuardPaused, '5 小时.*重置.*每周.*重置.*查询时间.*请确认额度后重试') as raised:
                self.attach()
            self.assertEqual(raised.exception.category, category)
            saved = self.store.load(self.project['id'])['calls'][-1]
            self.assertEqual(saved['status'], 'quota_paused')
            self.assertEqual(saved['quota_snapshot'], raised.exception.quota)
            self.assertFalse(saved['quota_snapshot']['ok'])
        self.assertEqual(len(self.project['calls']), 4)
        self.assertEqual(check_codex_quota(sessions_dir=self.root / 'absent')['status'], 'unreadable')
        generate_mock.assert_not_called()

    def test_guard_save_state_and_queue_pause(self):
        self.quota(27, 14)
        pid = self.project['id']
        request = dict(action='save_quota_guard', project_id=pid, min_5h_percent=30, min_weekly_percent=15)
        self.service.action(request)
        with self.assertRaises(ValueError):
            self.service.action({**request, 'min_weekly_percent': -1})
        state = self.service.state(pid)
        self.assertEqual(state['quota_guard'], {'min_5h_percent': 30, 'min_weekly_percent': 15})
        self.assertEqual(len(state['codex_quota']['reasons']), 2)
        self.assertIn('readiness_preflight', state['project']['lessons'][0])
        path = self.service.jobdir / 'test.json'
        write(path, dict(id='test', kind='storyboard', project_id=pid, lesson_id=self.lesson['id'],
                         status='queued', created=1, options={}))
        with patch('production_pipeline.execute_job', side_effect=QuotaGuardPaused(state['codex_quota'])):
            self.service._loop()
        job = read(path)
        self.assertEqual(job['status'], 'budget_paused')
        self.assertIn('27%', job['error'])
        self.assertEqual(job['quota_snapshot'], state['codex_quota'])
        self.assertEqual(job['failure_guidance']['action_target'], 'queue')

    def test_all_cache_dimensions_and_no_charge_on_hits(self):
        gen = self.mock('production_storyboard_images.generate', side_effect=self.generated)
        frame = self.root / 'sample.png'
        frame.write_bytes(b'first')
        self.context['sample_frames'] = [{'path': str(frame)}]
        write(self.folder / 'lesson-context.json', self.context)
        self.attach()
        self.quota(0, 0)
        with patch('production_storyboard_job.check_codex_quota', side_effect=AssertionError('unexpected precheck')):
            self.attach()
        summary = read(self.folder / 'image-dispatch-summary.json')
        self.assertEqual([summary[k] for k in ('planned', 'cache_hits', 'to_generate', 'reused')], [1, 1, 0, 1])
        self.assertEqual([row['outcome'] for row in self.project['calls']], ['generated', 'reused'])
        self.quota()
        for count, change in enumerate([
                lambda: self.item.update(prompt='蓝色教学模型'),
                lambda: self.item.update(slot=[0, 0, 300, 300]),
                lambda: self.item.update(slot=[0, 0, 500, 500]),
                lambda: self.locked['style'].update(version=2),
                lambda: self.route.update(model='model-two'),
                lambda: self.route.update(reasoning_effort='medium'),
                lambda: self.item.update(composition='侧视'),
                lambda: frame.write_bytes(b'second'),
                lambda: write(self.folder / 'lesson-context.json', dict(self.context, policy_version='test-v3'))], 2):
            change()
            self.attach()
            self.assertEqual(gen.call_count, count)
            self.assertNotEqual(self.project['calls'][-1]['cache_key'], self.project['calls'][-2]['cache_key'])
        self.assertEqual(image_cache_key(self.item, reference_hashes=['b', 'a', 'a']),
                         image_cache_key(self.item, reference_hashes=['a', 'b']))

    def test_corrupt_attempt_and_conflicting_model_are_misses(self):
        self.mock('production_storyboard_images.generate', side_effect=self.generated)
        self.attach()
        attempt = next(self.folder.glob('image-jobs/*/attempt-*'))
        (attempt / '原图.png').write_bytes(b'wrong')
        self.quota(0)
        with self.assertRaises(QuotaGuardPaused):
            self.attach()
        path = attempt / '生图回执.json'
        write(path, dict(read(path), model='other', image_sha256=sha256(b'wrong').hexdigest()))
        with self.assertRaises(QuotaGuardPaused):
            self.attach()

    def test_failed_cli_receipt_binds_full_prompt(self):
        work = self.root / 'failure'
        self.mock('production_storyboard_images.find_codex', return_value='test')
        self.mock('production_storyboard_images.cli_version', return_value='test')
        run = self.mock('production_storyboard_images.subprocess.run', side_effect=OSError('offline'))
        with self.assertRaises(ValueError):
            generate(self.item, self.route, work, self.root / 'test.png')
        receipt = read(work / '生图回执.json')
        prompt = full_image_prompt(self.item).encode()
        self.assertEqual(prompt, run.call_args.kwargs['input'])
        self.assertEqual(receipt['full_prompt_sha256'], sha256(prompt).hexdigest())
        self.assertEqual(receipt['failure_category'], 'io_error')
        self.assertEqual(receipt['cache_key'], image_cache_key(self.item, route=self.route))
        self.assertEqual(receipt['aspect_ratio']['ratio'], '3:2')
        self.assertIn('elapsed_seconds', receipt)

    def run_session(self):
        execute(self.service, self.job, self.project, self.lesson, self.root, lambda *_: None)

    def setup_session(self):
        self.job = dict(id='job', options={'according_to_ppt': False})
        write(self.folder / 'lesson-context.json', self.context)
        self.mock('production_storyboard_job.check_request')
        self.mock('production_storyboard_job.required_route', return_value=dict(self.route, backend='test'))
        self.mock('production_layered_design.prepare', return_value={'folder': str(self.folder), 'id': 'job'})
        self.mock('production_layered_design.lesson_timing', return_value={'duration': 2})
        self.mock('production_storyboard_job.check_before_images')
        self.proposal = self.mock('production_storyboard_job.plan_proposal', side_effect=lambda *_: {
            'plan': {'scenes': deepcopy(self.locked['scenes'])}, 'draft': deepcopy(self.draft)})

        def lock(*_):
            write(self.folder / 'storyboard-plan.lock.json', self.locked)
            return self.locked

        def render(*_, **kwargs):
            manifest = {'scenes': [], 'session': {}}
            write(self.folder / 'manifest.json', dict(manifest, digest=digest(manifest)))

        self.mock('production_layered_design.lock_session_image_plan', side_effect=lock)
        self.render = self.mock('production_layered_design.render_session', side_effect=render)
        self.review = self.mock('production_storyboard_job.review_render', return_value=(
            {'approved': True, 'selected_model': 'test'}, {'status': 'passed', 'bindings': []}))
        self.mock('production_layered_design.publish', return_value={'id': 'published'})

    def test_resume_partial_images_then_reuse_render_and_invalidate(self):
        self.locked['scenes'][0]['images'].append(dict(self.item, layer_id=2, prompt='第二图', prompt_sha256='b'))
        self.draft['scenes'][0]['layers'].append({'kind': 'image'})
        self.setup_session()

        def interrupted(*args, **kwargs):
            if gen.call_count == 2:
                args[2].mkdir(parents=True)
                raise ValueError('模拟中断')
            return self.generated(*args, **kwargs)

        gen = self.mock('production_storyboard_images.generate', side_effect=interrupted)
        with self.assertRaisesRegex(ValueError, '模拟中断'):
            self.run_session()
        path = self.folder / 'step_checkpoints.json'
        steps = read(path)
        self.assertEqual(tuple(steps), STORYBOARD_STEPS)
        self.assertEqual([s['status'] for s in steps.values()], ['passed', 'passed', 'failed', 'pending', 'pending'])
        self.assertEqual(self.job['image_summary']['failed'], 1)
        self.assertEqual(self.project['calls'][-1]['outcome'], 'failed')
        self.run_session()
        self.proposal.assert_called_once()
        self.assertEqual(gen.call_count, 3)
        self.assertEqual([r['outcome'] for r in self.project['calls']], ['generated', 'failed', 'reused', 'retried'])
        self.assertEqual(read(path), self.job['step_checkpoints'])
        for key, step in read(path).items():
            self.assertEqual(step['status'], 'passed')
            self.assertEqual(step['reused'], key in STORYBOARD_STEPS[:2])
            for field in ('input_digest', 'output_digest'):
                self.assertEqual(len(step[field]), 64)
        self.run_session()
        self.render.assert_called_once()
        self.review.assert_called_once()
        self.assertTrue(all(step['reused'] for step in read(path).values()))
        write(self.folder / 'manifest.json', dict(read(self.folder / 'manifest.json'), scenes=['tampered']))
        self.run_session()
        self.assertEqual(self.render.call_count, 2)
        self.assertEqual(self.review.call_count, 2)
        self.proposal.assert_called_once()
        self.job['options']['feedback'] = '调整版式'
        self.run_session()
        self.assertEqual(self.proposal.call_count, 2)
        self.assertEqual(self.render.call_count, 3)
        self.assertEqual(gen.call_count, 3)
        self.context['storyboard_p1']['skin'] = self.locked['style']
        self.locked['style']['version'] = 2
        write(self.folder / 'lesson-context.json', self.context)
        self.run_session()
        self.assertEqual(self.proposal.call_count, 3)
        self.assertEqual(gen.call_count, 5)
        for filename in ('draft.json', 'storyboard-plan.json', 'storyboard-plan.lock.json'):
            write(self.folder / filename, {'tampered': True})
            self.run_session()
        self.assertEqual(self.proposal.call_count, 6)

    def test_quota_rechecked_before_second_dispatch_and_on_resume(self):
        self.locked['scenes'][0]['images'].append(dict(self.item, layer_id=2, prompt='第二图', prompt_sha256='b'))
        self.draft['scenes'][0]['layers'].append({'kind': 'image'})
        self.setup_session()

        def drain(*args, **kwargs):
            self.quota(10)
            return self.generated(*args, **kwargs)

        gen = self.mock('production_storyboard_images.generate', side_effect=drain)
        with self.assertRaises(QuotaGuardPaused):
            self.run_session()
        self.assertEqual(self.job['image_summary']['quota_paused'], 1)
        self.assertEqual(self.job['step_checkpoints']['generate_images']['status'], 'quota_paused')
        self.assertEqual(gen.call_count, 1)
        self.quota()
        self.run_session()
        self.proposal.assert_called_once()
        self.assertEqual(gen.call_count, 2)
        self.assertEqual(self.job['image_summary']['cache_hits'], 1)

    def test_concurrent_guard_change_applies_before_next_image(self):
        self.locked['scenes'][0]['images'].append(dict(self.item, layer_id=2, prompt='第二图', prompt_sha256='b'))
        self.draft['scenes'][0]['layers'].append({'kind': 'image'})

        def change_guard(*args, **kwargs):
            self.service.action(dict(action='save_quota_guard', project_id=self.project['id'],
                                     min_5h_percent=90, min_weekly_percent=15))
            return self.generated(*args, **kwargs)

        gen = self.mock('production_storyboard_images.generate', side_effect=change_guard)
        with self.assertRaises(QuotaGuardPaused):
            self.attach()
        gen.assert_called_once()
        saved = self.store.load(self.project['id'])
        self.assertEqual(saved['quota_guard']['min_5h_percent'], 90)
        self.assertEqual([r['status'] for r in saved['calls']], ['generated', 'quota_paused'])

    def test_rejection_replans_once_then_resumes_without_repeated_dispatch(self):
        self.setup_session()
        gen = self.mock('production_storyboard_images.generate', side_effect=self.generated)
        self.review.side_effect = [({'approved': False, 'note': '改标题'}, {'status': 'blocked'}),
                                   ({'approved': True, 'selected_model': 'test'}, {'status': 'passed'})]
        with self.assertRaisesRegex(ValueError, '改标题'):
            self.run_session()
        self.assertEqual(self.job['step_checkpoints']['visual_review']['status'], 'failed')
        self.mock('production_layered_design.publish', side_effect=[ValueError('发布中断'), {'id': 'done'}])
        with self.assertRaisesRegex(ValueError, '发布中断'):
            self.run_session()
        self.run_session()
        gen.assert_called_once()
        self.assertEqual(self.proposal.call_count, 2)
        self.assertEqual(self.review.call_count, 2)
        self.assertTrue(all(r['reused'] for r in self.job['step_checkpoints'].values()))
        self.assertFalse((self.folder / 'storyboard-rejected.json').exists())

    def test_incomplete_window_and_bad_settings_fail_closed(self):
        self.log.write_text(json.dumps({'payload': {'type': 'token_count', 'rate_limits': {
            'primary': {'used_percent': 1}}}}), encoding='utf8')
        self.assertEqual(check_codex_quota()['status'], 'unreadable')
        self.quota()
        write(self.store.directory / 'quota_guard.json', {'min_5h_percent': 101})
        with patch('production_storyboard_images.generate') as gen, self.assertRaises(QuotaGuardPaused):
            self.attach()
        gen.assert_not_called()

    def test_service_state_preflight_runs_before_add_urls_mutation(self):
        sample = self.root / 'sample.prproj'
        sample.write_bytes(b'test')
        self.project['shared']['sample_project'] = dict(path=str(sample), fingerprint=fingerprint(sample))
        audio = self.root / 'audio.wav'
        audio.write_bytes(b'audio')
        self.lesson['selected_audio'] = dict(path=str(audio), channel='stereo', stream_index=0)
        record_audio_confirmation(self.lesson)
        self.store.save(self.project, 'fixture')

        pid = self.project['id']
        project = self.service.state(pid)['project']
        report = project['lessons'][0]['readiness_preflight']
        statuses = {item['key']: item['status'] for group in report['groups'] for item in group['items']}
        for key in ('main_audio', 'sample_project'):
            with self.subTest(key=key):
                self.assertEqual(statuses[key], 'ready')
        self.assertEqual(project['shared']['sample_project']['path_url'],
                         f'/api/production-media/{pid}/{digest(str(sample))[:16]}')

    def test_readiness_dependencies_and_thresholds(self):
        sample = self.root / 'sample.prproj'
        sample.write_bytes(b'test')
        asset = {'path': str(sample), 'fingerprint': fingerprint(sample)}
        project, lesson = self.project, self.lesson
        project['shared'].update({role: asset for role in REQUIRED_MATERIALS}, sample_project=asset)
        project['output'].update(fps=25, fps_confirmed=True)
        project['approved_skin'] = dict(token='test', version=1, image_style='统一插画', image_style_description='简洁线稿')
        lesson.update(assets=dict(main_video=asset, teacher_namebar=asset), keying={'color': '0x009900'},
                      sync_confirmed=True, selected_audio=dict(path=str(sample), channel='stereo', stream_index=0))
        original = deepcopy(project)

        def report(free=6, quota='ok'):
            return lesson_readiness_preflight(project, lesson, disk_free_gb=free, quota_snapshot={'status': quota},
                                              encoder_status={'actual': 'h264_nvenc'})

        full = report()
        self.assertEqual(project, original)
        self.assertEqual(full['overall_status'], 'ready', full)
        self.assertEqual(len(full['groups']), 4)
        self.assertEqual(report(5)['overall_status'], 'ready')
        self.assertEqual(report(1)['overall_status'], 'needs_confirm')
        self.assertEqual(report(.99)['overall_status'], 'blocked')
        for status in ('low_quota', 'unreadable'):
            limited = report(quota=status)
            self.assertEqual(limited['overall_status'], 'needs_confirm')
            self.assertEqual(limited['blocked_steps'], [])
            self.assertEqual(limited['groups'][-1]['items'][-1]['blocks_steps'], ['generate_images'])
        lesson['sync_confirmed'] = False
        self.assertIn('transcribe', report()['blocked_steps'])
        self.assertNotIn('premiere_produce', report()['blocked_steps'])
        lesson['sync_confirmed'] = True
        project['approved_skin'].pop('image_style_description')
        self.assertIn('generate_images', report()['blocked_steps'])
        self.assertNotIn('cuts', report()['blocked_steps'])
        sample.write_bytes(b'changed')
        self.assertIn('premiere_produce', report()['blocked_steps'])

    def test_web_renders_controls_counts_and_outcomes(self):
        script = Path(__file__).resolve().parents[1] / 'web/production.js'
        subprocess.run(['node', '--check', script], check=True)
        content = script.read_text(encoding='utf8')
        self.assertIn("act('save_quota_guard'", content)
        source = content[content.index('function readinessCard('):content.index('function queueJobFailure(')]
        program = source + """
const esc=String;
console.log(readinessCard({overall_status:'blocked',counts:{ready:2,blocked:1,needs_confirm:0},
 groups:[{title:'素材',status:'blocked',items:[{label:'视频',status:'blocked',target:'materials'}]}]}));
console.log(quotaPanel({status:'low_quota',five_hour:{remaining_percent:15}}, {min_5h_percent:30,min_weekly_percent:15}));
console.log(storyboardJobSummary({image_summary:{planned:3,cache_hits:2,to_generate:1,generated:0},
 step_checkpoints:{plan_anchors:{status:'passed',reused:true},generate_images:{status:'quota_paused'}}}));
for(const outcome of ['generated','reused','retried','quota_paused','failed']){
 console.log(imageCallStatus({outcome,cache_hit:outcome==='reused'}));
}
"""
        output = subprocess.run(['node'], input=program, capture_output=True, encoding='utf8', check=True).stdout
        for marker in ('开工预检摘要', '被阻断 1', 'data-guidance-target="materials"', 'Codex 配图额度保护',
                       'min_5h_percent', 'min_weekly_percent', '15%', '低于阈值自动暂停', '规划 3 张', '已完成 1/5',
                       '时间锚点 已复用', '首次生成', '缓存复用 · 缓存命中', '重试生成', '额度暂停', '失败'):
            self.assertIn(marker, output)

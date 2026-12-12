import copy
from contextlib import ExitStack, nullcontext
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from atomic_json import read, write
from agent_routing import AgentRouteError, image_route, save_settings
from local_agent import AgentAdapterError
from production_storyboard_images import generate, generated_image
from production_storyboard_job import (agent_instruction, attach_images, check_before_images, check_request, execute, image_review,
                                        combined_feedback, known_jump_reviews, plan_proposal, rejection_feedback,
                                        review_rejection_feedback, require_current, scope_revision,
                                       storyboard_failure_guidance)
from production_layered_design import checked_reveal_at
from production_service import ProductionService
from production_store import ProjectStore
from test_project_layout_rules import fixture


class StoryboardJobTests(unittest.TestCase):
    def test_combined_feedback_and_plan_payload(self):
        expected='人工退改要求：\n缩小配图\n\n上轮校验或视觉审核退改意见（须与人工要求一并满足）：\n箭头错指'
        self.assertEqual(combined_feedback(' 缩小配图 ', ' 箭头错指 '),expected)
        self.assertEqual(combined_feedback(' 同一意见 ', '同一意见'), '同一意见')
        self.assertEqual(combined_feedback(None, ' 审核意见 '), '审核意见')
        self.assertIsNone(combined_feedback('  ', None))
        context={'storyboard_p1':{'joins':[],'capacity_basis':{'groups':{}},'skin':None,
                                  'skeletons':{},'visual_candidates':[]},
                 'sample_frames':[],'packaging_choices':[],'transcript':'','regions':{},'fonts':{},
                 'assets':[],'according_to_ppt':False,'reusable_namebar':None,'teacher_ending':None,
                 'production_rules':{}}
        previous={'plan':{'scenes':[]},'draft':{'scenes':[]},'feedback':' 箭头错指 '}
        store=SimpleNamespace(folder=lambda _:Path('.'),directory=Path('.'))
        with patch('production_layered_design.lesson_timing',return_value={'duration':1,'words':[]}), \
             patch('production_storyboard_job.source_join_evidence',return_value={}), \
             patch('production_storyboard_job.contact_frames',return_value=[]), \
             patch('production_storyboard_job.invoke',return_value={}) as invoked:
            plan_proposal(store,{'id':'project'},{'name':'测试','assets':{'main_video':{'path':'video'}}},
                          Path('.'),context,{'options':{'feedback':' 缩小配图 '}},previous,None,
                          {},lambda *_:None,Path('.'))
        self.assertEqual(invoked.call_args.args[3]['feedback'],expected)

    def test_cancel_storyboard_jobs_unlocks_current_review(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temp:
            with patch.object(ProductionService,'_start'):
                service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),Path(temp)/'data')
            project=service.store.save(fixture(),'fixture')
            pid=project['id'];lid=project['lessons'][0]['id'];job_id='a'*16
            job={'id':job_id,'kind':'storyboard','project_id':pid,'lesson_id':lid,
                 'status':'failed','created':1}
            write(service.jobdir/(job_id+'.json'),job)
            project['lessons'][0]['storyboard_rework']={'job_id':job_id}
            project=service.store.save(project,'rework',expected=project['revision'])
            with patch.object(service,'_start'):
                service.action({'action':'job','project_id':pid,'job_id':job_id,'operation':'cancel'})
            current=service.store.load(pid)
            self.assertNotIn('storyboard_rework',current['lessons'][0])
            require_current(service.store,current,current['lessons'][0])
            project=current
            project['lessons'][0]['storyboard_rework']={'job_id':job_id}
            project=service.store.save(project,'rework',expected=project['revision'])
            write(service.jobdir/(job_id+'.json'),{**job,'status':'queued'})
            service.action({'action':'cancel_storyboard_rework','project_id':pid,'lesson_id':lid,
                            'expected_revision':project['revision']})
            current=service.store.load(pid)
            self.assertNotIn('storyboard_rework',current['lessons'][0])
            self.assertEqual(read(service.jobdir/(job_id+'.json'))['status'],'cancelled')
            require_current(service.store,current,current['lessons'][0])

    def test_execute_retry_keeps_prior_feedback_for_whole_and_single_scene(self):
        for target in (None,'S01'):
            for stage in ('check_before_images','render_session'):
                with self.subTest(target=target,stage=stage),tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temp:
                    root=Path(temp);folder=root/'session';folder.mkdir();work=root/'work';work.mkdir()
                    write(folder/'lesson-context.json',{'storyboard_p1':{'joins':[]}})
                    plan={'scenes':[{'start_frame':0}]} if target else {'scenes':[]}
                    draft={'scenes':[{'start':0}]} if target else {'scenes':[]}
                    baseline={'plan':copy.deepcopy(plan),'draft':copy.deepcopy(draft),'folder':folder}
                    rejected={'feedback':'上轮审核箭头错指'} if target else {
                        'plan':plan,'draft':draft,'feedback':'上轮审核箭头错指'}
                    write(folder/'storyboard-rejected.json',rejected)
                    store=SimpleNamespace(directory=root);service=SimpleNamespace(store=store)
                    lesson={'id':'lesson','scenes':[{'id':target}] if target else []}
                    job={'id':'job','options':{'according_to_ppt':False,'feedback':'人工缩小配图',
                                               'scene_id':target}}
                    with ExitStack() as stack:
                        def mocked(name,**kwargs):return stack.enter_context(patch(name,**kwargs))
                        mocked('production_storyboard_job.check_request')
                        mocked('production_storyboard_job.required_route',return_value={
                            'backend':'test','model':'test','reasoning_effort':'high'})
                        mocked('production_storyboard_job.prior_version',return_value=baseline if target else None)
                        proposal=mocked('production_storyboard_job.plan_proposal',return_value={
                            'plan':copy.deepcopy(plan),'draft':copy.deepcopy(draft)})
                        mocked('production_storyboard_job.known_jump_reviews',return_value={})
                        mocked('production_layered_design.prepare',return_value={'folder':str(folder),'id':'session'})
                        mocked('production_layered_design.lock_session_image_plan',return_value={'scenes':[]})
                        mocked('production_layered_design.lesson_timing',return_value={})
                        mocked('production_storyboard_job.check_before_images',
                               side_effect=ValueError('出场顺序错误') if stage=='check_before_images' else None)
                        mocked('production_storyboard_job.attach_images',return_value={})
                        mocked('production_layered_design.render_session',
                               side_effect=ValueError('预览图文倒序') if stage=='render_session' else None)
                        with self.assertRaises(ValueError):
                            execute(service,job,{'id':'project'},lesson,work,lambda *_:None)
                    previous=proposal.call_args.args[6]
                    self.assertEqual(previous['feedback'],'上轮审核箭头错指')
                    self.assertEqual(previous['plan'],plan)
                    self.assertEqual(previous['draft'],draft)
                    self.assertIn('人工缩小配图',combined_feedback(job['options']['feedback'],previous['feedback']))
                    self.assertIn('上轮审核箭头错指',combined_feedback(job['options']['feedback'],previous['feedback']))
                    saved=read(folder/'storyboard-rejected.json')
                    self.assertEqual(set(saved),{'feedback','stage'} if target else {'plan','draft','feedback','stage'})
                    self.assertEqual(saved['stage'],stage)
                    self.assertTrue(saved['feedback'])
    def test_plan_forbids_generated_bars_and_invented_chinese_explanations(self):
        prompt = agent_instruction('storyboard_plan')
        for requirement in ('generated 配图只画干净的教学主体与必要简短部位名',
                            '禁止在图内自绘顶部标题栏、底部边条、装饰外框',
                            '大段中文句子与因果公式', '完整文字解释与数据放旁边的可编辑正文层',
                            '编造错误箭头/多车型混指'):
            self.assertIn(requirement, prompt)

    def test_generate_saves_composition_floor_without_changing_prompt_identity(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temp:
            root = Path(temp)
            item = {'prompt': '锁定的三段提示词', 'prompt_sha256': 'unchanged-hash'}
            work = root / 'attempt-01'
            with patch('production_storyboard_images.find_codex', return_value='codex'), \
                 patch('production_storyboard_images.cli_version', return_value='test'), \
                 patch('production_storyboard_images.subprocess.run', side_effect=OSError('模拟调用失败')):
                with self.assertRaisesRegex(ValueError, '模拟调用失败'):
                    generate(item, {'model': 'test', 'reasoning_effort': 'high'}, work, root / 'image.png')
            prompt = (work / '完整提示词.txt').read_text(encoding='utf-8')
            for requirement in ('只画干净的教学主体插画或示意图', '严禁自绘顶部标题栏、底部总结条、装饰边框',
                                '大段中文说明', '严禁自行编造未提及的因果箭头、对比结论或数值'):
                self.assertIn(requirement, prompt)
            self.assertTrue(prompt.endswith(item['prompt']))
            self.assertEqual(item['prompt_sha256'], 'unchanged-hash')
            self.assertEqual(read(work / '生图回执.json')['prompt_sha256'], 'unchanged-hash')

    def test_review_rejection_feedback_keeps_details_and_handles_missing_fields(self):
        issues = [' 顶栏重复 ', '顶栏重复', '箭头指错'] + [f'问题{i}' for i in range(10)]
        visual = {'items': [
            {'image_id': 'I001', 'scene_ids': ['S01', 'S02'], 'accepted': True, 'note': '构图可复用'},
            {'image_id': 'I002', 'scene_ids': ['S03'], 'accepted': False, 'note': '中文误标'},
        ]}
        review = {'sample_review': [
            {'scene_id': 'S01', 'approved': True, 'note': '已通过'},
            {'scene_id': 'S03', 'approved': False, 'note': '配图错指'},
        ]}
        feedback = review_rejection_feedback('整体打回', issues, visual, review)
        self.assertTrue(feedback.startswith('整体打回\n待改清单：'))
        self.assertEqual(feedback.count('- 顶栏重复'), 1)
        self.assertEqual(feedback.split('逐图审核明细：')[0].count('\n- '), 10)
        self.assertNotIn('问题9', feedback)
        self.assertIn('I001｜关联分镜：S01、S02｜通过可复用｜构图可复用', feedback)
        self.assertIn('I002｜关联分镜：S03｜打回须重改｜中文误标', feedback)
        self.assertIn('未通过分镜：\n- S03｜配图错指', feedback)
        self.assertNotIn('已通过', feedback)
        self.assertEqual(review_rejection_feedback('仅摘要', None, None, None), '仅摘要')
        self.assertEqual(review_rejection_feedback('仅摘要', [], {}, {}), '仅摘要')
        self.assertIn('审核状态未标明', review_rejection_feedback('摘要', [], {'items': [{}]}, {}))

    def test_execute_review_rejection_saves_details_but_raises_brief_error(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temp:
            root = Path(temp)
            folder = root / 'session'
            folder.mkdir()
            work = root / 'work'
            work.mkdir()
            write(folder / 'lesson-context.json', {'storyboard_p1': {'joins': []}})
            write(folder / 'manifest.json', {'digest': 'manifest', 'scenes': []})
            store = SimpleNamespace(directory=root)
            service = SimpleNamespace(store=store)
            job = {'id': 'job', 'options': {'according_to_ppt': False}}
            project, lesson = {'id': 'project'}, {'id': 'lesson', 'scenes': []}
            proposal = {'plan': {'scenes': []}, 'draft': {'scenes': []}}
            review = {'approved': False, 'note': '整体打回', 'design_issues': ['中文误标'],
                      'sample_review': [{'scene_id': 'S03', 'approved': False, 'note': '画面错指'}]}
            visual = {'status': 'blocked', 'items': [
                {'image_id': 'I002', 'scene_ids': ['S03'], 'accepted': False, 'note': '箭头错误'}]}
            with ExitStack() as stack:
                def mocked(name, **kwargs):
                    return stack.enter_context(patch(name, **kwargs))
                mocked('production_storyboard_job.check_request')
                mocked('production_storyboard_job.required_route', return_value={
                    'backend': 'test', 'model': 'test', 'reasoning_effort': 'high'})
                mocked('production_storyboard_job.prior_version', return_value=None)
                mocked('production_storyboard_job.plan_proposal', return_value=proposal)
                mocked('production_storyboard_job.known_jump_reviews', return_value={})
                mocked('production_storyboard_job.provenance', return_value={})
                mocked('production_layered_design.prepare', return_value={'folder': str(folder), 'id': 'session'})
                mocked('production_layered_design.lock_session_image_plan', return_value={'scenes': []})
                mocked('production_layered_design.lesson_timing', return_value={})
                mocked('production_storyboard_job.check_before_images')
                mocked('production_storyboard_job.attach_images', return_value={})
                mocked('production_layered_design.render_session')
                mocked('production_storyboard_job.review_render', return_value=(review, visual))
                with self.assertRaises(ValueError) as error:
                    execute(service, job, project, lesson, work, lambda *_: None)
            self.assertEqual(str(error.exception), '设计 Agent 打回本版，按审核意见退改重算：整体打回')
            feedback = read(folder / 'storyboard-rejected.json')['feedback']
            for detail in ('整体打回', '待改清单：\n- 中文误标',
                           '逐图审核明细：\n- I002｜关联分镜：S03｜打回须重改｜箭头错误',
                           '未通过分镜：\n- S03｜画面错指'):
                self.assertIn(detail, feedback)

    def test_plan_requires_consistent_generated_style_and_unframed_bottom_anchor(self):
        prompt = agent_instruction('storyboard_plan')
        self.assertIn('同课所有 origin:generated 配图的 composition 必须使用完全一致的画风', prompt)
        self.assertIn('严禁同课内混用三维渲染与纯白底扁平图', prompt)
        self.assertIn('kind:person 未加出镜框（frame）时底层素材为 1920×1080', prompt)
        self.assertIn('侧板右置讲师须保持 16:9 比例并贴齐画布底边', prompt)

    def test_review_rejection_guidance_preserves_safe_slash_and_redacts_unsafe_text(self):
        detail = '设计 Agent 打回本版，按审核意见退改重算：S04/S05 同课样片配图风格不一致。' + '请统一画风。' * 35
        guidance = storyboard_failure_guidance(ValueError(detail), has_existing_design=True)
        self.assertEqual((guidance['code'], guidance['action_target']), ('review_rejected', 'design'))
        self.assertIn('S04/S05', guidance['summary'])
        self.assertIn(detail[:200], guidance['summary'])
        self.assertEqual(guidance['summary'], f'设计审核退改：{detail[:200]}。请点「继续」按审核意见自动重算。')
        unsafe_details = (detail + '\nTraceback (most recent call last):', detail + ' ValueError: secret',
                          detail + ' Error: secret', detail + ' Exception: secret',
                          detail + ' C:\\secret\\file.py', detail + ' /etc/passwd',
                          detail + ' /Users/private', detail + ' /home/private',
                          detail + ' /tmp/private', detail + ' /var/private',
                          detail + ' file.js', detail + ' file.json', detail + ' file.exe',
                          detail + ' file.ps1', detail + '\x7f')
        for unsafe in unsafe_details:
            with self.subTest(unsafe=unsafe[-25:]):
                summary = storyboard_failure_guidance(ValueError(unsafe))['summary']
                self.assertNotIn('S04/S05', summary)
                self.assertNotIn('secret', summary)
                self.assertNotIn('private', summary)

    def test_browser_corrects_review_rejection_saved_as_sample_missing(self):
        source = Path(__file__).parent.parent / 'web' / 'production.js'
        script = source.read_text(encoding='utf-8')
        start = script.index('function storyboardFailureGuidance(job){')
        end = script.index('\nfunction goToGuidanceTarget', start)
        detail = '设计 Agent 打回本版，按审核意见退改重算：S04/S05 样片配图风格不一致。' + '请统一画风。' * 35
        saved = {'code': 'sample_missing', 'summary': '项目样片或模板依据需要补齐。',
                 'action_target': 'template_library'}
        jobs = [{'raw_error': detail, 'failure_guidance': saved},
                {'raw_error': detail, 'has_existing_design': True, 'failure_guidance': saved},
                {'raw_error': detail + ' /tmp/private', 'failure_guidance': saved},
                {'raw_error': detail + '\nTraceback', 'failure_guidance': saved},
                {'raw_error': detail + ' Error: secret', 'failure_guidance': saved},
                {'raw_error': detail + ' Exception: secret', 'failure_guidance': saved}]
        node = script[start:end] + '\nprocess.stdout.write(JSON.stringify(' + json.dumps(jobs, ensure_ascii=False) + '.map(storyboardFailureGuidance)))'
        guidance = json.loads(subprocess.run(['node', '-e', node], capture_output=True, text=True, check=True).stdout)
        self.assertEqual([row['code'] for row in guidance], ['review_rejected'] * len(jobs))
        self.assertEqual([row['action_target'] for row in guidance[:2]], ['cuts', 'design'])
        self.assertIn('S04/S05', guidance[0]['summary'])
        self.assertIn(detail[:200], guidance[0]['summary'])
        for row in guidance[2:]:
            self.assertNotIn('S04/S05', row['summary'])
            self.assertNotIn('private', row['summary'])

    def test_plan_instruction_defines_relative_reveal_seconds(self):
        prompt = agent_instruction('storyboard_plan')
        self.assertIn('所有 reveal_at 均为相对本幕起点 start 的秒数', prompt)
        self.assertIn('从 0 开始，范围 0 至本幕时长减 1 帧', prompt)
        self.assertIn('禁止填写整课绝对秒数', prompt)

    def test_plan_instruction_defines_ratio_and_single_side_body(self):
        prompt = agent_instruction('storyboard_plan')
        self.assertIn('image_to_body = 教学图面积之和 ÷ 同幕全部正文与标签外接框面积', prompt)
        self.assertIn('不是配图占画布面积比', prompt)
        self.assertIn('side 侧板每幕最多 1 个 role:body 图层', prompt)
        self.assertIn('多行可合并在同一 body 图层内', prompt)

    def test_plan_warns_against_repeated_dark_fills(self):
        prompt = agent_instruction('storyboard_plan')
        self.assertIn('勿用大面积深色替代', prompt)
        self.assertIn('多个并列标签或卡片避免批量填充深色实底，以免渲染深底占比超标', prompt)

    def _reveal_precheck_inputs(self, kind='text', value=9.5):
        layer = {'kind': kind, 'x': 0, 'y': 0, 'w': 100, 'h': 100, 'reveal_at': value}
        if kind == 'text':
            layer.update(text='讲解要点', role='body', size=30, color='#ffffff')
        elif kind == 'rect':
            layer['color'] = '#ffffff'
        draft = {'scenes': [
            {'start': 0, 'visual_mode': 'full', 'layers': [
                {'kind': 'text', 'x': 0, 'y': 0, 'w': 100, 'h': 100,
                 'text': '课程开始', 'role': 'body', 'size': 30, 'color': '#ffffff'}]},
            {'start': 12, 'visual_mode': 'full', 'layers': [layer]},
        ]}
        locked = {'scenes': [
            {'start_frame': 0, 'visual_mode': 'full', 'images': []},
            {'start_frame': 360, 'visual_mode': 'full', 'images': []},
        ]}
        return draft, locked, {'fonts': {}, 'assets': {}}, {'duration': 22.67, 'words': []}

    def test_reveal_precheck_rejects_absolute_seconds_and_displays_detail(self):
        args = self._reveal_precheck_inputs(value=29.6)
        with patch('production_layered_design.sample_style_rows'), patch('production_layered_design.verify_opening_namebar'), patch('production_layered_design.verify_teacher_ending'):
            with self.assertRaises(ValueError) as raised:
                check_before_images(*args)
        detail = str(raised.exception)
        for expected in ('第 2 幕', '29.6', '0～10.64 秒', '须填写相对本幕起点的秒数而非整课绝对秒数'):
            self.assertIn(expected, detail)
        self.assertFalse(any(char in detail for char in '/\\:\r\n'))
        self.assertIn(detail, storyboard_failure_guidance(raised.exception)['summary'])

    def test_reveal_precheck_rejects_non_text_image_layer(self):
        args = self._reveal_precheck_inputs(kind='rect', value=1)
        with patch('production_layered_design.sample_style_rows'), patch('production_layered_design.verify_opening_namebar'), patch('production_layered_design.verify_teacher_ending'):
            with self.assertRaises(ValueError) as raised:
                check_before_images(*args)
        detail = str(raised.exception)
        self.assertIn('只可为文字或配图指定本幕出场时间', detail)
        self.assertIn('第 2 幕', detail)
        self.assertIn('须填写相对本幕起点的秒数而非整课绝对秒数', detail)
        self.assertIn(detail, storyboard_failure_guidance(raised.exception)['summary'])

    def test_relative_reveal_seconds_pass_both_checks(self):
        args = self._reveal_precheck_inputs(value=9.5)
        with patch('production_layered_design.sample_style_rows'), patch('production_layered_design.verify_opening_namebar'), patch('production_layered_design.verify_teacher_ending'):
            check_before_images(*args)
        self.assertEqual(checked_reveal_at(9.5, 'text', 12, 22.67, scene_index=2), 9.5)

    def test_plan_instruction_requires_reveal_at_for_conceptual_labels(self):
        prompt = agent_instruction('storyboard_plan')
        self.assertIn('未在口播中逐字出现的概括性分组小标题/标签', prompt)
        self.assertIn('必须显式填写 reveal_at（秒）', prompt)
        self.assertIn('不得晚于下方对应条目', prompt)

    def test_plan_instruction_requires_relative_reveal_for_item_body_and_label(self):
        prompt = agent_instruction('storyboard_plan')
        self.assertIn('分条出现的正文（body）与对应标签（label）也须显式填写', prompt)
        self.assertIn('按阅读顺序（同行从左到右、多行自上而下）单调不减', prompt)

    def test_preimage_check_rejects_effective_reveal_inversion_from_words(self):
        draft, locked, context, timing = self._reveal_precheck_inputs(value=1)
        draft['scenes'][1]['layers'].insert(0, {
            'kind':'text','role':'body','text':'较晚讲述的正文','x':0,'y':0,'w':100,'h':40,
            'size':30,'color':'#ffffff'})
        draft['scenes'][1]['layers'][1]['y'] = 150
        timing['words'] = [{'text':'较晚讲述的正文','start':20,'end':21,'kept_span':0}]
        with patch('production_layered_design.sample_style_rows'), patch('production_layered_design.verify_opening_namebar'), patch('production_layered_design.verify_teacher_ending'):
            with self.assertRaisesRegex(ValueError, '实际出字倒序'):
                check_before_images(draft, locked, context, timing)

    def test_preimage_preview_preserves_checked_layers_and_valid_cues(self):
        draft, locked, context, timing = self._reveal_precheck_inputs(value=1)
        draft['scenes'][1]['layers'].append({
            'kind':'rect','x':0,'y':0,'w':100,'h':100,'color':'#ffffff','cue_with':[1]})
        timing['words'] = [{'text':'讲解要点','start':13,'end':14,'kept_span':0}]
        with patch('production_layered_design.sample_style_rows'), patch('production_layered_design.verify_opening_namebar'), patch('production_layered_design.verify_teacher_ending'), patch('production_layered_design.validate_effective_reveal_order') as checked:
            check_before_images(draft, locked, context, timing)
        scenes, words = checked.call_args.args
        self.assertEqual(words, timing['words'])
        layer = scenes[1]['plan']['layers'][0]
        self.assertTrue({'id','kind','role','text','x','y','w','h','reveal_at'} <= layer.keys())
        self.assertEqual((layer['id'],layer['reveal_at']), (1,1))
        self.assertEqual(scenes[1]['plan']['layers'][1]['cue_with'], [1])

    def test_failure_guidance_prioritizes_reveal_order_without_leaking_unsafe_details(self):
        detail = ('第 2 幕「课程导入与核心模块总览」实际出字倒序：上方「核心展开模块」在 20.1 秒，'
                  '下方「通用试验条件」在 10.8 秒；请按口播调整排版或 reveal_at')
        guidance = storyboard_failure_guidance(ValueError(detail))
        self.assertIn(detail, guidance['summary'])
        self.assertIn('实际出字倒序', guidance['summary'])
        self.assertNotEqual(guidance['code'], 'cuts')
        for unsafe in (f'{detail}\nTraceback (most recent call last):',
                       f'C:\\secret\\file.py {detail}', f'ValueError: {detail}'):
            with self.subTest(unsafe=unsafe):
                summary = storyboard_failure_guidance(ValueError(unsafe))['summary']
                self.assertNotIn('实际出字倒序', summary)
                self.assertNotIn('secret', summary)
                self.assertNotIn('Traceback', summary)

    def test_image_generation_guidance_precedes_cli_configuration_and_hides_unsafe_details(self):
        detail = 'Codex CLI 生图未通过：Codex 生图未指明该会话中唯一提交的原图'
        guidance = storyboard_failure_guidance(ValueError(detail))
        self.assertEqual((guidance['code'], guidance['action_target']), ('image_generation', 'agent_settings'))
        self.assertIn('分镜配图生成未通过', guidance['summary'])
        self.assertIn('唯一提交的原图', guidance['summary'])
        self.assertNotIn('设计 Agent 配置不可用', guidance['summary'])
        for unsafe in (f'{detail}\nTraceback (most recent call last):', f'C:\\secret\\file.py {detail}'):
            with self.subTest(unsafe=unsafe):
                summary = storyboard_failure_guidance(ValueError(unsafe))['summary']
                self.assertNotIn('唯一提交的原图', summary)
                self.assertNotIn('secret', summary)
                self.assertNotIn('Traceback', summary)

    def test_historical_agent_config_image_failure_guidance_is_corrected_in_browser(self):
        source = Path(__file__).parent.parent / 'web' / 'production.js'
        script = source.read_text(encoding='utf-8')
        start = script.index('function storyboardFailureGuidance(job){')
        end = script.index('\nfunction goToGuidanceTarget', start)
        detail = 'Codex CLI 生图未通过：Codex 生图未指明该会话中唯一提交的原图'
        saved = {'code': 'agent_config', 'summary': '设计 Agent 配置不可用，请检查 Agent 设置。',
                 'action_label': '前往 Agent 设置', 'action_target': 'agent_settings'}
        jobs = [{'raw_error': detail, 'failure_guidance': saved},
                {'raw_error': 'Codex 生图未指明该会话中唯一提交的原图'},
                {'raw_error': f'C:\\secret\\file.py {detail}', 'failure_guidance': saved},
                {'raw_error': f'{detail}\nTraceback (most recent call last):', 'failure_guidance': saved}]
        node = script[start:end] + '\nprocess.stdout.write(JSON.stringify(' + json.dumps(jobs, ensure_ascii=False) + '.map(storyboardFailureGuidance)))'
        completed = subprocess.run(['node', '-e', node], capture_output=True, text=True, check=True)
        guidance = json.loads(completed.stdout)
        for row in guidance[:2]:
            self.assertEqual((row['code'], row['action_target']), ('image_generation', 'agent_settings'))
            self.assertIn('分镜配图生成未通过', row['summary'])
            self.assertNotIn('设计 Agent 配置不可用', row['summary'])
        for row in guidance[2:]:
            self.assertNotIn('唯一提交的原图', row['summary'])
            self.assertNotIn('secret', row['summary'])
            self.assertNotIn('Traceback', row['summary'])

    def test_historical_cuts_guidance_uses_clean_raw_validation_detail(self):
        source = Path(__file__).parent.parent / 'web' / 'production.js'
        script = source.read_text(encoding='utf-8')
        start = script.index('function storyboardFailureGuidance(job){')
        end = script.index('\nfunction goToGuidanceTarget', start)
        detail = ('第 2 幕「课程导入与核心模块总览」实际出字倒序：上方「核心展开模块」在 20.1 秒，'
                  '下方「通用试验条件」在 10.8 秒；请按口播调整排版或 reveal_at')
        saved = {'code': 'cuts', 'summary': '剪辑或口播时间依据需要核对',
                 'action_label': '前往剪辑与文稿', 'action_target': 'cuts'}
        jobs = [{'raw_error': detail, 'failure_guidance': saved}]
        jobs += [{'raw_error': unsafe, 'failure_guidance': saved} for unsafe in (
            f'{detail}\nTraceback (most recent call last):',
            f'C:\\secret\\file.py {detail}', f'ValueError: {detail}')]
        node = script[start:end] + '\nprocess.stdout.write(JSON.stringify(' + json.dumps(jobs, ensure_ascii=False) + '.map(storyboardFailureGuidance)))'
        completed = subprocess.run(['node', '-e', node], capture_output=True, text=True, check=True)
        guidance = json.loads(completed.stdout)
        self.assertIn(detail, guidance[0]['summary'])
        self.assertEqual(guidance[0]['code'], 'unknown')
        for row in guidance[1:]:
            self.assertNotIn('实际出字倒序', row['summary'])
            self.assertNotIn('secret', row['summary'])
            self.assertNotIn('Traceback', row['summary'])

    def test_render_skin_guidance_precedes_sample_missing_and_redacts_unsafe_details(self):
        detail = '渲染包装偏离同类样片的实读配色。逐点记录见 storyboard-checks.json'
        guidance = storyboard_failure_guidance(ValueError(detail))
        self.assertEqual(guidance['code'], 'unknown')
        self.assertIn(detail, guidance['summary'])
        self.assertNotIn('项目样片或模板依据需要补齐', guidance['summary'])
        for unsafe in (f'C:\\secret\\file.py {detail}', f'{detail}\nTraceback (most recent call last):'):
            with self.subTest(unsafe=unsafe):
                summary = storyboard_failure_guidance(ValueError(unsafe))['summary']
                self.assertNotIn(detail, summary)
                self.assertNotIn('secret', summary)
                self.assertNotIn('Traceback', summary)
        missing = storyboard_failure_guidance(ValueError('缺少项目样片，请先补齐'))
        self.assertEqual(missing['code'], 'sample_missing')

    def test_browser_corrects_historical_sample_missing_for_render_skin(self):
        source = Path(__file__).parent.parent / 'web' / 'production.js'
        script = source.read_text(encoding='utf-8')
        start = script.index('function storyboardFailureGuidance(job){')
        end = script.index('\nfunction goToGuidanceTarget', start)
        detail = '渲染包装偏离同类样片的实读配色。逐点记录见 storyboard-checks.json'
        saved = {'code': 'sample_missing', 'summary': '项目样片或模板依据需要补齐，请检查两层模板库。',
                 'action_label': '前往两层模板库', 'action_target': 'template_library'}
        jobs = [{'raw_error': detail, 'failure_guidance': saved},
                {'raw_error': detail},
                {'raw_error': f'C:\\secret\\file.py {detail}', 'failure_guidance': saved},
                {'raw_error': f'{detail}\nTraceback (most recent call last):', 'failure_guidance': saved},
                {'raw_error': '缺少项目样片，请先补齐'}]
        node = script[start:end] + '\nprocess.stdout.write(JSON.stringify(' + json.dumps(jobs, ensure_ascii=False) + '.map(storyboardFailureGuidance)))'
        completed = subprocess.run(['node', '-e', node], capture_output=True, text=True, check=True)
        guidance = json.loads(completed.stdout)
        for row in guidance[:2]:
            self.assertEqual(row['code'], 'unknown')
            self.assertIn(detail, row['summary'])
            self.assertNotIn('项目样片或模板依据需要补齐', row['summary'])
        for row in guidance[2:4]:
            self.assertNotIn(detail, row['summary'])
            self.assertNotIn('secret', row['summary'])
            self.assertNotIn('Traceback', row['summary'])
        self.assertEqual(guidance[4]['code'], 'sample_missing')

    def _execute_at_stage(self, failing_stage=None, checks=None):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temp:
            root = Path(temp)
            folder = root / 'session'
            folder.mkdir()
            work = root / 'work'
            work.mkdir()
            write(folder / 'lesson-context.json', {'storyboard_p1': {'joins': []}})
            write(folder / 'manifest.json', {'digest': 'manifest', 'scenes': []})
            if checks is not None:
                write(folder / 'storyboard-checks.json', checks)
            rejected = folder / 'storyboard-rejected.json'
            if failing_stage is None:
                write(rejected, {'plan': {}, 'draft': {}, 'feedback': '旧退改'})
            store = SimpleNamespace(directory=root, load=lambda _: {}, lesson=lambda *_: {}, lock=nullcontext())
            service = SimpleNamespace(store=store, lock=nullcontext())
            job = {'id': 'job', 'options': {'according_to_ppt': False}}
            project, lesson = {'id': 'project'}, {'id': 'lesson', 'scenes': []}
            proposal = {'plan': {'scenes': []}, 'draft': {'scenes': []}}
            with ExitStack() as stack:
                def mocked(name, **kwargs):
                    return stack.enter_context(patch(name, **kwargs))
                mocked('production_storyboard_job.check_request')
                mocked('production_storyboard_job.required_route', return_value={
                    'backend': 'test', 'model': 'test', 'reasoning_effort': 'high'})
                mocked('production_storyboard_job.prior_version', return_value=None)
                mocked('production_storyboard_job.plan_proposal', return_value=proposal)
                mocked('production_storyboard_job.known_jump_reviews', return_value={})
                mocked('production_layered_design.prepare', return_value={'folder': str(folder), 'id': 'session'})
                mocked('production_layered_design.lock_session_image_plan', return_value={'scenes': []})
                mocked('production_layered_design.lesson_timing', return_value={})
                mocked('production_storyboard_job.check_before_images',
                       side_effect=ValueError('第 2 幕出场顺序错误') if failing_stage == 'check_before_images' else None)
                mocked('production_storyboard_job.attach_images', return_value={})
                mocked('production_layered_design.render_session',
                       side_effect=ValueError('第 2 幕实际出字倒序') if failing_stage == 'render_session' else None)
                mocked('production_storyboard_job.review_render', return_value=(
                    {'approved': True, 'selected_model': 'test'}, {'status': 'no_images'}))
                mocked('production_layered_design.publish', return_value={'id': 'published'})
                if failing_stage:
                    with self.assertRaises(ValueError):
                        execute(service, job, project, lesson, work, lambda *_: None)
                    saved = read(rejected)
                    self.assertEqual(set(saved), {'plan', 'draft', 'feedback', 'stage'})
                    self.assertEqual(saved['plan'], proposal['plan'])
                    self.assertEqual(saved['draft'], proposal['draft'])
                    self.assertEqual(saved['stage'], failing_stage)
                    self.assertIn('第 2 幕', saved['feedback'])
                    self.assertNotIn('storyboard_p1', saved['draft'])
                    return saved
                else:
                    execute(service, job, project, lesson, work, lambda *_: None)
                    self.assertFalse(rejected.exists())
                    self.assertEqual(job['result']['id'], 'published')

    def test_validation_failures_save_json_rejection_for_whole_lesson(self):
        for stage in ('check_before_images', 'render_session'):
            with self.subTest(stage=stage):
                self._execute_at_stage(stage)

    def test_render_rejection_includes_unique_scene_issues(self):
        issues = [
            {'scene': 'L02', 'frame': 30, 'code': 'side_copy', 'detail': '侧板正文过多',
             'adjustments': ['拆幕', '换全屏板']},
            {'scene': 'L02', 'frame': 60, 'code': 'side_copy', 'detail': '侧板正文过多',
             'adjustments': ['拆幕', '换全屏板']},
            {'scene': 'L03', 'frame': 90, 'code': 'ratio_range', 'detail': '图文比超范围',
             'adjustments': ['缩图']},
        ]
        checks = {'status': 'blocked', 'scene_checks': [{'scene_id': 'L01'}, {'scene_id': 'L02'},
                                                       {'scene_id': 'L03'}], 'issues': issues}
        saved = self._execute_at_stage('render_session', checks)
        self.assertIn('第 2 幕（L02）', saved['feedback'])
        self.assertIn('第 3 幕（L03）', saved['feedback'])
        self.assertIn('side_copy｜侧板正文过多；建议：拆幕、换全屏板', saved['feedback'])
        self.assertIn('ratio_range｜图文比超范围；建议：缩图', saved['feedback'])
        self.assertEqual(saved['feedback'].count('side_copy｜侧板正文过多'), 1)

    def test_rejection_feedback_falls_back_and_caps_issues(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temp:
            folder = Path(temp)
            error = ValueError('原始阻断')
            self.assertEqual(rejection_feedback(error, folder), str(error))
            for checks in ({'status': 'passed', 'issues': [{'scene': 'L01', 'code': 'x', 'detail': 'x'}]},
                           {'status': 'blocked', 'issues': []}):
                write(folder / 'storyboard-checks.json', checks)
                self.assertEqual(rejection_feedback(error, folder), str(error))
            write(folder / 'storyboard-checks.json', {'status': 'blocked', 'issues': [
                {'scene': f'L{i:02d}', 'code': 'ratio_range', 'detail': f'错误{i}', 'adjustments': ['调整']}
                for i in range(21)]})
            feedback = rejection_feedback(error, folder)
            self.assertEqual(feedback.count('｜ratio_range｜'), 20)
            self.assertNotIn('错误20', feedback)

    def test_attach_images_reuses_attempt_cache_with_prior_missing_storyboard_p1(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temp:
            folder = Path(temp)
            attempt = folder / 'image-jobs' / 's001-l01' / 'attempt-01'
            attempt.mkdir(parents=True)
            source = attempt / '原图.png'
            source.write_bytes(b'cached image')
            receipt = {'status': 'passed', 'image_sha256': __import__('hashlib').sha256(source.read_bytes()).hexdigest(),
                       'prompt_sha256': 'prompt'}
            write(attempt / '生图回执.json', receipt)
            locked = {'digest': 'plan', 'scenes': [{'images': [
                {'origin': 'generated', 'layer_id': 1, 'prompt_sha256': 'prompt'}]}]}
            draft = {'scenes': [{'layers': [{'kind': 'image'}]}]}
            previous = {'folder': folder, 'draft': {'scenes': [{'layers': [{'kind': 'image'}]}]}}
            with patch('production_storyboard_images.generate') as generate:
                receipts = attach_images(None, locked, draft, folder, previous, lambda *_: None)
                generate.assert_not_called()
            self.assertTrue(receipts['illustration:s001-l01.png']['reused'])
            self.assertEqual((folder / 'illustrations' / 's001-l01.png').read_bytes(), b'cached image')

    def test_successful_publish_removes_stale_rejection(self):
        self._execute_at_stage()

    def test_plan_instruction_requires_numeric_weight(self):
        self.assertIn('weight（100–900 数字，如 400/500/700）',agent_instruction('storyboard_plan'))

    def test_failure_guidance_exposes_only_clean_value_error_detail(self):
        summary=storyboard_failure_guidance(ValueError('字重超出允许范围'))['summary']
        self.assertIn('字重超出允许范围',summary)
        self.assertIn('设计稿校验未通过',summary)
        for error in (ValueError('C:\\secret\\a.py 失败'),
                      RuntimeError('字重超出允许范围'),
                      ValueError('Traceback (most recent call last):\n  File "secret.py"'),
                      ValueError('ValueError: 字重超出允许范围')):
            with self.subTest(error=repr(error)):
                guidance=storyboard_failure_guidance(error)
                self.assertNotIn('字重超出允许范围',guidance['summary'])
                self.assertNotIn('secret',guidance['summary'])
                self.assertNotIn('Traceback',guidance['summary'])

    def test_plan_instruction_prefers_word_start_frame(self):
        prompt = agent_instruction('storyboard_plan')
        self.assertIn('anchor_frame 优先选 words 中该词播报的起帧', prompt)

    def test_unapproved_skin_stops_before_agent_invoke(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            store = ProjectStore(Path(folder))
            project = store.create('未批准项目')
            project['workflow_version'] = 2
            service = SimpleNamespace(store=store)
            with patch('production_storyboard_job.invoke') as invoke:
                with self.assertRaisesRegex(ValueError, '项目配图风格尚未批准'):
                    check_request(project, {}, {}, store=store)
                with self.assertRaisesRegex(ValueError, '项目配图风格尚未批准'):
                    execute(service, {'options': {}}, project, {}, Path(folder), lambda *_: None)
                invoke.assert_not_called()

    def test_failure_guidance_maps_known_and_strips_unknown_traceback(self):
        skin = storyboard_failure_guidance(ValueError('项目配图风格尚未批准'))
        self.assertEqual((skin['code'], skin['action_target']), ('skin_unapproved', 'project_skin'))
        unknown = storyboard_failure_guidance('Traceback (most recent call last):\n  File "secret.py", line 9\nRuntimeError: private')
        self.assertEqual(unknown['code'], 'unknown')
        self.assertNotIn('Traceback', unknown['summary'])
        self.assertNotIn('secret.py', unknown['summary'])

    def test_failure_guidance_maps_agent_quota(self):
        for error in (AgentAdapterError('usage_limit', '账号达到上限'), 'Agent 用量已达上限', '额度已用尽', 'HTTP 429'):
            with self.subTest(error=str(error)):
                guidance = storyboard_failure_guidance(error)
                self.assertEqual((guidance['code'], guidance['action_target']), ('agent_quota', 'agent_settings'))

    def test_failure_guidance_maps_unavailable_model_and_cli(self):
        for error in (AgentRouteError('model_unavailable', '拒绝所选型号'),
                      AgentAdapterError('cli_missing', '无法启动'), '所选型号不可用', 'Agent CLI 不可用'):
            with self.subTest(error=str(error)):
                guidance = storyboard_failure_guidance(error)
                self.assertEqual((guidance['code'], guidance['action_target']), ('agent_config', 'agent_settings'))

    def test_failure_guidance_maps_timeout_and_invalid_response(self):
        for error in (AgentAdapterError('timeout_without_salvage', '没有完整回复'),
                      AgentAdapterError('invalid_response', '返回内容错误'),
                      '等待超时', '返回无法使用的结果', '缺少 plan 或 draft'):
            with self.subTest(error=str(error)):
                guidance = storyboard_failure_guidance(error)
                self.assertEqual((guidance['code'], guidance['action_target']),
                                 ('agent_timeout_or_format', 'agent_settings'))

    def test_failure_guidance_ignores_keywords_in_raw_traceback_paths(self):
        traceback = 'Traceback (most recent call last):\n  File "素材/文件/额度/模型.py", line 9\nRuntimeError: private'
        guidance = storyboard_failure_guidance(traceback)
        self.assertEqual(guidance['code'], 'unknown')
        self.assertNotIn('素材', guidance['summary'])
    def test_visual_review_requires_actual_images_and_preserves_local_identity(self):
        expected = {'I001': {'image_id': 'I001', 'scene_ids': ['scene-a'], 'path': 'actual.png', 'sha256': 'same'}}
        conclusion = {'image_review': {'consistent': True, 'note': '同一写实摄影风格', 'items': []}}
        with self.assertRaisesRegex(ValueError, '没有覆盖'):
            image_review(conclusion, expected)
        row = {'image_id': 'I001', 'scene_ids': ['wrong'], 'accepted': True, 'note': '光照柔和'}
        conclusion['image_review']['items'] = [row]
        with self.assertRaisesRegex(ValueError, '错误或重复'):
            image_review(conclusion, expected)
        row.update(scene_ids=['scene-a'], path='forged.png', sha256='wrong')
        image = image_review(conclusion, expected)['items'][0]
        self.assertEqual((image['path'], image['sha256']), ('actual.png', 'same'))
        row['accepted'] = False
        self.assertEqual(image_review(conclusion, expected)['status'], 'blocked')

    def test_single_rework_keeps_other_rows_and_rejects_retiming(self):
        old = {'plan': {'scenes': [{'start_frame': 0}, {'start_frame': 90, 'reason': 'old'}]},
               'draft': {'scenes': [{'start': 0, 'title': 'first'}, {'start': 3, 'title': 'second'}]}}
        plan, draft = copy.deepcopy(old['plan']), copy.deepcopy(old['draft'])
        draft['scenes'][0]['title'] = 'changed unintentionally'
        draft['scenes'][1]['title'] = 'requested change'
        scope_revision(plan, draft, old, 1)
        self.assertEqual([row['title'] for row in draft['scenes']], ['first', 'requested change'])
        draft['scenes'][1]['start'] = 4
        with self.assertRaisesRegex(ValueError, '时间切分'):
            scope_revision(plan, draft, old, 1)

    def test_known_cut_evidence_is_scoped_to_the_rough_version(self):
        lesson = {'rough_audio': {'signature': 'r1'}, 'confirmed_rough_jumps': {
            'rough_signature': 'r1', 'points': {'join-90': '已确认的讲师位移', 'join-45': '不在本次保留段'}}}
        joins = [{'id': 'join-90'}]
        self.assertEqual(set(known_jump_reviews(lesson, joins)), {'join-90'})
        lesson['rough_audio']['signature'] = 'r2'
        self.assertEqual(known_jump_reviews(lesson, joins), {})

    def test_cli_recovery_is_scoped_to_reported_session(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            session = '47f161c9-619b-4201-a9f9-671e2e8ef3cc'
            filename = 'exec-47f161c9-619b-4201-a9f9-671e2e8ef3cc.png'
            events = [{'type': 'thread.started', 'thread_id': session}]
            (root / filename).write_bytes(b'outside')
            with self.assertRaisesRegex(ValueError, '不在本次会话'):
                generated_image(events, filename, root)
            target = root / session / filename
            target.parent.mkdir()
            target.write_bytes(b'inside')
            self.assertEqual(generated_image(events, filename, root), (session, target.resolve()))

    def test_cli_recovery_accepts_call_name_only_inside_reported_session(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            session = '47f161c9-619b-4201-a9f9-671e2e8ef3cc'
            filename = 'call_YhbX4StVEjxjYDgu1e1xnbhI.png'
            events = [{'type': 'thread.started', 'thread_id': session}]
            (root / filename).write_bytes(b'outside')
            with self.assertRaisesRegex(ValueError, '不在本次会话'):
                generated_image(events, filename, root)
            target = root / session / filename
            target.parent.mkdir()
            with self.assertRaisesRegex(ValueError, '不在本次会话'):
                generated_image(events, filename, root)
            target.write_bytes(b'inside')
            self.assertEqual(generated_image(events, filename, root), (session, target.resolve()))

    def test_image_route_is_optional_separate_and_explicit(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            routes = {'analysis': None, 'design': None}
            with self.assertRaisesRegex(ValueError, '配置分镜生图'):
                image_route(root)
            selected = {'backend': 'codex', 'model': 'config-model', 'reasoning_effort': 'high'}
            save_settings(root, {'routes': routes, 'expected_revision': 0, 'image_generation': selected})
            self.assertEqual(image_route(root), selected)
            with self.assertRaisesRegex(ValueError, 'Codex CLI'):
                save_settings(root, {'routes': routes, 'expected_revision': 1,
                                     'image_generation': {**selected, 'backend': 'antigravity'}})

    def test_plan_instruction_requires_opening_and_ending_namebar(self):
        from production_storyboard_job import agent_instruction
        plan_prompt = agent_instruction('storyboard_plan')
        self.assertIn('首次讲师开场与整课结尾（最后一幕）讲师收束', plan_prompt)
        self.assertIn('讲师图层上方放置对应人名条', plan_prompt)


class VisualBindingTests(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        from decision_engine import digest
        from production_media import fingerprint, sha
        from production_store import scene_signature, current_design_signature
        from production_layered_design import library_digest, packaging_digest
        stack = ExitStack()
        self.addCleanup(stack.close)
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=Path(__file__).parent)))
        with patch.object(ProductionService, '_start'):
            self.service = ProductionService(None,None,None,folder/'data')
        self.store = self.service.store
        project = fixture()
        project['output'].update(fps=30,fps_confirmed=True)
        lesson = project['lessons'][0]
        lesson.update(scenes=[], manual_layer_images=[])
        items = []
        self.files = []
        for i, color in enumerate(('red','green','blue')):
            path = folder/str(i)/'figure.png'
            path.parent.mkdir()
            Image.new('RGB',(64,36),color).save(path)
            self.files.append(path)
            lesson['manual_layer_images'].append({'path':str(path)})
            if i==2:
                continue
            sid = f'S{i}'
            preview = path.with_name('preview.png')
            preview.write_bytes(path.read_bytes())
            layer = dict(kind='image',id=1,source='illustration:figure.png',path=str(path),
                         fingerprint=fingerprint(path),x=100,y=100,w=640,h=360,opacity=1)
            scene = {'id':sid,'history':[],'edit_log':[],'locked':False,'plan':{
                'mode':'layered','scene':{'start':i,'end':i+1,'title':sid,'points':[]},'layers':[layer],
                'storyboard_p1':{'rendered_preview':{'path':str(preview),'sha256':sha(preview)}}}}
            scene['approval'] = scene_signature(scene)
            lesson['scenes'].append(scene)
            items.append(dict(image_id=f'I{i}',scene_ids=[sid],path=str(path),sha256=sha(path),accepted=True))
        previous = copy.deepcopy(lesson['scenes'][0])
        previous['plan']['layers'][0].update(path=str(self.files[2]),fingerprint=fingerprint(self.files[2]))
        lesson['scenes'][0]['history'] = [previous]
        proof = dict(status='passed',plan_digest='locked',draft_digest=digest({}))
        manifest = dict(session={},scenes=lesson['scenes'],storyboard_p1=proof)
        manifest['digest'] = digest(manifest)
        write(folder/'manifest.json',manifest)
        write(folder/'draft.json',{})
        write(folder/'session.json',dict(library_digest=library_digest(project,lesson),
                                         packaging_digest=packaging_digest(project,lesson)))
        lesson['layered_design'] = {'folder':str(folder),'storyboard_review':{
            'design_signature':current_design_signature(lesson),'manifest_digest':manifest['digest'],
            'visual':{'items':items,'status':'passed'}}}
        self.project = self.store.save(project,'fixture')
        self.lesson = self.project['lessons'][0]
        for name, value in [('production_layered_design.checked_context',{}),
                            ('production_design_rules.check_snapshot',None),
                            ('production_layered_design.lesson_timing',{}),
                            ('production_layered_design.session_image_plan',{'digest':'locked'}),
                            ('production_storyboard_job.verify_evidence',None),
                            ('production_layered_design.refresh_layer_previews',None),
                            ('production_layered_design.added_layer_issues',[]),
                            ('production_pipeline.validate_scene',[])]:
            stack.enter_context(patch(name,return_value=value))

    def act(self, action, scene_index=0, **params):
        from production_store import scene_signature
        scene = self.lesson['scenes'][scene_index]
        request = dict(action=action,project_id=self.project['id'],lesson_id=self.lesson['id'],
                       scene_id=scene['id'],layer_id=1,expected_signature=scene_signature(scene))
        self.project = self.service.action({**request,**params})
        self.lesson = self.project['lessons'][0]

    def test_t04_cross_session_undo_requires_explicit_visual_confirmation(self):
        from production_media import sha
        other = self.lesson['scenes'][1]['approval']
        self.act('undo')
        original, current = sha(self.files[0]), sha(self.files[2])
        with self.assertRaisesRegex(ValueError,f'S0.*图层 1.*{original[:12]}.*{current[:12]}'):
            require_current(self.store,self.project,self.lesson)
        self.assertEqual(self.lesson['scenes'][1]['approval'],other)
        self.act('approve_scene',1)
        for changes in [{'note':' '},{'expected_signature':'old'},{'current_sha256':original}]:
            with self.assertRaises(ValueError):
                self.act('confirm_visual_change',**{'current_sha256':current,'note':'已核图',**changes})
        self.act('confirm_visual_change',current_sha256=current,note='已核图')
        row = self.lesson['layered_design']['storyboard_review']['visual']['bindings'][0]
        self.assertEqual(row['status'],'human_approved')
        self.assertEqual(row['manual_override']['previous_sha256'],original)
        self.assertEqual(row['manual_override']['accepted_sha256'],current)
        self.assertEqual(self.lesson['scenes'][0]['edit_log'][-1]['manual_override'],row['manual_override'])
        self.assertIsNone(self.lesson['scenes'][0]['approval'])
        self.assertIsNone(self.lesson['design_approval'])
        self.act('approve_scene')
        require_current(self.store,self.project,self.lesson)

    def test_t06_replacement_blocks_scene_course_and_premiere(self):
        from production_store import current_design_signature
        self.act('edit_layer',patch={'image_path':str(self.files[2])})
        with self.assertRaisesRegex(ValueError,'配图与视觉审核回执不一致'):
            self.act('approve_scene')
        with self.assertRaisesRegex(ValueError,'配图与视觉审核回执不一致'):
            self.act('approve_design',expected_design_signature=current_design_signature(self.lesson))
        with self.assertRaisesRegex(ValueError,'配图与视觉审核回执不一致'):
            self.service.check_gate(self.project,self.lesson,'premiere_produce')
        self.act('restore_history',index=0)
        with self.assertRaisesRegex(ValueError,'配图与视觉审核回执不一致'):
            require_current(self.store,self.project,self.lesson)

    def test_visual_geometry_and_timing_need_review(self):
        for patch_data in [{'x':150},{'reveal_at':.3}]:
            self.act('edit_layer',patch=patch_data)
            with self.assertRaisesRegex(ValueError,'槽位或出现时间'):
                self.act('approve_scene')
            self.act('undo')
            require_current(self.store,self.project,self.lesson)

    def test_t20_tampered_bytes_even_with_original_size_and_mtime(self):
        import os
        require_current(self.store,self.project,self.lesson)
        path = self.files[0]
        stat = path.stat()
        content = bytearray(path.read_bytes())
        content[-1] ^= 1
        path.write_bytes(content)
        os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        with self.assertRaisesRegex(ValueError,'S0.*图层 1.*SHA-256'):
            require_current(self.store,self.project,self.lesson)
        self.act('approve_scene',1)


class ProtectionTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        with patch.object(ProductionService, '_start'):
            self.service = ProductionService(None, None, None, self.root/'data')
        self.store = self.service.store
        self.project = fixture()
        self.lesson = self.project['lessons'][0]
        self.lesson.update(assets={}, scenes=[])
        for index in range(2):
            sid = f'lesson-L{index+1:02d}'
            text = dict(kind='text', id=1, text='人工精修', x=120, y=220, w=340, h=80,
                        role='body', color='#111111', size=32, opacity=.85, reveal_at=.2)
            plan = dict(mode='layered', layers=[text], scene=dict(title=sid, start=index,
                        end=index+1, points=[text['text']]))
            self.lesson['scenes'].append(dict(id=sid, plan=plan, history=[], edit_log=[], locked=False))

    def test_t05_live_revision_retains_human_work_and_blocks_drift(self):
        from PIL import Image
        from decision_engine import digest
        from production_layered_design import basis, library_digest, packaging_digest, publish, session_root
        from production_media import fingerprint, sha
        from production_store import scene_signature
        from production_storyboard_job import prior_version, visual_bindings
        from production_storyboard_visual import VERSION

        folder = session_root(self.store, 'abc', 'lesson')/'revision01'
        (folder/'previews').mkdir(parents=True)
        retained, target = self.lesson['scenes']
        old = self.root/'original'
        old.mkdir()
        write(old/'storyboard-plan.json', {'scenes':[{'start_frame':0}, {'start_frame':30}]})
        write(old/'draft.json', {'scenes':[{'start':i, 'layers':[]} for i in range(2)]})
        figure = old/'edited.png'
        Image.new('RGB', (480, 300), 'white').save(figure)
        retained['plan']['layers'].append(dict(id=2, kind='image', source='illustration:fig.png',
            path=str(figure), fingerprint=fingerprint(figure), x=600, y=100, w=480, h=300, opacity=1))
        retained['history'].append(copy.deepcopy(retained))
        retained['edit_log'].append({'label':'人工微调'})
        for scene in self.lesson['scenes']:
            preview = folder/'previews'/(scene['id']+'.png')
            preview.write_bytes(figure.read_bytes())
            scene['plan'].update(composition_preview=dict(path=str(preview),fingerprint=fingerprint(preview)),
                storyboard_p1={'rendered_preview':dict(path=str(preview),sha256=sha(preview))})
            scene['approval'] = scene_signature(scene)
        item = dict(scene_ids=[retained['id']], path=str(figure), sha256=sha(figure), accepted=True)
        visual = {'items':[item], 'status':'passed'}
        self.lesson['layered_design'] = {'folder':str(old),'storyboard_review':{'visual':visual}}
        binding = visual_bindings(self.store, self.project, self.lesson)[0]
        binding.update(status='human_approved',manual_override={'accepted_sha256':sha(figure),'note':'人工复核'})
        self.project = self.store.save(self.project,'fixture')
        self.lesson = self.project['lessons'][0]
        prior = prior_version(self.lesson)
        proposed = copy.deepcopy(prior['draft'])
        proposed['scenes'][0]['layers'] = []
        proposed['scenes'][1]['layers'][0]['x'] = 330
        _, draft = scope_revision(copy.deepcopy(prior['plan']), proposed, prior, 1)
        self.assertEqual(draft['scenes'][0]['layers'], retained['plan']['layers'])
        scenes = copy.deepcopy(self.lesson['scenes'])
        scenes[1]['plan']['layers'] = draft['scenes'][1]['layers']
        saved = dict(id=folder.name, project_id='abc', lesson_id='lesson', storyboard_job='job',
                     storyboard_p1=True, basis=basis(self.project,self.lesson), according_to_ppt=False,
                     sample_refs_digest=digest(None), fonts_digest=digest(None),
                     library_digest=library_digest(self.project,self.lesson),
                     packaging_digest=packaging_digest(self.project,self.lesson))
        proof = dict(status='passed', plan_digest='locked', draft_digest=digest(draft),
                     visual_contract={'version':VERSION}, scene_checks=[], jump_cut_coverage=[], multi_image_decisions=[])
        manifest = dict(session=saved, scenes=scenes, storyboard_p1=proof)
        manifest['digest'] = digest(manifest)
        write(folder/'manifest.json', manifest)
        write(folder/'session.json', saved)
        write(folder/'draft.json', draft)
        write(folder/'lesson-context.json', {'assets':{}})
        write(folder/'review.json', dict(approved=True, manifest_digest=manifest['digest'],
                                         scene_ids=[s['id'] for s in scenes]))
        write(folder/'storyboard-agent.json', dict(job='job', manifest_digest=manifest['digest'],
              visual=dict(status='passed', items=[item], bindings=[])))
        signatures = {retained['id']:scene_signature(retained)}
        def submit():
            publish(self.store,self.project,self.lesson,folder.name,background_job='job',
                    target_scene_id=target['id'],retained_signatures=signatures)
        with patch('production_layered_design.lesson_timing',return_value={'duration':2}), \
             patch('production_layered_design.session_image_plan',return_value={'digest':'locked'}):
            def move(d,x):
                d['lessons'][0]['scenes'][0]['plan']['layers'][0]['x'] = x
            self.store.mutate('abc','drift',lambda d:move(d,222))
            with self.assertRaisesRegex(ValueError,'非目标幕'):
                submit()
            self.assertEqual(self.store.load('abc')['lessons'][0]['scenes'][0]['plan']['layers'][0]['x'],222)
            self.store.mutate('abc','restore',lambda d:move(d,120))
            submit()
            project = self.store.load('abc')
            lesson = project['lessons'][0]
            self.assertEqual(lesson['scenes'][0],retained)
            self.assertEqual(lesson['scenes'][1]['plan']['layers'][0]['x'],330)
            self.assertEqual(lesson['scenes'][1]['history'][-1]['plan'],target['plan'])
            self.assertIsNone(lesson['scenes'][1]['approval'])
            self.assertIsNone(lesson['design_approval'])
            self.assertEqual(visual_bindings(self.store,project,lesson),[binding])
            for sid in (None,retained['id'],target['id']):
                require_current(self.store,project,lesson,sid)

    def test_bug14_edit_undo_restore_and_approval(self):
        from production_store import scene_signature
        scene = self.lesson['scenes'][0]
        invalid = copy.deepcopy(scene)
        invalid['plan']['layers'][0]['x'] = 1700
        scene['history'].append(invalid)
        self.store.save(self.project,'fixture')
        def act(action, **args):
            current = self.store.load('abc')['lessons'][0]['scenes'][0]
            return self.service.action(dict(project_id='abc', lesson_id='lesson', scene_id=scene['id'],
                                       action=action, expected_signature=scene_signature(current), **args))
        with patch('production_layered_design.refresh_layer_previews'):
            for action, kwargs in [('undo',{}),('restore_history',{'index':0}),
                                   ('edit_layer',{'layer_id':1,'patch':{'x':1700}})]:
                with self.assertRaisesRegex(ValueError,'画布'):
                    act(action,**kwargs)
            act('edit_layer',layer_id=1,patch={'x':180})
            restored = act('undo')['lessons'][0]['scenes'][0]
            self.assertEqual(scene_signature(restored),scene_signature(scene))
            self.assertEqual(act('approve_scene')['lessons'][0]['scenes'][0]['approval'],scene_signature(scene))
            self.store.mutate('abc','inject',lambda d:d['lessons'][0]['scenes'].__setitem__(0,invalid))
            with self.assertRaisesRegex(ValueError,'画布'):
                act('approve_scene')

    def test_bug14_capacity_occlusion_anchor_and_jump(self):
        from PIL import Image
        from production_layered_design import added_layer_issues, validate_scene_deterministic
        scene = self.lesson['scenes'][0]
        plan = scene['plan']
        image = self.root/'full.png'
        Image.new('RGB',(640,360),'white').save(image)
        layers = plan['layers']
        layers.insert(0,dict(id=2,kind='image',source='full',path=str(image),x=0,y=0,w=1920,h=1080,opacity=1))
        layers.append(dict(id=3,kind='image',source='illustration:fig.png',path=str(image),
                           x=600,y=200,w=320,h=180,opacity=1,reveal_at=.2))
        plan['storyboard_p1'] = {'planning':{'images':[dict(layer_id=3,anchor_frame=12,origin='generated')],
                                            'ratio_targets':{'full/1':{'range':[1,3]}}}}
        self.lesson['layered_design'] = {'storyboard_review':{'jump_cut_coverage':[
            {'frame':10,'method':'full_screen_cover','status':'confirmed'}]}}
        self.assertEqual(validate_scene_deterministic(self.project,self.lesson,scene),[])
        for index, patch_data, expected in [(2,{'w':160},'可见宽'),(2,{'w':480},'宽高比'),
                (2,{'x':130},'遮挡'),(2,{'reveal_at':.6},'未显示'),(0,{'opacity':.5},'跳帧'),
                (1,{'w':100},'图文比')]:
            changed = copy.deepcopy(layers)
            changed[index].update(patch_data)
            self.assertIn(expected,' '.join(added_layer_issues(self.project,scene,changed,self.lesson)))
        layers[2]['w'] = 160
        changed = copy.deepcopy(layers)
        changed[1]['color'] = '#333333'
        self.assertEqual(added_layer_issues(self.project,scene,changed,self.lesson),[])

    def test_bug14_rendered_dark_area_and_headroom(self):
        from PIL import Image, ImageDraw
        from production_layered_design import validate_scene_deterministic
        scene = self.lesson['scenes'][0]
        ref, person, source = (self.root/name for name in ('ref.png','person.png','alpha.png'))
        Image.new('RGB',(1920,1080),'white').save(ref)
        alpha = Image.new('L',(1920,1080))
        ImageDraw.Draw(alpha).ellipse((880,100,1040,280),fill=255)
        alpha.save(source)
        poster = Image.new('RGB',alpha.size,'gray')
        poster.putalpha(alpha)
        poster.save(person)
        base = dict(x=0,y=0,w=1920,h=1080,opacity=1)
        scene['plan'].update(visual_mode='full_presenter',sample_ref='ref',layers=[
            dict(base,id=1,kind='image',source='full',path=str(ref)),
            dict(base,id=2,kind='rect',color='#000000',radius=0),
            dict(base,id=3,kind='person',source='person',path=str(person),source_alpha=str(source))],
            storyboard_p1={'visual_audit':[{'kind':'skin','profile':{'reference':{'path':str(ref)},
                            'sample_id':'ref','sample_second':0}}]})
        self.lesson['layered_design'] = {'folder':str(self.root)}
        layers = scene['plan']['layers']
        layers[1]['h'] = 8
        self.assertEqual(validate_scene_deterministic(self.project,self.lesson,scene),[])
        layers[1]['h'] = 600
        layers[2]['y'] = -90
        problems = ' '.join(validate_scene_deterministic(self.project,self.lesson,scene))
        self.assertIn('深底',problems)
        self.assertIn('头顶',problems)

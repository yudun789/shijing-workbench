import io,struct,tempfile,unittest,wave
from pathlib import Path
from urllib.parse import quote
from planning_fixtures import write_approved_fixture
from types import SimpleNamespace
from unittest.mock import patch

from decision_engine import digest
from decision_service import write_json
from production_media import fingerprint
from production_pipeline import execute_job
from production_service import ProductionService
from production_store import current_design_signature,now,scene_signature
from production_workflow import REQUIRED_MATERIALS,state
from test_project_layout_rules import fixture


class ProductionNavigationTests(unittest.TestCase):
    def test_legacy_rule_library_link_is_absent(self):
        html=(Path(__file__).resolve().parents[1]/'web'/'production.html').read_text(encoding='utf-8')
        self.assertNotIn('参考与规则库',html)
        self.assertIn('id="open-agent-settings"',html)
        self.assertIn('data-tab="project_rules"',html)


class GuidedProductionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录')
        self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.folder)
        if self.service.worker:self.service.worker.join(3)
        self.d=fixture();self.l=self.d['lessons'][0]
        self.d['output'].setdefault('subtitle_y',1030)
        file=self.folder/'material.mp4';file.write_bytes(b'test material')
        self.asset={'path':str(file)}
        self.d['shared'].update({role:self.asset for role in REQUIRED_MATERIALS})
        self.d['instructor']={'name':'测试讲师','verified':True}
        self.l['assets']={'main_video':self.asset}
        self.l.update(selected_audio={'path':self.asset['path'],'stream_index':1,'channel':'stereo'},sync_confirmed=True)

    def steps(self):return state(self.d,self.l)['steps']

    def call(self,action,**fields):
        return self.service.action({'project_id':self.d['id'],'lesson_id':self.l['id'],'action':action,**fields})

    def test_new_lesson_explicitly_starts_then_can_only_queue_the_next_task(self):
        self.l.update(workflow_started=False,scenes=[],composition=None,selected_audio=None,transcript=None)
        self.d['instructor']={}
        saved=self.service.store.save(self.d,'fixture')
        self.assertFalse(state(self.d,self.l)['checklist']['namebar'])
        self.assertEqual(self.steps()['materials']['action']['kind'],'start')
        self.assertFalse(self.steps()['cuts']['open'])
        saved=self.call('workflow_start',expected_revision=saved['revision'])
        self.assertTrue(saved['lessons'][0]['workflow_started'])
        self.assertFalse(saved['instructor'].get('verified',False))
        with self.assertRaisesRegex(ValueError,'制作步骤已更新'):self.call('workflow_task',step='cuts',kind='design')
        with patch.object(self.service,'_start'):
            self.assertEqual(self.call('workflow_task',step='cuts',kind='auditions')['kind'],'auditions')
        steps=self.service.state(self.d['id'])['project']['lessons'][0]['workflow']['steps']
        self.assertTrue(steps['cuts']['open'])
        self.assertFalse(steps['design']['open'])

    def test_auditions_task_uses_media_probe_and_lists_each_audio_stream(self):
        self.service.store.save(self.d,'fixture')
        streams=[{'index':0,'codec_type':'video'},
                 {'index':1,'codec_type':'audio','channels':2},
                 {'index':2,'codec_type':'audio','channels':1,'duration':'7.5'}]
        with patch.object(self.service,'_start'):
            job=self.call('task',kind='auditions')
        with patch('production_pipeline.probe',return_value={'streams':streams,'duration':120}) as probe, patch('production_media.run') as run:
            execute_job(self.service,job)
        probe.assert_called_once_with(self.asset['path'])
        lesson=self.service.store.load(self.d['id'])['lessons'][0]
        self.assertTrue(lesson['auditions_checked'])
        self.assertEqual([(row['stream_index'],row['channel']) for row in lesson['auditions']],
                         [(1,'stereo'),(1,'left'),(1,'right'),(2,'stereo')])
        self.assertEqual([row['range'] for row in lesson['auditions']],[[30,90]]*3+[[0,7.5]])
        args=run.call_args.args[0]
        self.assertEqual(args[args.index('-ss')+1],0)

    def test_existing_draft_waits_for_audio_confirmation_and_a_stale_job_cannot_bypass_it(self):
        self.l.update(sync_confirmed=False,av_offset=0)
        self.service.store.save(self.d,'unconfirmed_audio')
        self.assertFalse(self.steps()['design']['open'])
        self.assertEqual(self.steps()['cuts']['action']['label'],'去确认主收音')
        for kind in ('cuts','design_preflight','design','sample','full','export'):
            with self.subTest(kind=kind),self.assertRaisesRegex(ValueError,'主收音'):
                self.call('task',kind=kind)
        saved=self.call('sync_confirm',offset=0)
        lesson=saved['lessons'][0]
        self.assertGreater(lesson['audio_confirmation']['at'],0)
        self.assertEqual(lesson['audio_confirmation']['source']['stream_index'],1)
        self.assertEqual(len(lesson['scenes']),len(self.l['scenes']))
        self.assertTrue(state(saved,lesson)['steps']['design']['open'])
        with patch.object(self.service,'_start'):
            job=self.call('task',kind='cuts')
        self.service.store.mutate(self.d['id'],'replace_track',
                                  lambda d:d['lessons'][0]['selected_audio'].update(channel='right'))
        with self.assertRaisesRegex(ValueError,'主收音'):
            execute_job(self.service,job)

    def test_multiple_recordings_require_each_track_and_assembled_map(self):
        from production_workflow import main_audio_ready,record_audio_confirmation
        group={'id':'part','main':self.asset['path'],'selected_audio':self.l['selected_audio'].copy()}
        self.l['recordings']=[group]
        record_audio_confirmation(group)
        self.assertFalse(main_audio_ready(self.l))
        self.l['recording_map']=[{'recording_id':'part'}]
        self.assertTrue(main_audio_ready(self.l))
        group['selected_audio']['stream_index']=2
        self.assertFalse(main_audio_ready(self.l))

    def test_natural_feedback_reflows_one_ppt_page_and_undo_restores_native_layer(self):
        from decision_engine import render_plan_svg
        from openfilm_adapter import page_document
        from production_visual_profile import geometry_issues

        scene=self.l['scenes'][0]
        plan=scene['plan']
        title=plan['scene']['title']
        plan['layout'].update(kind='native_ppt_layout',nodes=[],pages=[[]],image=plan['layout']['box'].copy())
        plan['ppt_layout']={'page':9,'source':'provided_ppt','editable_title':True}
        self.l['documents']={'ppt':{'pages':[{'page':9,'text':title+'\n原课件正文\n另一道思考题'}]}}
        saved=self.service.store.save(self.d,'native_ppt_fixture')
        saved=self.call('natural',scene_id=scene['id'],expected_revision=saved['revision'],
                        expected_signature=scene_signature(scene),instruction='文字不能重叠，字体颜色与背景拉开')
        updated=saved['lessons'][0]['scenes']
        refined=updated[0]['plan']
        self.assertEqual(updated[1:],self.l['scenes'][1:])
        self.assertEqual(refined['scene']['title'],title)
        self.assertEqual([n['text'] for n in refined['layout']['nodes']],['原课件正文','另一道思考题'])
        self.assertEqual(geometry_issues(refined),[])
        self.assertIn('#f4f8f2',render_plan_svg(refined))
        self.assertIn('#f4f8f2',page_document(refined))
        undone=self.call('undo',scene_id=scene['id'])['lessons'][0]['scenes'][0]
        self.assertEqual(undone['plan'],plan)

    def test_contrast_only_feedback_keeps_text_positions_and_preserves_readable_colors(self):
        from copy import deepcopy
        from PIL import Image
        from production_scene_layout import feedback_options, refine

        options=feedback_options('字体颜色需要和背景板颜色拉开，版式不改')
        self.assertEqual(options,{'contrast','preserve_layout'})
        with self.assertRaisesRegex(ValueError,'两种操作'):
            feedback_options('重新排版，版式不改')
        scene=self.l['scenes'][0]
        plan=scene['plan']
        background=self.folder/'full.png'
        Image.new('RGB',(1920,1080),'#d1d1d1').save(background)
        self.d['resources']={'full':str(background)}
        plan['asset_urls']={'full':'/api/production-media/abc/full'}
        first,second=plan['layout']['nodes'][:2]
        first['color']='#f9f9f9'
        second['color']='#10362d'
        expected=deepcopy(plan)
        expected['layout']['nodes'][0]['color']='#122520'
        self.assertEqual(refine(self.d,self.l,scene,options,self.folder),expected)

    def test_local_instruction_handles_speech_phrasing_and_protected_side(self):
        from production_instruction import local_rules,trial_for
        scene=self.l['scenes'][0]
        result=local_rules('左边的字看不清，让它清楚一点，右边别动',scene,[])
        self.assertEqual(result['operations'],[{'type':'contrast','region':'left'}])
        result=local_rules('第一段往右挪十像素，再把字和字之间拉开一点，标题别动',scene,[])
        self.assertEqual(result['operations'][0]['patch']['group'],{'ids':[0],'operation':'move','dx':10})
        self.assertEqual(result['operations'][1]['patch']['text_style']['letter_spacing_delta'],1)
        self.assertIsNone(local_rules('字距和行距都松一点',scene,[]))
        with self.assertRaisesRegex(ValueError,'版式不改'):
            trial_for(self.d,self.l,scene,'版式不改，向右移10像素',[],self.folder,None)

    def test_local_instruction_job_keeps_draft_until_preview_is_adopted(self):
        scene=self.l['scenes'][0]
        self.service.store.save(self.d,'fixture')
        with patch.object(self.service,'_start'):
            job=self.call('task',kind='local_instruction',options={'scene_id':scene['id'],'instruction':'第一段往右挪十像素'})
        with patch('local_agent.invoke',side_effect=RuntimeError('Codex CLI unavailable')):
            execute_job(self.service,job)
        current=self.service.store.load(self.d['id'])
        self.assertEqual(current['lessons'][0]['scenes'],self.l['scenes'])
        write_json(self.service.jobdir/(job['id']+'.json'),{**job,'status':'done'})
        candidate=self.call('ai_preview',job_id=job['id'])['rows'][0]
        self.assertEqual(candidate['status'],'ready')
        self.assertEqual(candidate['ai']['source_model'],'本机规则')
        updated=self.call('ai_apply_preview',job_id=job['id'],scene_ids=[scene['id']],expected_revision=current['revision'])
        scenes=updated['lessons'][0]['scenes']
        self.assertEqual(scenes[1:],self.l['scenes'][1:])
        self.assertEqual(scenes[0]['plan']['layout']['nodes'][0]['x'],scene['plan']['layout']['nodes'][0]['x']+10)
        preview_file=self.service.store.folder(self.d['id'])/'work'/job['id']/'ai-preview.json'
        import json
        outdated=json.loads(preview_file.read_text(encoding='utf-8'))
        outdated.pop('instruction_contract')
        write_json(preview_file,outdated)
        with self.assertRaisesRegex(ValueError,'旧版排版逻辑'):
            self.call('ai_preview',job_id=job['id'])

    def test_numbered_feedback_resolves_independent_actions_and_native_panel(self):
        from production_instruction import local_rules
        from production_ppt_layout import center_panel
        result=local_rules('1.左侧字色和背景拉开。2.底部框里的文字超出，让它居中。3.整体版式不变。',
                           self.l['scenes'][0],[])
        self.assertEqual(result['operations'],[{'type':'contrast','region':'left'},{'type':'center_panel','region':'bottom'}])
        shapes={'shapes':[{'key':'panel','text':'','box':[100,800,1000,240]},
                         {'key':'note','text':'提示','box':[200,950,500,48]},
                         {'key':'other','text':'其他区域','box':[900,300,600,80]}],
                'runs':[{'key':'note','box':[220,955,220,38]}]}
        self.assertEqual(center_panel(shapes,(0,100,1920,970),'bottom'),[{'key':'note','dx':270,'dy':-89}])

    def test_horizontal_center_does_not_change_existing_vertical_offset(self):
        from production_instruction import local_rules
        from production_ppt_layout import center_panel
        text='画面下方的文字超出了方框，将文字与方框水平居中，不是垂直居中。'
        result=local_rules(text,self.l['scenes'][0],[])
        self.assertEqual(result['operations'],[{'type':'center_panel','region':'bottom','axis':'horizontal'}])
        objects={'shapes':[{'key':'box','text':'','box':[100,800,1000,240]},
                           {'key':'text','text':'提示','box':[200,950,500,48]}],
                 'runs':[{'key':'text','box':[220,955,220,38]}]}
        notices=[]
        previous=[{'key':'text','dx':0,'dy':7}]
        moves=center_panel(objects,(0,100,1920,970),'bottom',previous=previous,axis='horizontal',notices=notices)
        self.assertEqual(moves,[{'key':'text','dx':270,'dy':7}])
        self.assertIn('纵向超出',notices[0])

    def test_old_ppt_layer_can_recover_saved_text_color_without_override_metadata(self):
        import numpy as np
        from production_contrast import _legacy_colors
        original=np.full((10,10,4),255,dtype=np.uint8)
        committed=original.copy();committed[2:7,2:7,:3]=[18,37,32]
        run={'key':'old','start':1,'length':3,'rgb':0xffffff,'box':[2,2,5,5]}
        self.assertEqual(_legacy_colors(committed,original,[run],(0,0,10,10),{}),
                         [{'key':'old','start':1,'length':3,'rgb':0x202512}])

    def test_cut_preview_uses_saved_channel_offset_and_context(self):
        source=self.folder/'voice.wav'
        with wave.open(str(source),'wb') as audio:
            audio.setparams((2,2,24000,0,'NONE','not compressed'))
            for second in range(12):audio.writeframes(struct.pack('<hh',-2000,second*1000)*24000)
        self.l.update(selected_audio={'path':str(source),'stream_index':0,'channel':'right'},av_offset=2,
                      cut_candidates=[{'id':'cut-1','start':4,'end':5}],cuts=[])
        self.service.store.save(self.d,'fixture')
        path=self.service.cut_preview(self.d['id'],self.l['id'],'cut-1',str(self.l['input_version']))
        with wave.open(str(path),'rb') as audio:
            self.assertEqual(audio.getnchannels(),1)
            self.assertAlmostEqual(audio.getnframes()/audio.getframerate(),7)
            self.assertEqual(struct.unpack('<h',audio.readframes(1)),(3000,))
        with self.assertRaisesRegex(ValueError,'刷新'):
            self.service.cut_preview(self.d['id'],self.l['id'],'cut-1','0')
        self.assertEqual(self.service.store.load(self.d['id'])['lessons'][0]['cuts'],[])

    def test_confirm_cuts_queues_rough_audio_before_composition(self):
        source=self.folder/'rough-source.wav'
        with wave.open(str(source),'wb') as audio:
            audio.setparams((1,2,24000,0,'NONE','not compressed'))
            audio.writeframes(struct.pack('<h',1000)*24000*5)
        self.l.update(workflow_started=True,scenes=[],composition=None,sync_confirmed=True,transcript={'source':'test'},
                      selected_audio={'path':str(source),'stream_index':0,'channel':'stereo'},
                      cuts=[{'id':'remove-1','start':1,'end':2,'enabled':True}])
        self.l['assets']['main_video']={'path':str(source)}
        self.service.store.save(self.d,'fixture')
        with patch.object(self.service,'_start'):
            self.call('cuts_confirm')
        job=self.service.jobs()[0]
        self.assertEqual(job['kind'],'rough_audio')
        with self.assertRaisesRegex(ValueError,'粗剪试听'):
            self.call('task',kind='compose')
        execute_job(self.service,job)
        lesson=self.service.state(self.d['id'])['project']['lessons'][0]
        self.assertAlmostEqual(lesson['rough_audio']['duration'],4)
        self.assertTrue(Path(lesson['rough_audio']['path']).is_file())
        self.assertEqual(lesson['workflow']['steps']['cuts']['action']['value'],'workflow-rough-audio')
        self.call('cut',cut_id='remove-1',enabled=False)
        lesson=self.service.state(self.d['id'])['project']['lessons'][0]
        self.assertNotIn('rough_audio',lesson)

    def test_prepare_editing_runs_the_missing_stages_in_a_single_job(self):
        self.l.update(workflow_started=True,scenes=[],composition=None,transcript=None,words=[],cut_reviewed=False,cuts=[{'id':'saved', 'start':4, 'end':5, 'enabled':True}])
        self.l.pop('cut_candidates',None)
        self.d['workflow_version']=2
        self.l['assets']['script']=self.asset
        self.l['documents_ready']=False
        self.service.store.save(self.d,'fixture')
        with patch.object(self.service,'_start'):
            job=self.call('workflow_task',step='cuts',kind='prepare_editing')
        words=[{'text':'A','start':0.0,'end':1.0}]
        with patch('production_pipeline.run'), patch('production_models.run_worker',return_value={'words':words}) as asr, patch(
            'production_pipeline.document',return_value={'text':'A'}
        ) as document, patch('production_local_cuts.propose',return_value=[]) as suggest:
            execute_job(self.service,job)
            execute_job(self.service,job)
        lesson=self.service.store.load(self.d['id'])['lessons'][0]
        self.assertEqual(lesson['words'],words)
        self.assertTrue(lesson['documents_ready'])
        self.assertEqual(lesson['cut_candidates'],[])
        self.assertEqual(lesson['cuts'],self.l['cuts'])
        self.assertTrue(lesson['selected_audio']['preview']['path'])
        asr.assert_called_once()
        document.assert_called_once()
        suggest.assert_called_once()

    def test_confirm_only_applies_checked_suggestions_once(self):
        self.l.update(cuts=[],cut_reviewed=False,cut_candidates=[
            {'id':'first','start':1,'end':2},{'id':'second','start':3,'end':4}])
        saved=self.service.store.save(self.d,'fixture')
        self.assertEqual(saved['lessons'][0]['cuts'],[])
        with patch.object(self.service,'_start'),patch('production_media.probe',return_value={'duration':12}):
            result=self.call('cuts_confirm',selected_suggestions=['second'],expected_revision=saved['revision'])
        lesson=result['lessons'][0]
        self.assertEqual([(c['start'],c['end']) for c in lesson['cuts']],[(3,4)])
        self.assertTrue(lesson['cuts'][0]['enabled'])
        self.assertTrue(all(c['reviewed'] for c in lesson['cut_candidates']))
        self.assertTrue(lesson['cut_reviewed'])

    def test_manual_cut_from_rough_audio_maps_across_join_and_checks_preview(self):
        from production_workflow import rough_audio_signature
        self.l.update(cuts=[{'id':'old','start':5,'end':10,'enabled':True}],cut_reviewed=True)
        self.l['rough_audio']={'path':self.asset['path'],'signature':rough_audio_signature(self.l)}
        saved=self.service.store.save(self.d,'fixture')
        args={'timebase':'rough','start':4,'end':7,'expected_revision':saved['revision']}
        with patch('production_media.probe',return_value={'duration':20}):
            with self.assertRaisesRegex(ValueError,'试听已更新'):
                self.call('add_manual_cut',preview_signature='stale',**args)
            saved=self.call('add_manual_cut',preview_signature=self.l['rough_audio']['signature'],**args)
        lesson=saved['lessons'][0]
        self.assertEqual([(c['start'],c['end']) for c in lesson['manual_cut_suggestions']],[(4,5),(10,12)])
        self.assertEqual(lesson['cuts'],self.l['cuts'])
        self.assertTrue(lesson['cut_reviewed'])
        self.assertTrue(all(not c['enabled'] for c in lesson['manual_cut_suggestions']))

    def test_direct_cut_from_rough_video_applies_and_queues_new_preview(self):
        from production_workflow import rough_audio_signature
        self.l.update(cuts=[{'id':'old','start':5,'end':10,'enabled':True}],cut_reviewed=True)
        signature=rough_audio_signature(self.l)
        self.l['rough_audio']={'path':self.asset['path'],'signature':signature}
        self.l['rough_video']={'path':self.asset['path'],'signature':signature}
        saved=self.service.store.save(self.d,'fixture')
        with patch.object(self.service,'_start'),patch('production_media.probe',return_value={'duration':20}):
            saved=self.call('add_manual_cut',timebase='rough',preview_kind='video',start=4,end=7,
                            preview_signature=signature,expected_revision=saved['revision'],apply_immediately=True)
        lesson=saved['lessons'][0]
        self.assertEqual([(c['start'],c['end']) for c in lesson['cuts']],[(5,10),(4,5),(10,12)])
        self.assertTrue(all(c['enabled'] for c in lesson['cuts']))
        self.assertTrue(lesson['cut_reviewed'])
        self.assertNotEqual(lesson['input_version'],self.l['input_version'])

    def test_batch_manual_cut_maps_all_ranges_and_increments_input_once(self):
        from production_workflow import rough_audio_signature
        self.l.update(cuts=[{'id':'old','start':5,'end':10,'enabled':True}],cut_reviewed=True)
        signature=rough_audio_signature(self.l)
        self.l['rough_audio']={'path':self.asset['path'],'signature':signature}
        saved=self.service.store.save(self.d,'fixture')
        version=self.l['input_version']
        with patch.object(self.service,'queue') as queued,patch('production_media.probe',return_value={'duration':20}):
            saved=self.call('add_manual_cut',ranges=[{'start':1,'end':2},{'start':4,'end':7},
                {'start':4,'end':7}],timebase='rough',preview_signature=signature,
                expected_revision=saved['revision'],apply_immediately=True)
        lesson=saved['lessons'][0]
        self.assertEqual([(c['start'],c['end']) for c in lesson['cuts']],[(5,10),(1,2),(4,5),(10,12)])
        self.assertEqual(lesson['input_version'],version+1)
        self.assertTrue(lesson['rough_audio_required'])
        queued.assert_called_once_with(self.d['id'],self.l['id'],'rough_audio')

    def test_media_download_headers_and_json_report(self):
        import app
        from types import SimpleNamespace
        project_file=self.folder/'课节-V1.prproj';project_file.write_bytes(b'premiere')
        report=self.folder/'工程回读.json';report.write_text('{}',encoding='utf-8')
        self.d['lessons'][0]['artifacts']=[{'kind':'premiere_project','path':str(project_file),
                                         'structure_report':{'path':str(report)}}]
        self.service.store.save(self.d,'fixture')
        with patch.object(app,'DecisionService'),patch.object(app,'ExecutionReview'),patch.object(app,'SemanticService'),\
             patch.object(app,'ProductionService',return_value=self.service):
            handler_class=app.make_handler(SimpleNamespace(),18744)
        def headers(path):
            handler=handler_class.__new__(handler_class)
            handler.path=path;handler.command='HEAD';handler.headers={'Host':'127.0.0.1:18744'}
            handler.wfile=io.BytesIO();result={}
            handler.send_response=lambda status:result.update(status=status)
            handler.send_header=lambda key,value:result.update({key:value})
            handler.end_headers=lambda:None
            handler.do_GET()
            return result
        prefix=f'/api/production-media/{self.d["id"]}/'
        name='测试课节_v1.prproj'
        project_headers=headers(prefix+digest(str(project_file))[:16]+'?download='+quote(name))
        self.assertEqual(project_headers['status'],200)
        self.assertIn("filename*=UTF-8''"+quote(name),project_headers['Content-Disposition'])
        self.assertEqual(project_headers['Content-Type'],'application/octet-stream')
        self.assertIn('attachment;',headers(prefix+digest(str(project_file))[:16])['Content-Disposition'])
        report_headers=headers(prefix+digest(str(report))[:16]+'?download='+quote('工程回读.json'))
        self.assertEqual(report_headers['status'],200)
        self.assertIn(quote('工程回读.json'),report_headers['Content-Disposition'])

    def test_layered_output_keeps_existing_premiere_after_design_edit(self):
        self.d['workflow_version']=2
        self.l['layered_design']={'id':'test-design'}
        self.l['design_approval']=None
        self.assertFalse(self.steps()['output']['open'])
        project_file=self.folder/'课节-V1.prproj';project_file.write_bytes(b'premiere')
        self.l['artifacts']=[{'id':'v1','kind':'premiere_project','path':str(project_file)}]
        output=self.steps()['output']
        self.assertTrue(output['open'])
        self.assertIn('可查看历史版本',output['status'])
        saved=self.service.store.save(self.d,'fixture')
        self.assertEqual(self.service.media(saved['id'],digest(str(project_file))[:16]),project_file.resolve())

    def test_rough_video_uses_synchronized_audio_and_maps_marks_across_join(self):
        from core import MEDIA_BIN
        from production_media import run,probe
        source=self.folder/'rough-source.mp4'
        run([MEDIA_BIN/'ffmpeg.exe','-v','error','-f','lavfi','-i','color=blue:size=96x54:rate=30:d=4',
             '-f','lavfi','-i','sine=frequency=440:duration=4','-c:v','libx264','-c:a','aac','-shortest',source])
        self.l.update(workflow_started=True,scenes=[],composition=None,cut_reviewed=True,
                      selected_audio={'path':str(source),'stream_index':1,'channel':'stereo'},
                      cuts=[{'id':'remove','start':1,'end':2,'enabled':True}])
        self.l['assets']['main_video']={'path':str(source)}
        self.service.store.save(self.d,'fixture')
        with patch.object(self.service,'_start'):
            audio=self.call('task',kind='rough_audio')
            execute_job(self.service,audio)
            video=self.call('task',kind='rough_video')
            execute_job(self.service,video)
        saved=self.service.state(self.d['id'])['project']
        preview=saved['lessons'][0]['rough_video']
        self.assertAlmostEqual(probe(preview['path'])['duration'],3,places=1)
        self.assertEqual({row['codec_name'] for row in probe(preview['path'])['streams']},{'h264','aac'})
        saved=self.call('add_manual_cut',timebase='rough',preview_kind='video',start=.9,end=1.2,
                        preview_signature=preview['signature'],expected_revision=saved['revision'])
        self.assertEqual([(row['start'],row['end']) for row in saved['lessons'][0]['manual_cut_suggestions']],
                         [(.9,1),(2,2.2)])
        self.assertTrue(all(row['reason']=='从粗剪视频标记' and not row['enabled']
                            for row in saved['lessons'][0]['manual_cut_suggestions']))
        self.call('cut',cut_id='remove',enabled=False)
        self.assertNotIn('rough_video',self.service.state(self.d['id'])['project']['lessons'][0])

    def test_crew_countdown_is_separate_from_normal_lesson_numbers(self):
        from production_local_cuts import countdowns,checked
        tokens=['先看','第一步','数到','3','2','1','。','准备好了。','3.','2.','1.','开始','大家好']
        words=[{'index':i,'text':word,'start':i*.4,'end':i*.4+.28} for i,word in enumerate(tokens)]
        rows=list(countdowns(words))
        self.assertEqual([(row['quote'],row['start']) for row in rows],[('321开始',words[8]['start'])])
        self.assertFalse(rows[0]['enabled'])
        model=checked({'cuts':[{'start_word':8,'end_word':11,'category':'crew_cue','reason':'现场口令'}]},words)
        self.assertFalse(model[0]['enabled'])

    def test_design_feedback_markdown_retains_project_version_and_scopes_session_context(self):
        from production_design_history import markdown,record_failure
        saved=self.service.store.save(self.d,'fixture')
        self.call('project_design_feedback',description='出场顺序要跟口播一致',expected_revision=saved['revision'])
        record_failure(self.service.store,self.d['id'],self.l['id'],'render_design_check_failed','侧板配图遮挡文字')
        report=self.call('design_history')['markdown']
        self.assertIn('出场顺序要跟口播一致',report)
        self.assertIn('项目版本',report)
        self.assertIn('侧板配图遮挡文字',report)
        memory=(self.service.store.directory/'制作修改复盘.md').read_text(encoding='utf-8')
        self.assertFalse((self.service.store.directory.parent/'制作修改复盘.md').exists())
        self.assertIn('按剪后口播顺序安排分镜和文字入场',memory)
        self.assertNotIn('项目版本',memory)
        self.assertNotIn('侧板配图遮挡文字',memory)
        write_approved_fixture(self.service.store.directory,{
            'status':'ready','version':2,'created':25,'sources':[{'video':'公共样片.mp4'}],
            'active_rules':[{'id':'G2-test','category':'readability','instruction':'保证正文可读',
                             'condition':'信息较密时','exception':'纯讲师串讲','confidence':'high',
                             'evidence':[{'video':'公共样片.mp4','second':12}]}]})
        from production_revision_memory import sync
        memory=sync(self.service.store).read_text(encoding='utf-8')
        self.assertIn('G2-test',memory)
        self.assertIn('信息较密时',memory)
        self.assertIn('纯讲师串讲',memory)
        session=markdown(self.service.store,max_per_project=30,context_project='aabbcc')
        self.assertNotIn('侧板配图遮挡文字',session)
        self.assertIn('按剪后口播顺序',session)

    def test_premiere_notes_bind_version_and_publish_reviewed_copy(self):
        import base64,gzip
        from production_media import sha
        self.d['workflow_version']=2
        self.l['layered_design']={'id':'test-design'}
        original=self.folder/'课节-V1.prproj'
        original.write_bytes(gzip.compress(b'<PremiereData><Sequence><Name>Main-V1</Name></Sequence></PremiereData>'))
        video=self.folder/'original.mp4'
        video.write_bytes(b'original')
        srt=self.folder/'original.srt'
        srt.write_text('1\n00:00:00,000 --> 00:00:01,000\n原字幕\n',encoding='utf-8')
        self.l['artifacts']=[{'id':'original','kind':'premiere_video','path':str(video),
                             'pr_project':{'path':str(original)},'subtitle_file':{'path':str(srt)},
                             'design_signature':current_design_signature(self.l),'created':now()}]
        saved=self.service.store.save(self.d,'fixture')
        attachment={'name':'意见.txt','base64':base64.b64encode('修改片头'.encode()).decode()}
        row=self.call('prepare_premiere_feedback',artifact_id='original',attachment=attachment,
                      expected_revision=saved['revision'])
        self.assertEqual(row['version'],2)
        self.assertEqual(self.service.state(self.d['id'])['session_tasks'][0]['stage'],'prepared')
        self.call('finish_premiere_feedback',operation='start',session_id=row['id'])
        self.assertEqual(self.service.state(self.d['id'])['session_tasks'][0]['stage'],'authoring')
        self.assertEqual(Path(row['attachment']['path']).read_text(encoding='utf-8'),'修改片头')
        revised=Path(row['pr_project']['path'])
        self.assertEqual(sha(revised),sha(original))
        self.assertEqual(revised.parent,original.parent)
        Path(row['movie']['path']).write_bytes(b'movie')
        write_json(Path(row['folder'])/'review.json',{'approved':True,'main_sequence':'Main-V2',
                   'note':'已核对片头及字幕','learning':[{'issue':'片头包装需要修改',
                   'cause':'当前工程片头与本次意见不符','change':'更新片头图层',
                   'next_check':'出片核对片头样片与字幕',
                   'rule':'片头包装应按项目样片逐项核对','applies_when':'制作或修改片头时'}]})
        with self.assertRaisesRegex(ValueError,'尚未保存'):
            self.call('finish_premiere_feedback',operation='publish',session_id=row['id'])
        revised.write_bytes(gzip.compress(b'<PremiereData><Sequence><Name>Main-V2</Name></Sequence><Sequence><Name>Board-V2</Name></Sequence></PremiereData>'))
        streams=[{'codec_name':'h264','codec_type':'video'},{'codec_name':'aac','codec_type':'audio'}]
        with patch('production_premiere_feedback.probe',return_value={'duration':4,'streams':streams}):
            result=self.call('finish_premiere_feedback',operation='publish',session_id=row['id'])
            self.assertEqual(self.call('finish_premiere_feedback',operation='publish',session_id=row['id']),result)
        lesson=self.service.store.load(self.d['id'])['lessons'][0]
        self.assertEqual(len(lesson['artifacts']),2)
        self.assertEqual(lesson['artifacts'][0]['id'],'original')
        self.assertEqual(lesson['premiere_revisions'][0]['status'],'published')
        memory=(self.service.store.directory/'制作修改复盘.md').read_text(encoding='utf-8')
        self.assertFalse((self.service.store.directory.parent/'制作修改复盘.md').exists())
        self.assertIn('片头包装应按项目样片逐项核对',memory)
        self.assertIn('制作或修改片头时',memory)
        self.assertNotIn('Premiere V2',memory)
        self.assertEqual(self.service.state(self.d['id'])['session_tasks'][0]['stage'],'done')

    def test_manual_cut_is_pending_until_checked_and_validates_source_times(self):
        self.l.update(cuts=[],cut_reviewed=False,cut_candidates=[])
        saved=self.service.store.save(self.d,'fixture')
        with patch('production_media.probe',return_value={'duration':20}),patch.object(self.service,'_start'):
            for start,end in ((10,5),(0,21),(0,.01)):
                with self.assertRaises(ValueError):
                    self.call('add_manual_cut',start=start,end=end,expected_revision=saved['revision'])
            saved=self.call('add_manual_cut',start=5,end=10,expected_revision=saved['revision'])
            lesson=saved['lessons'][0]
            pending=lesson['manual_cut_suggestions'][0]
            self.assertFalse(pending['enabled'])
            self.assertEqual(lesson['cuts'],[])
            saved=self.call('cuts_confirm',selected_suggestions=[],expected_revision=saved['revision'])
            self.assertFalse(saved['lessons'][0]['manual_cut_suggestions'][0]['reviewed'])
            saved=self.call('cuts_confirm',selected_suggestions=[pending['id']],expected_revision=saved['revision'])
        lesson=saved['lessons'][0]
        self.assertEqual([(c['start'],c['end']) for c in lesson['cuts'] if c['enabled']],[(5,10)])
        self.assertTrue(lesson['manual_cut_suggestions'][0]['reviewed'])

    def test_document_change_requires_reload_and_regeneration_but_keeps_rough_cut(self):
        self.l.pop('workflow_started',None)
        self.l['composition']={'path':'existing rough cut'}
        self.service.store.save(self.d,'fixture')
        self.assertTrue(self.steps()['design']['open'])
        script=self.folder/'new-script.txt';script.write_text('新文稿',encoding='utf-8')
        self.d=self.call('asset',role='script',path=str(script));self.l=self.d['lessons'][0]
        self.assertFalse(self.steps()['design']['open'])
        self.assertTrue(self.l['workflow_refresh_content'])
        self.assertEqual(self.l['composition'],{'path':'existing rough cut'})
        self.assertEqual(self.steps()['cuts']['action']['value'],'prepare_editing')
        self.l['documents_ready']=True
        self.assertEqual(self.steps()['cuts']['action']['label'],'重新生成设计稿')

    def test_typography_review_source_survives_ui_round_trip(self):
        source=fingerprint(self.asset['path'])
        self.d['shared']['sample']={**self.asset,'fingerprint':source}
        roles=self.d['typography']['roles']
        self.d['typography']['confirmed']=False
        self.service.store.save(self.d,'fixture')
        write_json(self.service.store.folder(self.d['id'])/'typography_measurement.json',{'source':source,'roles':roles})
        public=self.service.state(self.d['id'])['project']
        self.assertEqual(public['typography_measurement']['source'],source)
        legacy_source=public['shared']['sample']['fingerprint']
        self.assertIn('path_url',legacy_source)
        with self.assertRaisesRegex(ValueError,'测量来源不同'):
            self.call('typography',roles=roles,confirmed=True,measurement_source={**legacy_source,'bytes':0})
        saved=self.call('typography',roles=roles,confirmed=True,measurement_source=legacy_source)
        self.assertTrue(saved['typography']['confirmed'])

    def sample_report_with_layout_candidate(self):
        from project_sample_rules import report_for

        project = self.d
        project['shared']['sample'] = {**self.asset, 'fingerprint': fingerprint(self.asset['path'])}
        frame = {'second': 2, 'mode': 'full', 'align': 'left', 'observation': '两栏并列对照', 'frame': self.asset}
        report = report_for(project, [frame], '测试')
        report['rules'] = [{
            'id': 'fixture-align', 'title': '全屏左对齐', 'detail': '仅本测试样片的候选',
            'kind': 'project_layout', 'evidence': [frame['second']],
            'source_ref': {'sample': report['source'], 'second': frame['second']},
            'spec': {'kind': 'text_align', 'scope': 'project', 'modes': ['full'],
                     'values': {'full': 'left'}, 'lesson_id': None, 'scene_id': None},
        }]
        return report

    def test_sample_rules_require_review_then_require_existing_design_to_be_updated(self):
        from project_sample_rules import layout_defaults,signature
        self.d['sample_design_rules'] = self.sample_report_with_layout_candidate()
        self.l['composition']={'path':'existing rough cut'}
        self.service.store.save(self.d,'fixture')
        public=self.service.state(self.d['id'])['project']
        self.assertFalse(public['sample_rules_review']['ready'])
        self.assertEqual(public['lessons'][0]['workflow']['steps']['design']['action']['value'],'project_rules')
        with self.assertRaisesRegex(ValueError,'样片设计规则'):self.call('task',kind='design')
        saved=self.call('sample_rules_confirm',selected_rules=['fixture-align'],report_token=public['sample_rules_review']['token'],expected_revision=public['revision'])
        self.assertEqual(layout_defaults(saved)[0]['spec']['values'],{'full':'left'})
        lesson=saved['lessons'][0]
        self.assertEqual(state(saved,lesson)['steps']['design']['action']['value'],'design')
        with self.assertRaisesRegex(ValueError,'重新生成'):self.service.check_gate(saved,lesson,'design')
        lesson['sample_rules_signature']=signature(saved)
        self.assertEqual(state(saved,lesson)['steps']['design']['action']['kind'],'review' if state(saved,lesson)['steps']['design']['pending'] else 'approve_design')

    def test_overall_feedback_only_drafts_the_entry_user_selects(self):
        saved=self.service.store.save(self.d,'fixture')
        note='全屏正文左对齐\n配图尽量用实验照片'
        saved=self.call('project_design_feedback',description=note,expected_revision=saved['revision'])
        feedback=saved['project_design_feedback'][0]
        self.assertEqual(feedback['text'],note)
        self.assertFalse(saved.get('project_layout_rules'))
        saved=self.call('project_feedback_draft',note_id=feedback['id'],entry_index=0,expected_revision=saved['revision'])
        self.assertIn('rule_id',saved['project_design_feedback'][0]['entries'][0])
        self.assertNotIn('rule_id',saved['project_design_feedback'][0]['entries'][1])
        draft=saved['project_layout_rules'][0]
        self.assertEqual(draft['draft']['modes'],['full'])
        self.assertFalse(draft['enabled'])
        self.assertEqual(saved['lessons'][0]['scenes'],self.l['scenes'])

    def test_bulk_review_does_not_save_partial_approvals(self):
        for i,scene in enumerate(self.l['scenes']):scene['plan']['scene'].update(start=i*10,end=(i+1)*10)
        self.l['duration']=30
        self.l['scenes'][0]['plan']['blockers']=['待核对配图']
        saved=self.service.store.save(self.d,'fixture');lesson=saved['lessons'][0]
        fields={'expected_revision':saved['revision'],'expected_design_signature':current_design_signature(lesson)}
        with self.assertRaisesRegex(ValueError,'待核对配图'):self.call('approve_all_scenes',**fields)
        self.assertEqual(self.service.store.load(self.d['id'])['lessons'][0]['scenes'],lesson['scenes'])
        self.l['scenes'][0]['plan']['blockers']=[]
        saved=self.service.store.save(self.d,'corrected');lesson=saved['lessons'][0]
        fields={'expected_revision':saved['revision'],'expected_design_signature':current_design_signature(lesson)}
        done=self.call('approve_all_scenes',**fields)['lessons'][0]
        self.assertTrue(all(s['approval']==scene_signature(s) for s in done['scenes']))
        self.assertEqual(done['design_approval']['signature'],current_design_signature(done))

    def test_review_state_rechecks_an_approved_scene_when_its_figure_disappears(self):
        first=self.l['scenes'][0]
        first['plan']['figure_path']=str(self.folder/'removed.png')
        first['approval']=scene_signature(first)
        self.service.store.save(self.d,'fixture')
        public=self.service.state(self.d['id'])['project']['lessons'][0]
        self.assertIn('配图文件已不存在',public['scenes'][0]['review_blockers'])
        self.assertFalse(public['scenes'][0]['review_current'])
        self.assertEqual(public['workflow']['steps']['design']['pending'],1)

    def test_merging_ppt_versions_prefers_manual_layout_and_keeps_the_timeline(self):
        first,second,other=self.l['scenes']
        for i,scene in enumerate((first,second)):
            scene['plan']['ppt_layout']={'page':8,'source':'provided_ppt'}
            scene['plan']['scene'].update(start=i*10,end=(i+1)*10)
            scene['plan']['layout'].update(nodes=[],pages=[[]])
        second['manual_edits']={'layout':True}
        second['plan']['ppt_layout']['text_color_overrides']={'1':'#0000ff'}
        second['plan']['layout']['image']={'x':300,'y':400,'w':500,'h':300}
        second['plan']['reveal_timing']={'items':[{'point_id':0,'reveal_at':1}]}
        saved=self.service.store.save(self.d,'fixture')
        options={'expected_revision':saved['revision'],'scene_ids':[first['id'],second['id']]}
        with self.assertRaisesRegex(ValueError,'同一张'):self.call('merge_design_pages',**{**options,'scene_ids':[first['id'],other['id']]})
        done=self.call('merge_design_pages',**options)['lessons'][0]
        merged=done['scenes'][0]
        self.assertEqual(merged['plan']['layout'],second['plan']['layout'])
        self.assertEqual(merged['plan']['scene'],first['plan']['scene'])
        self.assertEqual(merged['history'][0],{k:v for k,v in first.items() if k!='history'})
        self.assertEqual(merged['design_reuse_source'],second['id'])
        self.assertIsNone(merged['approval']);self.assertIsNone(done['design_approval'])

    def test_agent_workflow_rejects_legacy_preflight_and_composition_tasks(self):
        self.d['workflow_version']=2
        self.service.store.save(self.d,'fixture')
        for kind in ('agent_keying','compose','key_preview','defects','design_preflight','sample','full'):
            with self.subTest(kind=kind),self.assertRaises(ValueError):
                self.call('task',kind=kind)

    def test_rough_confirmation_prepares_manual_session_without_a_design_job(self):
        from production_workflow import rough_audio_signature
        self.d.update(workflow_version=2,typography={'roles':{},'confirmed':False})
        self.l.update(workflow_started=True,transcript={'source':'test'},cut_reviewed=True,composition=None,scenes=[])
        self.l['rough_audio']={**self.asset,'signature':rough_audio_signature(self.l)}
        self.assertEqual(self.steps()['cuts']['action']['value'],'materials')
        self.d['shared']['sample']={**self.asset,'fingerprint':fingerprint(self.asset['path'])}
        self.service.store.save(self.d,'fixture')
        self.assertEqual(self.steps()['cuts']['action']['value'],'workflow-rough-audio')
        with patch('production_layered_design.prepare',return_value={'id':'session'}) as prepare,patch.object(self.service,'_start'):
            with self.assertRaisesRegex(ValueError,'粗剪试听已更新'):
                self.call('confirm_rough_and_design',expected_rough_signature='stale')
            session=self.call('confirm_rough_and_design',
                              expected_rough_signature=rough_audio_signature(self.l),
                              expected_design_signature=current_design_signature(self.l),according_to_ppt=True)
        prepare.assert_called_once()
        self.assertTrue(prepare.call_args.kwargs['according_to_ppt'])
        self.assertEqual(session['id'],'session')
        self.assertFalse(self.service.jobs())

    def test_new_project_requires_current_sample_and_this_lessons_preflight(self):
        from production_preflight import signature

        self.d['format']='shijing-project-v1'
        self.service.store.save(self.d,'fixture')
        with self.assertRaisesRegex(ValueError,'关联本项目样片'):self.call('task',kind='design')
        self.d['sample_design_rules'] = self.sample_report_with_layout_candidate()
        d=self.service.store.save(self.d,'sample')
        token=digest([d['sample_design_rules']['source'],d['sample_design_rules']['generated_at']])
        d=self.call('sample_rules_confirm',selected_rules=['fixture-align'],report_token=token,expected_revision=d['revision'])
        with self.assertRaisesRegex(ValueError,'标题样式'):self.call('task',kind='design')
        d=self.service.store.mutate(self.d['id'],'regions',lambda p:p['regions'].update({
            'full':{'x':100,'y':200,'w':1700,'h':700,'confirmed':True},
            'side':{'x':100,'y':300,'w':680,'h':390,'confirmed':True},
        }))
        settings={'full':{'box':[100,100,1600,90],'color':'#15403a','align':'left','weight':700},
                  'side':{'box':[100,200,680,80],'color':'#194630','align':'center','weight':800},
                  'side_board':[80,180,730,580]}
        d=self.call('visual_profile_confirm',visual_profile=settings,report_token=token,expected_revision=d['revision'])
        with self.assertRaisesRegex(ValueError,'预检样张'):self.call('task',kind='design')
        with patch.object(self.service,'_start'):
            job=self.call('workflow_task',step='design',kind='design_preflight')
        self.assertEqual(job['preflight_signature'],signature(d,d['lessons'][0]))
        def store_report(p):
            l=p['lessons'][0]
            l['design_preflight']={'token':'checked','signature':signature(p,l),'items':[{}],'portraits':[{}],'issues':[],'approved':False}
        d=self.service.store.mutate(self.d['id'],'preview',store_report)
        blocked=self.service.store.mutate(self.d['id'],'preflight_overlap',
                                          lambda p:p['lessons'][0]['design_preflight'].update(issues=['正文重叠']))
        with self.assertRaisesRegex(ValueError,'解决预检问题'):
            self.call('design_preflight_approve',preflight_token='checked',expected_revision=blocked['revision'])
        with self.assertRaisesRegex(ValueError,'预检有问题'):
            self.call('task',kind='design')
        d=self.service.store.mutate(self.d['id'],'corrected_preview',store_report)
        d=self.call('design_preflight_approve',preflight_token='checked',expected_revision=d['revision'])
        with patch.object(self.service,'_start'):
            self.assertEqual(self.call('task',kind='design')['kind'],'design')
        self.service.store.mutate(self.d['id'],'rekey',lambda p:p['lessons'][0].update(keying={'color':'0x117733'}))
        with self.assertRaisesRegex(ValueError,'预检样张'):self.call('task',kind='design')
        with self.assertRaisesRegex(ValueError,'预检条件已变化'):
            execute_job(self.service,job)
        self.service.store.mutate(self.d['id'],'replace_reference',lambda p:p['shared']['sample'].update(fingerprint={'path':'different'}))
        with self.assertRaisesRegex(ValueError,'样片设计规则'):self.call('task',kind='design')

    def test_foreign_project_media_and_jobs_are_rejected(self):
        saved=self.service.store.save(self.d,'fixture')
        other=self.service.store.create('独立项目')
        other=self.service.store.add_lesson(other['id'],'独立课节')
        directory=self.service.store.folder(other['id'])
        source=directory/'source.mp4';source.write_bytes(b'other media')
        with self.assertRaisesRegex(ValueError,'其他项目'):
            self.call('asset',role='main_video',path=str(source))
        key=digest(str(source))[:16]
        self.service.store.mutate(self.d['id'],'invalid_legacy_reference',lambda p:p.update(resources={key:str(source)}))
        with self.assertRaisesRegex(ValueError,'其他项目'):
            self.service.media(self.d['id'],key)
        with patch.object(self.service,'_start'):
            job=self.service.queue(other['id'],other['lessons'][0]['id'],'inspect')
        self.assertEqual(self.service.state(saved['id'])['jobs'],[])
        with self.assertRaisesRegex(ValueError,'不属于当前项目'):
            self.call('job',job_id=job['id'],operation='cancel')
        self.assertEqual(self.service.state(other['id'])['jobs'][0]['status'],'queued')

    def test_output_change_requires_current_sample_but_local_edit_keeps_sample_pass(self):
        self.l['composition']={'path':'existing rough cut'}
        for s in self.l['scenes']:s['approval']=scene_signature(s)
        sig=current_design_signature(self.l)
        self.l['design_approval']={'signature':sig}
        self.l['artifacts']=[{'id':'old','kind':'sample','created':now()-1,'design_signature':sig,'output_signature':digest(self.d['output'])}]
        self.l['sample_approval']={'artifact_id':'old','style_version':self.d['style_version']}
        self.assertEqual(self.steps()['output']['action']['value'],'full')
        self.l['design_approval']=None
        self.assertFalse(self.steps()['output']['open'])
        self.l['design_approval']={'signature':sig}
        self.assertEqual(self.steps()['output']['action']['value'],'full')
        self.service.store.save(self.d,'fixture')
        self.d=self.call('settings',burn_subtitles=True);self.l=self.d['lessons'][0]
        self.assertTrue(self.steps()['output']['open'])
        self.assertIsNone(self.steps()['output']['sample_id'])
        self.assertEqual(self.steps()['output']['action']['label'],'重新制作三分钟样片')
        self.assertEqual(self.l['artifacts'][0]['id'],'old')

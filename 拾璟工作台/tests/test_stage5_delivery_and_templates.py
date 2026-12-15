"""Stage 5A contracts, using isolated project files and the normal service boundaries."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock
from urllib.parse import unquote
import subprocess

import app
from atomic_json import read, write
from production_delivery_index import (load_index, sanitize_download_component, sanitize_download_filename,
                                       merged_lesson_deliveries, record_delivery)
from production_layered_design import template_context
from production_service import ProductionService
from production_store import ProjectStore, current_design_signature, scene_signature
from production_storyboard_p1 import prepare_plan
from production_template_library import (overview, project_file, public_file, project_library,
                                         select_skeleton_candidates, public_library)

ROOT = Path(__file__).resolve().parents[1]


class StageFiveTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=ROOT/'核验记录', prefix='stage-five-')
        self.addCleanup(tmp.cleanup)
        with patch.object(ProductionService, '_start'):
            self.service = ProductionService(None,None,None,tmp.name)
        self.store = self.service.store
        self.pid = self.store.create('测试工程')['id']
        self.folder = self.store.folder(self.pid)
        self.project = self.store.add_lesson(self.pid,'AUX.讲义 / 入门')
        self.lesson = self.project['lessons'][0]
        self.lid = self.lesson['id']

    def act(self, action, **kwargs):
        return self.service.action(dict(action=action, project_id=self.pid, lesson_id=self.lid, **kwargs))

    def artifact(self, version):
        def media(name):
            path = self.folder/f'{version}-{name}'
            path.write_bytes(path.name.encode())
            return dict(path=str(path),sha256=sha256(path.read_bytes()).hexdigest())
        pr = media('工程.prproj')
        movie = dict(media('电影.mp4'),report=media('成片回读.json'))
        return dict(id=f'p{version}',kind='premiere_project',pr_project=dict(pr,version=version),path=pr['path'],
                    created=version, fps=25, project_sha256=pr['sha256'], host_review={'status':'pending'},
                    design_signature=current_design_signature(self.lesson),style_version=1,input_version=1,
                    movie=movie,subtitle_file=media('字幕.srt'),approved_timeline=media('时间线.json'),
                    structure_report=media('工程回读.json'),delivery_status='ready_for_host_review')

    def test_windows_names(self):
        for reserved in ('CON','aux','NuL','prn','COM1','com9','LPT1','Lpt9'):
            self.assertEqual(sanitize_download_component(reserved),reserved+'_文件')
            self.assertEqual(sanitize_download_filename(reserved+'.text.json'),reserved+'_文件.text.json')
        self.assertEqual(sanitize_download_component(' ..课  节<>:"/\\|?*\x00\x1f\x7f. '),'课 节'+'－'*12)
        self.assertEqual(sanitize_download_component('...'),'课节')
        self.assertEqual(len(sanitize_download_component('课'*180)),64)
        self.assertTrue(sanitize_download_filename('课'*180+'.prproj').endswith('.prproj'))
        self.assertEqual(sanitize_download_component('CONSOLE'), 'CONSOLE')

    def test_t18_restore_freezes_name_and_preserves_all_bytes_and_headers(self):
        self.project['workflow_version'] = 2
        self.lesson['artifacts'].append(self.artifact(1))
        target = self.store.save(self.project,'produce_premiere_project')['revision']
        snapshot = self.folder/'versions'/f'{target:06d}.json'
        before = snapshot.read_bytes()
        self.lesson['artifacts'].append(self.artifact(2))
        saved = self.store.save(self.project,'produce_premiere_project')
        frozen = saved['lessons'][0]['artifacts'][1]['download_files']
        self.act('rename_lesson', name='新版课名',expected_revision=saved['revision'])
        index_file = self.folder/'deliveries_index.json'
        original = index_file.read_bytes()
        preview = self.act('preview_restore_version', revision=target)
        self.assertEqual(preview['affected_lessons'][0]['name'],'新版课名')
        self.assertEqual([r['version'] for r in preview['preserved_deliveries']], [2])
        self.assertEqual(original,index_file.read_bytes())
        self.assertFalse(preview['locked_scenes'])
        self.act('restore_version',revision=target,expected_revision=preview['current_revision'])
        self.assertEqual(before,snapshot.read_bytes())
        self.assertEqual(len(self.store.load(self.pid)['lessons'][0]['artifacts']),1)
        lesson = self.service.state(self.pid)['project']['lessons'][0]
        first, newer = lesson['artifacts']
        self.assertEqual(first['delivery_relation'],'current')
        self.assertEqual(newer['delivery_relation'],'newer_than_restored')
        self.assertEqual(newer['download_files'],frozen)
        self.assertTrue(lesson['workflow']['steps']['output']['open'])
        roles = dict(prproj=newer,mp4=newer['movie'],srt=newer['subtitle_file'],structure_report=newer['structure_report'],
                     movie_report=newer['movie']['report'],approved_timeline=newer['approved_timeline'])
        with patch.object(app,'ProductionService',return_value=self.service), patch.object(app,'DecisionService'), \
                patch.object(app,'ExecutionReview'), patch.object(app,'SemanticService'),patch('production_asset_imports.AssetImports'):
            handler = app.make_handler(None,0)
        for key, obj in roles.items():
            path = self.service.media(self.pid,obj['path_url'].split('/')[-1])
            self.assertEqual(sha256(path.read_bytes()).hexdigest(),frozen[key]['sha256'])
            name = frozen[key]['filename']
            self.assertTrue(name.startswith('AUX_文件.讲义 － 入门_v2'))
            request = Mock(headers={},command='HEAD')
            handler.file(request,path,True,name)
            header = dict(c.args for c in request.send_header.call_args_list)['Content-Disposition']
            self.assertEqual(unquote(header.split("filename*=UTF-8''")[1]),name)
        with self.assertRaisesRegex(ValueError,'重新预览'):
            self.act('restore_version', revision=target,expected_revision=preview['current_revision'])

    def test_legacy_mappings_and_repeated_restores(self):
        legacy = ProjectStore(self.store.directory)
        a = self.artifact(1)
        a.update(kind='premiere_video',path=a.pop('movie')['path'])
        self.lesson['artifacts'].append(a)
        old = legacy.save(self.project,'legacy')
        legacy.manage_lesson(self.pid,self.lid,'rename_lesson',old['revision'],'新名字')
        files = {f:f.read_bytes() for f in (self.folder/'versions').glob('*.json')}
        index = load_index(legacy,self.pid)
        self.assertEqual(index['entries'][0]['lesson_name_at_delivery'],self.lesson['name'])
        self.assertFalse((self.folder/'deliveries_index.json').exists())
        for _ in range(2):
            self.act('restore_version',revision=old['revision']-1)
        self.assertEqual(load_index(self.store,self.pid),index)
        for file,data in files.items():
            self.assertEqual(file.read_bytes(),data)

    def test_review_on_restored_pr_only_snapshot_keeps_completed_movie(self):
        a = self.artifact(1)
        movie = a.pop('movie')
        a['delivery_status'] = 'pr_only'
        self.lesson['artifacts'].append(a)
        target = self.store.save(self.project,'produce_premiere_project')['revision']
        a.update(movie=movie,delivery_status='ready_for_host_review')
        self.store.save(self.project,'premiere_movie_verified')
        self.act('restore_version',revision=target)
        restored = self.store.load(self.pid)
        current = restored['lessons'][0]['artifacts'][0]
        self.assertNotIn('movie',current)
        current['host_review']['status']='failed'
        self.store.save(restored,'record_premiere_host_review')
        row, = load_index(self.store,self.pid)['entries']
        self.assertEqual(row['movie'],movie)
        self.assertEqual(row['delivery_status'],'host_failed')

    def test_receipt_progress_and_lock_block(self):
        a = self.artifact(1)
        movie = a.pop('movie')
        for status in ('pr_only','movie_failed','ready_for_host_review','host_passed'):
            a['delivery_status'] = status
            if status=='ready_for_host_review':
                a['movie'] = movie
            if status=='host_passed':
                a['host_review']['status']='passed'
            record_delivery(self.store,self.project,self.lesson,a)
            row, = load_index(self.store,self.pid)['entries']
            self.assertEqual(row['delivery_status'],status)
        self.assertEqual(row['download_files']['mp4']['sha256'],movie['sha256'])
        self.lesson['artifacts'].append(a)
        self.lesson['scenes']=[self.scene('one',locked=True)]
        self.assertEqual(merged_lesson_deliveries(self.store,self.project,self.lesson)[0]['delivery_relation'],'historical')
        self.store.save(self.project,'locked')
        self.assertEqual(len(self.act('preview_restore_version',revision=2)['locked_scenes']),1)
        with self.assertRaisesRegex(ValueError,'锁定'):
            self.act('restore_version',revision=2)

    @staticmethod
    def scene(key,locked=False):
        return dict(id=key,locked=locked,plan=dict(mode='layered',scene=dict(start=0,end=1,title=key),layers=[]))

    def test_skeleton_order_hard_gates_and_actual_usage(self):
        def row(key,count):
            return dict(id=key,mode='full',content_type='list',version=1,sample_count=count,frame_count=2)
        write(public_file(self.store),dict(skeletons={k:row(k,n) for k,n in [('x',12),('z',10),('p',1),('a',10)]},
                                           reviews=[],corrections={}))
        lib = project_library(self.store,self.pid)
        lib['approved_patterns']={'local':row('local',2)}
        write(project_file(self.store,self.pid),lib)
        self.act('template_use',skeleton_id='p',version=1)
        self.act('template_skeleton_policy',skeleton_id='x',status='excluded',allow_novel=False)
        context = template_context(self.store,self.project)
        self.assertEqual(context['candidate_order'],['p','local','a','z'])
        self.assertEqual(context['excluded_ids'],['x'])
        self.assertFalse(select_skeleton_candidates(self.store,self.project,content_type='other')['candidates'])
        lib = project_library(self.store,self.pid)
        self.assertEqual(lib['patterns_used'],{'p':1})
        def plan(**extra):
            scene = dict(start_frame=0,visual_mode='full',reason='纯文字',images=[])
            scene.update(extra)
            return prepare_plan({'scenes':[scene]},lib,public_library(self.store),
                                dict(duration=1,kept_spans=[]))['scenes'][0]['skeleton_decision']
        with self.assertRaisesRegex(ValueError,'排除'):
            plan(skeleton_id='x',skeleton_version=1)
        with self.assertRaisesRegex(ValueError,'不允许新创'):
            plan(is_new_pattern=True)
        chosen = plan(skeleton_id='local',skeleton_version=1,
                      not_selected_reasons=[dict(skeleton_id='p',reason='缺少列表栏位')])
        self.assertEqual(chosen['candidate_order'],context['candidate_order'])
        self.assertEqual(chosen['recommended_id'],'p')
        self.assertEqual(chosen['selected_source'],'project_approved')
        self.assertEqual(chosen['not_selected_reasons'][0]['reason'],'缺少列表栏位')
        novel = plan(visual_mode='side',is_new_pattern=True,new_pattern_reason='同屏讲解',new_pattern_evidence='样片')
        self.assertEqual(novel['novel_reason'],'同屏讲解')
        self.lesson['scenes']=[dict(plan={'skeleton_decision':chosen}),dict(plan={'skeleton_decision':novel}),
                               dict(plan={'storyboard_p1':{'planning':{'skeleton_id':'local'}}})]
        view = overview(self.store,self.pid,self.project)
        self.assertEqual((view['preferred_count'],view['excluded_count']),(1,1))
        self.assertEqual(view['actual_usage'],dict(total_scenes=3,approved_scene_count=2,novel_scene_count=1,
                                                   by_skeleton={'local':2}))
        for status in ('default','preferred','excluded'):
            result = self.act('template_skeleton_policy',skeleton_id='p',status=status)
            self.assertEqual('p' in result['patterns_used'],status=='preferred')

    def test_rendered_scene_and_evidence_share_the_validated_decision(self):
        from PIL import Image
        from production_storyboard_p1 import check_rendered
        row = dict(visual_mode='full', start_frame=0, reason='文字归纳', images=[],
                   skeleton_id='approved', skeleton_version=1)
        public = {'skeletons':{'approved':dict(version=1, mode='full')}}
        locked = prepare_plan(dict(scenes=[row]), {'samples':{}}, public, dict(duration=1,kept_spans=[]))
        frame = self.folder/'preview.png'
        Image.new('RGB',(1920,1080),'white').save(frame)
        scene = self.scene('sample')
        scene['plan'].update(visual_mode='full',composition_preview=dict(path=str(frame)))
        check_rendered({},[scene],[{}],locked,dict(plan_digest=locked['digest']),None,self.folder,None)
        report = read(self.folder/'storyboard-checks.json')
        decision = scene['plan']['skeleton_decision']
        self.assertEqual(decision['selected_source'],'public_approved')
        self.assertEqual(report['scene_checks'][0]['skeleton_decision'],decision)
        self.assertEqual(locked['scenes'][0]['skeleton_decision'],decision)

    def test_promotion_scope_preview_and_proposal(self):
        d = self.store.add_lesson(self.pid,'第二课')
        d['lessons'][0]['scenes']=[self.scene('a'),self.scene('b')]
        d['lessons'][1]['scenes']=[self.scene('c')]
        rev = self.store.save(d,'fixture')['revision']
        def promote(scope, **extra):
            return self.act('promote_manual_rule',scope=scope,scene_id='a',category='layout',
                            summary='标题靠左',note='复核留白',expected_revision=rev,**extra)
        with self.assertRaises(ValueError):
            promote('invalid')
        for scope, count in [('scene',1),('lesson',2),('project',3),('public_proposal',0),('ignore',0)]:
            path = project_file(self.store,self.pid)
            before = path.read_bytes() if path.exists() else None
            preview = promote(scope,preview=True)
            self.assertEqual(len(preview['affected_scenes']),count)
            self.assertEqual(before,path.read_bytes() if path.exists() else None)
            if scope in ('lesson','project','public_proposal'):
                with self.assertRaisesRegex(ValueError,'确认'):
                    promote(scope)
            record = promote(scope,confirmed=True)
            self.assertEqual(record['source_signature'],scene_signature(d['lessons'][0]['scenes'][0]))
        rows = project_library(self.store,self.pid)['manual_promotions']
        self.assertEqual(len(rows),5)
        self.assertEqual(rows[3]['status'],'pending_review')
        self.assertFalse(public_file(self.store).exists())

    def test_board_and_isolated_queue(self):
        d = self.store.add_lesson(self.pid,'第二课')
        second = d['lessons'][1]['id']
        doc = self.folder/'教学文稿.txt'
        doc.write_text('隔离测试',encoding='utf-8')
        d['lessons'][0]['assets']['script']={'path':str(doc)}
        self.store.save(d,'fixture')
        with patch.object(self.service,'_start'):
            result = self.act('batch',kind='documents',isolate_lessons=True)
            self.assertEqual([j['lesson_id'] for j in result['queued']],[self.lid])
            self.assertEqual(result['skipped'][0]['lesson_id'],second)
            self.assertEqual(result['skipped'][0]['status'],'blocked')
            rows = self.service.state(self.pid)['multilesson_board']
            self.assertEqual(len(rows),2)
            self.assertEqual(rows[0]['active_job']['id'],result['queued'][0]['id'])
            self.assertTrue(rows[1]['pending_items'])
            self.assertEqual(rows[1]['preflight_status'],'blocked')
            d['lessons'][1]['assets']['script']={'path':str(doc)}
            self.store.save(d,'fixture')
            retry = self.act('batch',kind='documents',isolate_lessons=True,lesson_ids=[second])
            self.assertEqual([j['lesson_id'] for j in retry['queued']],[second])
            self.assertFalse(retry['skipped'])

    def test_pipeline_registers_pr_failure_retry_and_host_receipt(self):
        from test_premiere_fps import PremiereFpsTests
        from production_premiere_offline import record_host_review
        fixture = PremiereFpsTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        service,pid,lid = fixture.delivery_service()
        def indexed():
            row, = read(service.store.folder(pid)/'deliveries_index.json')['entries']
            return row
        seen = []
        def fault(*args, **kwargs):
            seen.append(indexed())
            raise RuntimeError('测试编码中断')
        service.queue(pid,lid,'premiere_produce',dict(fps=25,fps_confirmed=True))
        with patch('production_offline_movie._encode',side_effect=fault):
            service._loop()
        self.assertEqual(seen[0]['delivery_stages']['pr_written']['status'],'passed')
        self.assertEqual(indexed()['delivery_status'],'movie_failed')
        options = dict(artifact_id=indexed()['id'], project_sha256=indexed()['project_sha256'])
        service.queue(pid,lid,'premiere_movie_retry',options)
        service._loop()
        row = indexed()
        self.assertEqual(row['delivery_status'],'ready_for_host_review')
        self.assertEqual(seen[0]['download_basename'],row['download_basename'])
        self.assertEqual(row['download_files']['mp4']['sha256'],row['movie']['sha256'])
        self.assertEqual(row['download_files']['movie_report']['sha256'],row['movie']['report']['sha256'])
        d = service.store.load(pid)
        record_host_review(service.store,d,d['lessons'][0],dict(options,status='failed',
            checks=dict(media=False,editability=False,animation=False),notes='模拟未通过',dependencies=[]))
        self.assertEqual(indexed()['host_review']['status'],'failed')
        self.assertEqual(indexed()['delivery_status'],'host_failed')

    def test_isolated_gates_keep_old_batch_contract(self):
        d = self.store.add_lesson(self.pid,'另一节')
        second = d['lessons'][1]['id']
        def gate(project, lesson, *args):
            if lesson['id']==self.lid:
                raise ValueError('请先确认整课')
        def fake_queue(pid,lid,kind,options):
            return dict(lesson_id=lid,kind=kind)
        with patch.object(self.service,'queue',side_effect=fake_queue) as queue, \
                patch.object(self.service,'check_gate',side_effect=gate), \
                patch('production_preflight.require_design',side_effect=gate):
            with self.assertRaisesRegex(ValueError,'确认整课'):
                self.act('batch',kind='sample')
            queue.assert_not_called()
            for kind in ('design','sample','full','export','premiere_produce'):
                result = self.act('batch',kind=kind,isolate_lessons=True)
                self.assertEqual(result['skipped'][0]['status'],'needs_confirm')
                self.assertEqual(result['queued'],[dict(lesson_id=second,kind=kind)])

    def test_frontend_contracts(self):
        web = ROOT/'web'
        for name in ('production.js','production_multilesson.js','production_project_rules.js'):
            subprocess.run(['node','--check',name],cwd=web,check=True)
        html = (web/'production.html').read_text(encoding='utf-8')
        self.assertLess(html.index('production_multilesson.js'),html.index('/production.js'))
        script = r"""
const fs=require('fs'), vm=require('vm'), assert=require('node:assert/strict');
const read=file=>fs.readFileSync(file+'.js','utf8');
const main=read('production'), rules=read('production_project_rules');
const actions=[],messages=[];
const sandbox={state:{jobs:[]},pid:'a',lid:'b',scopeVersion:1,esc:String,crypto:{randomUUID:()=>1},
 refresh:async()=>{},confirm:s=>{messages.push(s);return true},alert:s=>messages.push(s),
 project:()=>({output:{},template_library:{samples:[],project_candidates:[],public_candidates:[],approved:[]}}),
 api:async(url,data)=>{actions.push(data);return {current_revision:8,target_revision:4,locked_scenes:[],
  affected_lessons:[{name:'原名'}],preserved_deliveries:[{version:2,lesson_name_at_delivery:'课名',download_basename:'旧版'}]}}};
vm.createContext(sandbox);
vm.runInContext(read('production_multilesson')+'\n'+main.slice(main.indexOf('function safeDownloadName'),main.indexOf('function output()'))+
 main.slice(main.indexOf('async function act('),main.indexOf('async function ask('))+
 rules.slice(rules.indexOf('const templateLibraryDrafts'),rules.indexOf('const templateBaseRules')),sandbox);
const lesson={name:'改名',artifacts:[{kind:'premiere_project',id:'p',path_url:'/p',pr_project:{version:2},
 download_files:{prproj:{filename:'原名_v2.prproj'}},delivery_relation:'newer_than_restored',delivery_relation_label:'恢复后保留的较新交付'}]};
const markup=sandbox.premiereOutput(lesson);
assert.match(markup,/原名_v2.prproj/);assert.match(markup,/恢复后保留的较新交付/);
assert.doesNotMatch(markup,/data-movie-retry/);
lesson.artifacts=[{kind:'premiere_video',id:'v',path_url:'/v',download_basename:'旧版_v1'}];
assert.match(sandbox.premiereOutput(lesson),/旧版_v1.mp4/);
assert.match(sandbox.multilessonMarkup([{name:'课节甲',pending_items:[],next_action:{},preflight_status:'ready'}],
 {receipts:new Map()}),/多课看板[\s\S]+课节甲/);
const decision=sandbox.skeletonDecisionMarkup({plan:{skeleton_decision:{selected_id:'x',recommended_id:'y',
 not_selected_reasons:[{skeleton_id:'y',reason:'容量不足'}]}}});
assert.match(decision,/容量不足/);assert.equal((decision.match(/data-promote=/g)||[]).length,5);
assert.match(sandbox.templateLibraryMarkup(),/允许 AI 新创版式/);
assert.match(sandbox.skeletonPolicyButtons({id:'x'},{}),/加入优先.*\s+.*本项目排除/);
assert.match(sandbox.skeletonPolicyButtons({id:'x'},{skeleton_preferences:{x:'excluded'}}),/取消排除/);
(async()=>{
 await sandbox.act('restore_version',{revision:4});
 assert.deepEqual(actions.map(a=>a.action),['preview_restore_version','restore_version']);
 assert.equal(actions[1].expected_revision,8);assert.match(messages[0],/原名[\s\S]+旧版/);
 sandbox.confirm=()=>false;
 await sandbox.act('restore_version',{revision:4});
 assert.equal(actions.length,3);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
        subprocess.run(['node','-'],input=script,cwd=web,text=True,encoding='utf-8',check=True)

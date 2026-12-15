"""Stage 5C contracts. All disk mutations are confined to disposable projects."""
import copy
import gzip
import json
from http.server import HTTPServer
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
from unittest import TestCase
from unittest.mock import patch
from urllib.request import urlopen

import app
from atomic_json import write
import production_service as service
import production_service_ops as ops
import production_storage as storage

ROOT = Path(__file__).resolve().parents[1]


class StageFiveGovernance(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=ROOT/'核验记录', prefix='governance-')
        self.addCleanup(tmp.cleanup)
        with patch.object(service.ProductionService, '_start'):
            self.api = service.ProductionService(None, None, None, tmp.name)
        self.store = self.api.store
        self.pid = self.store.create('测试项目')['id']
        self.folder = self.store.folder(self.pid)
        self.project = self.store.add_lesson(self.pid, '第一课')
        self.lesson = self.project['lessons'][0]
        self.lid = self.lesson['id']

    def action(self, action, **kw):
        return self.api.action(dict(action=action, project_id=self.pid, **kw))

    def test_t19_summary(self):
        layers = [dict(id=str(i), kind='text', x=150, y=70*i, w=500, h=60, opacity=1, role='body',
                       text=f'第{i}层教学内容', size=32, weight=400, color='#333333', align='left',
                       line_height=1.2) for i in range(10)]
        self.lesson['scenes'] = [
            dict(id=str(i), history=[], approval=None, locked=False,
                 plan=dict(mode='layered', layers=layers,
                           scene=dict(title='分镜', start=i*10, end=i*10+10, points=[])))
            for i in range(4)]
        for n in range(1, 24):
            self.project['lessons'].append(dict(copy.deepcopy(self.lesson), id=f'{n:016x}', name=f'课程 {n}'))
        self.store.save(self.project, 'fixture')

        def measure(fn, *args):
            start = perf_counter()
            result = fn(*args)
            body = json.dumps(result, ensure_ascii=False).encode()
            return result, len(body), perf_counter()-start

        self.api.summary(self.pid, self.lid)  # warm up quota and encoder probes
        full, full_size, full_time = measure(self.api.state, self.pid)
        with patch('production_service.render_plan_svg', side_effect=AssertionError), \
                patch('production_pipeline.validate_scene', side_effect=AssertionError), \
                patch('production_template_library.overview', side_effect=AssertionError), \
                patch('production_asset_management.catalog', side_effect=AssertionError), \
                patch('production_service.lesson_readiness_preflight', wraps=service.lesson_readiness_preflight) as check:
            small, size, elapsed = measure(self.api.summary, self.pid, self.lid)
            check.assert_called_once()
        print(f'T19 state {full_size} B / {full_time*1000:.1f} ms, summary {size} B / {elapsed*1000:.1f} ms')
        self.assertEqual(small['project']['lesson_count'], 24)
        self.assertEqual(small['project']['lessons'][0]['scene_count'], 4)
        self.assertEqual(small['project']['revision'], full['project']['revision'])
        self.assertIn('groups', small['current_lesson_preflight'])
        self.assertNotIn('preview_svg', json.dumps(small))
        self.assertLess(size, full_size*.2)
        self.assertLess(elapsed, full_time)
        self.assertIsNone(self.api.summary(self.pid)['current_lesson_preflight'])
        self.assertIsNone(self.api.summary()['project'])

    def test_t19_http(self):
        with HTTPServer(('127.0.0.1', 0), None) as server:
            port = server.server_port
            with patch.object(app, 'ProductionService', return_value=self.api), patch.object(app, 'DecisionService'), \
                    patch.object(app, 'ExecutionReview'), patch.object(app, 'SemanticService'), \
                    patch('production_asset_imports.AssetImports'):
                server.RequestHandlerClass = app.make_handler(None, port)
            server.timeout = 5
            thread = Thread(target=server.handle_request)
            thread.start()
            url = f'http://127.0.0.1:{port}/api/production-summary?project={self.pid}&lesson={self.lid}'
            with urlopen(url, timeout=10) as response:
                self.assertEqual(response.status, 200)
                self.assertIn('groups', json.load(response)['current_lesson_preflight'])
            thread.join(5)

    def test_t19_incremental_polling(self):
        script = r"""
const fs=require('node:fs'),assert=require('node:assert/strict'),vm=require('node:vm');
const main=fs.readFileSync('production.js','utf8');
let calls=0,renders=0,summaries=0,offline=false,version=1,ai=1,route=1;
const status={},drafts=new Map([['s:1','草稿']]);
const snapshot=()=>({project:{id:'p',revision:version,lessons:[{id:'l'}]},
 online_ai_revision:ai,agent_settings:{revision:route},jobs:[],projects:[]});
const c=vm.createContext({
 scopeVersion:0,refreshTicket:0,tab:'design',pid:'p',lid:'l',sid:'s',drag:null,pendingState:null,
 document:{activeElement:null},$:id=>id==='save-state'?status:null,state:snapshot(),
 layerDrafts:drafts,hasUnsavedLayerDrafts:()=>drafts.size>0,
 project:()=>c.state.project,lesson:()=>c.state.project.lessons[0],syncLessonSelection(){},
 render(){renders++},projectState:async()=>{calls++;return snapshot()},
 projectSummary:async(pid,lid)=>{
  summaries++;assert.equal(pid,'p');assert.equal(lid,'l');if(offline)throw Error('offline');
  return {...snapshot(),jobs:[{id:1}],memory_sync:{status:'ok'},codex_quota:{ok:true},
   quota_guard:{min_5h_percent:20},current_lesson_preflight:{overall_status:'ready'}};
 }
});
vm.runInContext(main.slice(main.indexOf('function renderSaveState('),main.indexOf('setInterval(pollProductionState')),c);
(async()=>{
 await c.pollProductionState();
 assert.equal(summaries,1);assert.equal(calls,0);assert.equal(renders,0);
 assert.equal(c.state.jobs.length,1);assert.equal(c.state.codex_quota.ok,true);
 assert.equal(c.lesson().readiness_preflight.overall_status,'ready');
 offline=true;await c.pollProductionState();
 assert.match(status.textContent,/刷新失败/);assert.equal(drafts.get('s:1'),'草稿');
 offline=false;await c.pollProductionState();assert.doesNotMatch(status.textContent,/刷新失败/);
 version++;await c.pollProductionState();await c.pollProductionState();
 assert.equal(calls,1);assert.equal(renders,0);assert.equal(c.pendingState.project.revision,2);
 assert.equal(c.state.project.revision,1);assert.equal(drafts.get('s:1'),'草稿');
 drafts.clear();c.document.activeElement={matches:()=>true};
 ai++;await c.pollProductionState();assert.equal(c.pendingState.online_ai_revision,2);
 assert.equal(calls,2);assert.equal(renders,0);
 c.document.activeElement=null;await c.pollProductionState();
 assert.equal(calls,2);assert.equal(renders,1);assert.equal(c.pendingState,null);
 route++;await c.pollProductionState();assert.equal(calls,3);assert.equal(renders,2);
 c.tab='queue';await c.pollProductionState();assert.equal(calls,3);assert.equal(renders,2);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
        subprocess.run(['node', '-e', script], cwd=ROOT/'web', check=True)

    def fixture(self):
        def media(name, data=b'file'):
            path = self.folder/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return str(path)
        source = media('render-cache/片段&声音.mov')
        xml = '<Project><FilePath>' + source.replace('&', '&amp;') + '</FilePath></Project>'
        pr = media('work/published/course.prproj', gzip.compress(xml.encode()))
        movie = media('work/published/course.mp4')
        report = media('render-cache/report.json')
        write(self.folder/'deliveries_index.json', dict(project_id=self.pid, entries=[
            dict(version=3, pr_project=dict(path=pr), movie=dict(path=movie, report=dict(path=report)))]))
        self.project['shared']['background'] = dict(path=media('layer-previews/current.png'))
        self.store.save(self.project, 'fixture')
        for name in ['render-cache/a.bin', 'layer-previews/b.png', 'render.pending', 'cache/render/c.mp4',
                     'work/old/cache/d.bin', 'left.pending/file.bin', 'orphan.tmp']:
            media(name)
        (self.folder/'empty.pending').mkdir()

    def snapshot(self):
        return {p.relative_to(self.folder).as_posix():p.read_bytes() for p in self.folder.rglob('*') if p.is_file()}

    def test_readonly_inventory_and_approval(self):
        self.fixture()
        before = self.snapshot()
        report = self.action('scan_storage')
        self.assertEqual(before, self.snapshot())
        self.assertEqual(report['scan_token'], self.action('scan_storage')['scan_token'])
        self.assertEqual(report['totals']['total_bytes'], sum(map(len, before.values())))
        self.assertEqual(report['totals']['file_count'], len(before))
        rows = {i['rel_path']:i for i in report['items']}
        for name in ['work/published/course.prproj', 'work/published/course.mp4', 'render-cache/片段&声音.mov',
                     'render-cache/report.json', 'versions/000001.json', 'layer-previews/current.png']:
            self.assertEqual(rows[name]['category'], 'protected_delivery')
            self.assertFalse(rows[name]['cleanable'])
        self.assertIn('work/published/course.prproj', rows['render-cache/片段&声音.mov']['referenced_by'])
        self.assertIn('3', rows['render-cache/片段&声音.mov']['affected_versions'])
        for name in ['render-cache/a.bin', 'layer-previews/b.png', 'cache/render/c.mp4', 'work/old/cache/d.bin']:
            self.assertEqual(rows[name]['category'], 'rebuildable_cache')
            self.assertTrue(rows[name]['cleanable'])
        for name in ['render.pending', 'orphan.tmp', 'empty.pending', 'left.pending/file.bin']:
            self.assertEqual(rows[name]['category'], 'orphan_temp')
        target = 'render-cache/a.bin'
        args = dict(scan_token=report['scan_token'], item_ids=[rows[target]['id']], confirmed=True)
        for invalid in [dict(confirmed=False), dict(confirmed=1), dict(item_ids=[]), dict(scan_token='expired'),
                        dict(item_ids=args['item_ids']+['../outside']),
                        dict(item_ids=args['item_ids']+[rows['render-cache/片段&声音.mov']['id']])]:
            with self.assertRaises(ValueError):
                self.action('clean_storage', **{**args, **invalid})
            self.assertEqual(before, self.snapshot())
        self.api.running_job = dict(project_id=self.pid, folder=str(self.folder/'render-cache'))
        busy = self.action('scan_storage')
        self.assertTrue(busy['has_active_jobs'])
        self.assertFalse(next(i for i in busy['items'] if i['rel_path']==target)['cleanable'])
        with self.assertRaisesRegex(ValueError, '活动任务'):
            self.action('clean_storage', **args)
        self.api.running_job = None
        self.assertEqual(before, self.snapshot())
        result = self.action('clean_storage', **args)
        self.assertEqual(result['deleted_count'], 1)
        self.assertEqual(result['freed_bytes'], len(before.pop(target)))
        after = self.snapshot()
        audit = json.loads(after.pop('storage-cleanup.jsonl'))
        self.assertEqual(audit['deleted_paths'], [str(self.folder/target)])
        self.assertEqual(before, after)

    def test_changed_disk_revision_or_unreadable_pr_blocks_cleanup(self):
        self.fixture()
        for change in [lambda: (self.folder/'render-cache/a.bin').write_bytes(b'new content'),
                       lambda: self.store.save(self.store.load(self.pid), 'new_revision'),
                       lambda: (self.folder/'other.prproj').write_bytes(b'broken')]:
            report = self.action('scan_storage')
            ids = [i['id'] for i in report['items'] if i['cleanable']]
            change()
            before = self.snapshot()
            with self.assertRaisesRegex(ValueError, '重新扫描'):
                self.action('clean_storage', item_ids=ids, scan_token=report['scan_token'], confirmed=True)
            self.assertEqual(before, self.snapshot())
        report = self.action('scan_storage')
        self.assertTrue(report['warnings'])
        self.assertEqual(report['totals']['reclaimable_bytes'], 0)

    def test_outside_path_rejects_entire_selection(self):
        self.fixture()
        report = self.action('scan_storage')
        items = [i for i in report['items'] if i['cleanable']]
        outside = self.folder.parent/'outside.tmp'
        outside.write_bytes(b'outside')
        items[1]['path'] = str(outside)
        before = self.snapshot()
        with patch.object(storage, 'scan_project_storage', return_value=report), self.assertRaises(ValueError):
            storage.clean_project_storage(self.store, self.pid, confirmed=True,
                item_ids=[i['id'] for i in items[:2]], scan_token=report['scan_token'])
        self.assertEqual(before, self.snapshot())
        self.assertEqual(outside.read_bytes(), b'outside')

    def test_storage_panel_requires_selection_and_confirmation(self):
        script = r"""
const fs=require('node:fs'),assert=require('node:assert/strict'),vm=require('node:vm');
const main=fs.readFileSync('production.js','utf8'),calls=[];
let selected=[],confirmed=false;
const scan={isConnected:true},clean={disabled:true},status={};
const output={replaceChildren(){this.innerHTML=''},querySelectorAll:()=>selected};
const elements={'scan-storage':scan,'clean-storage':clean,'storage-report':output,'storage-status':status};
const report={scan_token:'token',warnings:[],has_active_jobs:false,
 totals:{file_count:2,total_bytes:8,reclaimable_bytes:3},
 categories:{protected_delivery:{bytes:5},rebuildable_cache:{bytes:3},orphan_temp:{bytes:0}},
 items:[{category:'protected_delivery',cleanable:false,rel_path:'movie.mp4',id:'protected',bytes:5,referenced_by:[]},
        {category:'rebuildable_cache',cleanable:true,rel_path:'preview',id:'allowed',bytes:3,referenced_by:[]}]};
const c=vm.createContext({pid:'p',esc:String,$:id=>elements[id],confirm:()=>confirmed,
 api:async(url,data)=>{calls.push(data);return data.action==='scan_storage'?report:{freed_bytes:3,deleted_count:1}}});
vm.runInContext(main.slice(main.indexOf('function storagePanel('),main.indexOf('function imageCallStatus(')),c);
(async()=>{
 c.wireStoragePanel();assert.equal(calls.length,0);
 await scan.onclick();assert.equal(calls.length,1);assert.ok(clean.disabled);
 assert.match(output.innerHTML,/movie\.mp4/);assert.doesNotMatch(output.innerHTML,/value="protected"| checked/);
 assert.match(output.innerHTML,/value="allowed"/);
 selected=[{value:'allowed'}];output.onchange();assert.equal(clean.disabled,false);
 await clean.onclick();assert.equal(calls.length,1);
 confirmed=true;await clean.onclick();
 assert.deepEqual(JSON.parse(JSON.stringify(calls[1])),{action:'clean_storage',project_id:'p',
  scan_token:'token',item_ids:['allowed'],confirmed:true});
 assert.match(status.textContent,/已清理 1 项/);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
        subprocess.run(['node', '-e', script], cwd=ROOT/'web', check=True)

    def test_historical_and_relative_references_survive(self):
        self.fixture()
        old = self.store.load(self.pid)
        old['shared'].clear()
        self.store.save(old, 'detach')
        historical = self.folder/'work/old/previous.prproj'
        historical.write_text('<Project><FilePath>../../layer-previews/b.png</FilePath></Project>', encoding='utf8')
        rows = {i['rel_path']:i for i in self.action('scan_storage')['items']}
        self.assertIn('versions/000003.json', rows['layer-previews/current.png']['referenced_by'])
        self.assertIn('work/old/previous.prproj', rows['layer-previews/b.png']['referenced_by'])
        self.assertFalse(rows['layer-previews/b.png']['cleanable'])
        (self.folder/'work/published/course.prproj').unlink()
        self.assertEqual(self.action('scan_storage')['totals']['reclaimable_bytes'], 0)

    def test_service_compatibility(self):
        for key in ('apply_cut_batch', 'undo_cut_batch', 'cut_snapshot', 'CUT_LISTS', 'update_cut_version'):
            self.assertIs(getattr(service, key), getattr(ops, key))
        for key in ('_board', '_isolated_batch', '_restore'):
            self.assertIs(getattr(service.ProductionService, key), getattr(ops.ProductionOperations, key))
        self.assertEqual(self.api._board(self.project | {'lessons':[]}, []), [])
        self.assertEqual(self.api._restore(self.pid, 1, True, 2)['target_revision'], 1)
        batch = self.api._isolated_batch(self.pid, {'kind':'inspect'})
        self.assertEqual(batch['skipped'][0]['lesson_id'], self.lid)
        old = copy.deepcopy(service.cut_snapshot(self.lesson))
        service.apply_cut_batch(self.lesson, [[(1,2)]], 10, '测试')
        service.undo_cut_batch(self.lesson, self.lesson['last_cut_receipt']['batch_id'])
        self.assertEqual(service.cut_snapshot(self.lesson), old)

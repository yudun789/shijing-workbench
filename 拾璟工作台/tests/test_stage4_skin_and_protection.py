"""Stage 4A acceptance on isolated projects and the shipped browser scripts."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from production_service import ProductionService
from production_storyboard_p1 import image_prompt, normalize_illustration_style, style_identity
from production_template_library import approve_skin, install, overview, project_library

ROOT = Path(__file__).resolve().parents[1]
SPEC = dict(medium='扁平矢量', line_style='细描边', palette='低饱和蓝灰',
            texture='纸张', perspective='平视', references='参考示意图', forbidden='文字标注')


class ProjectProtectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        with patch.object(ProductionService, '_start'):
            self.service = ProductionService(None, None, None, Path(tmp.name))
        self.store = self.service.store
        self.project = self.store.create('测试项目')
        self.pid = self.project['id']
        self.folder = self.store.folder(self.pid)

    def skin_candidate(self):
        sample = dict(sample_id='sample', project_id=self.pid, video_sha256='video', project_sha256='project',
                      observations=[], media=[], style_evidence=[dict(title_estimate={'color': '#375366'},
                                                                      native_title=[], other_estimates={})])
        install(self.store, self.pid, [sample])
        return overview(self.store, self.pid)['skin_candidate']['token']

    def test_missing_or_invalid_required_field_blocks_both_approval_paths(self):
        token = self.skin_candidate()
        for key, label in [('medium', '媒介'), ('line_style', '线条'), ('palette', '用色')]:
            for invalid in (None, '  ', 1, '色'*201):
                with self.subTest(field=key, value=invalid):
                    spec = SPEC.copy()
                    if invalid is None:
                        del spec[key]
                    else:
                        spec[key] = invalid
                    with self.assertRaisesRegex(ValueError, label):
                        approve_skin(self.store, self.pid, token, '统一插画', image_style_spec=spec)
                    with self.assertRaisesRegex(ValueError, label):
                        self.service.action(dict(action='template_approve_skin', project_id=self.pid,
                                                 token=token, image_style='统一插画', image_style_spec=spec,
                                                 image_style_description='不能绕过结构化校验'))
                    with self.assertRaisesRegex(ValueError, label):
                        style_identity(dict(image_style='统一插画', image_style_spec=spec))
        with self.assertRaisesRegex(ValueError, '媒介、线条及用色'):
            approve_skin(self.store, self.pid, token, '统一插画')
        self.assertIsNone(project_library(self.store, self.pid)['approved_skin'])

    def test_approved_constraints_round_trip_and_reach_prompt(self):
        token = self.skin_candidate()
        payload = dict(action='template_approve_skin', project_id=self.pid, token=token,
                       image_style='统一插画', image_style_spec={**SPEC, 'medium': ' 扁平矢量 '})
        approved = self.service.action(payload)
        desc = '媒介：扁平矢量；线条：细描边；用色：低饱和蓝灰；材质：纸张；透视：平视；参考图：参考示意图；禁用项：文字标注'
        self.assertEqual(approved['image_style_description'], desc)
        self.assertEqual(project_library(self.store, self.pid)['approved_skin']['image_style_spec'], SPEC)
        style = style_identity(approved)
        self.assertEqual(style_identity({**approved, 'image_style_description': None}), style)
        prompt = image_prompt(dict(slot=[0, 0, 320, 240], content='两片树叶', composition='并排'), style)
        self.assertIn(desc, prompt)
        self.assertEqual(self.service.action(payload)['version'], 1)
        payload['image_style_spec']['palette'] = '暖色'
        self.assertEqual(self.service.action(payload)['version'], 2)
        custom = self.service.action({**payload, 'image_style_description': ' 自定义插画描述 '})
        self.assertEqual(custom['version'], 3)
        self.assertTrue(style_identity(custom)['suffix'].endswith('自定义插画描述'))
        other = self.service.action({**payload, 'image_style': '写实为主'})
        self.assertEqual(other['version'], 4)
        self.assertFalse(other.get('image_style_spec') or other.get('image_style_description'))

    def test_legacy_description_and_empty_optional_fields(self):
        token = self.skin_candidate()
        legacy = approve_skin(self.store, self.pid, token, '统一插画', image_style_description=' 旧风格 ')
        self.assertTrue(style_identity(legacy)['suffix'].endswith('旧风格'))
        clean, desc = normalize_illustration_style({**SPEC, 'texture': ' ', 'references': None}, ' ')
        self.assertNotIn('texture', clean)
        self.assertNotIn('参考图', desc)
        with self.assertRaises(ValueError):
            normalize_illustration_style([], '无效')

    def assert_committed(self, revision):
        current = json.loads((self.folder/'project.json').read_text('utf-8'))
        snapshot = json.loads((self.folder/'versions'/f'{revision:06d}.json').read_text('utf-8'))
        self.assertEqual(current, snapshot)
        self.assertEqual(current['revision'], revision)
        self.assertNotIn('memory_sync', current)
        self.assertEqual(len(list((self.folder/'versions').glob('*.json'))), revision)
        return current

    def test_occupied_memory_keeps_commit_deduplicates_and_retries_on_state(self):
        self.project['production_learning'] = [{'rule': '保留图例', 'applies_when': '说明图'}]
        with patch('production_revision_memory.sync', side_effect=PermissionError('被占用')) as sync:
            result = self.store.save(self.project, 'record_production_learning', 1, client_op_id='first')
            self.assertEqual(self.assert_committed(2), result)
            self.assertEqual(self.store.memory_sync_status(self.pid)['status'], 'pending')
            self.assertEqual(self.store.save(self.project, 'record_production_learning', 1,
                                             client_op_id='first'), result)
            sync.assert_called_once_with(self.store)
            self.assertTrue(self.store._last_save_meta[self.pid]['deduplicated'])
            action = dict(action='rename_project', name='测试改名', project_id=self.pid,
                          expected_revision=2, client_op_id='second')
            reply = self.service.action(action)
            self.assertEqual(reply['notice'], '项目已保存，复盘文件待同步')
            self.assertEqual(reply['memory_sync']['status'], 'pending')
            self.assertEqual(reply['memory_sync']['revision'], 3)
            self.assertEqual(self.service.action(action), reply)
            self.assertEqual(self.assert_committed(3)['name'], '测试改名')
            self.assertEqual(self.service.state(self.pid)['memory_sync']['error'], '被占用')
            with self.assertRaisesRegex(ValueError, '已有新修改'):
                self.service.action({**action, 'client_op_id': 'different'})
        status = self.service.state(self.pid)['memory_sync']
        self.assertEqual(status['status'], 'synced')
        self.assertIsNone(status['error'])
        self.assertIn('保留图例', (self.store.directory/'制作修改复盘.md').read_text('utf-8'))
        self.assert_committed(3)

    def test_retry_all_and_followup_save(self):
        with patch('production_revision_memory.sync', side_effect=OSError('第一次')):
            self.store.save(self.project, 'record_production_learning')
            other = self.store.create('另一个项目')['id']
        with patch('production_revision_memory.sync', side_effect=PermissionError('仍占用')) as sync:
            self.store.retry_pending_memory_sync()
            sync.assert_called_once()
            for pid in [self.pid, other]:
                self.assertEqual(self.store.memory_sync_status(pid)['error'], '仍占用')
        self.store.add_lesson(self.pid, '课节')
        self.assertEqual(self.store.memory_sync_status(self.pid)['status'], 'synced')
        self.assertEqual(self.store.memory_sync_status(other)['status'], 'synced')

    def test_op_cache_is_bounded_and_project_scoped(self):
        other = self.store.create('另一个项目')
        self.store.save(other, 'test', client_op_id='0')
        with patch('production_revision_memory.sync'):
            for i in range(129):
                self.store.save(self.store.load(self.pid), 'test', client_op_id=str(i))
        self.assertEqual(self.store.load(self.pid)['revision'], 130)
        self.assertNotIn((self.pid, '0'), self.store._recent_ops)
        self.assertIn((other['id'], '0'), self.store._recent_ops)
        self.assertEqual(len(self.store._recent_ops), 129)

    def test_project_write_failure_does_not_mark_operation_successful(self):
        with patch('production_store.write_json', side_effect=[None, PermissionError('项目文件')]), \
                patch('production_revision_memory.sync') as sync:
            with self.assertRaisesRegex(PermissionError, '项目文件'):
                self.store.save(self.project, 'save', 1, client_op_id='retry')
            sync.assert_not_called()
        self.assertEqual(self.store.save(self.project, 'save', 1, client_op_id='retry')['revision'], 2)
        self.assert_committed(2)


class BrowserProtectionTests(unittest.TestCase):
    def test_js_syntax(self):
        for script in ('production.js', 'production_layers.js', 'production_project_rules.js'):
            with self.subTest(script=script):
                subprocess.run(['node', '--check', script], cwd=ROOT/'web', check=True)

    def test_browser_requests_and_legacy_skin_readiness(self):
        script = r"""
const assert=require('node:assert/strict'),vm=require('node:vm'),main=require('node:fs').readFileSync('production.js','utf8');
const skin={image_style:'统一插画'},requests=[],messages=[];
let refreshed=0;
const ctx=vm.createContext({
 project:()=>({template_library:{approved_skin:skin}}),scopeVersion:1,pid:'p',lid:'l',
 crypto:require('node:crypto'),toast:t=>messages.push(t),refresh:async()=>refreshed++,
 api:async(url,p)=>{requests.push(p);return {memory_sync:{status:'pending'}}}
});
vm.runInContext(main.slice(main.indexOf('function storyboardSkinReady('),main.indexOf('function storyboardFailureGuidance(')),ctx);
vm.runInContext(main.slice(main.indexOf('async function act('),main.indexOf('async function ask(')),ctx);
assert.equal(ctx.storyboardSkinReady(),false);
skin.image_style_description='历史描述';
assert.equal(ctx.storyboardSkinReady(),true);
delete skin.image_style_description;
skin.image_style_spec={medium:'矢量',line_style:'细线',palette:' '};
assert.equal(ctx.storyboardSkinReady(),false);
skin.image_style_spec.palette='暖色';
assert.equal(ctx.storyboardSkinReady(),true);
(async()=>{
 await ctx.act('settings');await ctx.act('settings');await ctx.act('settings',{client_op_id:'replay'});
 assert.ok(requests[0].client_op_id);
 assert.notEqual(requests[0].client_op_id,requests[1].client_op_id);
 assert.equal(requests[2].client_op_id,'replay');
 assert.equal(messages[0],'项目已保存，复盘文件待同步');
 assert.equal(refreshed,3);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        subprocess.run(['node', '-e', script], cwd=ROOT/'web', check=True)

    def test_alignment_distribution_keyboard_and_poll(self):
        script = r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const layers=fs.readFileSync('production_layers.js','utf8'),main=fs.readFileSync('production.js','utf8');
let keydown,steps=[],renders=0;
const canvas={nudge:(...args)=>steps.push(args)},status={};
const context=vm.createContext({
 design(){},wire(){},document:{addEventListener:(name,fn)=>{if(name==='keydown')keydown=fn},querySelector:()=>null},
 tab:'design',sid:'s',scene:()=>({}),lesson:()=>({}),$:id=>id==='layered-canvas'?canvas:id==='save-state'?status:null,
 project:()=>context.state.project,pid:'p',state:{project:{id:'p',revision:1}},scopeVersion:0,refreshTicket:0,drag:null,
 projectState:async()=>({project:{id:'p',revision:2}}),pendingState:null,syncLessonSelection(){},render(){renders++}
});
vm.runInContext(layers,context);
vm.runInContext(main.slice(main.indexOf('function renderSaveState('),main.indexOf('setInterval(pollProductionState')),context);
const a={id:1,x:10,y:30,w:100,h:40},b={id:2,x:150,y:110,w:60,h:20},c={id:3,x:300,y:250,w:80,h:30};
const align=(key,ref,items=[a,b])=>JSON.parse(JSON.stringify(context.computeAlignOperations(items,key,ref,b)));
assert.deepEqual(align('center','selection'),[{id:1,patch:{x:60}},{id:2,patch:{x:80}}]);
assert.deepEqual(align('top','selection'),[{id:1,patch:{y:30}},{id:2,patch:{y:30}}]);
assert.deepEqual(align('right','key'),[{id:1,patch:{x:110}}]);
assert.deepEqual(align('middle','key'),[{id:1,patch:{y:100}}]);
assert.deepEqual(align('left','selection',[a]),[]);
for(const [key,patch] of Object.entries({left:{x:0},center:{x:910},right:{x:1820},top:{y:0},middle:{y:520},bottom:{y:1040}}))
 assert.deepEqual(align(key,'canvas',[a]),[{id:1,patch}]);
const dist=context.computeDistributeOperations([c,a,b],'y');
assert.equal(dist.gap,80);assert.equal(dist.operations[0].patch.y,150);assert.equal(dist.hasOverlap,false);
const overlap=context.computeDistributeOperations([a,{...b,x:35},{...c,x:90}],'x');
assert.equal(overlap.gap,-40);assert.equal(overlap.hasOverlap,true);
let prevented=0;
const key=(key,shiftKey=false)=>keydown({key,shiftKey,preventDefault(){prevented++}});
key('ArrowLeft');key('ArrowDown',true);
context.document.activeElement={matches:()=>true};
key('ArrowRight');context.document.activeElement=null;
assert.deepEqual(steps,[[-1,0],[0,10]]);assert.equal(prevented,2);
for(const marker of ['fields.oninput','fields.onchange','restoreFields()', 'allowDiscard()', 'layer-align-ref',
                     'layer-key-object','multiDrag','负间距','键盘微移','setTimeout(async()=>','250)'])
 assert.ok(layers.includes(marker),marker);
(async()=>{
 vm.runInContext("layerDrafts.set('s:1',{'layer-text':'草稿'})",context);
 await context.pollProductionState();
 assert.equal(context.pendingState.project.revision,2);assert.equal(renders,0);
 assert.equal(vm.runInContext("layerDrafts.get('s:1')['layer-text']",context),'草稿');
 vm.runInContext('layerDrafts.clear();applyPendingLayerState()',context);
 assert.equal(context.pendingState,null);assert.equal(context.state.project.revision,2);assert.equal(renders,1);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        subprocess.run(['node', '-e', script], cwd=ROOT/'web', check=True)

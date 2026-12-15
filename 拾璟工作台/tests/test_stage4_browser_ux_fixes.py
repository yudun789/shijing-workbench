
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

import production_layered_design as design
from production_service import ProductionService
from production_store import scene_signature
from production_storyboard_p1 import check_edit_states, text_ink_box
from production_storyboard_visual import check_states, measure_skin, sample_skin
from test_project_layout_rules import fixture


ROOT = Path(__file__).resolve().parents[1]


def text_layer(**changes):
    return dict(dict(id=1, kind='text', text='测试标题', role='body', size=40, weight=500,
                     x=100, y=200, w=1200, h=120, align='left', line_height=1.2,
                     color='#112233', opacity=1), **changes)


def make_scene(*layers):
    return dict(id='scene', locked=False, history=[], edit_log=[],
                plan=dict(mode='layered', layers=list(layers),
                          scene=dict(title='测试', start=0, end=2, points=['测试标题'])))


class BrowserValidationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT/'tests')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_alpha_threshold_and_visible_denominator(self):
        path = self.root/'skin.png'
        Image.new('RGB', (480, 270), 'white').save(path)
        profile = sample_skin(path)
        image = Image.new('RGBA', (480, 270))
        for expected, color in [(0, None), (0, (0, 0, 0, 127)), (.5, (0, 0, 0, 128))]:
            if color:
                image.paste('white', (120, 0, 240, 270))
                image.paste(color, (240, 0, 360, 270))
            image.save(path)
            stats = measure_skin(path, profile)
            self.assertEqual(stats['dark_share'], expected)
            self.assertEqual(stats['off_palette_share'], expected)

    def test_registered_plates_keep_alpha_and_dark_overlays_still_fail(self):
        ref, plate = self.root/'ref.png', self.root/'plate.png'
        size = (1920, 1080)
        Image.new('RGB', size, 'white').save(ref)
        blue = Image.new('RGBA', size, '#001040')
        blue.paste((0, 0, 0, 0), (0, 0, 100, 1080))
        blue.save(plate)

        def capture(project, views, root):
            for view in views:
                canvas = Image.new('RGBA', size)
                for item in view['plan']['layers']:
                    if item['kind'] == 'image':
                        with Image.open(item['path']) as picture:
                            self.assertEqual(picture.getpixel((1, 1))[3], 0)
                            canvas.alpha_composite(picture)
                    elif item['kind'] == 'rect':
                        ImageDraw.Draw(canvas).rectangle((100, 0, 1919, 250), fill='#000000')
                path = root/(view['id']+'.png')
                canvas.save(path)
                view['plan']['composition_preview'] = {'path': str(path)}

        for mode in ('full', 'side'):
            base = dict(id=1, kind='image', source=mode+':registered', path=str(plate))
            layers = [base]
            if mode == 'side':
                layers.append(dict(id=2, kind='person', path=str(plate)))
            context = {'sample_frames': [dict(id='ref', mode=mode, path=str(ref), second=0)]}
            for extra in ([], [dict(id=3, kind='rect')], [dict(base, id=3, decoration=True)],
                          [dict(base, id=3, source='unknown')]):
                with self.subTest(mode=mode, extra=extra), patch('production_storyboard_visual.measure_head',
                                                               return_value={'status': 'passed'}):
                    issues = []
                    check_states({}, [(make_scene(), 0, layers+extra)], context, self.root, capture, issues)
                    self.assertEqual(any(i['code']=='skin_dark_area' for i in issues), bool(extra))

    def test_ink_alignment_wrapping_clipping_and_occlusion(self):
        for align in ('left', 'center', 'right'):
            text = text_layer(align=align)
            x, y, w, h = text_ink_box(text)
            self.assertLess(w, 400)
            self.assertGreater(h, 0)
            tail = 1100 if align != 'right' else 120
            cover = dict(id=2, kind='rect', opacity=1, x=tail, y=200, w=80, h=120)
            scene = make_scene(text, cover)
            self.assertNotIn('遮挡', ''.join(check_edit_states({}, {}, scene)))
            cover.update(x=x+w/2)
            self.assertIn('遮挡', ''.join(check_edit_states({}, {}, scene)))
        bottom = text_layer(id=2, x=800, w=400)
        self.assertNotIn('遮挡', ''.join(check_edit_states({}, {}, make_scene(bottom, text_layer()))))
        self.assertIn('遮挡', ''.join(check_edit_states({}, {}, make_scene(bottom, text_layer(x=800, w=400)))))
        with patch('semantic_layout_feedback.font_at', side_effect=OSError):
            x, y, w, h = text_ink_box(text_layer(x=1860, y=1000, w=80, text='标题文字'))
            self.assertEqual(x+w, 1920)
            self.assertEqual(y+h, 1080)
            self.assertGreater(h, 40)

    def test_interactive_service_commit_replay_and_explicit_gates(self):
        with patch.object(ProductionService, '_start'):
            service = ProductionService(None, None, None, self.root/'data')
        data = fixture()
        scene = make_scene(text_layer())
        scene['approval'] = scene_signature(scene)
        data['lessons'][0].update(assets={}, scenes=[scene], layered_design={'storyboard_review': {'visual': {'items': []}}})
        saved = service.store.save(data, 'fixture')
        params = dict(project_id='abc', lesson_id='lesson', scene_id='scene', action='edit_layer',
                      layer_id=1, expected_revision=saved['revision'], expected_signature=scene['approval'])
        with (patch.object(design, 'added_layer_issues', wraps=design.added_layer_issues) as added,
              patch.object(design, 'refresh_layer_previews') as preview,
              patch.object(design, 'capture_scenes', side_effect=AssertionError('browser started')),
              patch.object(design, 'validate_scene_deterministic', wraps=design.validate_scene_deterministic) as validate):
            request = dict(params, patch={'x': 101}, interactive=True, client_op_id='one')
            result = service.action(request)
            self.assertEqual(service.action(request), result)
            self.assertNotIn('lessons', result)
            self.assertEqual(result['history_count'], 1)
            self.assertEqual(result['layers'][0]['x'], 101)
            self.assertIsNone(result['approval'])
            lesson = service.store.load('abc')['lessons'][0]
            self.assertIsNone(lesson['design_approval'])
            self.assertEqual(lesson['layered_design']['storyboard_review']['manual_edits']['count'], 1)
            self.assertEqual(lesson['scenes'][0]['history'][0]['plan']['layers'][0]['x'], 100)
            added.assert_not_called()
            preview.assert_not_called()
            validate.assert_not_called()
            params.update(expected_revision=result['revision'], expected_signature=result['scene_signature'])
            saved = service.action(dict(params, patch={'x': 110}, interactive=False))
            added.assert_called_once()
            validate.assert_called_once()
            preview.assert_called_once()
            current = saved['lessons'][0]['scenes'][0]
            params.update(expected_revision=saved['revision'], expected_signature=scene_signature(current))
            result = service.action(dict(params, patch={'x': 1700}, interactive=True))
            with patch('production_storyboard_job.require_current'), self.assertRaisesRegex(ValueError, '画布'):
                service.action(dict(params, action='approve_scene', expected_revision=result['revision'],
                                    expected_signature=result['scene_signature']))
            self.assertEqual(validate.call_count, 2)
            self.assertIsNone(service.store.load('abc')['lessons'][0]['scenes'][0]['approval'])

    def test_percentage_drift_preserves_other_issues(self):
        with patch.object(design, 'validate_scene_deterministic', side_effect=[
                ['深底占比 25.12%，上限 3.08%', '图层 2 遮挡'], ['深底占比 25.11%，上限 3.08%', '图层 1 遮挡']]):
            self.assertEqual(design.added_layer_issues({}, make_scene(), []), ['图层 2 遮挡'])


class BrowserScriptTests(unittest.TestCase):
    def run_node(self, script):
        result = subprocess.run(['node', '-'], input=script, cwd=ROOT/'web',
                                encoding='utf-8', capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_keyboard_queue_alignment_and_inline_validation(self):
        self.run_node(r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const main=fs.readFileSync('production.js','utf8'),requests=[],responses=[],nodes={};
const layers=[1,2].map(id=>({id,x:id*100,y:100,w:80,h:30,kind:'text',text:'示例',align:'left'}));
const scene={id:'s',review_signature:'v1',plan:{layers},approval:'v1',review_current:true};
const project={id:'p',revision:1},lesson={id:'l',design_approval:'old'};
let keydown, timer, renders=0;
function node(id){
 return nodes[id]??={id,dataset:{},classList:{toggle(){}},querySelectorAll:()=>[],addEventListener(){},
  setAttribute(k,v){this[k]=v},value:'',get valueAsNumber(){return Number(this.value)}};
}
const $=id=>['layer-frame-center','layer-image-upload','layer-reveal','layer-image'].includes(id)?null:node(id);
const canvas=$('layered-canvas'),svg=node('svg'),groups=layers.map(l=>node('g'+l.id));
groups.forEach((g,i)=>g.dataset.layerId=String(i+1));
canvas.querySelector=()=>svg;
svg.querySelectorAll=()=>groups;
const left=node('left');left.dataset.layerBoxAlign='left';
$('layer-box-align-tools').querySelectorAll=()=>[left];
$('layer-fields').querySelectorAll=()=>[$('layer-x'),$('layer-y')];
const ctx=vm.createContext({
 design(){},wire(){},esc:String,$,document:{addEventListener:(name,fn)=>keydown=fn,querySelector:()=>null,querySelectorAll:()=>[]},
 pid:'p',lid:'l',sid:'s',tab:'design',scopeVersion:0,pendingState:null,workbenchKey:()=>'p:l',
 scene:()=>scene,lesson:()=>lesson,project:()=>project,projectState:async()=>({project}),
 setTimeout:(fn,ms)=>{assert.equal(ms,250);timer=fn},clearTimeout(){},renderSaveState(){},
 render(){renders++},refresh(){renders++},crypto:require('node:crypto'),
 api:async(url,p)=>{requests.push(p);if(!p.interactive)throw Error('第一项；第二项');
  return new Promise(resolve=>responses.push(resolve))},
});
vm.runInContext(main.slice(main.indexOf('async function act('),main.indexOf('async function ask(')),ctx);
vm.runInContext(fs.readFileSync('production_layers.js','utf8'),ctx);
ctx.wireLayers();
const tick=()=>new Promise(resolve=>setImmediate(resolve));
function key(key,shiftKey=false){
 let prevented=false;keydown({key,shiftKey,preventDefault(){prevented=true}});assert.ok(prevented);
}
function answer(n){
 const batch=requests[n-2];
 const saved=layers.map(l=>({...l,...batch.operations.find(op=>op.id===l.id)?.patch}));
 responses.shift()({revision:n,scene_id:'s',scene_signature:'v'+n,layers:saved,history_count:n-1,edit_log:[{label:batch.label}]});
}
(async()=>{
 for(let i=0;i<30;i++)key('ArrowRight');
 assert.equal(layers[1].x,230);assert.equal($('layer-x').value,'230');assert.equal(requests.length,0);
 timer();assert.equal(requests.length,1);
 for(let i=0;i<20;i++)key('ArrowLeft');
 key('ArrowDown',true);await timer();
 assert.equal(requests.length,1);assert.equal(groups[1].transform,'translate(10 10)');
 assert.equal($('layer-y').value,'110');
 $('layer-fields').oninput();assert.equal(ctx.hasUnsavedLayerDrafts('s'),false);
 answer(2);await tick();assert.equal(requests.length,2);
 assert.equal(requests[1].expected_revision,2);assert.equal(requests[1].expected_signature,'v2');
 assert.equal(requests[1].operations[0].patch.x,210);assert.equal(layers[1].x,210);
 answer(3);await tick();assert.equal(project.revision,3);assert.equal(scene.approval,null);
 assert.equal(lesson.design_approval,null);assert.equal(scene.history.length,2);
 assert.equal($('layer-undo').disabled,false);assert.equal($('layer-approve').disabled,false);
 $('layer-select-text').onclick();left.onclick();
 assert.equal(layers[1].x,100);assert.equal(requests[2].operations.length,2);
 answer(4);await tick();assert.ok(requests.every(r=>r.interactive===true));assert.equal(renders,0);
 await $('layer-approve').onclick();
 const issues=$('layer-validation-issues');
 assert.equal(issues.hidden,false);assert.equal(issues.innerHTML,'<li>第一项</li><li>第二项</li>');
 await $('layer-save').onclick();assert.equal(requests.at(-1).action,'edit_layer');
 assert.equal(requests.at(-1).interactive,undefined);assert.equal(issues.hidden,false);
})().catch(e=>{console.error(e);process.exitCode=1});
""")

    def test_guidance_shortcuts_and_required_fields(self):
        self.run_node(r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const nodes={},shortcuts=[],sent=[],messages=[];
const $=id=>nodes[id]??={dataset:{},value:'',focus(){},setAttribute(k,v){this[k]=v}};
const row={status:'pending',source_refs:[],projects:[],observed_roles:[],layout:{},thumbnail:''};
const skin={token:'candidate',title_roles:{},media_index:[]};
const library={skin_candidate:skin,samples:[],project_candidates:[row],public_candidates:[row],approved:[]};
const ctx=vm.createContext({pid:'p',lid:'l',sid:'s',esc:String,state:{jobs:[]},$,document:{querySelectorAll:()=>shortcuts},
 project:()=>({workflow_version:2,template_library:library,lessons:[],shared:{}}),
 toast:v=>messages.push(v),act:(action,payload)=>sent.push({action,payload}),projectRuleTools:()=>''});
vm.runInContext(fs.readFileSync('production_project_rules.js','utf8'),ctx);
ctx.projectFeedbackMarkup=ctx.projectRulePreviewMarkup=()=>'';const html=ctx.projectRules();
assert.match(html,/id="template-library-panel" open/);
for(const phrase of ['批量提炼','提取版式','项目皮肤','核对字体','项目候选','公共候选','已批准公共骨架',
 '优先参考','不改动字体和配色','本项目样片规则','字号和排版','项目排版规则','先保存草稿','本项目已保存规则',
 '自动沿用','「通过」','「修正」','「否决」','填写原因','统一插画（需填写媒介/线条/用色）','id="illustration-error"'])
 assert.ok(html.includes(phrase),phrase);
assert.equal(html.split('「通过」').length-1,4);
for(const [,mode] of html.matchAll(/data-image-style="([^"]+)"/g)){
 const item=$(mode);item.dataset.imageStyle=mode;shortcuts.push(item);
}
assert.equal(shortcuts.length,4);
const button=$('template-approve-skin'),mode=$('template-image-style'),fields=$('illustration-style'),error=$('illustration-error');
ctx.wireIllustrationStyle(button,skin);assert.ok(fields.hidden);
$('统一插画').onclick();assert.equal(mode.value,'统一插画');assert.equal(fields.hidden,false);
assert.equal(fields.disabled,false);assert.equal($('统一插画')['aria-pressed'],'true');
$('illustration-line_style').value='细线';$('illustration-medium').value='  ';button.onclick();
assert.equal(sent.length,0);assert.equal(error.hidden,false);
assert.equal(error.textContent,'保存已拦截：请填写插画媒介、插画用色');assert.equal(messages[0],error.textContent);
assert.equal($('illustration-medium')['aria-invalid'],'true');
$('illustration-medium').value='矢量';fields.oninput();assert.equal(error.textContent,'保存已拦截：请填写插画用色');
$('illustration-palette').value='浅蓝';fields.oninput();assert.equal(error.hidden,true);
assert.equal($('illustration-palette')['aria-invalid'],'false');
button.onclick();assert.equal(sent[0].payload.image_style_spec.medium,'矢量');
mode.value='写实为主';mode.onchange();assert.equal(fields.hidden,true);assert.equal($('写实为主')['aria-pressed'],'true');
""")

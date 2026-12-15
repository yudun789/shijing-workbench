import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import agent_routing
from production_service import ProductionService


WEB = Path(__file__).resolve().parents[1] / 'web'


def run_node(script, data=None):
    prelude = """
const fs=require('node:fs'),assert=require('node:assert/strict'),vm=require('node:vm');
const main=fs.readFileSync('production.js','utf8');
"""
    result = subprocess.run(['node', '-e', prelude + script], cwd=WEB, check=True,
                            input=json.dumps(data), encoding='utf8', stdout=subprocess.PIPE)
    return result.stdout


class StageFivePolish(TestCase):
    def test_agent_entries_and_live_queue(self):
        html = (WEB / 'production.html').read_text(encoding='utf8')
        self.assertRegex(html, r'<button id="open-agent-settings"[^>]*>AI 模型 / Agent 设置</button>')
        dialog = html.split('<dialog id="agent-settings-dialog"', 1)[1].split('</dialog>', 1)[0]
        self.assertIn('AI 模型与 Agent 后端设置', dialog)
        for kind in ('analysis', 'design', 'image_generation'):
            field = dialog.split(f'data-agent-route="{kind}"', 1)[1].split('</fieldset>', 1)[0]
            self.assertEqual(re.findall(r'name="(\w+)"', field), ['backend', 'model', 'reasoning_effort'])
        run_node(r"""
const workflow=fs.readFileSync('production_agent_workflow.js','utf8');
const fields=['analysis','design','image_generation'].map(agentRoute=>{
  const inputs={};
  return {dataset:{agentRoute},querySelector:key=>inputs[key]??={}};
});
const events=()=>({addEventListener(name,fn){this[name]=fn}});
const header=events(),save={},close=events(),status={},form=events(),document=events();
form.querySelectorAll=()=>fields;
form.querySelector=s=>s==='button[type=submit]'?save:close;
let opens=0,reads=0,saves=0,renders=0,markup='';
const dialog={querySelector:s=>s==='form'?form:status,showModal(){opens++},close(){}};
document.getElementById=id=>({'agent-settings-dialog':dialog,'open-agent-settings':header})[id];
document.createElement=()=>({querySelector:()=>null});
const route=model=>({backend:'codex',model,reasoning_effort:'high'});
const c=vm.createContext({document,state:{},esc:String,agentWorkflow:()=>true,queue:()=>'',
  render(){renders++;markup=c.queue()},
  async fetch(url,opts){
    assert.equal(url,'/api/agent-settings');
    if(!opts.body)return {ok:true,json:()=>({revision:++reads,routes:{analysis:route('a'),design:route('d')}})};
    assert.equal(opts.method,'POST');
    const body=JSON.parse(opts.body);
    assert.equal(body.expected_revision,2+saves);
    saves++;
    return {ok:true,json:()=>({...body,revision:2+saves})};
  }});
vm.runInContext(main.slice(main.indexOf('function agentRouteSummary('),main.indexOf('function storyboardSkinReady(')),c);
vm.runInContext(workflow.slice(workflow.indexOf('const agentOriginalQueue='),workflow.indexOf('const agentOriginalNotice=')),c);
vm.runInContext(fs.readFileSync('production_agent_settings.js','utf8'),c);
(async()=>{
  assert.match(c.queue(),/data-open-agent-settings>配置 AI 模型/);
  assert.equal(c.queue().match(/未配置/g).length,3);
  await header.click();
  close.click();
  await document.click({target:{closest:s=>s==='[data-open-agent-settings]'}});
  assert.equal(opens,2);
  assert.equal(reads,2);
  fields[2].querySelector('[name=backend]').value='codex';
  fields[2].querySelector('[name=model]').value='image';
  fields[2].querySelector('[name=reasoning_effort]').value='medium';
  await form.submit({preventDefault(){}});
  assert.equal(c.state.agent_settings.revision,3);
  assert.equal(renders,1);
  assert.match(markup,/样片与公共视频分析.*codex · a · high/);
  assert.match(markup,/设计稿与制作审核.*codex · d · high/);
  assert.match(markup,/分镜配图生成.*codex · image · medium/);
  delete c.state;
  await form.submit({preventDefault(){}});
  assert.match(status.textContent,/已保存/);
  assert.equal(saves,2);
  assert.equal(renders,1);
})().catch(e=>{console.error(e);process.exitCode=1});
""")

    def test_next_call_and_provenance(self):
        with TemporaryDirectory() as directory:
            for revision in (0, 1):
                analysis = dict(backend='antigravity', model=f'analysis-{revision}', reasoning_effort='high')
                design = dict(backend='codex', model=f'design-{revision}', reasoning_effort='medium')
                image = dict(backend='codex', model=f'image-{revision}', reasoning_effort='low')
                saved = agent_routing.save_settings(directory, dict(
                    expected_revision=revision, routes=dict(analysis=analysis, design=design), image_generation=image))
                self.assertEqual(saved['revision'], revision + 1)
                self.assertEqual(agent_routing.required_route('storyboard_plan', directory), design)
                self.assertEqual(agent_routing.required_route('first_sample', directory), analysis)
                self.assertEqual(agent_routing.image_route(directory), image)
        trace = dict(task='storyboard_plan', task_type='design', backend='codex', requested_model='requested',
                     selected_model='selected', actual_model='actual', model_evidence='cli',
                     reasoning_effort='high', selected_reasoning_effort='medium', cli_version='1', session_id='session')
        self.assertEqual(agent_routing.provenance(dict(trace, other='ignored')), trace)

    def test_select_rebuildable_cache_and_confirm(self):
        with TemporaryDirectory() as directory, patch.object(ProductionService, '_start'):
            api = ProductionService(None, None, None, directory)
            pid = api.store.create('测试项目')['id']
            folder = api.store.folder(pid)
            (folder / 'render-cache').mkdir(exist_ok=True)
            for name in ('render-cache/a.bin', 'render-cache/b.bin', 'orphan.tmp'):
                (folder / name).write_bytes(b'data')
            report = api.action(dict(action='scan_storage', project_id=pid))
            payload = run_node(r"""
const {report,pid}=JSON.parse(fs.readFileSync(0,'utf8'));
const scan={isConnected:true},clean={},select={},clear={},summary={},details={},calls=[];
let boxes=[],confirmed=false;
const output={
  replaceChildren(){boxes=[]},
  set innerHTML(html){
    boxes=Array.from(html.matchAll(/<input type="checkbox" data-storage-category="([^"]+)" value="([^"]+)">/g),
      ([,category,value])=>({category,value,checked:false}));
    assert.doesNotMatch(html.split('data-storage-group="protected_delivery"')[1].split('</details>')[0],/<input/);
    for(const id of ['select-rebuildable-cache','clean-storage','clear-storage-selection'])
      assert.ok(html.includes('id="'+id+'" disabled'));
  },
  querySelectorAll(s){
    if(s==='input:checked')return boxes.filter(b=>b.checked);
    assert.equal(s,'input[type="checkbox"][data-storage-category="rebuildable_cache"]');
    return boxes.filter(b=>b.category==='rebuildable_cache');
  },
  querySelector(s){assert.equal(s,'details[data-storage-group="rebuildable_cache"]');return details}
};
const elements={'scan-storage':scan,'storage-status':{},'storage-report':output,'clean-storage':clean,
  'select-rebuildable-cache':select,'clear-storage-selection':clear,'storage-selection':summary};
const c=vm.createContext({pid,esc:String,$:id=>elements[id],confirm:()=>confirmed,
  api:async(url,data)=>{if(data.action==='scan_storage')return report;calls.push(data);return {}}});
vm.runInContext(main.slice(main.indexOf('function storagePanel('),main.indexOf('function imageCallStatus(')),c);
(async()=>{
  c.wireStoragePanel();
  const selected=()=>boxes.filter(b=>b.checked).map(b=>b.value);
  const ids=report.items.filter(i=>i.category==='rebuildable_cache').map(i=>i.id);
  assert.equal(ids.length,2);
  report.items.find(i=>i.category==='protected_delivery').cleanable=true;
  await scan.onclick();
  assert.equal(boxes.length,3);
  assert.deepEqual(selected(),[]);
  assert.ok(clean.disabled&&clear.disabled&&!select.disabled);
  select.onclick();
  assert.deepEqual(selected(),ids);
  assert.ok(details.open&&!clean.disabled&&!clear.disabled);
  assert.match(summary.textContent,/已勾选 2 项/);
  assert.equal(calls.length,0);
  await clean.onclick();
  assert.equal(calls.length,0);
  const orphan=boxes.find(b=>b.category==='orphan_temp');
  orphan.checked=true;
  output.onchange();
  clear.onclick();
  assert.deepEqual(selected(),[]);
  assert.ok(clean.disabled&&clear.disabled);
  assert.match(summary.textContent,/已勾选 0 项/);
  orphan.checked=true;
  select.onclick();
  assert.equal(orphan.checked,false);
  confirmed=true;
  await clean.onclick();
  assert.equal(calls.length,1);
  assert.deepEqual(JSON.parse(JSON.stringify(calls[0])),{action:'clean_storage',project_id:pid,
    scan_token:report.scan_token,item_ids:ids,confirmed:true});
  report.has_active_jobs=true;
  await scan.onclick();
  assert.ok(select.disabled&&clean.disabled);
  report.has_active_jobs=false;
  report.items=report.items.filter(i=>i.category!=='rebuildable_cache');
  await scan.onclick();
  assert.ok(select.disabled&&clean.disabled);
  console.log(JSON.stringify(calls[0]));
})().catch(e=>{console.error(e);process.exitCode=1});
""", dict(report=report, pid=pid))
            result = api.action(json.loads(payload))
            self.assertEqual(result['deleted_count'], 2)
            self.assertEqual(list((folder / 'render-cache').iterdir()), [])
            self.assertEqual((folder / 'orphan.tmp').read_bytes(), b'data')

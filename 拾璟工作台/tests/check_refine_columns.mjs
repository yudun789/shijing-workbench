import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync, existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');
const { chromium } = require('playwright');
const folder = path.dirname(fileURLToPath(import.meta.url));
const web = path.resolve(folder, '../web');
const artifacts = path.join(folder, '_artifacts');
const state = JSON.parse(readFileSync(path.join(artifacts, 'agent-workflow-fixture.json'), 'utf8'));
state.version = '2.2-agent-layers';
const lesson = state.project.lessons[0];
const svg = title => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080"><rect width="1920" height="1080" fill="#e4eff9"/><rect x="120" y="140" width="1680" height="800" rx="28" fill="white"/><text x="230" y="350" font-size="92" fill="#183654">${title}</text><g data-body-id="0"><text x="235" y="525" font-size="56" fill="#385d84">量程越大，测量范围越宽。</text></g></svg>`;
lesson.workflow.steps.design.open = true;
lesson.scenes = ['量程与分辨率', '系统响应'].map((title, index) => ({
  id: `S${index + 1}`, review_signature: `sig${index + 1}`, locked: index === 1,
  review_blockers: [], preview_svg: svg(title),
  plan: { scene: { start: index * 10, end: (index + 1) * 10, title }, mode: 'side', mode_label: '人物＋侧板', blockers: [],
    layout: { kind: 'sample_text_stack', nodes: [{ id: 0, text: '量程越大，测量范围越宽。', x: 235, y: 465, w: 960, font_size: 56 }] } },
}));
const layered = {id: 'S3', review_signature: 'sig3', locked: false, review_blockers: [],
  preview_svg: svg('整课开场'), plan: {mode:'layered', blockers:[], scene:{start:20,end:30,title:'整课开场'},
  layers:[{id:1, kind:'text', role:'title', text:'整课开场', x:200,y:230,w:900,h:90,size:44,color:'#112255',align:'left'}]}};
lesson.scenes.push(layered);
lesson.layered_design = {review_note:'47 幕审图记录'};
lesson.words = [{ start: 1, text: '先看量程与分辨率。' }, { start: 10, text: '接下来分析系统响应。' }];
state.jobs = [];
const requests = [];
const errors = [];
const browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1050 } });
  page.setDefaultTimeout(4000);
  page.on('pageerror', err => errors.push(err.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/production-state') return route.fulfill({ json: state });
    if (url.pathname === '/api/production') {
      const body = route.request().postDataJSON();
      requests.push(body);
      if (body.action === 'task' && body.kind === 'local_instruction') {
        const id = body.options.scene_id === 'S3' ? 'preview-3' : 'preview-1';
        state.jobs.push({ id, kind: body.kind, status: 'done', project_id: state.project.id, lesson_id: lesson.id });
        return route.fulfill({ json: { id } });
      }
      if (body.action === 'ai_preview') return route.fulfill({ json: { rows: [{
        status: 'ready', summary: '在当前画面调整文字', before_signature: body.job_id === 'preview-3' ? 'sig3' : 'sig1',
        before_svg: svg('当前画面'), after_svg: svg('当前画面 · 修改预览'),
      }] } });
      if (body.action === 'ai_apply_preview') return route.fulfill({ json: { ok: true } });
      if (body.action === 'workflow_task' && body.kind === 'premiere_produce') {
        state.jobs.push({id:'timeline-1',kind:body.kind,status:'queued',project_id:state.project.id,lesson_id:lesson.id});
        return route.fulfill({json:{id:'timeline-1'}});
      }
    }
    if (url.pathname.startsWith('/api/')) return route.fulfill({ status: 404, json: { error: 'isolated test' } });
    const file = path.resolve(web, '.' + decodeURIComponent(url.pathname));
    if (!file.startsWith(web + path.sep) || !existsSync(file)) return route.fulfill({ status: 404, body: '' });
    return route.fulfill({ path: file, contentType: file.endsWith('.js') ? 'text/javascript' : file.endsWith('.css') ? 'text/css' : 'text/html' });
  });
  await page.goto(`http://workbench.test/production.html?project=${state.project.id}&lesson=${lesson.id}&tab=design&view=detail&scene=S1`);
  await page.locator('.review-agent').waitFor();
  const columns = page.locator('.review-editor-grid');
  const layout = () => columns.evaluate(el => Array.from(el.children, item => { const r = item.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width }; }));
  const [draft, inspector, agent] = await layout();
  assert.ok(draft.x < inspector.x && inspector.x < agent.x && draft.y === agent.y && draft.width > inspector.width);
  assert.equal(await page.locator('.review-stage .review-transcript-text').textContent(), '先看量程与分辨率。');
  assert.equal(await page.locator('.review-inspector #object-text').count(), 1);
  assert.equal(await page.locator('.review-agent #instruction').count(), 1);
  assert.equal(await page.locator('#apply-instruction').textContent(), '理解并预览');
  assert.equal(await page.locator('.review-agent #regenerate-scene').isVisible(), true);
  await page.locator('#design-canvas [data-body-id="0"] text').click();
  assert.equal(await page.locator('#object-text').inputValue(), '量程越大，测量范围越宽。');
  await page.screenshot({ path: path.join(artifacts, 'refine-three-columns-desktop.png') });

  await page.locator('#instruction').fill('把左侧正文排得更清楚');
  await page.locator('#regenerate-scene').click();
  await page.locator('#use-local-instruction').waitFor();
  const task = requests.find(r => r.action === 'task');
  assert.equal(task.kind, 'local_instruction');
  assert.equal(task.options.scene_id, 'S1');
  assert.equal(task.options.instruction, '把左侧正文排得更清楚');
  assert.equal(task.options.redesign, true);
  assert.equal(task.options.expected_signature, 'sig1');
  assert.deepEqual(task.options.selected_ids, [0]);
  assert.equal(requests.some(r => r.action === 'ai_apply_preview'), false);
  await page.locator('#use-local-instruction').click();
  await page.waitForFunction(() => document.querySelector('#review-layout-status')?.textContent.includes('已保存'));
  assert.deepEqual(requests.find(r => r.action === 'ai_apply_preview').scene_ids, ['S1']);

  await page.locator('#review-next').click();
  assert.equal(await page.locator('.review-transcript-text').textContent(), '接下来分析系统响应。');
  assert.equal(await page.locator('#instruction').isDisabled(), true);
  assert.equal(await page.locator('#regenerate-scene').isDisabled(), true);
  await page.setViewportSize({ width: 390, height: 900 });
  const stacked = await layout();
  assert.ok(stacked[0].y < stacked[1].y && stacked[1].y < stacked[2].y);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.screenshot({ path: path.join(artifacts, 'refine-three-columns-mobile.png'), fullPage: true });
  await page.locator('#review-next').click();
  assert.ok(await page.locator('#layered-canvas').isVisible());
  assert.equal(await page.locator('.review-agent #review-layout-heading').textContent(), '调整这张画面');
  assert.equal(await page.locator('.review-agent details[open]').count(), 0);
  await page.locator('#instruction').fill('把开场标题往上移');
  await page.locator('#apply-instruction').click();
  await page.locator('#use-local-instruction').waitFor();
  const layerTask = requests.find(r => r.action === 'task' && r.options.scene_id === 'S3');
  assert.equal(layerTask.options.instruction, '把开场标题往上移');
  assert.equal(layerTask.options.expected_signature, 'sig3');
  assert.equal(requests.some(r => r.action === 'ai_apply_preview' && r.job_id === 'preview-3'), false);
  await page.locator('#use-local-instruction').click();
  await page.waitForFunction(() => document.querySelector('#review-layout-status')?.textContent.includes('已保存'));
  assert.deepEqual(requests.find(r => r.action === 'ai_apply_preview' && r.job_id === 'preview-3').scene_ids, ['S3']);
  state.project.workflow_version = 2;
  lesson.review_signature = 'confirmed-design';
  lesson.design_approval = {signature:lesson.review_signature};
  Object.assign(lesson.workflow.steps.design,{open:true,status:'已通过',hint:'整课已通过',
    action:{kind:'goto',value:'output',label:'进入 Premiere 制作'}});
  Object.assign(lesson.workflow.steps.output,{open:true,status:'可导出 Premiere 时间线',hint:'在 Premiere 中制作',
    action:{kind:'task',value:'premiere_produce',label:'由本机 Agent 制作成片'}});
  const url = new URL(page.url());
  url.searchParams.set('tab','design');
  url.searchParams.set('view','overview');
  url.searchParams.delete('scene');
  await page.goto(url.href);
  const next = page.locator('#review-confirm-lesson');
  assert.match(await next.textContent(), /下一步.*进入 Premiere 制作/);
  assert.equal(await next.isEnabled(), true);
  await next.click();
  await page.getByRole('button',{name:'由本机 Agent 制作成片',exact:true}).click();
  await page.getByRole('button',{name:'查看队列',exact:true}).waitFor();
  assert.deepEqual(requests.find(r => r.action === 'workflow_task'), {
    action:'workflow_task',project_id:state.project.id,lesson_id:lesson.id,step:'output',kind:'premiere_produce',
  });
  assert.deepEqual(errors, []);
  console.log('5 checks passed: desktop layout, scene-scoped Agent preview/apply, locked mobile view, layered Agent editing, Premiere handoff');
} catch (error) {
  throw new Error([...errors, error.message].join('\n'), { cause: error });
} finally {
  await browser.close();
}

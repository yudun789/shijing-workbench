const assert=require('assert/strict'),fs=require('fs'),path=require('path');
const {chromium}=require('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const out=path.resolve(__dirname,'../核验记录');
(async()=>{
 const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 const results={checked_at:new Date().toISOString(),errors:[],checks:[]};
 try{
  const page=await browser.newPage({viewport:{width:1500,height:1000}});
  page.on('pageerror',e=>results.errors.push(e.message));
  await page.goto('http://127.0.0.1:18744');await page.waitForSelector('.evidence');
  assert.equal(await page.locator('.source').count(),9);
  const main=await (await page.request.get('http://127.0.0.1:18744/api/state')).json();
  assert(main.sources.every(s=>s.status==='sampled'));assert(main.rules.every(r=>r.status==='pending'));
  const idem=await page.request.post('http://127.0.0.1:18744/api/candidates',{data:{ids:main.sources.map(s=>s.id)}});
  assert.equal((await idem.json()).created.length,0);
  results.checks.push('九条真实参考完成结构采样；真实规则未被测试自动确认；候选整理可重复且不重复新增');
  const source=main.sources.find(s=>s.name==='批量课1.mp4');
  await page.locator(`[data-source="${source.id}"]`).click();await page.locator('.evidence').first().click();
  await page.waitForFunction(()=>document.getElementById('source-video').readyState>=1);
  assert.equal(await page.locator('#source-video').evaluate(v=>v.error?.code||0),0);
  const range=await page.request.get('http://127.0.0.1:18744/media/'+source.id,{headers:{Range:'bytes=0-1023'}});
  assert.equal(range.status(),206);assert.equal((await range.body()).length,1024);
  const badRange=await page.request.get('http://127.0.0.1:18744/media/'+source.id,{headers:{Range:'bytes=999999999999-'}});
  assert.equal(badRange.status(),416);
  const rejected=await page.request.post('http://127.0.0.1:18744/api/candidates',{headers:{Origin:'https://example.invalid'},data:{ids:[source.id]}});
  assert.equal(rejected.status(),403);
  await page.locator('#replay').click();await page.waitForFunction(()=>document.getElementById('source-video').currentTime>.5,{},{timeout:20000});
  await page.locator('#source-video').evaluate(v=>v.pause());
  await page.screenshot({path:path.join(out,'原片证据回看.png')});
  results.checks.push('真实原片可以加载、定位和播放；媒体范围读取206、越界416及外部来源写入403符合预期');
  await page.setViewportSize({width:390,height:844});await page.screenshot({path:path.join(out,'手机宽度检查.png')});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  results.checks.push('390像素宽度无整页横向溢出');
  await page.setViewportSize({width:1500,height:1000});
  await page.goto('http://127.0.0.1:18745');await page.waitForSelector('.evidence');await page.locator('.evidence').first().click();await page.locator('#new-rule').click();
  await page.locator('#r-title').fill('界面测试专用：分类版式');await page.locator('#r-condition').fill('人工测试设置，用于验证规则应用；不是视频自动学习结论。');await page.locator('#r-type').selectOption('classification');await page.locator('#r-mode').selectOption('full');await page.locator('#suggest-region').click();await page.locator('#r-status').selectOption('confirmed');
  async function save(){const [response]=await Promise.all([page.waitForResponse(r=>r.url().includes('/api/rules')&&r.request().method()==='POST'),page.locator('#save-rule').click()]);assert.equal(response.status(),200);return response.json()}
  const rule1=await save();assert.equal(rule1.version,1);await page.waitForFunction(()=>document.getElementById('editor-version').textContent==='版本 1');
  await page.locator('[data-tab="apply"]').click();
  async function apply(){const [response]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/apply')&&r.request().method()==='POST'),page.locator('#apply-form .primary').click()]);return {status:response.status(),body:await response.json()}}
  const first=await apply();assert.equal(first.status,200);assert(first.body.passed);assert.equal(first.body.rule.version,1);assert.equal(first.body.rule.action.mode,'full');
  await page.waitForSelector('#application-image svg');await page.screenshot({path:path.join(out,'应用测试_版本1全屏.png')});
  await page.locator('[data-tab="rules"]').click();await page.locator('.rule-row').first().click();await page.locator('#r-mode').selectOption('side');await page.locator('#suggest-region').click();await page.locator('#r-font').fill('48');const rule2=await save();assert.equal(rule2.version,2);await page.waitForFunction(()=>document.getElementById('editor-version').textContent==='版本 2');
  await page.locator('[data-tab="apply"]').click();const second=await apply();assert.equal(second.status,200);assert(second.body.passed);assert.equal(second.body.rule.version,2);assert.equal(second.body.rule.action.mode,'side');assert.notEqual(first.body.svg,second.body.svg);assert(second.body.title_locked);
  await page.waitForFunction(()=>document.getElementById('application-trace').textContent.includes('版本 2'));await page.screenshot({path:path.join(out,'应用测试_版本2侧板.png')});
  results.checks.push('独立测试库中确认规则→应用全屏→修改规则版本2→应用侧板，输出随规则改变且标题约束保留');
  await page.locator('[data-tab="rules"]').click();await page.locator('.rule-row').first().click();await page.locator('#r-status').selectOption('disabled');const rule3=await save();assert.equal(rule3.version,3);await page.waitForFunction(()=>document.getElementById('editor-version').textContent==='版本 3');
  await page.locator('#show-history').click();await page.waitForSelector('.history-row');assert.equal(await page.locator('.history-row').count(),3);
  await page.locator('[data-tab="apply"]').click();const stopped=await apply();assert.equal(stopped.status,400);assert(stopped.body.error.includes('暂无可用'));
  results.checks.push('停用后不再参与应用；三份规则历史版本仍可查看');
  const final=await (await page.request.get('http://127.0.0.1:18744/api/state')).json();assert(final.rules.every(r=>r.status==='pending'));
  assert.equal(results.errors.length,0);results.status='passed';
 }finally{await browser.close();fs.writeFileSync(path.join(out,'界面与功能检查.json'),JSON.stringify(results,null,2))}
 console.log(JSON.stringify(results));
})().catch(e=>{console.error(e);process.exit(1)});

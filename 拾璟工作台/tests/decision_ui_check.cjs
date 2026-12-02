const {chromium}=require('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const assert=require('assert/strict'),fs=require('fs'),path=require('path');
const out=path.resolve(__dirname,'../核验记录');
(async()=>{
 const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 const report={checked_at:new Date().toISOString(),errors:[],checks:[]};
 try{
  const page=await browser.newPage({viewport:{width:1600,height:1100}});page.on('pageerror',e=>report.errors.push(e.message));
  await page.goto('http://127.0.0.1:18744/decisions.html?rev=0.2');await page.waitForSelector('#decision-canvas svg');assert.equal(await page.locator('.decision-scene').count(),77);
  const [batchResponse]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/decide-batch')&&r.request().method()==='POST'),page.locator('#run-batch').click()]);
  assert.equal(batchResponse.status(),200);const batch=await batchResponse.json();assert.equal(batch.scene_count,77);assert.equal(batch.old_layouts_used_as_input,false);
  assert(batch.results.every(r=>r.implementation_hash&&!r.formal_design_approved&&!r.formal_sample_generated));
  report.batch={id:batch.id,counts:batch.counts,blocked_scenes:batch.blocked_scenes,review_needed_scenes:batch.review_needed_scenes};
  report.checks.push('77段真实内容完成条件试验，旧版式不作输入，正式审核状态未自动通过');
  await page.locator('[data-id="X-S04"]').click();await page.waitForFunction(()=>document.getElementById('selected-title').textContent.startsWith('X-S04')&&document.getElementById('decision-mode').textContent==='人物＋侧板');
  async function run(){const [response]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/decide')&&r.request().method()==='POST'),page.locator('#run-one').click()]);assert.equal(response.status(),200);return response.json()}
  await page.locator('[data-fact="needs_relationship"]').selectOption('true');let result=await run();assert.equal(result.mode,'full');assert(result.rule_trace.some(r=>r.id==='G02'));
  await page.waitForFunction(()=>document.getElementById('decision-mode').textContent==='全屏内容');
  await page.evaluate(async()=>{await document.fonts.ready;await Promise.all([...document.querySelectorAll('#decision-canvas image')].map(el=>new Promise((resolve,reject)=>{const im=new Image();im.onload=resolve;im.onerror=reject;im.src=el.getAttribute('href')})))});
  const title=await page.locator('.decision-title').evaluate(e=>{const c=getComputedStyle(e);return {size:c.fontSize,weight:c.fontWeight,color:c.color,background:c.backgroundColor,radius:c.borderRadius}});
  assert.equal(title.size,'52px');assert.equal(title.weight,'800');assert.equal(title.background,'rgb(98, 166, 222)');assert.equal(title.radius,'38px');
  await page.screenshot({path:path.join(out,'条件判定_关系转全屏.png')});
  await page.locator('[data-fact="needs_relationship"]').selectOption('false');result=await run();assert.equal(result.mode,'side');
  report.checks.push('同一真实片段改变关系阅读条件后在侧板/全屏间重算，固定标题样式保持');
  await page.locator('#override-scope').evaluate(e=>e.closest('details').open=true);await page.locator('#override-scope').selectOption('manual');await page.locator('#override-mode').selectOption('presenter');result=await run();assert.equal(result.mode,'presenter');assert.equal(result.override.scope,'manual');
  const extras=page.locator('#decision-controls details').filter({has:page.locator('#extra-facts')});await extras.evaluate(e=>e.open=true);await page.locator('[data-fact="locked"]').selectOption('true');result=await run();assert(result.blockers.some(x=>x.includes('锁定')));
  report.checks.push('本次人工覆盖优先，锁定问题仍会列出，不静默改写已锁定画面');
  await page.locator('#use-examples').click();await page.waitForSelector('[data-id="C15"]');await page.locator('[data-id="C15"]').click();await page.waitForFunction(()=>document.getElementById('selected-title').textContent.startsWith('C15')&&document.getElementById('decision-mode').textContent==='人物＋侧板');
  await extras.evaluate(e=>e.open=true);await page.locator('[data-fact="presenter_defect_verified"]').selectOption('true');await page.locator('[data-fact="style_allows_inset"]').selectOption('true');result=await run();assert.equal(result.mode,'full');assert.equal(result.presenter_inset,false);assert(result.rule_trace.some(r=>r.id==='G11'));assert.equal(result.input_provenance,'自定义试验输入');
  report.checks.push('独立参考条件试验中，声明异常会采用G11并隐藏人物小窗；未将它记为真实课程已检测缺陷');
  await page.locator('[data-fact="presenter_defect_verified"]').selectOption('false');await page.locator('[data-fact="style_allows_inset"]').selectOption('false');await run();
  const sceneData=await (await page.request.get('http://127.0.0.1:18744/api/decision-scenes')).json();assert(sceneData.cut_boundary_candidates.every(c=>!c.verified));report.cut_junction_candidates=sceneData.cut_boundary_candidates.length;
  const range=await page.request.get('http://127.0.0.1:18744/api/decision-assets/rough/X',{headers:{Range:'bytes=0-1023'}});assert.equal(range.status(),206);
  const assets=new Set();for(const r of batch.results){if(['side','presenter'].includes(r.mode))assets.add('/api/decision-assets/portrait/'+r.scene.id);if(r.scene.figure&&/^[XJ]\/\d+\/\d+$/.test(r.scene.figure))assets.add('/api/decision-assets/figure/'+r.scene.id)}assets.add('/api/decision-assets/side/plate');assets.add('/api/decision-assets/full/plate');
  const assetIssues=[];const queue=[...assets];async function worker(){while(queue.length){const url=queue.shift();const response=await page.request.get('http://127.0.0.1:18744'+url,{timeout:90000});if(response.status()!==200)assetIssues.push({url,status:response.status()})}}await Promise.all([worker(),worker()]);assert.deepEqual(assetIssues,[]);report.asset_links_checked=assets.size;
  report.checks.push('真实课节所需讲师预览、底板和PPT原图均能读取，删剪接口保持未核实，原声回看支持范围读取');
  await page.setViewportSize({width:390,height:844});await page.screenshot({path:path.join(out,'条件判定手机宽度.png')});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  assert.equal(report.errors.length,0);report.checks.push('390像素宽度无整页溢出，无界面脚本错误');report.status='passed';
 }finally{await browser.close();fs.writeFileSync(path.join(out,'条件判定界面与应用检查.json'),JSON.stringify(report,null,2))}
 console.log(JSON.stringify(report));
})().catch(e=>{console.error(e);process.exit(1)});

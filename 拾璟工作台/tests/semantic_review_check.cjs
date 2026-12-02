const {chromium}=require('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const assert=require('assert/strict'),fs=require('fs'),path=require('path');
const out=path.resolve(__dirname,'../核验记录');
(async()=>{
 const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 const result={checked_at:new Date().toISOString(),errors:[],checks:[]};
 try{
  const page=await browser.newPage({viewport:{width:1500,height:1050}});page.on('pageerror',e=>result.errors.push(e.message));
  await page.goto('http://127.0.0.1:18744/?rev=0.3#rules');await page.waitForSelector('.rule-row');
  assert.equal(await page.locator('#rule-kind').inputValue(),'semantic');assert.equal(await page.locator('.rule-row').count(),11);
  await page.locator('#rule-filter').selectOption('user_confirmed');assert.equal(await page.locator('.rule-row').count(),2);
  await page.locator('.rule-row').first().click();await page.waitForFunction(()=>!document.getElementById('rule-form').hidden&&!document.getElementById('semantic-editor-hint').hidden);assert.equal(await page.locator('#r-status option[value=confirmed]').evaluate(e=>e.disabled),true);
  await page.screenshot({path:path.join(out,'语义候选规则库.png')});result.checks.push('工作台显示十一条语义规则/候选，其中两条用户已明确；业务确认与执行状态区分');
  await page.locator('#semantic-nav').click();await page.waitForSelector('#scenario-result strong');
  assert.equal(await page.locator('article').count(),11);assert.equal(await page.locator('details.case').count(),23);
  await page.locator('#scenario').selectOption('7');assert.equal(await page.locator('#scenario-result strong').textContent(),'讲师＋人名条');await page.locator('#scenario').selectOption('8');assert((await page.locator('#scenario-result').textContent()).includes('不能证明参考原素材存在跳帧'));
  await page.locator('#scenario').selectOption('2');assert.equal(await page.locator('#scenario-result strong').textContent(),'全屏内容');
  await page.screenshot({path:path.join(out,'规则提炼审阅首屏.png')});
  await page.locator('#scenario-result a[href="#case-C07"]').click();assert.equal(await page.locator('#case-C07').evaluate(e=>e.open),true);
  const video=page.locator('#case-C07 video');await video.evaluate(v=>{v.muted=true;v.load()});await page.waitForFunction(()=>document.querySelector('#case-C07 video').readyState>=1);
  const metadata=await video.evaluate(v=>({duration:v.duration,width:v.videoWidth,error:v.error?.code||0}));assert.equal(metadata.error,0);assert.equal(metadata.width,768);assert(Math.abs(metadata.duration-38)<.15);
  await video.evaluate(v=>v.play());await page.waitForFunction(()=>document.querySelector('#case-C07 video').currentTime>.5);await video.evaluate(v=>v.pause());
  await page.screenshot({path:path.join(out,'提炼规则来源回看.png')});result.checks.push('案例演示会随场景改变；引用能展开对应来源；连续代理片段能播放，原片时间范围明确');
  const images=await page.locator('img.comparison').evaluateAll(es=>es.map(e=>e.src));const checks=await Promise.all(images.map(async url=>(await page.request.get(url)).status()));assert(checks.every(s=>s===200));
  const transcriptLinks=await page.locator('#coverage table a').evaluateAll(es=>es.map(e=>e.href));const textChecks=await Promise.all(transcriptLinks.map(async url=>(await page.request.get(url)).status()));assert.equal(textChecks.length,9);assert(textChecks.every(s=>s===200));
  result.checks.push('二十三处对照图和九份口播时间索引均可访问');
  await page.setViewportSize({width:390,height:844});await page.goto('http://127.0.0.1:18744/sample/semantic/'+encodeURIComponent('规则提炼审阅.html')+'?rev=1');await page.waitForSelector('#scenario-result strong');
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);await page.screenshot({path:path.join(out,'规则提炼手机宽度.png')});result.checks.push('提炼报告在390像素宽度无整页横向溢出');
  assert.equal(result.errors.length,0);result.status='passed';
 }finally{await browser.close();fs.writeFileSync(path.join(out,'语义候选与报告检查.json'),JSON.stringify(result,null,2))}
 console.log(JSON.stringify(result));
})().catch(e=>{console.error(e);process.exit(1)});

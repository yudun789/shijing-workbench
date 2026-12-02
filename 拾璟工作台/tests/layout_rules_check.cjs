const assert=require('assert/strict'),fs=require('fs'),path=require('path');
const {chromium}=require('C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const out=path.resolve(__dirname,'../核验记录');
(async()=>{
 const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 const result={checked_at:new Date().toISOString(),errors:[],checks:[]};
 try{
  const page=await browser.newPage({viewport:{width:1500,height:1050}});page.on('pageerror',e=>result.errors.push(e.message));
  await page.goto('http://127.0.0.1:18744/?rev=0.4#layout-rules');await page.waitForSelector('.rule-row');
  assert.equal(await page.locator('#rule-kind').inputValue(),'layout');assert.equal(await page.locator('.rule-row').count(),10);
  await page.locator('.rule-row').first().click();await page.waitForSelector('.document-evidence');
  assert.equal(await page.locator('.document-evidence a').getAttribute('href'),'https://sspai.com/post/51188');
  assert.equal(await page.locator('#rule-layout-binding').evaluate(e=>e.hidden),true);assert.equal(await page.locator('#body-tuning').evaluate(e=>e.hidden),true);
  const state=await (await page.request.get('http://127.0.0.1:18744/api/state')).json();const layouts=state.rules.filter(r=>(r.origin||'').startsWith('layout-review:'));
  assert.equal(layouts.length,10);assert(layouts.every(r=>r.evidence.length===0&&r.document_sources[0].url==='https://sspai.com/post/51188'&&r.execution_status==='not_implemented'));
  assert.equal(state.rules.filter(r=>r.knowledge_status==='user_confirmed').length,2);
  result.checks.push('十条正文排版建议在规则库独立分类，保留真实文章出处，不虚构视频时间；两条既有用户明确规则保留');
  await page.screenshot({path:path.join(out,'正文排版规则库.png')});
  await page.locator('#layout-nav').click();await page.waitForSelector('article');assert.equal(await page.locator('article').count(),10);
  assert((await page.locator('.boundaries').textContent()).includes('当前标题样式固定'));
  await page.evaluate(()=>document.fonts.ready);await page.screenshot({path:path.join(out,'正文排版规则审阅.png')});
  const catalog=await (await page.request.get('http://127.0.0.1:18744/sample/layout/'+encodeURIComponent('通用正文排版规则_v1.json'))).json();
  assert.equal(catalog.rules.find(r=>r.id==='P06').parameters.hierarchy_limit_is_hard,false);
  assert.equal(catalog.rules.find(r=>r.id==='P08').parameters.ratio_is_hard,false);
  assert.equal(catalog.rules.find(r=>r.id==='P02').parameters.title_style_mutation_allowed,false);
  assert.equal(catalog.rules.find(r=>r.id==='P10').parameters.subtitle_and_body_rules_are_separate,true);
  result.checks.push('文章摘要与课程适配分开；层级和行距为软建议，标题固定及字幕独立的约束保留');
  await page.setViewportSize({width:390,height:844});await page.screenshot({path:path.join(out,'正文排版规则手机宽度.png')});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  assert.equal(result.errors.length,0);result.checks.push('桌面及390像素页面检查通过，无浏览器脚本错误');result.status='passed';
 }finally{await browser.close();fs.writeFileSync(path.join(out,'正文排版规则检查.json'),JSON.stringify(result,null,2))}
 console.log(JSON.stringify(result));
})().catch(e=>{console.error(e);process.exit(1)});

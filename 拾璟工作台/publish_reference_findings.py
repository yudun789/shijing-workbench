"""Publish assistant-reviewed findings with traceable evidence, never auto-confirm."""
from pathlib import Path
import json
import html
import sqlite3
import urllib.request
from urllib.parse import quote

ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/'拾璟数据';OUT=DATA/'semantic'


def clock(sec):
    sec=int(sec);return f'{sec//60:02d}:{sec%60:02d}'


def sample(path):
    return '/sample/'+quote(str(path).replace('\\','/'),safe='/')


def post(path,payload):
    data=json.dumps(payload,ensure_ascii=False).encode('utf-8')
    return json.load(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:18744'+path,data=data,headers={'Content-Type':'application/json'})))


def main():
    progress=json.loads((OUT/'语义准备状态.json').read_text(encoding='utf-8'))
    assert progress['status']=='complete' and progress['aligned_chunks']==78
    findings=json.loads((Path(__file__).parent/'参考提炼/通用画面决策候选_v1.json').read_text(encoding='utf-8'))
    cases=json.loads((OUT/'案例证据索引.json').read_text(encoding='utf-8'))
    case_map={c['id']:c for c in cases}
    state=json.load(urllib.request.urlopen('http://127.0.0.1:18744/api/state'))
    assert len(state['sources'])==9 and all(not s['file_changed'] for s in state['sources'])
    sources={s['id']:s for s in state['sources']}
    for case in cases:
        transcription=json.loads((OUT/case['source_id']/'transcript.json').read_text(encoding='utf-8'))
        words=[w for w in transcription['words'] if case['start']<=(w['start']+w['end'])/2<case['end']]
        english=case['source_name'] in {'批量课5.mp4','批量课6.mp4'}
        case['machine_transcript']=(' ' if english else '').join(w['text'] for w in words)
        case['reviewed']=True
        case['reviewed_views']=['前中后对照']+(['重点一秒连续序列'] if case['id'] in {'C03','C05','C07'} else [])
        case['entire_excerpt_watched_frame_by_frame']=False
        case['matched_rules']=[r['id'] for r in findings['rules'] if case['id'] in r['evidence']]
        assert case['start']>=0 and case['end']<=sources[case['source_id']]['duration']
    for rule in findings['rules']:
        origin='semantic-review:v1:'+rule['id']
        existing=next((r for r in state['rules'] if r['origin']==origin),None)
        user_confirmed=rule.get('knowledge_status')=='user_confirmed'
        status_note='本条由用户本轮明确提出，业务规则已确认；自动执行尚未接入，不需要再次确认规则含义。' if user_confirmed else '本条为助手对照归纳的语义候选，尚未由用户确认。'
        condition='适用条件：\n'+'\n'.join('· '+s for s in rule['when'])+'\n\n选择/动作：'+rule['decision']+'\n\n例外：\n'+'\n'.join('· '+s for s in rule['exceptions'])+'\n\n时机：'+rule['timing']+'\n\n参考观察：'+rule['observed']+'\n\n判断把握：'+rule['confidence']+'\n\n参考依据的范围：'+rule.get('evidence_note','见上述观察与来源区间。')+'\n\n'+status_note+'版式编辑器中的初始字号/字数为测试默认值，非从参考自动测得；动态条件尚未接入自动执行。'
        if not existing:
            stored=post('/api/rules',{'title':rule['id']+' '+rule['title'],'status':'pending','scope':'general','scope_key':'','content_type':rule['content_type'],'condition':condition,'action':{'mode':rule['mode'],'text_box':None,'font_size':44,'max_chars':20},'evidence':[case_map[cid]['evidence_id'] for cid in rule['evidence']],'origin':origin})
        else:
            stored=existing  # Preserve every user edit, confirmation and disabled state.
        rule['library_id']=stored['id'];rule['library_status']=stored['status'];rule['library_version']=stored['version']
    report={**findings,'coverage':{'source_count':9,'source_duration_seconds':sum(s['duration'] for s in sources.values()),'structure_samples':sum(s['analysis']['sample_count'] for s in sources.values()),'asr_chunks':78,'aligned_chunks':78,'continuous_cases':18,'frame_sequence_review_cases':['C03','C05','C07'],'frame_by_frame_review_of_all_sources':False,'method':'九条时间索引＋全片本地口播识别/对齐＋十八处前中后对照，其中三处进一步看一秒连续序列；机器转写未做全文校订','general_learning_complete':False},'cases':cases,'sources':[{'name':s['name'],'id':s['id'],'duration':s['duration'],'source_fingerprint':s['fingerprint']} for s in sources.values()],'paid_api_calls':0,'raw_media_uploaded':False}
    report['coverage']['continuous_cases']=len(cases)
    report['coverage']['method']='九条全片时间索引、本地识别/对齐、前中后对照及重点一秒序列；本轮补充五处开场姓名条，区分用户规则与参考可证范围。'
    annotations={}
    annotation_path=OUT/'policy_annotations.json'
    if annotation_path.exists():annotations=json.loads(annotation_path.read_text(encoding='utf-8'))
    for rule in report['rules']:
        metadata={key:rule[key] for key in ['knowledge_status','execution_status','rule_origin','user_request','evidence_note'] if key in rule}
        metadata.setdefault('knowledge_status','pending_user_review');metadata.setdefault('execution_status','not_implemented');metadata.setdefault('rule_origin','assistant_inference')
        if annotations.get('semantic-review:v1:'+rule['id'],{}).get('planning_support')=='compiled_trial':metadata['execution_status']='trial_planning_only'
        annotations['semantic-review:v1:'+rule['id']]={**annotations.get('semantic-review:v1:'+rule['id'],{}),**metadata}
        rule['library_knowledge_status']=metadata['knowledge_status']
    report['knowledge_status_summary']={'assistant_candidates':sum(r.get('knowledge_status')!='user_confirmed' for r in report['rules']),'user_confirmed_rules':sum(r.get('knowledge_status')=='user_confirmed' for r in report['rules']),'runtime_execution':'trial_planning_only' if any(v.get('planning_support')=='compiled_trial' for v in annotations.values()) else 'not_implemented'}
    temp=annotation_path.with_suffix('.json.tmp');temp.write_text(json.dumps(annotations,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(annotation_path)
    (OUT/'通用画面决策提炼_v1.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (OUT/'案例证据索引.json').write_text(json.dumps(cases,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    # Rebuild readable English windows without changing raw ASR/alignment outputs.
    for source in sources.values():
        transcript=json.loads((OUT/source['id']/'transcript.json').read_text(encoding='utf-8'));joiner=' ' if source['name'] in {'批量课5.mp4','批量课6.mp4'} else ''
        lines=[f'[{clock(start)}—{clock(min(start+15,source["duration"]))}] '+joiner.join(w['text'] for w in transcript['words'] if start<=(w['start']+w['end'])/2<start+15) for start in range(0,int(source['duration'])+1,15)]
        (OUT/(Path(source['name']).stem+'_按时间阅读.txt')).write_text('\n'.join(lines),encoding='utf-8')
    e=html.escape
    rule_sections=[]
    for r in report['rules']:
        label='用户已明确 · 待接入执行' if r.get('knowledge_status')=='user_confirmed' else '候选 · 未自动生效'
        evidence_note='<p class="notice"><b>来源范围：</b>'+e(r['evidence_note'])+'</p>' if r.get('evidence_note') else ''
        links=''.join(f'<a href="#case-{cid}">{cid} · {e(case_map[cid]["source_name"])} {clock(case_map[cid]["start"])}—{clock(case_map[cid]["end"])}</a>' for cid in r['evidence'])
        rule_sections.append(f'<article id="{r["id"]}"><div class="rule-head"><span>{r["id"]} / {e(r["kind"])}</span><span class="pending">{e(label)}</span></div><h2>{e(r["title"])}</h2><ul>'+''.join('<li>'+e(x)+'</li>' for x in r['when'])+f'</ul><p class="decision">{e(r["decision"])}</p>{evidence_note}<p><b>何时出现/退出：</b>{e(r["timing"])}</p><details><summary>例外与判断依据</summary><ul>'+''.join('<li>'+e(x)+'</li>' for x in r['exceptions'])+f'</ul><p><b>实际观察：</b>{e(r["observed"])}</p><p><b>把握程度：</b>{e(r["confidence"])}</p></details><div class="evidence-links">{links}</div></article>')
    case_sections=[]
    for c in cases:
        case_sections.append(f'<details class="case" id="case-{c["id"]}"><summary><b>{c["id"]} {e(c["source_name"])}</b> <span>{clock(c["start"])}—{clock(c["end"])}</span>　{e(c["purpose"])}</summary><div class="case-body"><p>关联：{e("、".join(c["matched_rules"]))}</p><img class="comparison" loading="lazy" src="{sample(Path(c["clip"]).parent/"comparison.jpg")}" alt="切换前中后对照"><div class="media-row"><div><video controls preload="none" src="{sample(c["clip"])}"></video><p class="muted">原声连续代理片段，时间相对本段从零开始。原片区间见上方。</p></div><div><p><a href="/media/{c["source_id"]}#t={c["start"]},{c["end"]}" target="_blank">打开原视频对应位置</a></p><p><a href="{sample(c["sequence"])}" target="_blank">查看重点一秒序列</a></p><details><summary>查看机器识别口播</summary><p class="transcript">{e(c["machine_transcript"])}</p><p class="muted">仅辅助定位，未逐字校订，以视频原声为准。</p></details></div></div></div></details>')
    nav=''.join(f'<a href="#{r["id"]}">{r["id"]} {e(r["title"])}</a>' for r in report['rules'])
    source_rows=''.join(f'<tr><td>{e(s["name"])}</td><td>{clock(s["duration"])}</td><td><a target="_blank" href="{sample("semantic/"+Path(s["name"]).stem+"_按时间阅读.txt")}">口播时间索引</a></td></tr>' for s in report['sources'])
    style='''@font-face{font-family:Course;src:url('/font.ttf')}*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;color:#203f50;background:#eef3f5;font:15px/1.8 Course,'Microsoft YaHei',sans-serif}header{background:#16455a;color:white;padding:20px 32px;display:flex;justify-content:space-between;align-items:center}header a{color:#d4ecf6}.layout{display:grid;grid-template-columns:250px minmax(0,1fr);max-width:1600px;margin:auto}nav{padding:28px 18px;position:sticky;top:0;height:100vh;overflow:auto}nav a{display:block;margin:0 0 12px;color:#376c84;font-size:13px;text-decoration:none}main{background:#fff;padding:38px 48px;min-width:0}h1{font-size:30px;line-height:1.5;margin:0 0 12px}h2{font-size:22px;line-height:1.5;margin:14px 0}h3{font-size:19px}p{margin:10px 0}a{color:#176f8b;text-underline-offset:3px}.intro{max-width:1000px;color:#587583}.notice{background:#eaf3f7;border-left:3px solid #3a8ba6;padding:16px 20px;margin:22px 0}.notice p{font-size:13px}.decision-table,table{width:100%;border-collapse:collapse;margin:22px 0;font-size:14px}td,th{text-align:left;padding:14px 12px;border-bottom:1px solid #dbe6eb;vertical-align:top}th{font-weight:650;background:#edf4f7}article{padding:30px 0;border-top:1px solid #cbdce4;scroll-margin-top:20px}.rule-head{display:flex;justify-content:space-between;font-size:12px;color:#658390}.pending{color:#94631c;background:#fff2da;padding:2px 9px;border-radius:3px}.decision{font-size:17px;color:#0f617b;background:#edf6f9;padding:17px 20px}.evidence-links{display:flex;flex-wrap:wrap;gap:8px 18px;margin:18px 0 0;font-size:12px}.case{border-top:1px solid #d6e3e9;padding:16px 0;scroll-margin-top:18px}summary{cursor:pointer;color:#2a566c}.case summary span{font-size:12px;color:#728a97}.case-body{padding-top:16px}.comparison{display:block;width:100%;height:auto;margin:14px 0}.media-row{display:grid;grid-template-columns:1fr 1fr;gap:25px}video{width:100%;background:#163d50}.muted{font-size:12px;color:#718b99}.transcript{font-size:13px;max-height:350px;overflow:auto;white-space:pre-wrap}.foot{border-top:1px solid #ccdde5;padding-top:22px;margin-top:30px;font-size:13px;color:#6b8490}li{margin-bottom:6px}.scenario{border:1px solid #c6dce6;padding:20px;margin:25px 0}select{font:inherit;max-width:100%;padding:9px;border:1px solid #b6cdd8;background:white;color:#244b60}#scenario-result{margin-top:12px}.scenario strong{color:#106b82}@media(max-width:900px){.layout{grid-template-columns:1fr}nav{position:static;height:auto;display:flex;flex-wrap:wrap;gap:8px;padding:18px}nav a{margin:0;background:#e4eef3;padding:5px 8px}main{padding:25px 20px}.media-row{grid-template-columns:1fr}h1{font-size:25px}header{padding:16px 20px;font-size:13px}.decision-table{font-size:12px}.rule-head{gap:10px}}@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}'''
    scenarios=[{'name':'短定义，板内能读清，无需看复杂关系','result':'人物＋侧板','reason':'讲师解释为主，辅助信息在侧板足够清楚。','rules':['G01','G08'],'cases':['C03','C05']},{'name':'同样是定义，但要看多个概念的关系','result':'全屏内容','reason':'判断依据是关系阅读任务，而不是“定义”这个标签。','rules':['G02','G08'],'cases':['C04']},{'name':'总结，需要并排比较三种运动','result':'全屏内容','reason':'总结有同时比较任务，不能因为是总结就固定回侧板。','rules':['G02','G08'],'cases':['C07']},{'name':'单幅辅助结构图，侧板仍能看清','result':'可继续侧板','reason':'存在图并不自动触发全屏。','rules':['G01'],'cases':['C15']},{'name':'操作近景或场景本身需要被观看','result':'演示占主画面','reason':'视觉素材承担学习任务，即使字少也可以全屏。','rules':['G03'],'cases':['C13','C01']},{'name':'流程尚未讲完，口播换了一句','result':'保持当前内容主画面','reason':'同一视觉任务继续进行，以局部推进代替无必要的切换。','rules':['G04','G06'],'cases':['C06']},{'name':'图解结束，讲师转为解释或直接建议','result':'回人物或人物＋侧板','reason':'旧图已不再必要，按新讲述是否需要辅助信息选择。','rules':['G05'],'cases':['C08','C11','C16']}]
    scenarios.extend([{'name':'正文开场，讲师首次正式出镜且姓名已提供','result':'讲师＋人名条','reason':'按用户明确的通用默认规则建立讲师身份；具体样式服从项目。','rules':['G10'],'cases':['C19','C20','C21','C22','C23']},{'name':'讲师跳帧已定位，附近有完整且相关的全屏知识点','result':'在语义边界切全屏，覆盖异常区间','reason':'按用户新增规则演示处理条件；参考仅说明切换方法，不能证明参考原素材存在跳帧。需保证小窗也不露出异常画面。','rules':['G11'],'cases':['C05','C06','C13']}])
    scenario_options=''.join(f'<option value="{i}">{e(x["name"])}</option>' for i,x in enumerate(scenarios))
    page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>拾璟 · 侧板与全屏条件提炼 v1</title><style>'+style+'</style><header><b>拾璟 / 通用规则提炼</b><a href="/?rev=0.2#rules">返回工作台规则库</a></header><div class="layout"><nav>'+nav+'<a href="#cases">十八处来源证据</a><a href="#coverage">学习范围与边界</a></nav><main><h1>何时用侧板，何时切全屏</h1><p class="intro">先判断这一段要求观众听讲师、看辅助信息、比较关系，还是观看演示。内容类型、字数和是否出现人物，都不能单独决定画面。</p><div class="notice"><b>已自行提炼九条通用候选，并写入规则库。</b><p>这是助手结合实际参考做出的对照归纳，尚未由你确认，也不是软件已具备自动视觉语义学习。当前项目样片、人工修改与固定标题要求继续按原优先级生效。</p></div><table class="decision-table"><tr><th>当前任务</th><th>画面选择</th><th>关键检查</th></tr><tr><td>听讲师解释，少量信息辅助</td><td>人物＋侧板</td><td>侧板是否清楚，是否无需同时比较复杂关系</td></tr><tr><td>看关系、表格、对照、过程或细节</td><td>内容主导的全屏</td><td>给关联元素足够空间；可按风格保留小窗人物</td></tr><tr><td>观看操作或视觉演示本身</td><td>演示占主画面</td><td>看动作/场景的任务，不能只按文字多少判断</td></tr><tr><td>当前视觉任务还未完成</td><td>保持当前内容画面</td><td>逐步出现或强调；不按固定秒数或换句切画面</td></tr><tr><td>视觉解释完成，回到讲师承接</td><td>人物或人物＋侧板</td><td>确认后续语句已不依赖旧图</td></tr></table><div class="scenario"><h3>用具体情况核对候选条件</h3><select id="scenario" aria-label="选择核对场景">'+scenario_options+'</select><div id="scenario-result"></div><p class="muted">这是已归纳案例的条件演示，尚不自动分析新课程。不是将未确认候选直接应用到制作。</p></div>'+''.join(rule_sections)+'<section id="cases"><h2>十八处来源证据</h2><p class="muted">点开每条可查看前中后对照及连续原声片段。两秒索引和一秒序列是分析线索，精确切点仍需结合原片；转写只辅助定位。</p>'+''.join(case_sections)+'</section><section id="coverage"><h2>学习范围与边界</h2><p>九条参考共约 '+clock(report['coverage']['source_duration_seconds'])+'；已有全片两秒采样共2217张，本轮新增全片78个本地识别与对齐区间。</p><p>助手查看九条全片时间索引，核对十八处前中后画面与对应口播，其中C03、C05、C07进一步查看一秒连续序列；已保存十八段原声代理供回看。本轮没有逐帧通看全部原片，机器识别也未做全文人工校订。</p><p>观察到的画面安排与助手推导的使用条件分别写在规则中。不同风格可能有例外；本轮不宣称全部通用规则学习完成，不设未经实测的字数、切换频率或转场时长阈值。</p><table><tr><th>参考</th><th>时长</th><th>记录</th></tr>'+source_rows+'</table><h3>执行补充</h3>'+''.join('<p><b>'+e(x['origin'])+'：</b>'+e(x['text'])+'</p>' for x in report['execution_supplements'])+'</section><div class="foot">2026-10-29 · 候选v1 · 原视频留在本地 · 本轮无付费调用。下一步可据这些条件验证自动分镜，动态条件执行与新课程语义识别仍需开发。</div></main></div>'
    script = "function show(){\n const x=scenarios[Number(document.getElementById('scenario').value)];\n const container=document.getElementById('scenario-result');container.replaceChildren();\n const strong=document.createElement('strong');strong.textContent=x.result;container.append(strong);\n const explanation=document.createElement('p');explanation.textContent=x.reason;container.append(explanation);\n const links=document.createElement('p');\n for(const id of [...x.rules,...x.cases]){const a=document.createElement('a');a.href='#'+(id.startsWith('C')?'case-':'')+id;a.textContent=id;links.append(a,document.createTextNode('\u3000'));}\n container.append(links);\n}\n document.getElementById('scenario').onchange=show;show();\n document.addEventListener('click',event=>{const a=event.target.closest('a');if(a&&a.hash.startsWith('#case-')){const target=document.getElementById(a.hash.slice(1));if(target)target.open=true;}});"
    page += '<script>const scenarios='+json.dumps(scenarios,ensure_ascii=False).replace('</','<\\/')+';'+script+'</script></html>'
    page=page.replace('已自行提炼九条通用候选，并写入规则库。','已整理11条通用规则：9条助手候选＋2条用户已明确规则。')
    page=page.replace('这是助手结合实际参考做出的对照归纳，尚未由你确认，也不是软件已具备自动视觉语义学习。','G10、G11来自你本轮明确要求，业务规则已确认；其余九条为助手归纳候选。业务确认与功能实现分别记录，自动语义识别和动态条件执行仍待接入。')
    page=page.replace('十八处来源证据',str(len(cases))+'处来源证据').replace('十八处前中后画面',str(len(cases))+'处前中后画面').replace('十八段原声代理',str(len(cases))+'段原声代理')
    page=page.replace('其中C03、C05、C07进一步查看一秒连续序列','其中C03、C05、C07进一步查看一秒连续序列；本轮另核对C19—C23的开场姓名条')
    page=page.replace('候选v1','通用规则v1.1').replace('?rev=0.2#rules','?rev=0.3#rules')
    page=page.replace('通用规则v1.1','通用规则v'+findings['version'])
    page=page.replace('</h1>','</h1><p class="notice">已新增<a href="/decisions.html?rev=0.2">条件判定与应用试验</a>：可运行结构化条件与文字测量。自由文字语义、精确动态入点和正式视频仍未自动完成。</p>',1)
    (OUT/'规则提炼审阅.html').write_text(page,encoding='utf-8')
    md=['# 通用画面决策条件提炼 v1.1','', '状态：G01—G09为助手候选；G10/G11为用户明确新增规则，业务已确认，执行待接入。', '', '依据：九条时间索引、全片本地识别/对齐、十八处前中后对照及三处重点逐秒序列。非逐帧通看全部视频。','']
    md=[line.replace('十八处前中后对照',str(len(cases))+'处前中后对照') for line in md]
    for rule in report['rules']:
        md.extend(['## '+rule['id']+' '+rule['title'],'','业务状态：'+('用户已明确；执行待接入' if rule.get('knowledge_status')=='user_confirmed' else '助手候选待确认'),'','适用条件：'+'；'.join(rule['when']),'','选择：'+rule['decision'],'','例外：'+'；'.join(rule['exceptions']),'','时机：'+rule['timing'],'','观察：'+rule['observed'],'','来源范围：'+rule.get('evidence_note','参考观察与归纳见上文。'),'','来源：'+'；'.join(f"{cid} {case_map[cid]['source_name']} {clock(case_map[cid]['start'])}—{clock(case_map[cid]['end'])}" for cid in rule['evidence']),''])
    (OUT/'通用画面决策条件提炼_v1.md').write_text('\n'.join(md),encoding='utf-8')
    print(json.dumps({'semantic_rules':len(report['rules']),'cases':len(cases),'report':str(OUT/'规则提炼审阅.html'),'knowledge_status':report['knowledge_status_summary']},ensure_ascii=False))


if __name__=='__main__':main()

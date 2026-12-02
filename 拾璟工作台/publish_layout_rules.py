"""Store article provenance and publish project-specific layout policy proposals."""
from pathlib import Path
import json
import html
import sys
import urllib.request

ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/'拾璟数据';OUT=DATA/'layout'
CATALOG=Path(__file__).parent/'参考提炼/通用正文排版规则_v1.json'


def main():
    catalog=json.loads(CATALOG.read_text(encoding='utf-8'));source=catalog['source']
    OUT.mkdir(parents=True,exist_ok=True)
    annotation_path=DATA/'semantic/policy_annotations.json'
    annotations=json.loads(annotation_path.read_text(encoding='utf-8')) if annotation_path.exists() else {}
    for rule in catalog['rules']:
        origin='layout-review:v1:'+rule['id']
        if rule.get('source_type')=='explicit_user_requirement':
            annotations.setdefault(origin,{'rule_family':'layout','rule_origin':'explicit_user_requirement','knowledge_status':'user_confirmed','execution_status':rule.get('execution_status','implemented_font_role_guard'),'policy_only':True,'instruction_sources':rule.get('instruction_sources',[{'quote':'项目中用的文字大小，严格按照项目样片中，对应层级的文字大小。','date':'2026-10-30','speaker':'user'}])})
            continue
        if origin in annotations:continue
        annotations[origin]={'rule_family':'layout','rule_origin':'article_adaptation','knowledge_status':'pending_user_review','execution_status':'not_implemented','document_sources':[{'id':source['id'],'title':source['title'],'url':source['url'],'section':rule['source_section'],'author_display':source['author_display'],'published':source['published'],'read_on':source['read_on']}],'article_principle_and_project_adaptation_are_separate':True}
    temp=annotation_path.with_suffix('.json.tmp');temp.write_text(json.dumps(annotations,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(annotation_path)
    if '--register' in sys.argv:
        print(json.dumps({'registered_article_rules':len(catalog['rules']),'video_evidence_created':False}));return
    base='http://127.0.0.1:18744'
    state=json.load(urllib.request.urlopen(base+'/api/state'))
    for rule in catalog['rules']:
        origin='layout-review:v1:'+rule['id'];existing=next((r for r in state['rules'] if r['origin']==origin),None)
        condition='适用：'+rule['when']+'\n\n课程适配：'+rule['course_adaptation']+'\n\n检查：\n'+'\n'.join('· '+x for x in rule['checks'])+'\n\n例外/边界：\n'+'\n'.join('· '+x for x in rule['exceptions'])+'\n\n这些是文章原则结合既有课程需求的适配建议，不是原文逐条规定，也尚未接入自动排版。当前标题固定，SRT与正文分别处理。'
        if rule.get('source_type')=='explicit_user_requirement':
            condition=condition.rsplit('\n\n',1)[0]+'\n\n本条为用户明确补充，非文章来源。'+rule.get('execution_note','已接入对应层级字号检查。')+'当前标题固定，SRT与正文分别处理。'
        if not existing:
            body={'title':rule['id']+' '+rule['title'],'status':'confirmed' if rule.get('source_type')=='explicit_user_requirement' else 'pending','scope':'general','scope_key':'','content_type':'other','condition':condition,'action':{'mode':'unknown','text_box':None,'font_size':44,'max_chars':20},'evidence':[],'origin':origin}
            request=urllib.request.Request(base+'/api/rules',data=json.dumps(body,ensure_ascii=False).encode('utf-8'),headers={'Content-Type':'application/json'})
            existing=json.load(urllib.request.urlopen(request))
        rule['library_id']=existing['id'];rule['library_version']=existing['version'];rule['library_status']=existing['status']
    (OUT/'通用正文排版规则_v1.json').write_text(json.dumps(catalog,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    e=html.escape
    sections=[]
    for rule in catalog['rules']:
        user_rule=rule.get('source_type')=='explicit_user_requirement'
        meta='用户明确要求 · '+rule.get('execution_note','已接入对应层级字号检查') if user_rule else '正文排版规则 · 执行效果待项目审核'
        ref='本条来源：用户明确补充；不归因于文章。' if user_rule else '文章关联概念：'+e(rule['source_section'])+'。课程条件与检查方式为项目适配。'
        sections.append(f'<article id="{rule["id"]}"><div class="meta">{rule["id"]} · {meta}</div><h2>{e(rule["title"])}</h2><p class="use">适用：{e(rule["when"])}</p><p class="adaptation">{e(rule["course_adaptation"])}</p><details open><summary>课程检查方式</summary><ul>'+''.join('<li>'+e(x)+'</li>' for x in rule['checks'])+'</ul></details><details><summary>例外与适用边界</summary><ul>'+''.join('<li>'+e(x)+'</li>' for x in rule['exceptions'])+f'</ul></details><p class="ref">{ref}</p></article>')
    nav=''.join(f'<a href="#{r["id"]}">{r["id"]} {e(r["title"])}</a>' for r in catalog['rules'])
    css="""@font-face{font-family:Course;src:url('/font.ttf')}*{box-sizing:border-box}body{margin:0;background:#edf3f5;color:#234558;font:15px/1.85 Course,'Microsoft YaHei',sans-serif}header{padding:20px 30px;background:#16455a;color:white;display:flex;justify-content:space-between;gap:20px}header a{color:#d7eef7}.page{display:grid;grid-template-columns:255px minmax(0,1fr);max-width:1600px;margin:auto}nav{position:sticky;top:0;height:100vh;overflow:auto;padding:27px 19px}nav a{display:block;margin-bottom:15px;font-size:13px;color:#386f85;text-decoration:none}main{min-width:0;background:white;padding:35px 48px 65px}h1{font-size:29px;line-height:1.5;margin:0 0 14px}h2{font-size:22px;line-height:1.5;margin:10px 0}h3{font-size:17px}p{margin:12px 0}a{color:#166d87;text-underline-offset:3px}.source{padding:18px 22px;background:#eaf3f7;border-left:3px solid #3a8fa6;margin:24px 0}.source p{font-size:13px}.caption,.ref,.meta{font-size:12px;color:#6a8794}.boundaries{padding:20px 24px;border:1px solid #bed4df;margin:24px 0}.boundaries p{font-size:14px}article{padding:30px 0;border-top:1px solid #d2e1e7;scroll-margin-top:20px}.adaptation{font-size:17px;background:#f0f7fa;padding:15px 20px;color:#1d617c}.use{font-size:13px;color:#69848f}summary{cursor:pointer;color:#315e74}li{margin-bottom:7px}.ref{margin-top:18px}.foot{padding-top:24px;border-top:1px solid #c9dbe4;margin-top:25px;font-size:13px;color:#648392}table{width:100%;border-collapse:collapse;font-size:14px;margin-top:20px}th,td{border-bottom:1px solid #d6e3e9;text-align:left;padding:13px;vertical-align:top}th{background:#eaf3f7}@media(max-width:900px){.page{grid-template-columns:1fr}nav{position:static;height:auto;display:flex;flex-wrap:wrap;gap:8px}nav a{margin:0;background:#e2edf2;padding:5px 9px}main{padding:25px 20px}h1{font-size:24px}header{padding:16px 20px;font-size:13px}table{font-size:12px;table-layout:fixed}th,td{padding:9px;overflow-wrap:anywhere}}"""
    introduction='从指定文章提取原则，再结合侧板、全屏与已有制作要求，形成P01—P10十条正文排版规则；P11起为用户另行明确补充的要求。'
    page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>拾璟 · 通用正文排版规则 v1</title><style>'+css+'</style><header><b>拾璟 / 通用正文排版规则</b><a href="/?rev=0.4#layout-rules">返回规则库</a></header><div class="page"><nav>'+nav+'</nav><main><h1>让正文结构清楚、阅读自然</h1><p>'+introduction+'</p><section class="source"><b>文章摘要与出处</b><p>'+e(source['summary'])+'</p><p>'+e(source['numeric_advice'])+'</p><p><a href="'+e(source['url'])+'" target="_blank" rel="noopener noreferrer">'+e(source['title'])+'</a> · 少数派 · '+e(source['published'])+'</p><p class="caption">'+e(source['author_display'])+'。阅读日期：'+e(source['read_on'])+'。仅保留简要摘要与来源，不复制文章全文或配图。</p></section><section class="boundaries"><h3>课程中的执行边界</h3><p>以下条件和检查方式为本项目适配，区别于上面的文章摘要。原文经验数值作为软建议使用。</p><table><tr><th>保留的要求</th><th>怎样处理</th></tr><tr><td>当前标题样式固定</td><td>自动排版主要处理正文；标题字体、大小、颜色、底形、位置和边距沿用既有基准。</td></tr><tr><td>风格统一，正文灵活</td><td>统一角色样式、版心与对齐线；分类、比较、流程和图解可采用不同内容结构。</td></tr><tr><td>数值只是起点</td><td>层级与行距的建议值需按底板、字体和阅读效果复核，不成为通用硬阈值。</td></tr><tr><td>字幕另有规则</td><td>十五字和无空格等要求继续约束SRT；侧板/全屏正文按要点及内容区域处理。</td></tr></table><p>人工明确修改 ＞ 项目样片 ＞ 风格/课程规则 ＞ 通用规则。正文越框仍必须处理。</p></section>'+''.join(sections)+'<div class="foot">规则已入库。项目制作工作台按对应层级应用用户确认的字号，保留人工审核与安全框检查。入库和自动检查不代表具体画面效果已通过验收。</div></main></div></html>'
    (OUT/'排版规则审阅.html').write_text(page,encoding='utf-8')
    md=['# 通用正文排版规则 v1','',source['summary'],'',source['numeric_advice'],'','来源：['+source['title']+']('+source['url']+')；'+source['author_display']+'。','',catalog['provenance_note'],'',catalog['scope'],'',catalog['priority'],'']
    for rule in catalog['rules']:
        md.extend(['## '+rule['id']+' '+rule['title'],'','适用：'+rule['when'],'','课程适配：'+rule['course_adaptation'],'','检查：']+['- '+x for x in rule['checks']]+['','边界：']+['- '+x for x in rule['exceptions']]+[''])
    (OUT/'通用正文排版规则_v1.md').write_text('\n'.join(md),encoding='utf-8')
    print(json.dumps({'layout_rules':len(catalog['rules']),'source_url':source['url'],'video_evidence_created':False,'review':str(OUT/'排版规则审阅.html')},ensure_ascii=False))


if __name__=='__main__':main()

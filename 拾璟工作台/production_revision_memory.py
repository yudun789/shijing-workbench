"""Reusable production rules distilled from local revision records."""

import os

from atomic_json import read


FIELDS=('issue','cause','change','next_check')
RULE_FIELDS=('rule','applies_when')

def checked_learning(value,required=False,require_rule=False):
    if value is None and not required:
        return []
    if not isinstance(value,list) or len(value)>50 or required and not value:
        raise ValueError('请逐项记录问题、原因、实际修改和可复用制作规则')
    rows=[]
    for item in value:
        fields=FIELDS+(RULE_FIELDS if require_rule else ())
        if not isinstance(item,dict) or any(not isinstance(item.get(key),str)
                or not item[key].strip() or len(item[key])>1000 for key in fields):
            raise ValueError('每项复盘须填写 issue、cause、change、next_check；新返工还须填写 rule、applies_when')
        row={key:item[key].strip() for key in FIELDS}
        for key in RULE_FIELDS:
            if isinstance(item.get(key),str) and item[key].strip():
                row[key]=item[key].strip()[:1000]
        rows.append(row)
    return rows


def clean(value):
    return str(value or '').replace('\r',' ').replace('\n',' ').replace('`','＇').replace('|','／').strip()[:1000]


def project_checks(project):
    rows=list(project.get('production_learning',[]))
    for lesson in project.get('lessons',[]):
        for revision in lesson.get('premiere_revisions',[]):
            if revision.get('status')=='published':
                rows.extend(revision.get('learning',[]))
    return list(dict.fromkeys((clean(row['rule']),clean(row['applies_when']),clean(row.get('next_check')))
                              for row in rows if row.get('rule') and row.get('applies_when')))


def markdown(store,project=None):
    from production_common_rules import approved_baseline
    report=approved_baseline(store.directory) or {}
    lines=['# 拾璟工作台制作规则与复核点','',
           '这里保留跨课可复用的规则和检查方法。具体课节的意见、修改过程、版本与失败记录仍由本机工作台保存，不作为下次制作指令。执行时按安全要求、当次用户意见、当前项目规则、通用规则的顺序判断；项目样片提供风格参考。','',
           '## 工程交付要求','',
           '来源：工作区 AGENTS.md。保留讲师原片与可编辑图层，核对讲师粗剪、主合成、底板嵌套和课程标记。工程和新序列使用一致的 -Vn 后缀。','']
    lines.extend(['来源：用户明确的制作要求。按剪后口播顺序安排分镜和文字入场，核对当前原片抠像与导出音画同步。',''])
    projects=[project] if project is not None else (read(file) for file in sorted(store.directory.glob('*/project.json')))
    for item in projects:
        if item.get('purpose') or item.get('deleted_at'):
            continue
        entries=project_checks(item)
        if entries:
            lines.extend([f"## 项目复核点 · {clean(item.get('name'))}",'仅供本项目复核，跨项目采用需批准。',''])
            for rule,when,check in entries:
                lines.extend([f'### {rule}',f'- 适用范围：{when}',f'- 检查：{check}',''])
    lines.extend(['## 当前通用规则',''])
    if report.get('status')!='ready':
        lines.extend(('暂无已启用的通用规则；分析中的候选不能作为已确认规则执行。',''))
    for rule in report.get('active_rules',[]) if report.get('status')=='ready' else []:
        lines.extend((f"### {clean(rule.get('instruction'))}",
                      f"- 适用：{clean(rule.get('condition')) or '按实际内容判断'}",
                      f"- 例外：{clean(rule.get('exception')) or '未记录'}",
                      f"- 规则编号：{clean(rule.get('id'))}"))
        if rule.get('check'):
            lines.append(f"- 怎么检查　{clean(rule['check'])}")
        if rule.get('source'):
            lines.append(f"- 来源　{clean(rule['source'])}")
        lines.append('')
    return '\n'.join(lines).rstrip()+'\n'


def memory_path(store,project=None):
    return (store.folder(project['id']) if project is not None else store.directory)/'制作修改复盘.md'


def sync(store,project=None):
    path=memory_path(store,project)
    path.parent.mkdir(parents=True,exist_ok=True)
    from tempfile import NamedTemporaryFile
    with NamedTemporaryFile('w',dir=path.parent,encoding='utf-8',delete=False) as draft:
        draft.write(markdown(store,project))
    os.replace(draft.name,path)
    return path

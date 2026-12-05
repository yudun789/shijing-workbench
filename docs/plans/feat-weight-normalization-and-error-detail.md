# 实施计划（极简小单）：字重关键字规范化、提示词补清与单行中文校验原因透出

> 状态：**Harris 已于 2026-12-05 明确确认本小单，授权在干净分支 `feat/weight-normalization-and-error-detail` 由 Codex 一次执行全部代码与测试改动。**
> - **Codex 额度预检快照（派发前实测）**：5 小时窗口剩余 **55.0%**（重置 2026-12-05 14:05:53 PST，4 小时 1 分），每周窗口剩余 **46.0%**（重置 2026-12-11 00:01:21 PST，5 天 13 小时 57 分）；均远高于阈值（5 小时 20% / 每周 10%），结论：**可派发 Codex**。日志来源：`C:\Users\admin\.codex\sessions\2026\12\05\rollout-2026-12-05T09-29-38-01a24741-05bd-7323-8bd5-d8f872d24228.jsonl`（记录时间 `2026-12-05T17:38:48.990Z`）。
> - **测试基线**：`main` @ `9acbe84`，全量 **622 项（621 通过，1 项已批准跳过，0 失败）**。

---

## 1. 目标说明

解决 8-4 真课 `attempt-07` 通过配图锚点校验后，因模型输出 CSS 字重字符串 `"bold"` / `"normal"` 触发 `字重超出允许范围`，且队列把该单行中文原因吞成笼统兜底文案的问题：

1. **兼容标准字重关键字**（`production_layered_design.py`）：`checked_layer()` 规范化标准 CSS 字重关键字与纯数字字符串为 100–900 数值，非法关键字或越界数值仍抛 `ValueError('字重超出允许范围')`。
2. **提示词同步写清**（`production_storyboard_job.py`）：`PLAN` 提示词明确 `weight（100–900 数字，如 400/500/700）`。
3. **队列透出干净的单行中文校验原因**（`production_storyboard_job.py` + `web/production.js`）：`unknown` 分支遇到不含 `Traceback`、不含本机路径、不含异常类前缀的简短单行中文业务 `ValueError`（如「字重超出允许范围」）时，在白话说明中附带该具体原因；原始 traceback、多行异常、非业务异常或含路径的错误仍严格屏蔽，绝不暴露。

---

## 2. 改动文件路径

| 序号 | 操作 | 路径（相对 `shijing-workbench-git/`） | 改动要点 |
| --- | --- | --- | --- |
| 1 | MODIFY | `拾璟工作台/production_layered_design.py` | 新增 `FONT_WEIGHT_NAMES` 与 `checked_weight(value)`，将 `normal/regular`→400、`medium`→500、`semibold/demibold`→600、`bold`→700 等标准字重字符串及纯数字字符串规范化后走 `checked_number(..., '字重', 100, 900)`；越界或非法值仍抛 `ValueError('字重超出允许范围')`。 |
| 2 | MODIFY | `拾璟工作台/production_storyboard_job.py` | ① `PLAN` 提示词明确 `weight（100–900 数字，如 400/500/700）`；② `storyboard_failure_guidance()` 在 `unknown` 分支识别干净单行中文业务 `ValueError`（长度 ≤ 120、单行、含中文、无 `Traceback`/路径/异常类前缀），输出 `设计稿校验未通过：<原因>。请检查本课设计稿和任务设置后重试。`，其余未知错误仍输出通用白话提示。 |
| 3 | MODIFY | `拾璟工作台/web/production.js` | `storyboardFailureGuidance()` 同步透出干净单行中文业务校验原因（含对已有历史 `raw_error` 如「字重超出允许范围」的展示）；含 `Traceback`/路径/多行异常仍严格屏蔽。 |
| 4 | MODIFY | `拾璟工作台/web/production.html` | 更新 `production.js` 的 `?rev=` 缓存修订号。 |
| 5 | MODIFY | `拾璟工作台/tests/test_production_layered_design.py` | 新增 `checked_weight` / `checked_layer` 正反边界测试。 |
| 6 | MODIFY | `拾璟工作台/tests/test_production_storyboard_job.py` | 新增 `PLAN` 字重提示词测试、`storyboard_failure_guidance` 透出单行中文 `ValueError` 与屏蔽含路径/traceback 错误的反测。 |
| 7 | NEW | `docs/reports/feat-weight-normalization-and-error-detail-report.md` | Codex 执行交付报告（含额度预检快照、全量测试计数、6 个修改文件实算 SHA-256）。 |

---

## 3. 禁止范围

1. 禁止改动清单以外任何业务文件或测试断言。
2. 禁止放宽 `100`–`900` 字重数值边界或泄露任何原始 `Traceback` / 文件路径到队列界面。
3. 禁止触碰红线文件及同级运行目录 `../拾璟工作台/`、`../拾璟数据/`。

---

## 4. 验收标准

- [ ] `checked_layer` / `checked_weight` 将 `"bold"`→`700`、`"normal"`→`400`、`"medium"`→`500`、`"semibold"`→`600`、`"700"`→`700` 正确转为数字；`"superbold"`、`""`、`50`、`1000`、`True` 均抛 `ValueError('字重超出允许范围')`。
- [ ] `agent_instruction('storyboard_plan')` 明确写清 `weight` 须为 `100–900` 数字。
- [ ] `storyboard_failure_guidance(ValueError('字重超出允许范围'))` 返回包含 `字重超出允许范围` 的白话摘要；`ValueError('C:\\secret\\a.py 失败')`、`RuntimeError('字重超出允许范围')` 及多行 `Traceback` 仍严格屏蔽为通用白话，不含路径或 `Traceback`。
- [ ] `web/production.js` 通过 `node --check`，前端兜底逻辑与后端同口径（且既有的 `test_storyboard_ux_improvements.py` 全过）。
- [ ] 全量单测 `622 + N` 项全过（仅既有 1 项批准跳过，0 失败）；`git -c core.whitespace=cr-at-eol diff --check` 零告警；报告中 6 个修改文件 SHA-256 与落盘字节一致。

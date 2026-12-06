# 实施计划（极简小单）：渲染打回落盘复用、`reveal_at` 提示词补清与分镜校验报错直显

> 状态：**Harris 已于 2026-12-05 明确确认本小单，授权在干净分支 `feat/render-reject-reuse-and-reveal-guidance` 由 Codex 一次执行全部代码与测试改动。**
> - **Codex 额度预检快照（派发前实测）**：5 小时窗口剩余 **100.0%**（已过重置时间预计已刷新），每周窗口剩余 **41.0%**（重置 2026-12-11 00:01:21 PST，5 天 1 小时 32 分）；均高于阈值（5 小时 20% / 每周 10%），结论：**可派发 Codex**。日志来源：`C:\Users\admin\.codex\sessions\2026\12\05\rollout-2026-12-05T11-02-07-01a24795-b930-7760-a18b-093cf77c0604.jsonl`。
> - **测试基线**：`main` @ `f4f8639`，全量 **629 项（628 通过，1 项已批准跳过，0 失败）**。

---

## 1. 目标说明

解决 8-4 `attempt-09` 在 `render_session()` 阶段因第 2 幕概括性小标题缺少 `reveal_at` 触发「实际出字倒序」时暴露的 3 个问题：

1. **渲染/前置校验打回也落盘 `storyboard-rejected.json` 供定点修正与配图复用**（`production_storyboard_job.py`）：
   - 当 `check_before_images()` 或 `render_session()` 抛出 `ValueError` 且为整课运行（`target is None`）时，写入 `storyboard-rejected.json`（含 `plan`, `draft`, `feedback: str(exc)`, `stage`），使下次点「继续」时设计 Agent 收到上一版完整草稿与精确报错，只定向修正出错图层并复用已生成的配图；
   - `attach_images()` 安全读取 `((previous.get('draft') or {}).get('storyboard_p1') or {}).get('image_receipts', {})`，防止 `check_before_images()` 失败写出的无 `storyboard_p1` 草稿在下一次重试时抛 `KeyError`；
   - 审核通过并进入发布后清理过期的 `storyboard-rejected.json`（`rejected.unlink(missing_ok=True)`）。
2. **`PLAN` 提示词补清 `reveal_at` 规则**（`production_storyboard_job.py`）：
   - 明确未在口播中逐字出现的概括性分组小标题/标签须显式填写 `reveal_at`（秒），且不晚于下方对应条目，避免自动词匹配造成出字倒序。
3. **队列引导优先透出具体分镜/排版校验报错**（`production_storyboard_job.py` + `web/production.js`）：
   - 遇到「实际出字倒序」「出场顺序」「reveal_at」或以 `第 N 幕` 开头的干净单行中文分镜校验 `ValueError` 时，直接透出具体原因（`设计稿校验未通过：<原因>。请检查本课设计稿和任务设置后重试。`），不再因为句尾包含「口播」两字被误吞进粗剪提示；
   - 干净单行中文原因长度上限放宽至 240 字（足以完整显示带幕标题的出字倒序提示）；原始 `Traceback`、路径、异常类前缀与非业务异常仍严格屏蔽。

---

## 2. 改动文件路径

| 序号 | 操作 | 路径（相对 `shijing-workbench-git/`） | 改动要点 |
| --- | --- | --- | --- |
| 1 | MODIFY | `拾璟工作台/production_storyboard_job.py` | ① `PLAN` 补清概括性小标题/标签的 `reveal_at` 规则；② `execute()` 中 `check_before_images()` 与 `render_session()` 抛 `ValueError` 时落盘 `storyboard-rejected.json`（`target is None`），发布时清理；③ `attach_images()` 安全读取 `previous['draft'].get('storyboard_p1')`；④ `storyboard_failure_guidance()` 优先识别并透出干净的 `第 N 幕` / `实际出字倒序` / `出场顺序` / `reveal_at` 校验原因，不被 `'口播'` 误归粗剪，长度上限 240。 |
| 2 | MODIFY | `拾璟工作台/web/production.js` | `storyboardFailureGuidance()` 与后端同口径：放宽干净单行中文原因至 240 字，优先透出「实际出字倒序 / 出场顺序 / reveal_at / 第 N 幕」类具体分镜校验原因，不被 `'口播'` 误归粗剪（同时对已落盘 `code==='cuts'` 但 `raw_error` 为具体分镜出字倒序的历史任务也能直接显示真实原因）。 |
| 3 | MODIFY | `拾璟工作台/web/production.html` | 更新 `production.js` 的 `?rev=` 缓存版本号。 |
| 4 | MODIFY | `拾璟工作台/tests/test_production_storyboard_job.py` | 新增测试：① `PLAN` 含概括性小标题 `reveal_at` 约束；② `render_session()` / `check_before_images()` 抛 `ValueError` 时落盘 `storyboard-rejected.json` 且下次重试 `attach_images()` 不报 `KeyError` 并复用缓存；③ `storyboard_failure_guidance()` 对 `第 2 幕「...」实际出字倒序：...请按口播调整排版或 reveal_at` 透出具体原因而不误归粗剪（且含路径/traceback 仍严格屏蔽）。 |
| 5 | NEW | `docs/reports/feat-render-reject-reuse-and-reveal-guidance-report.md` | Codex 执行交付报告（含额度预检快照、全量测试计数 `629 + N`、4 个修改文件的实算 SHA-256）。 |

---

## 3. 禁止范围

1. 禁止改动清单以外任何业务文件或既有测试断言。
2. 禁止放松出字顺序校验（`validate_effective_reveal_order`）或泄露任何 `Traceback`/本机路径。
3. 禁止触碰红线文件及同级运行目录 `../拾璟工作台/`、`../拾璟数据/`。

---

## 4. 验收标准

- [ ] `render_session()` 与 `check_before_images()` 在 `target is None` 抛 `ValueError` 时均写入 `storyboard-rejected.json`（含 `plan`、`draft`、`feedback`）；下次重试加载 `prior` 时 `attach_images()` 安全兼容无 `storyboard_p1` 的 `prior`。
- [ ] `agent_instruction('storyboard_plan')` 明确写出概括性小标题/标签的 `reveal_at` 要求。
- [ ] `storyboard_failure_guidance(ValueError('第 2 幕「课程导入与核心模块总览」实际出字倒序：上方「核心展开模块：」在 20.1 秒，下方「通用试验条件」在 10.8 秒；请按口播调整排版或 reveal_at'))` 透出完整具体原因（含「实际出字倒序」），不被误吞为笼统粗剪提示；前端 `storyboardFailureGuidance()` 同口径且对已落盘旧任务同样透出；含路径/`Traceback` 仍严格屏蔽。
- [ ] `web/production.js` 通过 `node --check`；全量单测 `629 + N` 项全过（仅既有 1 项批准跳过，0 失败）；`git -c core.whitespace=cr-at-eol diff --check` 零告警；报告 4 个文件实算 SHA-256 一致。

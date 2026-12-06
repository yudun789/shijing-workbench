# 交付与二方审查报告：修正渐进出字终态图文比校验、补齐侧板与图文比提示词并回传逐幕阻断明细

- **分支 / 基线**：`feat/storyboard-ratio-complete-state-and-feedback`（基于 `main` 提交 `6806155`）
- **计划文档**：`docs/plans/feat-storyboard-ratio-complete-state-and-feedback.md`
- **派发前 Codex 额度快照**（`scripts/check-codex-quota.py`）：
  - 会话日志：`C:\Users\admin\.codex\sessions\2026\12\06\rollout-2026-12-06T00-53-57-01a24a8f-43ac-7422-bbfa-7602935bc162.jsonl`
  - 5 小时窗口：剩余 `52.0%`（重置时间 `2026-12-06 02:42:13 PST`）
  - 每周窗口：剩余 `33.0%`（重置时间 `2026-12-11 00:01:21 PST`）
  - 判定：满足安全阈值（5 小时 ≥ 20%，每周 ≥ 10%），允许派发。
- **执行方**：Codex CLI（会话 `01a24ab3-0a13-7dd1-badf-0ac084f3cc76`）完成计划内 4 个文件的代码与单元测试改动并通过定向（47 项）与全量（652 项）测试；最终格式检查遇到 Windows `CreateProcessWithLogonW failed: 1909` 后按指令立即停机，由主控 Neon 独立完成逐行审查、`diff --check`、全量 652 项回归复跑、SHA-256 实算与本报告归档。
- **二方审查结论**：**PASS（通过）**

## 1. 改动范围核对（严格命中计划内 4 个文件）

1. `拾璟工作台/production_storyboard_p1.py`
   - `measure_state(..., *, check_ratio=True)` 保留默认 `check_ratio=True` 并始终计算返回 `image_to_body`/`ratio_target`/`body_area`，仅当 `check_ratio=True` 时记录 `ratio_basis` 与 `ratio_range` 阻断；
   - `check_rendered()` 仅在每段完整布局态（幕末最后一帧、下一帧为 `mid_changes` 帧或下一帧教学配图图层集合发生变化）传入 `check_ratio=True`，消除分条渐进出字中间帧的误报，同时保留完整态下的严格门禁。
2. `拾璟工作台/production_storyboard_job.py`
   - `PLAN` 提示词（L23）完整保留所有既有测试断言子串，并明确补充图文比公式 `image_to_body = 教学图面积之和 ÷ 同幕全部正文与标签外接框面积`（不是配图占画布面积比）与 `side` 侧板每幕最多 1 个 `role:body` 图层限制；
   - 新增 `rejection_feedback(exc, folder)`，在 `render_session()` 阻断写入 `storyboard-rejected.json` 时附带去重后的 `storyboard-checks.json` 逐幕明细（含幕号、场景 ID、帧、错误码、detail 与建议，最多 20 条）；非 `blocked` 或文件缺失时自动回退为 `str(exc)`。
3. `拾璟工作台/tests/test_production_storyboard_p1.py`（新增 1 项，零篡改既有断言）
   - `test_progressive_copy_checks_ratio_at_complete_layout_only`
4. `拾璟工作台/tests/test_production_storyboard_job.py`（新增 3 项，零篡改既有断言）
   - `test_plan_instruction_defines_ratio_and_single_side_body`
   - `test_render_rejection_includes_unique_scene_issues`
   - `test_rejection_feedback_falls_back_and_caps_issues`

## 2. 独立验证证据

- **静态与格式检查**：
  - `git status --short --branch`：仅计划内 4 个已跟踪文件改动，无范围外文件；
  - `git -c core.whitespace=cr-at-eol diff --check`：退出码 `0`。
- **单元测试验证**（基线 `648` → 本次 `652`，净增 `4`）：
  - Codex 实测：定向 47 项通过，全量 `Ran 652 tests in 117.821s — OK (skipped=1)`；
  - Neon 独立全量复跑（`unittest discover -s tests`）：`Ran 652 tests in 124.321s — OK (skipped=1)`（651 passed，1 项已批准退役 skip，0 failures）。
- **红线核查**：
  - 未触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json` 及 `拾璟数据/` 真实课节数据；
  - 未直接手改运行目录 `拾璟工作台/`。

## 3. 交付文件 SHA-256 校验清单（独立实算）

| 文件 | SHA-256 |
| --- | --- |
| `拾璟工作台/production_storyboard_p1.py` | `b3d61d221718737515d59cb0826d9bb80fe06dc337ee4e111b4acf2813762379` |
| `拾璟工作台/production_storyboard_job.py` | `86db379797f98f79408341eb240029fac51de60636ab9bcae751e0de47d51f29` |
| `拾璟工作台/tests/test_production_storyboard_p1.py` | `ee8dc135fbf6ba2012a3998bd6e5bbd91b534e467bb4a8472190c5d525b948b5` |
| `拾璟工作台/tests/test_production_storyboard_job.py` | `55cdd0718ce3bccc5b976d44db59faa1cc9ae6fd9de8e75912eb14361cce77f3` |

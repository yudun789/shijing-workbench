# 交付与二方审查报告：修复同行阅读序排序、要求分条正文同填 `reveal_at` 并前移实际出字倒序校验

- **分支 / 基线**：`feat/reading-order-and-preimage-reveal-check`（基于 `main` 提交 `acc35c2`）
- **计划文档**：`docs/plans/feat-reading-order-and-preimage-reveal-check.md`
- **派发前 Codex 额度快照**（`scripts/check-codex-quota.py`）：
  - 会话日志：`C:\Users\admin\.codex\sessions\2026\12\06\rollout-2026-12-06T00-09-39-01a24a66-b387-7fb1-aec3-bc68e4149d4a.jsonl`
  - 5 小时窗口：剩余 `58.0%`（重置时间 `2026-12-06 02:42:13 PST`）
  - 每周窗口：剩余 `34.0%`（重置时间 `2026-12-11 00:01:21 PST`）
  - 判定：满足安全阈值（5 小时 ≥ 20%，每周 ≥ 10%），允许派发。
- **执行方**：Codex CLI（会话 `01a24a8f-43ac-7422-bbfa-7602935bc162`）完成计划内 4 个文件的代码与单元测试改动并通过定向（55 项）与全量（648 项）测试；最终格式检查遇到 Windows `CreateProcessWithLogonW failed: 1909` 后按指令立即停机，由主控 Neon 独立完成逐行审查、`diff --check`、全量 648 项回归复跑、SHA-256 实算与本报告归档。
- **二方审查结论**：**PASS（通过）**

## 1. 改动范围核对（严格命中计划内 4 个文件）

1. `拾璟工作台/production_layered_design.py`
   - 新增公共阅读序辅助函数 `reading_order_text_layers(layers)`：按横向分离（`w` 存在时 `<= other['x'] + 16`，缺 `w` 时 `x != other['x']`）与纵向对齐/重叠（`abs(dy) <= 24` 或纵向重叠 `>= min_h * 0.5`）归并同行，同行按 `(x, y)` 从左到右排序，行间自上而下；
   - `validate_spoken_order()` 与 `validate_effective_reveal_order()` 统一复用 `reading_order_text_layers()`，保留既有报错文案格式。
2. `拾璟工作台/production_storyboard_job.py`
   - `PLAN` 提示词（L26）保留全部既有测试断言子串，并明确要求分条正文（`body`）与对应标签（`label`）均显式填写相对本幕起点的 `reveal_at`，按阅读顺序单调不减；
   - `check_before_images()` 构造轻量 `preview_scenes`（保留 `reveal_at` 与通过校验的 `cue_with`），在 `validate_spoken_order()` 后立即调用 `validate_effective_reveal_order(preview_scenes, words)`，于生图前拦截实际出字倒序。
3. `拾璟工作台/tests/test_production_layered_design.py`（新增 3 项，零篡改既有断言）
   - `test_reading_order_groups_offset_same_row_with_minimal_layers`
   - `test_same_row_label_before_higher_body_passes_both_orders`
   - `test_true_vertical_reveal_inversion_remains_blocked`
4. `拾璟工作台/tests/test_production_storyboard_job.py`（新增 3 项，零篡改既有断言）
   - `test_plan_instruction_requires_relative_reveal_for_item_body_and_label`
   - `test_preimage_check_rejects_effective_reveal_inversion_from_words`
   - `test_preimage_preview_preserves_checked_layers_and_valid_cues`

## 2. 独立验证证据

- **静态与格式检查**：
  - `git status --short --branch`：仅计划内 4 个已跟踪文件改动，无范围外文件；
  - `git -c core.whitespace=cr-at-eol diff --check`：退出码 `0`。
- **单元测试验证**（基线 `642` → 本次 `648`，净增 `6`）：
  - Codex 实测：定向 55 项通过，全量 `Ran 648 tests in 118.247s — OK (skipped=1)`；
  - Neon 独立全量复跑（`unittest discover -s tests`）：`Ran 648 tests in 118.307s — OK (skipped=1)`（647 passed，1 项已批准退役 skip，0 failures）。
- **红线核查**：
  - 未触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json` 及 `拾璟数据/` 真实课节数据；
  - 未直接手改运行目录 `拾璟工作台/`。

## 3. 交付文件 SHA-256 校验清单（独立实算）

| 文件 | SHA-256 |
| --- | --- |
| `拾璟工作台/production_layered_design.py` | `77bc42c7a29774e9216d1636f0702afa1459491c87249e1ebe4f4c017336bf73` |
| `拾璟工作台/production_storyboard_job.py` | `af7fc68395d565a1f2aa57db72789b494665ee25d5fbc3a32bd2abd4ffea7752` |
| `拾璟工作台/tests/test_production_layered_design.py` | `90fc87a2dbe99d8e96b360c02c1ac1625048edb61016bab9415453fe1bd45684` |
| `拾璟工作台/tests/test_production_storyboard_job.py` | `87dd94379f74dd59aa74cc41735bc8e6853adec1f218fdb5bc0c2c855f86c9d8` |

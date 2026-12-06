# 交付与二方审查报告：明确 `reveal_at` 相对秒数语义并前移至生图前门禁校验

- **分支 / 基线**：`feat/reveal-at-relative-prompt-and-precheck`（基于 `main` 提交 `5e91dc2`）
- **计划文档**：`docs/plans/feat-reveal-at-relative-prompt-and-precheck.md`
- **派发前 Codex 额度快照**（`scripts/check-codex-quota.py`）：
  - 会话日志：`C:\Users\admin\.codex\sessions\2026\12\05\rollout-2026-12-05T23-30-58-01a24a43-48eb-7d72-a039-90b661c28de6.jsonl`
  - 5 小时窗口：剩余 `65.0%`（重置时间 `2026-12-06 02:42:13 PST`）
  - 每周窗口：剩余 `35.0%`（重置时间 `2026-12-11 00:01:21 PST`）
  - 判定：满足安全阈值（5 小时 ≥ 20%，每周 ≥ 10%），允许派发。
- **执行方**：Codex CLI（会话 `01a24a66-b387-7fb1-aec3-bc68e4149d4a`）完成计划内 3 个文件的代码与单元测试改动并通过全量测试；最终格式检查遇到 Windows `CreateProcessWithLogonW failed: 1909` 后按指令立即停机，由主控 Neon 独立完成逐行代码审查、`diff --check`、全量 642 项回归复跑、SHA-256 实算与本报告归档。
- **二方审查结论**：**PASS（通过）**

## 1. 改动范围核对（严格命中计划内 3 个文件）

1. `拾璟工作台/production_layered_design.py`
   - 新增公共函数 `checked_reveal_at(value, kind, start, end, scene_index=None)`：校验仅限 `image`/`text` 图层、有限数值及 `[0, max(0, end - start - 1/30)]` 范围；
   - 报错信息含具体幕号（若提供）、当前值（若有限数值）、本幕允许区间 `0～{limit:.2f} 秒` 与「须填写相对本幕起点的秒数而非整课绝对秒数」提示，不含 ASCII `/`、`\`、`:` 或控制字符，可稳定通过前后端 `clean_detail` 展示；
   - `build_scenes()` 复用 `checked_reveal_at()`，不做静默自动换算。
2. `拾璟工作台/production_storyboard_job.py`
   - `PLAN` 提示词（L26）保留全部既有断言子串，并追加明确规范：`所有 reveal_at 均为相对本幕起点 start 的秒数（从 0 开始，范围 0 至本幕时长减 1 帧，禁止填写整课绝对秒数）。`
   - `check_before_images()` 在生图前逐幕逐层调用 `checked_reveal_at()`，提前拦截非法或绝对秒数 `reveal_at`，并将带幕号和相对秒数提示的反馈写入 `storyboard-rejected.json`。
3. `拾璟工作台/tests/test_production_storyboard_job.py`
   - 新增 4 项单元测试（零篡改既有断言）：
     - `test_plan_instruction_defines_relative_reveal_seconds`
     - `test_reveal_precheck_rejects_absolute_seconds_and_displays_detail`
     - `test_reveal_precheck_rejects_non_text_image_layer`
     - `test_relative_reveal_seconds_pass_both_checks`

## 2. 独立验证证据

- **静态与格式检查**：
  - `git status --short --branch`：仅计划内 3 个已跟踪文件改动，无范围外文件；
  - `git -c core.whitespace=cr-at-eol diff --check`：退出码 `0`。
- **单元测试验证**（基线 `638` → 本次 `642`，净增 `4`）：
  - Codex 实测：定向 49 项通过，全量 `Ran 642 tests in 116.566s — OK (skipped=1)`；
  - Neon 独立全量复跑（`unittest discover -s tests`）：`Ran 642 tests in 121.884s — OK (skipped=1)`（641 passed，1 项已批准退役 skip，0 failures）。
- **红线核查**：
  - 未触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json` 及 `拾璟数据/` 真实课节数据；
  - 未直接手改运行目录 `拾璟工作台/`。

## 3. 交付文件 SHA-256 校验清单（独立实算）

| 文件 | SHA-256 |
| --- | --- |
| `拾璟工作台/production_layered_design.py` | `64cb294334b7a670de8b03265fb698d74dcb5043401e72ccab8a249818309ad2` |
| `拾璟工作台/production_storyboard_job.py` | `12dd7290cff7581be4853ede73038d7523d813731f59c8056e69983de6bf9126` |
| `拾璟工作台/tests/test_production_storyboard_job.py` | `e6c02ea32b258e4dacf038cce3e42e56846b0781674265526ffb6b48e3be6493` |

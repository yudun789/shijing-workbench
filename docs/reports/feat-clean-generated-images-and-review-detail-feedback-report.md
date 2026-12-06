# 交付与二方审查报告：禁止生图自绘顶栏底条与错标中文，并在视觉审核打回时回传逐图逐幕明细

- **分支 / 基线**：`feat/clean-generated-images-and-review-detail-feedback`（基于 `main` 提交 `06d8674`）
- **计划文档**：`docs/plans/feat-clean-generated-images-and-review-detail-feedback.md`
- **派发前 Codex 额度快照**（`scripts/check-codex-quota.py`）：
  - 会话日志：`C:\Users\admin\.codex\sessions\2026\12\06\rollout-2026-12-06T06-09-01-01a24baf-b795-7413-bffb-2918a49e9f4c.jsonl`
  - 5 小时窗口：剩余 `73.0%`（重置时间 `2026-12-06 07:51:40 PST`）
  - 每周窗口：剩余 `28.0%`（重置时间 `2026-12-11 00:01:21 PST`）
  - 判定：满足安全阈值（5 小时 ≥ 20%，每周 ≥ 10%），允许派发。
- **执行方**：Codex CLI（会话 `01a24bd4-3539-7502-93d5-eee4e9836658`）完成计划内 3 个文件的代码与单元测试改动并通过定向（44 项）与全量（671 项）测试；最终执行 `git diff --check` 时遇到 Windows `CreateProcessWithLogonW failed: 1909` 按指令立即停机，由主控 Neon 独立完成逐行审查、`diff --check`、全量 671 项回归复跑、SHA-256 实算与本报告归档。
- **二方审查结论**：**PASS（通过）**

## 1. 改动范围核对（严格命中计划内 3 个文件）

1. `拾璟工作台/production_storyboard_images.py`
   - `generate()` 封装提示（L44-L45）加入通用构图底线：只画干净的教学主体插画或示意图，严禁自绘顶部标题栏、底部总结条、装饰边框或大段中文说明，严禁编造未提及的因果箭头、对比结论或数值；`image_prompt()` 三行结构与 `item['prompt_sha256']` 保持不变。
2. `拾璟工作台/production_storyboard_job.py`
   - `PLAN`（L22）保留全部既有断言子串，新增 `generated` 配图禁止自绘顶栏/底条/装饰外框或大段中文句子与因果公式的通用约束；
   - 新增 `review_rejection_feedback(note, issues, visual, review)`，在 `execute()` 视觉审核打回写入 `storyboard-rejected.json['feedback']` 时保留摘要 `note` 并附带去重 `待改清单`（最多 10 条）、`逐图审核明细`（含通过可复用/打回须重改及具体 `note`）与 `未通过分镜`；对外抛出的 `ValueError` 仍保持 `'设计 Agent 打回本版，按审核意见退改重算：' + note`。
3. `拾璟工作台/tests/test_production_storyboard_job.py`（新增 4 项，零篡改既有断言）
   - `test_plan_forbids_generated_bars_and_invented_chinese_explanations`
   - `test_generate_saves_composition_floor_without_changing_prompt_identity`
   - `test_review_rejection_feedback_keeps_details_and_handles_missing_fields`
   - `test_execute_review_rejection_saves_details_but_raises_brief_error`

## 2. 独立验证证据

- **静态与格式检查**：
  - `git status --short --branch`：仅计划内 3 个已跟踪文件改动，无范围外文件；
  - `git -c core.whitespace=cr-at-eol diff --check`：退出码 `0`。
- **单元测试验证**（基线 `667` → 本次 `671`，净增 `4`）：
  - Codex 实测：定向 44 项通过，全量 `Ran 671 tests in 117.659s — OK (skipped=1)`；
  - Neon 独立全量复跑（`unittest discover -s tests`）：`Ran 671 tests in 123.135s — OK (skipped=1)`（670 passed，1 项已批准退役 skip，0 failures）。
- **红线核查**：
  - 未触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json` 及 `拾璟数据/` 真实课节数据；
  - 未直接手改运行目录 `拾璟工作台/`。

## 3. 交付文件 SHA-256 校验清单（独立实算）

| 文件 | SHA-256 |
| --- | --- |
| `拾璟工作台/production_storyboard_images.py` | `bb0f57f8266c9868fd5006a7fc6c58444e41a2529aac6233b79b3bce46e9234c` |
| `拾璟工作台/production_storyboard_job.py` | `1dc30d398fa6f8fd121dbd64e0bd6591f33408f518fe786bf647813199a78114` |
| `拾璟工作台/tests/test_production_storyboard_job.py` | `1bb222ed54894efb736377ce127bc6da9c5d3bc1867af21f9b7d59214943f1b0` |

# 交付与二方审查报告：修复无框讲师悬空截断校验与排版口径、约束同课生图画风统一并修正审核打回误归类

- **分支 / 基线**：`feat/presenter-bottom-anchor-style-and-review-guidance`（基于 `main` 提交 `ca728ef`）
- **计划文档**：`docs/plans/feat-presenter-bottom-anchor-style-and-review-guidance.md`
- **派发前 Codex 额度快照**（`scripts/check-codex-quota.py`）：
  - 会话日志：`C:\Users\admin\.codex\sessions\2026\12\06\rollout-2026-12-06T03-37-11-01a24b24-b60e-7ef0-a84a-7b6864b2dc37.jsonl`
  - 5 小时窗口：剩余 `81.0%`（重置时间 `2026-12-06 07:51:40 PST`）
  - 每周窗口：剩余 `29.0%`（重置时间 `2026-12-11 00:01:21 PST`）
  - 判定：满足安全阈值（5 小时 ≥ 20%，每周 ≥ 10%），允许派发。
- **执行方**：Codex CLI（会话 `01a24baf-b795-7413-bffb-2918a49e9f4c`）完成计划内 6 个文件的代码与单元测试改动，通过定向（51 项）、全量（667 项）、`node --check` 与 `git diff --check`；主控 Neon 独立完成逐行审查、格式与 JS 语法复检、全量 667 项回归复跑、SHA-256 实算与本报告归档。
- **二方审查结论**：**PASS（通过）**

## 1. 改动范围核对（严格命中计划内 6 个文件）

1. `拾璟工作台/production_storyboard_visual.py`
   - 新增 `silhouette_bottom(path)`，沿用 `crown_box()` 实体轮廓判定提取最末实体行号；
   - `measure_head(layer, rendered)` 对无出镜框（`not layer.get('frame')`）且源前景已触底（`raw_bottom >= source_h - 2`）的半身讲师，若渲染后底边悬空超过 20px（`actual_bottom < 1080 - 20`），返回 `status='floating'` 并明确提示贴齐画布底边；全身非触底主体不误报。
2. `拾璟工作台/production_storyboard_job.py`
   - `PLAN`（L23、L27）保留全部既有断言子串，补充同课全部 `origin:generated` 配图须使用完全一致画风/渲染媒介/底色光照描述，以及无框 `kind:person` 按 `1920×1080` `contain` 缩放、侧板右置须保持 `16:9` 并贴齐画布底边（`y+h=1080`）；
   - `storyboard_failure_guidance()` 优先识别 `设计 Agent 打回本版` 为 `code='review_rejected'`（允许 `S04/S05` 类普通斜杠并截断至 200 字，对 Traceback/异常类名/盘符或系统路径/脚本后缀/控制字符严格脱敏），不再因含「样片」或超 240 字误归类为 `sample_missing`；渲染校验直透正则补充 `讲师底边|悬空截断`。
3. `拾璟工作台/web/production.js` & `拾璟工作台/web/production.html`
   - `storyboardFailureGuidance(job)` 同步实现 `review_rejected` 优先归类、历史 `sample_missing` 纠偏与严格脱敏，并补充 `讲师底边|悬空截断`；
   - `production.html` 递增脚本版本至 `/production.js?rev=12-review-rejected-guidance`。
4. `拾璟工作台/tests/test_production_storyboard_visual.py`（新增 1 项，零篡改既有断言）
   - `test_unframed_bottom_anchor_blocks_floating_half_body_only`
5. `拾璟工作台/tests/test_production_storyboard_job.py`（新增 3 项，零篡改既有断言）
   - `test_plan_requires_consistent_generated_style_and_unframed_bottom_anchor`
   - `test_review_rejection_guidance_preserves_safe_slash_and_redacts_unsafe_text`
   - `test_browser_corrects_review_rejection_saved_as_sample_missing`

## 2. 独立验证证据

- **静态与格式检查**：
  - `git status --short --branch`：仅计划内 6 个已跟踪文件改动，无范围外文件；
  - `git -c core.whitespace=cr-at-eol diff --check`：退出码 `0`；
  - `node --check 拾璟工作台/web/production.js`：退出码 `0`。
- **单元测试验证**（基线 `663` → 本次 `667`，净增 `4`）：
  - Codex 实测：定向 51 项通过，全量 `Ran 667 tests in 116.050s — OK (skipped=1)`；
  - Neon 独立全量复跑（`unittest discover -s tests`）：`Ran 667 tests in 122.086s — OK (skipped=1)`（666 passed，1 项已批准退役 skip，0 failures）。
- **红线核查**：
  - 未触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json` 及 `拾璟数据/` 真实课节数据；
  - 未直接手改运行目录 `拾璟工作台/`。

## 3. 交付文件 SHA-256 校验清单（独立实算）

| 文件 | SHA-256 |
| --- | --- |
| `拾璟工作台/production_storyboard_visual.py` | `f1616bb314db99d45aa3a67cd69c106a38bd29f44fc61347334535cf84b931cf` |
| `拾璟工作台/production_storyboard_job.py` | `73e752d42dc63629cc61dabfb82db532fdd0db1b734a31f7fe9b77c47637bfbd` |
| `拾璟工作台/web/production.js` | `7f8deb956ca70637442d43a73bcc93373a5687913bf4e664f4794b22683d7372` |
| `拾璟工作台/web/production.html` | `417dca53efbf90ee5c3e35d7667e93f52bfbd62d8aed3bd7543d0404af3dbcf2` |
| `拾璟工作台/tests/test_production_storyboard_visual.py` | `9ad670b20ffc2affc7fb2db4c14b65809992b7e7f1dd3b6ea93c9ca3b1dc08fb` |
| `拾璟工作台/tests/test_production_storyboard_job.py` | `96cdd77263c5dbb564a000ce6ca0d112cc74556d283ef470ed4c9c0364293b12` |

# 交付与二方审查报告：包装实测中性化登记人名条、修正渲染校验误归类为缺样片并细化深底提示词

- **分支 / 基线**：`feat/visual-audit-namebar-neutral-and-guidance`（基于 `main` 提交 `722675f`）
- **计划文档**：`docs/plans/feat-visual-audit-namebar-neutral-and-guidance.md`
- **派发前 Codex 额度快照**（`scripts/check-codex-quota.py`）：
  - 会话日志：`C:\Users\admin\.codex\sessions\2026\12\06\rollout-2026-12-06T03-05-26-01a24b07-a453-7a81-9870-72ea80ae9923.jsonl`
  - 5 小时窗口：剩余 `89.0%`（重置时间 `2026-12-06 07:51:40 PST`）
  - 每周窗口：剩余 `31.0%`（重置时间 `2026-12-11 00:01:21 PST`）
  - 判定：满足安全阈值（5 小时 ≥ 20%，每周 ≥ 10%），允许派发。
- **执行方**：Codex CLI（会话 `01a24b24-b60e-7ef0-a84a-7b6864b2dc37`）完成计划内 6 个文件的代码与单元测试改动并通过定向（47 项）与全量（663 项）测试；随后执行 `node --check` 时遇到 Windows `CreateProcessWithLogonW failed: 1909` 按指令立即停机，由主控 Neon 独立完成逐行审查、`node --check`、`diff --check`、全量 663 项回归复跑、SHA-256 实算与本报告归档。
- **二方审查结论**：**PASS（通过）**

## 1. 改动范围核对（严格命中计划内 6 个文件）

1. `拾璟工作台/production_storyboard_visual.py`
   - `check_states()`（L164、L195-L199）导入 `source_role`，对有真实 `path` 的人名条图片图层（`source_role(source) in {'namebar', 'teacher_namebar'}` 或 `namebar_role == 'bar'`）与讲师人像/教学配图同样调用 `neutral_picture()`，保留 Alpha 遮挡关系而不污染包装配色/深底统计；普通包装图片与 `rect` 仍受严格校验。
2. `拾璟工作台/production_storyboard_job.py`
   - `PLAN`（L27）在浅底包装提示后补充多标签避免批量深色实底的通用约束；
   - `storyboard_failure_guidance()`（L59）扩展直透正则覆盖 `storyboard-checks\.json|渲染包装|讲师头顶|图文比|侧板应使用`，优先透出真实渲染校验原因，不再因包含「样片」二字被误归类为 `sample_missing`。
3. `拾璟工作台/web/production.js` & `拾璟工作台/web/production.html`
   - `storyboardFailureGuidance(job)`（L34）同步扩展相同直透正则（位于 `saved` 前，自动纠偏历史已被存为 `sample_missing` 的渲染校验任务，仍保留不安全路径/Traceback 脱敏）；
   - `production.html` 递增脚本版本至 `/production.js?rev=11-visual-audit-guidance`。
4. `拾璟工作台/tests/test_production_storyboard_visual.py`（新增 3 项，零篡改既有断言）
   - `test_registered_namebar_images_are_neutralized_without_losing_alpha`
   - `test_other_image_and_rect_packaging_still_fail_skin_checks`
   - `test_namebar_without_path_is_not_neutralized`
5. `拾璟工作台/tests/test_production_storyboard_job.py`（新增 3 项，零篡改既有断言）
   - `test_plan_warns_against_repeated_dark_fills`
   - `test_render_skin_guidance_precedes_sample_missing_and_redacts_unsafe_details`
   - `test_browser_corrects_historical_sample_missing_for_render_skin`

## 2. 独立验证证据

- **静态与格式检查**：
  - `git status --short --branch`：仅计划内 6 个已跟踪文件改动，无范围外文件；
  - `git -c core.whitespace=cr-at-eol diff --check`：退出码 `0`；
  - `node --check 拾璟工作台/web/production.js`：退出码 `0`。
- **单元测试验证**（基线 `657` → 本次 `663`，净增 `6`）：
  - Codex 实测：定向 47 项通过，全量 `Ran 663 tests in 118.308s — OK (skipped=1)`；
  - Neon 独立全量复跑（`unittest discover -s tests`）：`Ran 663 tests in 123.949s — OK (skipped=1)`（662 passed，1 项已批准退役 skip，0 failures）。
- **红线核查**：
  - 未触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json` 及 `拾璟数据/` 真实课节数据；
  - 未直接手改运行目录 `拾璟工作台/`。

## 3. 交付文件 SHA-256 校验清单（独立实算）

| 文件 | SHA-256 |
| --- | --- |
| `拾璟工作台/production_storyboard_visual.py` | `335029f14d09847dd08041bfcc78748ede28d3746c6b5d34bc9cdfae2ea3c0a3` |
| `拾璟工作台/production_storyboard_job.py` | `2edcf82b8251180f77ba00c50493bd238023faf53a6186c613144599bdc7de44` |
| `拾璟工作台/web/production.js` | `66302caf8fb5bfb916ce6dbabff8ccba61bd7e008deb8a5f93ea753966c03d4b` |
| `拾璟工作台/web/production.html` | `d968aa10342738ca9c7380149f71ce5c2f4685c938e088f3112b3b1a77d9f2b0` |
| `拾璟工作台/tests/test_production_storyboard_visual.py` | `fd32dd7e646a05e8535c371d1ec622f8f027a6442ec79b718b7d688566c1c300` |
| `拾璟工作台/tests/test_production_storyboard_job.py` | `c466480cb3e873a89765a59f156e5eae1786f45d3b96409e453c3480d63d5867` |

# 交付与二方审查报告：打通 V2 模板库样片参考帧并补齐全屏切出跳帧覆盖判定

- **分支 / 基线**：`feat/v2-sample-refs-and-full-cover-jump`（基于 `main` 提交 `8aa5e42`）
- **计划文档**：`docs/plans/feat-v2-sample-refs-and-full-cover-jump.md`
- **派发前 Codex 额度快照**（`scripts/check-codex-quota.py`）：
  - 会话日志：`C:\Users\admin\.codex\sessions\2026\12\06\rollout-2026-12-06T01-32-59-01a24ab3-0a13-7dd1-badf-0ac084f3cc76.jsonl`
  - 5 小时窗口：已过重置时间，预计已刷新至 `100.0%`（重置时间 `2026-12-06 02:42:13 PST`）
  - 每周窗口：剩余 `32.0%`（重置时间 `2026-12-11 00:01:21 PST`）
  - 判定：满足安全阈值（5 小时 ≥ 20%，每周 ≥ 10%），允许派发。
- **执行方**：Codex CLI（会话 `01a24b07-a453-7a81-9870-72ea80ae9923`）完成计划内 4 个文件的代码与单元测试改动并通过定向（42 项）与全量（657 项）测试；最终格式检查遇到 Windows `CreateProcessWithLogonW failed: 1909` 后按指令立即停机，由主控 Neon 独立完成逐行审查、`diff --check`、全量 657 项回归复跑、SHA-256 实算与本报告归档。
- **二方审查结论**：**PASS（通过）**

## 1. 改动范围核对（严格命中计划内 4 个文件）

1. `拾璟工作台/production_layered_design.py`
   - 新增 `library_sample_frames(store, project)`：从 V2 `project_library(store, project['id'])['samples']` 与 `evidence_folder(...) / 'input-evidence.json'`（并兼容 `style_evidence` 文件名兜底，含路径穿越拦截）按 `frame_sha256` 装配带 `mode`、`second`、`path` 的真实样片帧；对 `store is None`、文件缺失或 JSON 损坏做安全回退返回 `[]`；
   - `prepare()` 在旧版 V1 `current(project)` 无帧时优先调用 `library_sample_frames(store, project)`，皆空时再回退 `extract_sample_frames()`。
2. `拾璟工作台/production_storyboard_p1.py`
   - `check_rendered()`（L616）将 `if full_cover(after):` 扩展为 `if full_cover(before) or full_cover(after):`，使「全屏图文切回讲师/侧板」在分镜切点处记为 `scene_switch`，前后均非全屏时仍严格拦截 `uncovered_jump`。
3. `拾璟工作台/tests/test_production_layered_design.py`（新增 3 项，零篡改既有断言）
   - `test_v2_library_frames_retain_observed_modes_and_visual_peers`
   - `test_v2_library_frames_safely_fall_back_when_evidence_is_missing_or_damaged`
   - `test_v2_library_without_observations_uses_legacy_frame_extraction`
4. `拾璟工作台/tests/test_production_storyboard_p1.py`（新增 2 项，零篡改既有断言）
   - `test_full_to_presenter_scene_switch_covers_confirmed_jump`
   - `test_nonfull_scene_switch_still_rejects_uncovered_jump`

## 2. 独立验证证据

- **静态与格式检查**：
  - `git status --short --branch`：仅计划内 4 个已跟踪文件改动，无范围外文件；
  - `git -c core.whitespace=cr-at-eol diff --check`：退出码 `0`。
- **单元测试验证**（基线 `652` → 本次 `657`，净增 `5`）：
  - Codex 实测：定向 42 项通过，全量 `Ran 657 tests in 117.848s — OK (skipped=1)`；
  - Neon 独立全量复跑（`unittest discover -s tests`）：`Ran 657 tests in 123.889s — OK (skipped=1)`（656 passed，1 项已批准退役 skip，0 failures）。
- **红线核查**：
  - 未触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json` 及 `拾璟数据/` 真实课节数据；
  - 未直接手改运行目录 `拾璟工作台/`。

## 3. 交付文件 SHA-256 校验清单（独立实算）

| 文件 | SHA-256 |
| --- | --- |
| `拾璟工作台/production_layered_design.py` | `a5d2db553fa3c581131abc7729ea5bdea6db21443989ccafd19b4b65ba3bad14` |
| `拾璟工作台/production_storyboard_p1.py` | `06851982f7aa07beb66643f0bebdca7e9bc01abbb23d7045405d319b98fb5503` |
| `拾璟工作台/tests/test_production_layered_design.py` | `5d7c76811f4f7849d0dcdedb4222ce1e7798033c20e6db0571aaee81ac2d0259` |
| `拾璟工作台/tests/test_production_storyboard_p1.py` | `e166017f2f8fdf639b76fd302d569bd8be2ac3f608650eb39ed0a8852f8b8a4b` |

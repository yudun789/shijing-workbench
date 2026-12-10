# 交付与二方审查报告：修复 `require_current()` 遗漏 `lesson` 参数导致带课节包装无法通过画面（2026-12-10）

- **计划文档**：[2026-12-10-require-current-packaging-digest.md](../plans/2026-12-10-require-current-packaging-digest.md)
- **分支**：`fix/require-current-packaging-digest`（Codex 实现，Neon 二方审查与独立全量回归）
- **改动摘要**：
  - `拾璟工作台/production_storyboard_job.py`（L630）：`packaging_digest(project)` → `packaging_digest(project, lesson)`，与 `prepare()`、`session_state()`、`publish()` 一致。
  - `拾璟工作台/tests/test_production_layered_design.py`：新增 `test_require_current_tracks_lesson_teacher_namebar_packaging`，未 mock `packaging_digest`，实测含 `teacher_namebar` 课节正常通过且指纹变动仍报错拦截。

## 独立验证
- `git -c core.whitespace=cr-at-eol diff --check`：通过（0 告警）。
- 全量单元测试：`python -m unittest discover -s tests` → **Ran 677 tests in 125.691s, OK (skipped=1)**。

## 交付文件 SHA-256
- `25A91B30AC82B55B87A27B4B6AB9375D673B13759A394F6FC315320096D27494`  `拾璟工作台/production_storyboard_job.py`
- `75B3BF005E80E42437794AE12CD1E420E3986DF6FAD65DDD101F9255B355746F`  `拾璟工作台/tests/test_production_layered_design.py`

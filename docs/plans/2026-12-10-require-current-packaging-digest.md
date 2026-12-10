# 修复 `require_current()` 遗漏 `lesson` 参数导致带课节包装（如专属人名条）的课节无法通过画面的计划（2026-12-10）

## 现象与通用根因

- **复现结果**：在 `http://127.0.0.1:18744/production.html` 审核页点击「通过当前画面」时，前端无 JS 报错，正常发出 `POST /api/production`（`approve_scene`），但后端返回 HTTP 400：`{"error": "项目素材或包装已更新，请重算设计稿"}`，底部 toast 弹出该提示、画面无法通过。
- **通用根因**：
  - `production_layered_design.py` 在 `prepare()`（L186）、`session_state()`（L152/L225）与 `publish()`（L1399）保存和校验 `session['packaging_digest']` 时，均调用 `packaging_digest(project, lesson)`（包含课节级包装，如 `teacher_namebar` 老师专属人名条）。
  - 而 `production_storyboard_job.py` 的 `require_current()`（L630）校验时漏传了 `lesson`，写成了 `packaging_digest(project)`。
  - 结果：任何包含课节级包装（如 `teacher_namebar`）的课节，在设计稿刚发布完就会立即触发 `saved.get('packaging_digest') != packaging_digest(project)` 失配，永久阻断 `approve_scene`、`approve_design` 与 Premiere 导出。

## 修复方案（通用、零特判）

1. **`拾璟工作台/production_storyboard_job.py`（L630）**：
   - 将 `packaging_digest(project)` 修正为 `packaging_digest(project, lesson)`，与 `prepare()` / `session_state()` / `publish()` 保持完全一致。
2. **回归测试（`拾璟工作台/tests/test_production_layered_design.py` 或 `拾璟工作台/tests/test_production_storyboard_job.py`）**：
   - 新增真实调用未 mock `packaging_digest` 的单元测试：构造带有 `lesson['assets']['teacher_namebar']` 的课节，`session.json` 写入 `packaging_digest(project, lesson)`，验证 `require_current(store, project, lesson)` 正常通过；随后修改该 `teacher_namebar` 指纹，验证 `require_current()` 仍准确拦截并报错「项目素材或包装已更新，请重算设计稿」。

# 修复离线 Premiere 工程导出在 V2 Agent 流程缺少超级键取色的问题（2026-12-10）

## 现象与通用根因

- **现象**：确认整课设计稿后，点击制作 Premiere 成片（离线原生工程路径 `produce_offline`），任务在 `139 / 140 项` 阻断并报错：`请先确认本课原片的 Premiere 超级键取色`。
- **通用根因**：
  - V2 Agent 流程（`workflow_version == 2`）刻意隐藏了旧版手动抠像面板（`web/production.js`），也不在设计稿审核前要求手动保存 `lesson['keying']`，设计稿预览通过 `preview_keying_fallback` → `sample_green_screen_color` 直接从本课原片采样绿幕颜色。
  - 在线 Premiere MCP 路径（`production_premiere.py` L365-370）会在调用 `build_timeline()` 前自动注入 `timeline_lesson = {**lesson, '_premiere_keying': ...}`；但离线原生工程路径 `production_premiere_offline.py` 的 `produce_offline()`（L842）直接把裸 `lesson` 传给了 `build_timeline(..., offline_native=True)`，从未解析 `_premiere_keying`。
  - 结果：任何含启用讲师图层（`kind == 'person'`）且未手填旧版 `keying` 的 V2 课节，在 `production_nle.py` 调用 `serialized_key_color()` 时必报 `请先确认本课原片的 Premiere 超级键取色`。

## 通用修复方案（零课节特判）

1. **`拾璟工作台/production_premiere_offline.py`**：
   - 新增 `offline_presenter_keying(project, lesson, work, progress)`：
     - 仅当本课存在启用的 `kind == 'person'` 图层（`opacity > 0`）、该图层未自带显式 `keying`（或有框图层的 `frame_keying`），且 `keying_settings(project, lesson)` 尚无有效 `0xRRGGBB` 颜色，同时本课 `assets['main_video']['path']` 存在可读文件时触发；
     - 用 `grid_times(duration, lesson.get('cuts') or [])` 在本课保留片段上抽取最多 3 帧（若无保留段则回退单帧 `duration * 0.5`），逐帧调用 `preview_keying_fallback()` / `sample_green_screen_color()`，取各通道中位数得到 `0xRRGGBB` 绿幕颜色，返回标准 `_premiere_keying` 字典（含 `source: 'main_video_sample'` 与 `sample_seconds`）。
     - 若图层自带显式 `keying` 或项目/课节已有合法 `keying_settings`，直接返回 `None` 不覆盖（保持对显式非法取色如 `'green'` 的拦截，以及与全部现有单测完全兼容）。
   - 在 `produce_offline()` 调用 `build_timeline(...)` 前：调用 `sampled_keying = offline_presenter_keying(project, lesson, work, progress)`，若非空则构造 `timeline_lesson = {**lesson, '_premiere_keying': sampled_keying}` 传入 `build_timeline(...)`，并在回读报告 `report` 中记录 `offline_keying`（如已采样）。
2. **单元测试（`拾璟工作台/tests/test_premiere_presenter_audio.py`）**：
   - 新增测试覆盖：
     1. 含启用无框/有框 `person` 图层且无旧版 `keying` 时，`offline_presenter_keying()` 从真实/合成绿幕视频多帧采样 `0xRRGGBB` 并在 `produce_offline()` 中传入 `build_timeline()`（带 `_premiere_keying`），离线工程写入与回读通过；
     2. 已有合法 `lesson['keying']` 或显式 `layer['keying']` 时不触发采样、原样沿用；
     3. 缺失 `main_video` 且无已确认取色时仍正常落入 `serialized_key_color` 报错，不伪造颜色。

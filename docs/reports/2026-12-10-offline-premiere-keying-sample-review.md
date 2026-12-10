# 交付与二方审查报告：离线 Premiere 工程导出自动采样本课绿幕超级键取色（2026-12-10）

- **计划文档**：[2026-12-10-offline-premiere-keying-sample.md](../plans/2026-12-10-offline-premiere-keying-sample.md)
- **分支**：`fix/offline-premiere-keying-sample`（Codex 实现，Neon 二方审查与独立全量回归）
- **改动摘要**：
  - `拾璟工作台/production_premiere_offline.py`：新增 `offline_presenter_keying()`，当课节存在启用 `person` 图层且无显式 `keying`/`frame_keying`、且项目/课节未保存合法 `0xRRGGBB` 取色时，从本课 `main_video` 保留片段最多 3 帧中位数采样绿幕颜色，通过 `_premiere_keying` 传入 `build_timeline()` 并在回读报告写入 `offline_keying`；缺原片时不伪造颜色，已有合法取色或显式图层取色不被覆盖。
  - `拾璟工作台/tests/test_premiere_presenter_audio.py`：新增 3 项单元测试覆盖多帧中位数采样与回读、已有/显式取色优先级、缺原片不伪造取色。

## 独立验证
- `git -c core.whitespace=cr-at-eol diff --check`：通过（0 告警）。
- 全量单元测试：`python -m unittest discover -s tests` → **Ran 680 tests in 125.326s, OK (skipped=1)**。

## 交付文件 SHA-256
- `D0FB81DBBE1122E3B130DCD48E78CDABCD0DD1B6E9B3872898B3309D255FB494`  `拾璟工作台/production_premiere_offline.py`
- `F7AB680159F14FA7440FF128791CEFCDEF8B3E223B6AEC60EF54D591495076F7`  `拾璟工作台/tests/test_premiere_presenter_audio.py`

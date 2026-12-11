# 交付与二方审查报告（第二批）：PR 样片转场复刻、不出镜片段真正关闭与同步成片 MP4（2026-12-11）

- **计划文档**：[2026-12-11-six-ux-and-premiere-upgrades.md](../plans/2026-12-11-six-ux-and-premiere-upgrades.md)
- **分支**：`feat/premiere-motion-mute-mp4`（Codex 实现并完成二方审查 2 处定位修补，Neon 独立审查与全量回归）

## 改动与二方审查闭环
1. **需求 4A（样片入场/出场转场复刻）**：`production_premiere_offline.py` 无动画计划时传 `animation=None`（修复空元组真值吞掉转场）；`production_premiere_layers.py` 在 `finish_graphics()` 中对所有无显式 `actions` 片段及 `board_role=='side'` 侧板挂接样片转场，并在 `compatible_sample_edge()` 为缺失独立图片转场的 `picture` 组回退复用同端 `graphic` 样例。
2. **需求 4B（不出镜讲师图层在工程里真正关闭）**：按真实 Premiere 工程（`刘洪伟_1.prproj`）标准 XML，`production_premiere_offline.py` 改为写入 `<ClipTrackItem><IsMuted>true</IsMuted></ClipTrackItem>` 并移除无效的 `TrackItem/Enabled`；`verify_unframed_presenters()` 与测试同步切换并新增故障注入校验。
3. **需求 5（同步产出成片 MP4）**：新增 `production_offline_movie.py` 复用本次已渲染透明图层 PNG、帧率对齐正机位与降噪收音合成 1080p h264+aac MP4，并在 `produce_offline()` 写入 `artifact['movie']` 与回读报告。二方审查中发现并由 Codex 修补了 2 处定位问题：预定位 1920×1080 动态人名条避免二次缩放偏移（且 `once=True` 按分段续播不循环）、无框讲师居中对齐，补齐像素级单测。

## 独立验证
- `git -c core.whitespace=cr-at-eol diff --check`：通过（0 告警）。
- 全量单元测试：`python -m unittest discover -s tests` → **Ran 690 tests in 148.722s, OK (skipped=1)**（新增 6 项测试）。

## 交付文件 SHA-256
- `A63F35D35725064A2541EFC1C2A0DF64AC2FF502E33501179E8DAC575CBC7C38`  `拾璟工作台/production_offline_movie.py`
- `ECEB0DF5D4A11B284688E1AA5AEA87929D2ED31C4C54B449660011D072A42A27`  `拾璟工作台/production_premiere_layers.py`
- `DD2798F88BFC504121EDB5C02D0941A522D4EF7CB8C56A92746912BF0E860356`  `拾璟工作台/production_premiere_offline.py`
- `F6164D4D6874CE525779D4BF56697CD5CBA65E10F695E34AEE5BF03657BB1CE4`  `拾璟工作台/tests/test_offline_movie.py`
- `36A545F4D5038EB41927993EB2B45F1816E15B7A69D1B480BB992E83F2CFAF3A`  `拾璟工作台/tests/test_premiere_presenter_audio.py`
- `3171A6C9CFC94CC7035E5BF3CCDBF2B5F324A77BC5AD17A638591BCECEAA88C4`  `拾璟工作台/tests/test_premiere_quality.py`

# V2 设计稿预览自动采样讲师原片绿幕色（方案 A）：交付与审查报告

## 依据与范围

- 分支：`feat/v2-preview-auto-keying`；基线 `main` @ `a025f4a`（计划文档）/`7eb2475`（上一轮代码），基线全量 626 项（625 通过、1 项批准跳过）。
- 依据：`docs/plans/feat-v2-preview-auto-keying.md`（Harris 2026-12-05 批准）、`AGENTS.md`、`docs/HANDOFF.md`；本小单不修改通用制作规则、Premiere 母版或真实课节数据。
- 额度预检（派发前实测）：5 小时窗口剩余 **46.0%**（重置 2026-12-05 14:05:53 PST），每周窗口剩余 **45.0%**（重置 2026-12-11 00:01:21 PST），结论：可派发 Codex。日志来源：`C:\Users\admin\.codex\sessions\2026\12\05\rollout-2026-12-05T10-05-48-01a24762-2444-7621-b20b-f3bc7c156d1c.jsonl`。
- 执行说明：全部代码与 3 项新增单测均由 Codex 完成；Codex 写报告前因本机 Windows 沙箱进程触发错误 `1909`（`CreateProcessWithLogonW failed: 1909`）中止，由 Neon 独立完成全量 629 项回归测试、SHA-256 实算核验与本验收记录归档（零代码手改）。

## 改动与反测

1. `拾璟工作台/production_layered_design.py`：
   - 新增 `sample_green_screen_color(image)`：跳过最外侧 2% 边缘防黑边/布边，采集左 2%–14%、右 86%–98%、顶 2%–12% 区域；优先筛选偏绿像素（`g > r + 15 and g > b + 15 and g >= 60` 且至少 50 像素），取 RGB 中位数返回 `0xRRGGBB`；否则回退边缘像素整体中位数。
   - 新增 `preview_keying_fallback(main_video, source_second, work_dir)`：用 ffmpeg 抽取当前时刻单帧采样并在 `finally` 中清理临时帧，返回带 `source: 'fallback'`、`field: 'keying.color'`、`usage: 'design_preview'`、`reason` 的预览参数（`colorkey`、`similarity=0.12`、`blend=0.05`、`despill=0.5`）。
   - `presenter_png()`：仅当 `project.get('workflow_version') == 2` 且 `settings` 无 `color` 时调用 `preview_keying_fallback()`；绝不写回 `project['keying']` 或 `lesson['keying']`；V1 项目行为不变。
2. `拾璟工作台/tests/test_production_layered_design.py`：
   - 新增 3 项测试：
     1. `test_sample_green_screen_color_ignores_dark_presenter_and_outer_black_border`
     2. `test_v2_presenter_preview_samples_current_video_without_saving_keying`（使用真实 ffmpeg 编码绿幕视频验证 RGBA 透明背景 `< 10`、中心人物不透明 `> 245`、`audit_alpha` 输出、临时帧清理及 `project`/`lesson` 零写回）
     3. `test_v1_presenter_preview_without_keying_still_requires_confirmation`（V1 缺失抠像参数仍报错拦截）

## 自动验收与 SHA-256

- 全量单测（Neon 独立运行）：**629 项（基线 626 + 新增 3）= 628 通过、1 项既有批准跳过、0 失败、0 错误**（耗时 122.139s，退出码 0）。
- `git -c core.whitespace=cr-at-eol diff --check`：零告警。
- Neon Code Review 结论：**PASS**（无 P0 / P1）。

| 修改文件 | SHA-256 |
| --- | --- |
| `拾璟工作台/production_layered_design.py` | `2e952d8c850f4b6e415b1eba2f4fed97feeb4acfa252fd49fdf7de9754081433` |
| `拾璟工作台/tests/test_production_layered_design.py` | `4217a717c56f292e4c27dd0a92ff03b12de1d37d72e2815744257ecc302d5dae` |

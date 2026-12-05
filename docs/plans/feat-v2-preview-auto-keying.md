# 实施计划（方案 A 小单）：V2 设计稿预览自动采样讲师原片绿幕色

> 状态：**Harris 已于 2026-12-05 明确选定方案 A 并授权在干净分支 `feat/v2-preview-auto-keying` 由 Codex 一次执行。**
> - **Codex 额度预检快照（派发前实测）**：5 小时窗口剩余 **46.0%**（重置 2026-12-05 14:05:53 PST，3 小时 12 分），每周窗口剩余 **45.0%**（重置 2026-12-11 00:01:21 PST，5 天 13 小时 7 分）；均高于阈值（5 小时 20% / 每周 10%），结论：**可派发 Codex**。日志来源：`C:\Users\admin\.codex\sessions\2026\12\05\rollout-2026-12-05T10-05-48-01a24762-2444-7621-b20b-f3bc7c156d1c.jsonl`（记录时间 `2026-12-05T18:13:56.934Z`）。
> - **测试基线**：`main` @ `7eb2475`，全量 **626 项（625 通过，1 项已批准跳过，0 失败）**。

---

## 1. 目标说明

解决全新 V2 项目（如 `汽车实验学 / 8-4`）因隐藏旧版手动抠像界面导致 `project.keying` 与 `lesson.keying` 为空、设计稿进入 `storyboard_render` 阶段时被 `presenter_png()` 报错「请先从当前讲师原片取色并确认抠像参数」阻断的问题：

- **仅在 V2（`project.get('workflow_version') == 2`）且未配置 `keying` 颜色时**，`presenter_png()` 自动从本课讲师原片当前抽帧边缘绿幕区域采样主绿幕色（`0xRRGGBB`），配合温和默认参数（`method='colorkey'`, `similarity=0.12`, `blend=0.05`, `despill=0.5`, `scale=1`, `x=0`, `y=0`）生成设计稿预览图及 `audit_alpha`（供头顶检测）。
- 标明 `source: 'fallback'`（含 `usage` 与 `reason`），**绝不写回或污染 `project['keying']` / `lesson['keying']`**；不改变 V1 项目缺失抠像参数时的报错门禁；不改变后续 `.prproj` 离线导出的抠像逻辑。

---

## 2. 改动文件路径

| 序号 | 操作 | 路径（相对 `shijing-workbench-git/`） | 改动要点 |
| --- | --- | --- | --- |
| 1 | MODIFY | `拾璟工作台/production_layered_design.py` | 新增 `sample_green_screen_color(image)` 与 `preview_keying_fallback(main_video, source_second, work_dir)`；在 `presenter_png()` 中当 `project.get('workflow_version') == 2` 且当前 `settings` 无 `color` 时自动采样生成仅用于预览的 fallback 抠像参数（清理临时采样帧，不修改 `project` / `lesson`）。 |
| 2 | MODIFY | `拾璟工作台/tests/test_production_layered_design.py` | 新增 3 项测试：① 边缘绿幕色采样（忽略中心深色人物与最外黑边）；② V2 缺失 `keying` 时 `presenter_png()` 自动抠像生成透明 PNG 与 `audit_alpha` 且不写回 `project/lesson`；③ V1 缺失 `keying` 时仍抛 `ValueError('请先从当前讲师原片取色并确认抠像参数')`。 |
| 3 | NEW | `docs/reports/feat-v2-preview-auto-keying-report.md` | Codex 执行交付报告（含额度预检快照、全量测试计数 `626 + N`、2 个改动文件的实算 SHA-256）。 |

---

## 3. 接口与采样约定

- `sample_green_screen_color(image)`：接收 PIL `Image`（转 RGB），跳过最外侧 2% 边缘（防黑边/布边），采集左侧 2%–14%、右侧 86%–98%、顶部 2%–12% 区域像素；优先在偏绿像素（`G > R + 15` 且 `G > B + 15` 且 `G >= 60`）不少于 50 个时取中位数 RGB 格式化为 `0xRRGGBB`；否则回退取采集区域整体中位数 RGB。
- `preview_keying_fallback(main_video, source_second, work_dir)`：用 `MEDIA_BIN / 'ffmpeg.exe'` 抽取该时刻单帧临时 PNG，调用 `sample_green_screen_color()` 取色后立即删除临时帧，返回带 `'source': 'fallback'` 标记的预览抠像参数字典。

---

## 4. 禁止范围

1. 禁止改动清单以外的任何业务文件或既有测试断言。
2. 禁止将预览 fallback 参数写回 `project['keying']`、`lesson['keying']` 或观测/基线文件。
3. 禁止放松 V1 项目缺失抠像参数时的校验门禁。
4. 禁止触碰红线文件及同级运行目录 `../拾璟工作台/`、`../拾璟数据/`。

---

## 5. 验收标准

- [ ] `sample_green_screen_color()` 对带中心人物和外圈黑边的绿幕图准确返回绿幕区域主色 `0xRRGGBB`。
- [ ] V2 项目且 `keying` 为空时，`presenter_png()` 成功输出 RGBA 透明人物预览 PNG 与 `audit_alpha`，背景绿幕区域变透明、中心人物保留不透明，且 `project` 与 `lesson` 中均不出现被写入的 `keying`。
- [ ] V1 项目且 `keying` 为空时，`presenter_png()` 仍抛 `ValueError('请先从当前讲师原片取色并确认抠像参数')`。
- [ ] 全量单测 `626 + N` 项全过（仅既有 1 项批准跳过，0 失败）；`git -c core.whitespace=cr-at-eol diff --check` 零告警；报告中 2 个改动文件实算 SHA-256 逐字节一致。

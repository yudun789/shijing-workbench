# 阶段五施工计划：交付可追溯、多课模板复用、同屏删剪、转场节奏学习与架构治理

> **状态**：已获 Harris 批准（3 项拍板全部确认）；**暂缓派发实施，待阶段四浏览器 3 项体验与校验修复复验通过后再切分支启动 5A**
> **基线 commit**：`412b73dc24854db0503faacebbd3f239e2da48e6`（`main`，764 项单测通过；阶段四浏览器 3 项修复合并后以最新 `main` 为准）
> **工作分支**：`feat/stage5-multilesson-and-governance`（同分支分 **5A / 5B / 5C** 三批推进，5A/5B 完成后各发简要 interim 汇报，三批后统一验收）
> **依据文档**：《拾璟工作台问题报告与优化方案》（`BUG-21 / BUG-24 / BUG-25`、§7.2、§8、§10、回归用例 `T18` / `T19`）、阶段三单列排期的「样品转场 1 秒变速节奏学习」、[AGENTS.md](../../AGENTS.md)、[HANDOFF.md](../HANDOFF.md)
> **执行前提不变**：8-4 仅作流程测试课样本，**全量实现均为通用逻辑、零 8-4 硬编码**；不触碰生产数据与 V1/V2/V3；8-4 不结项；设计质量优化后置；离线 MP4 保持 `offline_preview` 口径，正式交付仍以 Premiere `.prproj` 与宿主验收为准。

---

## 一、已拍板的 3 项约定

1. **三批节奏**：同分支 `feat/stage5-multilesson-and-governance` 分 **5A → 5B → 5C** 三批推进，5A 与 5B 过隔离副本复核后各发简要 interim 汇报，5C 完成后统一交付验收。
2. **样品转场 1 秒变速方案（方案 A）**：从项目样片工程学习包装转场片段的 `source_duration`、`target_duration` 与 `speed_ratio`，经人工确认后由 `motion_packaging()` 预渲染带 Alpha 通道的目标时长转场片段，同时供 PR 顶轨与 `ApprovedTimeline['transition_overlays']` / 离线 MP4 1:1 消费；**未经人工确认或无样片证据时绝不修改时长**。
3. **§10 轮询与模块拆分边界**：采用「轻量摘要接口 `/api/production-summary` + 按版本号/课节变化按需拉取」（SSE 列为后续可选），模块拆分采用「新职责独立建模块 + 优先拆解最重文件并保留旧符号兼容重导出」，存储治理坚持「只扫描、审批后清理非交付缓存、默认零删除」。

---

## 二、三批实施范围

### 批次 5A：交付可追溯与多课模板闭环（`BUG-21`, `BUG-24`, `BUG-25` + §8，覆盖 `T18`）
1. **BUG-21（只追加交付索引 + 恢复快照前影响预览）**
   - 新增 `拾璟工作台/production_delivery_index.py`：维护项目级只追加索引 `deliveries_index.json`（绝不因 `restore_version` 删除既有记录）；新增 `preview_restore_version` 预览恢复影响范围；恢复旧快照后仍保留所有历史交付版本下载入口并标明与当前制作状态的关系（`current` / `newer_than_restored` / `historical`）。
2. **BUG-24（交付下载文件名冻结 + Windows 安全命名 + 历史映射）**
   - 交付登记时固化 `lesson_name_at_delivery`、`download_basename`、`version` 与各文件映射（`ext`, `filename`, `sha256`）；统一处理 Windows 保留名（`CON/PRN/AUX/NUL/COM1-9/LPT1-9`）、非法字符与长度上限；旧版记录保留稳定只读映射，改课名不污染历史下载名（`T18`）。
3. **BUG-25 + §8（两层模板筛选排序、推广范围与多课看板）**
   - [production_template_library.py](../../拾璟工作台/production_template_library.py) 将「主动加入优先（`preferred`）」「排除（`excluded`）」「允许新创（`allow_novel`）」与「实际使用（`used_count`）」分开建模统计；`production_storyboard_p1.py` / `production_storyboard_job.py` 真正按优先级筛选并逐幕记录 `skeleton_decision`（候选排序、推荐原因、实际选用项、未选/新创原因）。
   - 前端新增 `web/production_multilesson.js` 并扩展 `web/production_project_rules.js`：骨架支持优先/排除/允许新创配置、逐幕审核通过后五态推广范围（仅本幕 / 整课 / 本项目 / 提议加入公共库 / 忽略）与影响预览；新增项目级「多课看板」与按课隔离失败的批量调度。

### 批次 5B：同屏删剪工作台与样品转场 1 秒变速节奏学习（§7.2 + 转场节奏学习）
1. **§7.2 删剪确认同屏工作台与专业快捷键**
   - 新增 `拾璟工作台/web/production_cuts_workspace.js`：左栏可点击跳转的句级口播/文稿/差异，中栏播放器 + 波形 + 原片/粗剪循环对比，右栏建议 + 待删区间 + 合并后净删时长/影响幕数汇总，底部双时间轴（原始时间 ↔ 剪后时间）；支持 `Space`、`J/K/L`、`I/O`、`Enter`、`Delete`、`Ctrl+Z`、`←/→`、`Ctrl+Enter` 快捷键，文本输入焦点下自动禁用。
2. **样品转场 1 秒变速节奏学习（通用逻辑，零 8-4 硬编码）**
   - 通用解析样片 `.prproj` 包装转场片段的时间线时长与源素材时长比，写入可审计学习项 `stinger_pacing`（`confirmed: false` 默认待确认）；人工确认后由 `production_nle.py` `production_transition_track()` 与 `production_backgrounds.py` `motion_packaging()` 按目标时长预渲染带 Alpha 转场片段，使 PR 顶轨与 `ApprovedTimeline['transition_overlays']` / 离线 MP4 1:1 严格一致。

### 批次 5C：轻量化轮询提速、存储审计治理与增量模块拆分（§10，覆盖 `T19`）
1. **轻量状态摘要与按需拉取（`T19`）**：新增 `/api/production-summary?project=<id>`，前端 4 秒轮询改拉摘要、按 `revision`/课节任务变化按需拉取完整视图，网络失败保留草稿；通过 24 课合成项目量化响应耗时与传输量降幅。
2. **存储占用扫描与安全清理审批**：新增 `拾璟工作台/production_storage.py`，只读扫描 `versions/*.json`、历史 `work/`、渲染缓存与孤立临时文件，交叉核对所有 `.prproj` 与 `deliveries_index.json` 引用，严格区分受保护正式交付与可重建缓存；`clean_storage` 须显式二次审批与锁内复核，默认零删除。
3. **增量模块拆分**：新职责独立建模块，优先拆解最重文件并保留旧符号兼容重导出，零破坏既有测试。

---

## 三、允许改动文件清单（均位于 `shijing-workbench-git/` 下）

- 新增后端：`拾璟工作台/production_delivery_index.py`、`拾璟工作台/production_storage.py`
- 修改后端：`拾璟工作台/production_service.py`、`拾璟工作台/production_premiere_offline.py`、`拾璟工作台/production_template_library.py`、`拾璟工作台/production_storyboard_p1.py`、`拾璟工作台/production_storyboard_job.py`、`拾璟工作台/production_nle.py`、`拾璟工作台/production_backgrounds.py`、`拾璟工作台/app.py`
- 新增/修改前端：`拾璟工作台/web/production_multilesson.js`、`拾璟工作台/web/production_cuts_workspace.js`、`拾璟工作台/web/production.js`、`拾璟工作台/web/production_project_rules.js`、`拾璟工作台/web/index.html`、`拾璟工作台/web/production.css`
- 新增测试：`拾璟工作台/tests/test_stage5_delivery_and_templates.py`、`拾璟工作台/tests/test_stage5_cuts_and_stinger_pacing.py`、`拾璟工作台/tests/test_stage5_perf_and_storage.py`

---

## 四、禁止范围与统一验收标准

- 禁止 8-4 硬编码；8-4 不结项；不触碰运行目录、生产数据与 V1/V2/V3；不自动删除任何磁盘文件；不修改 `native-*.xml.gz`、`skeletons.json`、`v1.json`、`docs/HANDOFF.md`（合并时再更新）；不放宽既有测试断言。
- 统一验收：全量单测全绿、22+ JS `node --check` 零错、`git diff --check` 零告警；隔离 8-4 演练 `T18`、模板筛选排序、样品转场 1 秒变速 PR/MP4 1:1 核验、`T19` 24 课性能基准与存储扫描审批；真 8-4 `project.json` SHA-256 零变动。

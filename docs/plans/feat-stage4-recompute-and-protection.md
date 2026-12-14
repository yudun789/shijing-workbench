# 阶段四施工计划：皮肤校验、精修保护、局部重算与额度可控

> **状态**：已获 Harris 批准（同分支 `feat/stage4-recompute-and-protection` 分 **批次 4A** 与 **批次 4B** 两批推进；4A 过隔离副本复核后发简要 interim 汇报再开 4B，阶段四完成后统一验收）
> **基线 commit**：`14e79a6266ae75add06aad05aec81a1e82b122e9`（`main`）
> **工作分支**：`feat/stage4-recompute-and-protection`
> **依据文档**：《拾璟工作台问题报告与优化方案》（`BUG-15 / BUG-20 / BUG-22`、§7.1、§7.3、§7.4、§9、回归用例 `T15` / `T19` 草稿保护）、[AGENTS.md](../../AGENTS.md)、[HANDOFF.md](../HANDOFF.md)
> **执行前提不变**：8-4 仅作流程测试课样本，**全部实现均为通用逻辑、零 8-4 硬编码**；不触碰生产数据与 V1/V2/V3；8-4 不结项；设计质量后置；**样品转场 1 秒变速节奏学习列入后续排期**；离线 MP4 仍标 `offline_preview`，正式交付以 Premiere `.prproj` 工程与宿主验收为准。

---

## 一、分批范围与已确认约定

### 批次 4A：皮肤校验、保存解耦与前端精修保护（`BUG-15`, `BUG-20`, `BUG-22` + §7.4 高优项）
1. **BUG-15（P1，「统一插画」风格描述入口与保存校验，对应 T15）**
   - 必填口径（已拍板）：**媒介（`medium`）/ 线条（`line_style`）/ 用色（`palette`）必填**；**材质（`texture`）/ 透视（`perspective`）/ 参考图（`references`）/ 禁用项（`forbidden`）可选**；支持前端与后端自动合成 `image_style_description` 并允许在统一插画下保存。
   - 后端 [production_template_library.py](../../拾璟工作台/production_template_library.py) `approve_skin()` 与 [production_service.py](../../拾璟工作台/production_service.py) `template_approve_skin` 接收 `image_style_spec` 与 `image_style_description`；当 `image_style == '统一插画'` 时，在保存入口即复用 [production_storyboard_p1.py](../../拾璟工作台/production_storyboard_p1.py) `style_identity()` 同一校验口径拦截缺项。
   - 前端 [web/production_project_rules.js](../../拾璟工作台/web/production_project_rules.js) 在项目皮肤面板选择「统一插画」时展开结构化表单并提供「带入样片建议」按钮（仅填草稿，须用户确认后保存）。
2. **BUG-20（P2，项目保存与复盘文件同步解耦 + 幂等去重）**
   - [production_store.py](../../拾璟工作台/production_store.py) `save()` 以 `versions/*.json` 与 `project.json` 原子写入为唯一成功准绳；随后同步复盘文件（`production_revision_memory.sync()`）若遇文件占用/`OSError`，不回滚、不抛错，记录独立同步状态 `memory_sync: {"status": "pending", "revision": ..., "error": ..., "at": ...}` 并向前端透出温和提示「项目已保存，复盘文件待同步」；下次状态读取或保存时自动重试补同步。
   - 支持可选 `client_op_id` 幂等去重，防止用户在同步待补期间重试造成重复提交或虚假版本冲突。
3. **BUG-22 + §7.4 高优项（P2，前端精修草稿保护、多选对齐参照与键盘微移）**
   - [web/production_layers.js](../../拾璟工作台/web/production_layers.js) & [web/production.js](../../拾璟工作台/web/production.js) & [web/production_layers.css](../../拾璟工作台/web/production_layers.css)：
     - 按 `(scene_id, layer_id)` 保留本地未保存草稿 `layerDrafts`；4 秒后台轮询刷新时若有未保存草稿或正在编辑输入框，保留草稿不被重绘覆盖，并显示「存在未保存改动」提示。
     - 切层、点对齐或切幕前检测未保存草稿：弹窗/确认提示先保存或放弃，防止误丢文本/坐标精修。
     - 多选对齐与分布升级：支持切换对齐参照（**选区边界 / 关键对象（当前主选图层）/ 画板 1920×1080**）；点击多选集合内图层拖动不退回单选；等距分布若出现负间距（`gap < 0`）导致重叠，先明确提示负间距像素并需确认后执行。
     - 键盘微移：非文本输入焦点下，方向键移动 `1 px`，`Shift + 方向键` 移动 `10 px`（防抖保存，支持撤销）。

### 批次 4B：设计 5 步可恢复、配图缓存增强、Codex 额度台账与开工预检（§7.3 + §9 + §7.1）
1. **§7.3 设计任务 5 步可恢复与配图复用缓存升级**
   - [production_storyboard_job.py](../../拾璟工作台/production_storyboard_job.py) 显式落盘 5 个带输入/输出摘要的可恢复步骤（`step_checkpoints.json`）：① `plan_anchors` → ② `layout_image_plan` → ③ `generate_images` → ④ `render_layers` → ⑤ `visual_review`；断点恢复逐步骤比对输入摘要，未变步骤直接复用。
   - `attach_images()` 配图复用缓存键升级为复合键 `image_cache_key(full_prompt_sha256, aspect_ratio, skin_version, model, composition, reference_hashes, policy_version)`，换皮肤/比例/参考图绝不误复用旧图。
2. **§9 Codex 额度预检接入配图派发与调用/复用台账 `calls`**
   - 新增 `拾璟工作台/production_quota.py`（复用 `scripts/check-codex-quota.py` 同源本地日志解析口径，零外部网络请求）：
     - 每次 `attach_images()` 实际派发 Codex 生图前检查 5 小时与每周剩余额度；默认阈值 **5 小时剩余 < 20% 或每周剩余 < 10%** 自动暂停（支持项目/全局配置）；**额度日志读取失败时显式提示并暂停等待人工确认，绝不静默放行消耗**；未经确认绝不自动切换模型或重复消耗。
   - 补齐 `project['calls']` 与任务级明细：每次配图无论首次生成、缓存复用、重试、额度暂停或失败，均写入结构化记录（`project_id, lesson_id, job_id, step, model, cache_hit, status, elapsed_seconds, failure_category, quota_snapshot`），并在前端展示预计生图数、缓存命中数与当前剩余额度。
3. **§7.1 课节入口开工预检摘要**
   - [production_workflow.py](../../拾璟工作台/production_workflow.py) 新增只读聚合函数 `lesson_readiness_preflight(project, lesson, store)`，集中核查 4 组依赖（素材与声音、脚本与课件、设计与讲师/皮肤、输出条件含编码器/磁盘余量/额度快照），给出「可继续 / 需确认 / 被阻断」三态结果与直达定位，只拦截缺项步骤。

---

## 二、允许改动文件清单

### 批次 4A 允许改动文件（均位于 `shijing-workbench-git/` 下）
- 修改：
  - `拾璟工作台/production_template_library.py`
  - `拾璟工作台/production_storyboard_p1.py`
  - `拾璟工作台/production_store.py`
  - `拾璟工作台/production_service.py`
  - `拾璟工作台/web/production_project_rules.js`
  - `拾璟工作台/web/production_layers.js`
  - `拾璟工作台/web/production.js`
  - `拾璟工作台/web/production_layers.css`
- 新增/修改测试：
  - `拾璟工作台/tests/test_stage4_skin_and_protection.py`
  - `拾璟工作台/tests/test_production_template_library.py`
  - `拾璟工作台/tests/test_production.py`

### 批次 4B 允许改动文件（均位于 `shijing-workbench-git/` 下）
- 新增：
  - `拾璟工作台/production_quota.py`
  - `拾璟工作台/tests/test_stage4_recompute_and_quota.py`
- 修改：
  - `拾璟工作台/production_storyboard_job.py`
  - `拾璟工作台/production_storyboard_images.py`
  - `拾璟工作台/production_workflow.py`
  - `拾璟工作台/production_service.py`
  - `拾璟工作台/web/production.js`

---

## 三、禁止范围
1. 禁止混入阶段五内容（不做 `BUG-21` 只追加交付索引、`BUG-24` 下载名冻结、`BUG-25` 多课看板/存储治理、§7.2 删剪同屏重构、§10 大文件拆分与 SSE 改造）或样品转场 1 秒变速节奏学习（另行排期）。
2. 禁止任何 8-4 硬编码；8-4 不结项；不触碰运行目录、生产数据与 V1/V2/V3。
3. 禁止修改 `native-*.xml.gz`、`skeletons.json`、`v1.json`、`docs/HANDOFF.md`（验收合并时再更新）；禁止放宽既有 740 项测试断言。

---

## 四、验收标准

### 批次 4A 准出（完成后发 interim 汇报再开 4B）
- [ ] 全量 Python unittest 通过（基线 740 只增不减，唯一跳过仍为既定退役夹具）；`node --check` 覆盖全部改动 JS 文件零错误；`git diff --check` 零告警。
- [ ] 通过 `T15`：选「统一插画」时缺媒介/线条/用色被保存接口与 `style_identity()` 一致拦截；补全后保存成功并可生成 `image_style_description` 供 `style_identity()` 通过；可选字段正确入库。
- [ ] 通过 `BUG-20` 故障注入测试：模拟 `production_revision_memory.sync()` 抛 `PermissionError`，验证 `project.json` 与 `versions/*.json` 仍保存成功且返回 `memory_sync.status == 'pending'`；重复 `client_op_id` 幂等不报错；解除占用后自动补同步。
- [ ] 通过 `BUG-22` 前端逻辑与 Node 核验：未保存草稿在轮询重绘后保留、切层/对齐前提示、三类对齐参照（选区/关键对象/画板）、负间距分布预警与方向键 1px / Shift+方向键 10px 微移。
- [ ] **8-4 隔离副本真实产物复核**：在隔离副本演练 `BUG-15` 皮肤保存校验、`BUG-20` 占用注入保存解耦与自动补同步，确认真 8-4 `project.json` SHA-256 零变动。

### 批次 4B 与阶段四最终准出（统一交付 Harris 验收）
- [ ] 全量 Python unittest 通过（740 + 4A + 4B 全绿）；`node --check` 与 `git diff --check` 零告警。
- [ ] 通过 §7.3 测试：5 步检查点落盘与断点恢复复用未变步骤；配图缓存键任一维度（提示词、比例、皮肤版本、模型、构图、参考图哈希、策略版本）变化即缓存失效，未变即命中复用。
- [ ] 通过 §9 测试：额度 `< 20%`（5h）或 `< 10%`（weekly）或日志读取失败时自动暂停并回报详情、不静默消耗；`calls` 准确记录首次生成/缓存复用/额度暂停/失败明细。
- [ ] 通过 §7.1 测试：`lesson_readiness_preflight` 对 8-4 隔离副本与缺项合成课返回准确三态与跳转锚点。
- [ ] **8-4 隔离副本复核 + Harris 浏览器实机核对清单（Neon 不代签）**：统一插画皮肤录入保存、精修防丢稿/关键对象对齐/负间距提示/方向键微移、开工预检卡片与调用/额度明细展示。

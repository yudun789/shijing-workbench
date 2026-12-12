# 阶段二施工计划：成果保护、并发可控与结项兼容

> **状态**：已获 Harris 批准（同分支 `fix/stage2-protection-and-closing` 分 **批次 2A** 与 **批次 2B** 两批执行；2A 过隔离副本复核后发简要 interim 汇报，再继续 2B，最后统一验收）
> **基线 commit**：`a40a112255b05a8b9202e0bfbcc6545a243a5e63`（`main`）
> **工作分支**：`fix/stage2-protection-and-closing`
> **依据文档**：《拾璟工作台问题报告与优化方案》（22 页）、[AGENTS.md](../../AGENTS.md)、[HANDOFF.md](../HANDOFF.md)、本机通用规则基线 `v1.json`（SHA-256 `4D7A36E4D259FC788402D873EB16A022D6BF294B703D0110D39E24C4069D02A8`）
> **执行前提**：8-4 仅作流程测试课样本，**全部修复均为通用逻辑、零 8-4 专用硬编码**；不触碰/覆盖生产数据与 V1/V2/V3；8-4 本身不结项；设计质量提升后置；验收看隔离副本真实产物证据，不只看测试全绿。

---

## 一、目标与分批范围

### 批次 2A：人工成果保护、并发状态机与批量删剪/收音差异（7 项）
- **BUG-13（P1）**：单幕退改可能覆盖其他幕人工精修（改为以当前 `project.json` 实时状态为基准，仅替换目标幕并校验非目标幕签名零漂移）
- **BUG-14（P1）**：精修/撤销后未完整重做本地确定性质量校验（复用完整本地确定性检查，保护人工精修与撤销链路）
- **BUG-16（P1）**：任务暂停或取消后仍有机会被旧内存对象写回登记为成功（引入 `run_id`、`state_version`、受控状态机与提交前锁内复核）
- **BUG-17（P1）**：旧粗剪任务可能拦住新版试听/粗剪视频（按 `(project_id, lesson_id, kind, input_version, rough_signature)` 去重并在旧任务退出时自动补齐最新版本试听/视频）
- **BUG-18（P1）**：批量删剪可能静默跳过未启用区间（区分已启用/未启用/待审核/新增，自动启用命中未启用区间、合并重叠区间并返回结构化回执）
- **BUG-23（P2）**：批量删剪满 100 段叠加当前选区共 101 段整批被拒且缺前置校验（前端按含当前选区后的最终总数预检，超限保留清单提示拆批）
- **BUG-19（P1）**：重新选择收音或调整同步偏移后文稿差异可能仍来自旧口播（拆分 Word/PPT 解析缓存与口播差异比对，换收音/改偏移清空旧差异并在新转写后重算）

### 批次 2B：帧率冻结、双交付独立恢复与结项兼容（3 项，`BUG-26` 置于阶段二末尾）
- **BUG-10（P1）**：帧率确认未绑定每一次工程生成（出工程前强制当次确认卡，展示课节、版本号、`25/30 fps` 与交付项，确认后冻结 `fps` 与 `fps_confirmed: true` 至任务与全链路回读）
- **BUG-06（P1）**：工程完成后成片失败无法独立恢复（分阶段登记 `pr_written / pr_verified / movie_rendered / movie_verified`，保留已通过工程版本号、路径、SHA-256 与工程回读报告，新增 `premiere_movie_retry` 仅重做成片与成片回读，沿用原 `Vn` 与原 `.prproj` 不跳号、不覆写、不改 `project_sha256`）
- **BUG-26（P2→P1，置于阶段二末尾）**：新版 `premiere_project` 交付类型贯通结项归档与模板提炼（建立统一交付读取适配器兼容新旧结构，统一 5 态交付判定，覆盖旧版、新版已验收、仅有工程、成片缺失、验收未通过 5 种数据验证）

---

## 二、改动文件路径（严格限定范围）

### 批次 2A 允许改动文件（均位于 `shijing-workbench-git/` 下）
- 后端：
  - `拾璟工作台/production_storyboard_job.py`（BUG-13）
  - `拾璟工作台/production_layered_design.py`（BUG-13, BUG-14）
  - `拾璟工作台/production_storyboard_p1.py`（BUG-14）
  - `拾璟工作台/production_service.py`（BUG-16, BUG-17, BUG-18, BUG-19, BUG-23）
  - `拾璟工作台/production_pipeline.py`（BUG-14, BUG-16, BUG-17, BUG-19）
  - `拾璟工作台/production_workflow.py`（BUG-19）
- 前端：
  - `拾璟工作台/web/production.js`（BUG-18, BUG-19, BUG-23）
  - `拾璟工作台/web/production_agent_workflow.js`（BUG-17, BUG-18）
- 测试：
  - `拾璟工作台/tests/test_production_storyboard_job.py`（`T05`, BUG-14）
  - `拾璟工作台/tests/test_stage2_protection_and_cuts.py`（新建：`T12, T13, T14`）

### 批次 2B 允许改动文件（均位于 `shijing-workbench-git/` 下）
- 后端：
  - `拾璟工作台/production_premiere_layers.py`（BUG-10）
  - `拾璟工作台/production_premiere_offline.py`（BUG-06, BUG-10）
  - `拾璟工作台/production_pipeline.py`（BUG-06, BUG-10）
  - `拾璟工作台/production_service.py`（BUG-06, BUG-10）
  - `拾璟工作台/production_workflow.py`（BUG-06, BUG-26）
  - `拾璟工作台/production_knowledge.py`（BUG-26）
  - `拾璟工作台/production_template_library.py`（BUG-26）
- 前端：
  - `拾璟工作台/web/production.js`（BUG-06, BUG-10）
  - `拾璟工作台/web/production_workflow.js`（BUG-10）
- 测试：
  - `拾璟工作台/tests/test_premiere_fps.py`（`T07`）
  - `拾璟工作台/tests/test_agent_premiere_flow.py`（`T11`）
  - `拾璟工作台/tests/test_production_template_library.py`、`拾璟工作台/tests/test_production_knowledge.py`（`T17`）

---

## 三、接口与数据结构约定

### 3.1 单幕退改基准保护（BUG-13）
- `production_storyboard_job.py:prior_version(lesson)`：保留旧会话 `storyboard-plan.json` 的规划元数据，但用当前 `project.json` 中 `lesson['scenes']` 的实时状态（图层坐标、文字、图片路径、出场时间、透明度等）构建 `draft['scenes']` 基准；若单幕退改（`target is not None`），记录 `retained_signatures = {s['id']: scene_signature(s) for i, s in enumerate(lesson['scenes']) if i != target}`。
- `scope_revision(plan, draft, previous, index)`：仅采用目标幕 `index` 的新规划与草稿，所有非目标幕强制原样沿用基于当前 `project.json` 的 `previous`。
- `production_layered_design.py:publish(..., target_scene_id=None, retained_signatures=None)`：
  - 当 `target_scene_id` 非空时，在 `store.mutate` 锁内逐幕比对当前 `target['scenes']` 中全部非目标幕的 `scene_signature` 与 `retained_signatures`，发现任何意外漂移立即抛出 `ValueError` 中止提交；
  - 仅替换 `target_scene_id` 幕的内容（清空该幕 `approval` 与整课 `design_approval`，刷新该幕视觉绑定并追加历史记录），**原样保留其余所有幕对象（图层、人工坐标、`approval`、`history`、`edit_log` 及已通过的 `visual_bindings`）**；
  - `require_current()` 在单幕发布后仍必须能通过全课与单幕校验（兼容单幕发布后 `draft.json` / `manifest.json` 摘要与保留幕状态一致）。

### 3.2 精修与撤销完整确定性检查（BUG-14）
- 在 `production_layered_design.py` 抽离共享校验入口 `validate_scene_deterministic(project, lesson, scene)`，复用 `production_storyboard_p1.py` 的本地确定性检查项：
  1. 文字越出画布与已确认正文安全框；
  2. 讲师头顶安全框（不得出画）；
  3. 深色底框占比上限；
  4. 教学配图可见尺寸/比例与容量；
  5. 文字与关键元素遮挡；
  6. 若该幕含 `storyboard_p1` 跳帧/口播锚点元数据，核对对应确定性规则（按改动增量校验，不因未改动旧项阻断无关编辑）。
- 在 `apply_edit`、`undo`、`restore_history` 与 `approve_scene` 中统一调用 `added_layer_issues()` / `validate_scene_deterministic()`，确保存量已通过的微调不被误伤，新增违规立即拦截；撤销恢复后同时复原确定性状态。

### 3.3 任务并发状态机与旧粗剪版本衔接（BUG-16, BUG-17）
- 任务对象新增字段：
  - `run_id`: 每次进入执行或 `resume` 重试生成唯一执行编号；
  - `state_version`: 整数，每次状态迁移递增；
  - `status`: 增加 `cancelling` 过渡态（运行中收到取消 → `cancelling`，后台线程退出落终态 `cancelled`；排队中收到取消 → 直接 `cancelled`）。
- 所有状态写回点（`service._loop()`、`service.progress()`、`service.action('job', ...)`、`production_pipeline.py:update()` 提交前）全部在 `self.lock` 下重读磁盘任务 JSON 并校验 `live['run_id'] == j['run_id']` 且 `live['status'] not in {'paused', 'cancelling', 'cancelled'}`；不满足时放弃写回并抛出受控取消异常，绝不把已取消/暂停任务写回为 `done` 或覆盖当前课节数据。
- `rough_audio` / `rough_video` 去重与补齐（BUG-17）：
  - 任务记录 `rough_signature = rough_audio_signature(lesson)`；
  - `service.queue()` 仅在同课节、同 `kind`、同 `input_version`、同 `rough_signature` 且 `status in {'queued', 'running'}` 时拦截重复；旧粗剪运行时允许新版本入队（并将过期 `queued` 任务标为 `superseded`）；
  - 任意 `rough_audio` / `rough_video` 任务退出时在 `finally` 检查最新课节状态：若 `cut_reviewed` 且当前 `rough_audio_signature` 缺少有效 `rough_audio`（或已有有效 `rough_audio` 但此前存在同版本/前版本 `rough_video` 需求且当前缺少同签名 `rough_video`），自动排队补齐。

### 3.4 批量删剪精确语义、回执与上限预检（BUG-18, BUG-23）
- 后端 `add_manual_cut`（`production_service.py`）：
  - 区分 `enabled`（`cuts` 中已启用）、`disabled`（`cuts` 中未启用）、`pending`（`cut_candidates` / `manual_cut_suggestions`）、`new` 四类状态；
  - 当 `apply_immediately=True` 时：命中 `disabled` 或 `pending` 区间直接转为启用（计入 `enabled_count`），命中已完全被现有启用区间覆盖的计入 `duplicate_skipped_count`，与已有启用区间或同批区间重叠时按原片时间轴求并集合并（计入 `merged_count`），全新区间计入 `added_count`；
  - 生成唯一 `batch_id` 标记本次新增/启用的删剪记录（支持按 `batch_id` 整批撤销，动作 `undo_cut_batch`，且绝不删除历史交付）；
  - 写入并随课节状态返回结构化回执 `last_cut_receipt`：
    ```json
    {
      "batch_id": "...",
      "input_version": 12,
      "selected_count": 8,
      "added_count": 4,
      "enabled_count": 2,
      "duplicate_skipped_count": 1,
      "merged_count": 1,
      "net_deleted_seconds": 32.6,
      "expected_body_duration": 418.4,
      "join_count": 9,
      "affected_scene_ids": ["L02", "L03"],
      "preview_signature": "..."
    }
    ```
- 前端 `web/production.js`：
  - 提交前先合并 `stagedCuts` 与当前已标记的有效选区，按最终请求段数检查 `<= 100`；若 > 100 段，**保留完整清单不清空、不截断**，明确提示移除或分批提交；
  - 提交后直接按后端 `last_cut_receipt` 渲染真实的新增/启用/合并/跳过数、净删秒数、预计正文时长与撤销本批入口，同时在 `web/production_agent_workflow.js` 准确展示当前版本试听/粗剪视频各自的排队/处理/完成/失败状态。

### 3.5 换收音或调偏移后文稿差异重算（BUG-19）
- `production_workflow.py:reset_transcript(lesson)`：
  - 保留未变的 `documents` / `media_library` / `documents_cache_signature` 解析缓存；
  - 显式清空 `script_differences = []`、`script_diff_basis = None`，设置 `script_diff_dirty = True`；
- `production_pipeline.py`：
  - 拆出独立辅助 `recompute_script_differences(lesson)`，计算 `basis = {'transcript_signature': digest(source_words), 'av_offset': av_offset, 'audio_path': selected_audio.path, 'script_fingerprint': ...}`；
  - `read_documents()` 仅在文档指纹变更（`documents_cache_signature` 不符）时重新解析 Word/PPT；否则复用缓存解析结果并只重算 `script_differences`；
  - `transcribe_audio()` 落盘新转写后自动调用 `recompute_script_differences()`（若已有 `script` 解析结果），确保 `prepare_editing` 一键处理绝不因旧 `documents_ready=True` 跳过新口播与脚本比对；
  - 前端展示本次比对依据（收音、偏移、转写摘要）并在 `script_diff_dirty` 时提示“收音或偏移已更新，待重算差异”。

### 3.6 帧率逐次确认冻结（BUG-10，批次 2B）
- `production_premiere_layers.py:resolve_project_fps(project, *, explicit_fps=None, require_confirmed=False, explicit_confirmed=None)`：
  - 当 `require_confirmed=True` 且传入 `explicit_fps` 时，必须同时满足 `explicit_confirmed is True`，否则抛出 `ValueError('生成 Premiere 工程前请明确确认本次目标帧率（25 或 30 fps）')`。
- `production_service.py` & `production_pipeline.py`：
  - 排队 `premiere_produce` 时将确认后的 `target_fps` 与 `fps_confirmation = {'fps': target_fps, 'confirmed_at': now(), 'lesson_id': lid, 'target_version': next_version}` 冻结到任务 JSON；若本次提交带了新的 `fps` 且 `fps_confirmed=True`，同步更新 `project['output']['fps']` 与 `fps_confirmed=True`；
  - 执行阶段 `check_gate(d, l, kind, j.get('options'))` 与 `produce_offline(..., fps=j['target_fps'])` 全程按任务冻结值校验，主序列、嵌套序列、图形流与成片回读全部一致核对。
- 前端 `web/production.js` & `web/production_workflow.js`：
  - 触发「后台生成 Premiere 工程」前弹出/展示本次交付确认卡（显示课节名、目标版本号 `Vn`、`25 / 30 fps` 选择器默认带当前下拉值、以及本次交付项清单），确认后将 `{fps, fps_confirmed: true}` 随任务提交。

### 3.7 双交付分阶段登记与成片失败独立恢复（BUG-06，批次 2B）
- `premiere_project` artifact 结构扩展：
  - `delivery_stages`: `pr_written`, `pr_verified`, `movie_rendered`, `movie_verified`（每项含 `status`, `at`, 可选 `error`）；
  - `delivery_status`: `pr_only | movie_failed | ready_for_host_review | host_passed | host_failed`。
- `produce_offline(..., on_pr_ready=None)`：
  - `.prproj` 写入与全部回读通过并原子替换正式路径后，立刻通过 `on_pr_ready(partial_artifact)` 落盘持久化至 `lesson['artifacts']`（`pr_written/pr_verified = passed`, `movie_rendered = running`）；
  - 随后渲染成片：成功则补全 `movie` 并置 `movie_rendered/movie_verified = passed`, `delivery_status = 'ready_for_host_review'`；失败则更新同一条 artifact 为 `movie_rendered = failed`, `delivery_status = 'movie_failed'`, 记录错误与失败回读报告路径（如有），**保留已完成工程的版本号、路径、SHA-256 与工程回读报告，不覆盖、不跳号、不误报整版已交付**。
- 新增 `retry_offline_movie(service, project, lesson, artifact, progress)` 与任务类型 `premiere_movie_retry`：
  - 严格校验 `artifact_id`、`project_sha256`、`design_signature` 与磁盘 `.prproj` 字节一致；
  - 沿用原版本号 `Vn`、原冻结 `fps` 与原工程目录，仅重跑 `render_offline_movie()` 与 `verify_offline_movie()`，补全同一 artifact，**绝不触碰原 `.prproj` 文件字节与 SHA-256**。
- 前端 `web/production.js`：当 `delivery_status === 'movie_failed'` 或缺成片时，保留 `.prproj` 与工程回读下载入口，单独展示成片失败原因和「仅重试渲染本版成片（Vn）」按钮。

### 3.8 结项与模板提炼兼容新版交付（BUG-26，批次 2B 末尾）
- 新增统一交付读取函数 `resolve_delivery(store, project, lesson)`（位于 `production_knowledge.py` 并供 `production_workflow.py`、`production_template_library.py` 共用）：
  - 兼容读取新版 `premiere_project`（`pr_project`、`movie`、`host_review`、`delivery_stages`）与旧版 `premiere_video`；
  - 返回统一 5 态：`project_ready` / `movie_ready` / `awaiting_host_review` / `accepted` / `needs_reverify`，附 `pr_path`、`pr_sha256`、`movie_path`、`movie_sha256`、`missing_reasons`；
  - 新版 `premiere_project` 仅在工程与成片均存在且哈希匹配、且 `host_review.status == 'passed'` 时判定为 `accepted`，方允许纳入 `template_deliveries()` 与 `prepare_closure()`；缺项或未验收时逐项返回清晰中文原因。

---

## 四、禁止范围

1. 禁止在阶段二混入阶段三～五功能（不改 PR/MP4 统一 IR BUG-04、不改音频混音 BUG-11、不改素材白名单 BUG-12、不改皮肤插画表单 BUG-15、不做大文件拆分）。
2. 禁止任何 8-4 专用硬编码；禁止对真实 8-4 执行结项操作。
3. 禁止直接修改运行目录 `D:\codex\codex-lvmu（SJ）\拾璟工作台\`；禁止修改生产库 `拾璟数据\`、`素材\`、`工具\` 与 8-4 现有 V1/V2/V3；禁止修改 `native-*.xml.gz`、`skeletons.json`、`v1.json`、`docs/HANDOFF.md`（交接文档待阶段二最终验收后再更新）；禁止放宽既有 704 项测试断言。

---

## 五、验收标准（逐项打勾）

### 批次 2A 准出（完成后发 interim 汇报再开 2B）
- [ ] 全量 Python unittest 通过（基线 704 只增不减，唯一跳过仍为既定退役夹具）；`node --check` 与 `git diff --check` 零告警。
- [ ] 通过 `T05`（BUG-13 单幕退改零漂移 + 漂移拦截）、BUG-14 确定性校验正向/反向注入、`T12`（BUG-16/17 并发取消与旧粗剪衔接）、`T13`（BUG-18/23 删剪分类/合并/回执/101 段超限保留清单）、`T14`（BUG-19 文档缓存复用与换收音差异重算）。
- [ ] **8-4 隔离副本真实产物复核**：在只读隔离副本实测单幕退改后其余 15 幕签名与首尾人名条坐标 `(177, 648)` / `(272, 621)` 100% 不变；实测批量删剪回执与换收音差异清空/重算真实落盘数据。

### 批次 2B 与阶段二最终准出（统一交付 Harris 验收）
- [ ] 全量 Python unittest 通过（基线 704 + 2A + 2B 新增用例全绿，唯一跳过仍为既定退役夹具）；`node --check web/production.js web/production_workflow.js web/production_agent_workflow.js` 全通过；`git diff --check` 零告警。
- [ ] 通过 `T07`（BUG-10 帧率逐次确认冻结与 25/30 fps 一致性）、`T11`（BUG-06 编码失败保留工程 + 仅重做成片不跳号不改 `.prproj` SHA-256）、`T17`（BUG-26 覆盖旧版、新版已验收、仅工程、成片缺失、验收未通过 5 种数据验证结项与模板提炼）。
- [ ] **8-4 隔离副本真实产物复核**：
  - [ ] 隔离副本故障注入成片失败 → 核对 `.prproj` SHA-256 与工程回读保留在位 → 执行 `premiere_movie_retry` → 核对版本号未跳号、`.prproj` SHA-256 零变化、补生成的 `.mp4` 与成片回读报告通过；
  - [ ] 隔离副本验证 `BUG-26` 结项读取在 `pending`（拦截并说明待宿主验收）与隔离模拟 `passed`（通过并生成候选）两种状态下的真实输出（绝不结项真实 8-4，原生产库 `project.json` SHA-256 前后零变化）。
- [ ] **Harris 实机 / 浏览器核对清单（Neon 不代签）**：
  - [ ] 浏览器核对出工程前帧率确认卡（改下拉框未单独保存直接确认出工程按选定值冻结）；
  - [ ] 浏览器核对批量删剪回执（新增/启用/合并/跳过与净删秒数）及 100 段超限保护；
  - [ ] 浏览器核对成片失败时的独立重试入口与已完成工程保留展示；
  - [ ] 若生成隔离 25/30 fps 对比工程，在 Premiere 26.0 抽检序列帧率与媒体链接。

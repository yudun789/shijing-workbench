# 阶段三施工计划：统一已批准时间线、音频规划与成片提速

> **状态**：已获 Harris 批准（同分支 `feat/stage3-unified-timeline` 分 **批次 3A** 与 **批次 3B** 两批推进；3A 过隔离副本复核后发简要 interim 汇报再开 3B，最后统一验收）
> **基线 commit**：`01af79ddc0cf62e7efd0a7b417ff8b831e86982a`（`main`）
> **工作分支**：`feat/stage3-unified-timeline`
> **依据文档**：《拾璟工作台问题报告与优化方案》（22 页，§4 BUG-04/11/12、§7.5/§7.6）、[AGENTS.md](../../AGENTS.md)、[HANDOFF.md](../HANDOFF.md)、本机通用规则基线 `v1.json`（SHA-256 `4D7A36E4D259FC788402D873EB16A022D6BF294B703D0110D39E24C4069D02A8`）
> **执行前提**：8-4 仅作流程测试课样本，**全部实现均为通用逻辑、零 8-4 专用硬编码**；不触碰生产数据与 V1/V2/V3；8-4 不结项；设计质量后置；**在统一时间线链路验收完成前，离线 MP4 仅作预览，正式交付以 Premiere `.prproj` 工程及宿主实机验收为准**。

---

## 一、目标与分批范围

### 批次 3A：素材注册表、共享音频规划、时间线 IR 底座与缓存/编码探针
- **BUG-12（P1）**：建立共享素材类型注册表 `production_asset_registry.py`，覆盖 `illustration`, `imagegen`, `ai_image`, `ppt`, `library`, `shared_library` 及全部包装角色，统一导入、设计、审核、PR 导出与 MP4 渲染的素材校验与 PR 位图白名单。
- **BUG-11（P1）**：建立共享音频规划 `AudioPlan`（位于 `production_approved_timeline.py`），统一 `source_start + av_offset` 整数帧算法（消除分别取整 vs 先相加再取整的 1 帧漂移）、负偏移前补静音、背景音乐默认覆盖 **`body`（仅正文，同时支持 `music_scope: "body" | "full"` 配置）**、增益与混音（关闭 FFmpeg `amix` 默认归一化 `normalize=0` + 防削波，让 PR 与 MP4 两端 0 帧偏差且人声响度一致）。
- **§7.5 底座 + §7.6 渲染缓存与 NVENC 探针**：
  - 建立 `ApprovedTimeline` 冻结数据结构底座（记录 `objects / timing / audio_plan / encoder / renderer_version / delivery_role: "offline_preview"`），并归档 `课节-V{n}-已批准时间线.json`；
  - 按源 SHA-256 与目标帧率缓存片头/片尾归一化结果与可复用包装/正文片段；
  - 每次渲染会话前执行 1 帧轻探针 `probe_nvenc_support()` 检测 `h264_nvenc` 可用性，不可用时自动回退 `libx264` 并在 `成片回读.json` 中显式记录 `encoder: {"requested", "actual", "fallback_reason"}`。

### 批次 3B：转场与关键帧统一消费、第三方近似与 PR 帧对照
- **BUG-04（P1）+ §7.5 完整闭环**：
  - 在 `production_premiere_layers.py` 中将最终写入 PR 的全部转场与关键帧结构化写入 `ApprovedTimeline`（效果类型、方向、起止帧、缓动、位移、透明度、缩放、依赖来源）；
  - 离线 MP4 渲染器消费 `ApprovedTimeline` 中的转场与动画：
    - **内置转场**（`Cross Dissolve` / `AE.ADBE Cross Dissolve New` / `Dip to Black` 等）：逐帧精确透明渐变复现；
    - **第三方插件转场**（如 `AE.AE_Impact_Plateau_Wipe`）：按精确起止帧映射为平滑方向擦除/淡入 FFmpeg 近似，并在 `课节-V{n}-成片回读.json`、`ApprovedTimeline` 与前端显式标注 `known_differences`（标注近似方式与「以 Premiere 宿主渲染为准」）；
  - 前端清晰区分离线预览 MP4 与 Premiere 宿主导出，展示 `known_differences`、编码器回退信息及 `已批准时间线.json` 下载入口。

---

## 二、改动文件路径（严格限定范围）

### 批次 3A 允许改动文件（均位于 `shijing-workbench-git/` 下）
- 新增：
  - `拾璟工作台/production_asset_registry.py`
  - `拾璟工作台/production_approved_timeline.py`
  - `拾璟工作台/tests/test_stage3_timeline_and_audio.py`
- 修改：
  - `拾璟工作台/production_storyboard_p1.py`（接入共享素材注册表）
  - `拾璟工作台/production_layered_design.py`（接入共享素材注册表）
  - `拾璟工作台/production_libraries.py`（接入共享素材注册表）
  - `拾璟工作台/production_premiere_timeline.py`（接入共享 `AudioPlan` 与整数帧音频取整）
  - `拾璟工作台/production_nle.py`（接入共享 `AudioPlan`，背景音乐默认 `body` 可配 `full`）
  - `拾璟工作台/production_premiere_offline.py`（接入共享素材注册表替换硬编码白名单；冻结并归档 `课节-V{n}-已批准时间线.json`）
  - `拾璟工作台/production_offline_movie.py`（消费 `AudioPlan` 与 `normalize=0` 混音；片头/片尾/包装与未变段缓存；1 帧 NVENC 探针与报告记录 `encoder`）

### 批次 3B 允许改动文件（均位于 `shijing-workbench-git/` 下）
- 修改：
  - `拾璟工作台/production_approved_timeline.py`（补全 `transitions`、`animations`、`known_differences` 字段与校验）
  - `拾璟工作台/production_premiere_layers.py`（回写完整结构化转场与关键帧记录供 `ApprovedTimeline` 汇总）
  - `拾璟工作台/production_premiere_offline.py`（将最终转场/关键帧/差异列表写入已批准时间线并传给离线渲染器）
  - `拾璟工作台/production_offline_movie.py`（消费 `ApprovedTimeline` 执行内置精准转场、第三方近似转场与关键帧；在成片回读写入 `known_differences`、`delivery_role` 与转场首/中/尾抽帧核验）
  - `拾璟工作台/web/production.js`（区分离线预览 MP4 与宿主导出，展示 `known_differences`、`encoder` 回退提示及 `已批准时间线.json` 下载入口）
- 测试：
  - `拾璟工作台/tests/test_offline_movie.py`
  - `拾璟工作台/tests/test_stage3_timeline_and_audio.py`
  - `拾璟工作台/tests/test_agent_premiere_flow.py`

---

## 三、接口与数据结构约定

### 3.1 共享素材类型注册表（`production_asset_registry.py`，BUG-12）
- 单一真源表 `ASSET_REGISTRY`：
  - 教学内容图：`illustration`、`imagegen`、`ai_image`、`ppt`、`library`、`shared_library`（全部 `allow_bitmap_in_pr = True` 并带明确中文保留依据）；
  - 包装美术：`background`、`full`、`side`、`intro`、`outro`、`namebar`、`teacher_namebar`、`transition`（全部 `allow_bitmap_in_pr = True`）。
- 共享函数：
  - `source_role(source)`（兼容 `base:<role>:...` 与 `<role>:...` 格式）；
  - `classify_source(source)`（返回注册表条目或 `None`）；
  - `is_teaching_source(source)`、`is_packaging_source(source)`、`pr_bitmap_reason(source)`（未注册角色返回 `None` 并在 PR 位图校验中抛明确 `ValueError` 拦截）。

### 3.2 共享音频规划 `AudioPlan`（`production_approved_timeline.py`，BUG-11）
- `build_audio_plan(project, lesson, *, fps, body_offset_frames, total_frames, voice_path, voice_duration_seconds, music_path=None, music_duration_seconds=None)`：
  - 统一整数帧取整：
    - `out_start = round(span['output_start'] * fps)`，`out_end = round(span['output_end'] * fps)`，`span_frames = out_end - out_start`；
    - `audio_start_frame = round((span['source_start'] + av_offset) * fps)`（先加再取整，消除分别取整的 1 帧漂移）；
    - `leading_silence_frames = max(0, -audio_start_frame)`；
    - `source_in_frame = max(0, audio_start_frame)`；
    - `available_frames = max(0, min(span_frames - leading_silence_frames, voice_duration_frames - source_in_frame))`；
    - `trailing_silence_frames = max(0, span_frames - leading_silence_frames - available_frames)`。
  - 背景音乐策略：
    - 从 `project.get('output', {}).get('music_scope', 'body')` 读取范围（仅允许 `'body'` 或 `'full'`，默认 `'body'`）；
    - `'body'` 对应 `[body_offset_frames, body_offset_frames + body_frames)`；`'full'` 对应 `[0, total_frames)`；
    - `music_gain = float((project.get('output') or {}).get('music_gain', 1.0))`；
    - 离线 MP4 混音采用 `[music]volume={gain}[m];[voice][m]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.98[a]`，防止 `amix` 默认衰减归一化压低人声；同时当 `music_scope == 'full'` 时背景音乐铺至整片，与 PR 轨道严格对齐。

### 3.3 冻结已批准时间线 `ApprovedTimeline` 与缓存/NVENC 探针（§7.5, §7.6）
- 归档文件：`work / f'课节-V{version}-已批准时间线.json'`，在 `artifact['approved_timeline'] = {'path': ..., 'sha256': ...}` 中登记，顶层字段：
  ```json
  {
    "schema_version": 1,
    "renderer_version": "stage3-v1",
    "delivery_role": "offline_preview",
    "version": 4,
    "fps": 30,
    "body_offset_frames": 520,
    "body_frames": 12892,
    "total_frames": 13712,
    "objects": [],
    "transitions": [],
    "animations": [],
    "audio_plan": {},
    "known_differences": []
  }
  ```
- 渲染缓存（§7.6）：
  - 缓存根目录：`project_folder / 'cache' / 'render'`（按源 SHA-256、帧率与参数哈希命名，原子写入防并发损坏，可随时安全删除重建）；
  - 覆盖片头/片尾归一化（`intro/outro`）与可定位的未变正文分段（按该段图层哈希/帧窗/转场/抠像/编码器摘要寻址），在成片回读报告记录 `cache_stats: {'intro_outro_hits', 'segment_hits', 'segment_misses'}`。
- 1 帧 NVENC 探针：
  - `probe_nvenc_support()` 通过 1 帧 `64x36` 极轻测试探测 `h264_nvenc`；
  - 若成功则全程使用 `h264_nvenc`；若失败则自动回退 `libx264` 并记录 `encoder: {'requested': 'h264_nvenc', 'actual': 'libx264', 'fallback_reason': '...'}` 到 `成片回读.json` 与 `artifact['movie']['encoder']`。

### 3.4 转场与关键帧统一消费（批次 3B，BUG-04）
- `production_premiere_layers.py` 在写入每个转场（含样片转场与动画案例转场）及关键帧时，输出精确记录：`scene_id, layer_id, clip_id, edge ('head'|'tail'), start_frame, end_frame, frames, match_name, category ('builtin'|'third_party'), direction, easing, keyframes`。
- `production_offline_movie.py` 按 `ApprovedTimeline` 消费：
  - **内置转场**（`Cross Dissolve` / `AE.ADBE Cross Dissolve New` / `Dip to Black`）：在对应图层入/出帧区间对 alpha 通道施加精确逐帧线性渐变（`t=in/out:alpha=1`），确保转场中点呈现半透明叠加而非硬切；
  - **第三方插件转场**（如 `AE.AE_Impact_Plateau_Wipe`）：在对应图层入/出帧区间施加平滑方向擦除 + 透明淡入/淡出近似，并在 `known_differences` 登记 `{match_name, category: 'third_party', count, scenes, approximation: 'directional_soft_wipe_fade', preview_only: true, host_authoritative: true}`；
  - **关键帧动画**（如位移/透明度曲线）：按起止帧和插值在图层叠加表达式中逐帧应用；
  - 成片回读补充 `transition_samples`（对代表性内置转场与第三方近似转场在首/中/尾帧核对像素渐进变化，验证非硬切），并写入 `delivery_role: "offline_preview"` 与 `known_differences`。

---

## 四、禁止范围

1. 禁止在阶段三混入阶段四～五功能（不改皮肤统一插画表单 BUG-15、不做设计 5 步拆解与 Codex 额度接入、不做复盘写入解耦 BUG-20、不做前端精修草稿重构 BUG-22、不做下载名冻结 BUG-24 或大文件拆分）。
2. 禁止任何 8-4 专用硬编码；8-4 不结项；不触碰运行目录、生产数据与 V1/V2/V3。
3. 禁止修改 `native-*.xml.gz`、`skeletons.json`、`v1.json`、`docs/HANDOFF.md`（待验收后更新）；禁止放宽既有 721 项测试断言。

---

## 五、验收标准（逐项打勾）

### 批次 3A 准出（完成后发 interim 汇报再开 3B）
- [ ] 全量 Python unittest 通过（基线 721 只增不减，唯一跳过仍为既定退役夹具）；`git diff --check` 零告警。
- [ ] 通过 `T16`（`ppt`、`library`、`shared_library`、`illustration` 合法图片均通过设计校验与 PR 导出，非法来源被拦）。
- [ ] 通过 `T08`（正偏移、负偏移补静音、非整数帧偏移 + `body`/`full` 背景音乐样本，PR 与 MP4 起止帧、静音帧、总帧数 0 帧偏差且人声不被 `amix` 衰减）。
- [ ] 通过 §7.6 缓存命中与 NVENC 1 帧探针失败自动回退 `libx264` 并记入 `encoder` / `fallback_reason` 测试。
- [ ] **8-4 隔离副本真实产物复核**：运行隔离导出验证 `课节-V4-已批准时间线.json` 落盘与 SHA-256、记录首次与缓存命中二次渲染耗时与 `cache_stats`、`encoder` 字段，确认生产库 `project.json` SHA-256 零变动。

### 批次 3B 与阶段三最终准出（统一交付 Harris 验收）
- [ ] 全量 Python unittest 通过（721 + 3A + 3B 全绿，唯一跳过仍为既定退役夹具）；`node --check web/production.js` 零错误；`git diff --check` 零告警。
- [ ] 通过 `BUG-04` 回归测试：内置 `Cross Dissolve` 首/中/尾帧像素渐进渐变；第三方 `AE.AE_Impact_Plateau_Wipe` 平滑近似且 `known_differences` 完整登记；`delivery_role == 'offline_preview'` 清晰标注。
- [ ] **8-4 只读隔离副本真实产物与转场帧对照证据**：
  - [ ] 隔离产出 `课节-V4.prproj`、`课节-V4.mp4`、`课节-V4-已批准时间线.json`、`课节-V4-工程回读.json`、`课节-V4-成片回读.json`，重算全部 SHA-256；
  - [ ] 核对 `已批准时间线.json` 中 150 个转场（82 个 `AE.AE_Impact_Plateau_Wipe` + 68 个 `Cross Dissolve`）与 `.prproj` XML 实写 1:1 吻合；
  - [ ] 抽取隔离 MP4 在 1 处 `Cross Dissolve` 与 1 处 `AE.AE_Impact_Plateau_Wipe` 的首/中/尾帧 PNG，实测渐变过渡非硬切，并附带同帧位信息供 Harris 在 Premiere 26.0 对照验证。
- [ ] **Harris Premiere 26.0 实机对照与浏览器核对清单（Neon 不代签）**：
  - [ ] 在 Premiere 26.0 打开隔离 `课节-V4.prproj`，核对抽检同帧位的 `Cross Dissolve` 与 `AE.AE_Impact_Plateau_Wipe` 与离线 MP4 近似帧的起止帧和层次一致性（以 Premiere 宿主渲染为准）；
  - [ ] 核对带背景音乐/偏移测试样本两端音画同步与听感一致；
  - [ ] 浏览器核对「离线预览成片」标识、`known_differences`、`encoder` 提示及 `已批准时间线.json` 下载入口。

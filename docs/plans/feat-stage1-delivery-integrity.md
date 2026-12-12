# 阶段一施工计划：交付纠错与审核证据闭环（含五阶段总路线图）

> **状态**：已获 Harris 批准（仅启动阶段一；阶段一复核通过后再开阶段二，不串联）
> **基线 commit**：`21be4c41a8652836345a2e9ae0ae07c106e63d84`
> **工作分支**：`fix/stage1-delivery-integrity`
> **依据文档**：《拾璟工作台问题报告与优化方案》（22 页）、[AGENTS.md](../../AGENTS.md)、[HANDOFF.md](../HANDOFF.md)、本机通用规则基线 `v1.json`（SHA-256 `4D7A36E4D259FC788402D873EB16A022D6BF294B703D0110D39E24C4069D02A8`）
> **Codex 额度预检**：已于开工前运行 `scripts/check-codex-quota.py`，5 小时剩余 `100.0%`、每周剩余 `100.0%`（结论：可派发 Codex）。执行引擎：本机 Codex CLI（`gpt-6.3-astra`，`model_reasoning_effort = "high"`）。

---

## 一、前提与已拍板的总路线图

### 关键前提
- 现有 `汽车实验学 / 8-4 转向系统试验` 仅作流程测试课样本，**所有修复必须针对通用逻辑，严禁任何 8-4 专用硬编码**。
- 阶段一验收目标为**验证通用逻辑正确**（拿 8-4 隔离副本及合成夹具作测试用例，并由 Harris 在 Premiere 实机核对工程逻辑），**不是验收 8-4 课节设计质量或结项**；严禁改动或覆盖真实生产数据及 8-4 现有 V1/V2/V3 产物。

### 五阶段总路线图（保留作后续分期基准）
1. **阶段一（本次唯一批准执行）**：交付纠错与审核证据闭环 — `BUG-01, BUG-02, BUG-03, BUG-05, BUG-07, BUG-08, BUG-09`（回归用例 `T01, T02, T03, T04, T06, T09, T10, T20`）。
2. **阶段二（待阶段一复核通过后开启）**：人工成果保护、并发安全与可控交付 — `BUG-06, BUG-10, BUG-13, BUG-14, BUG-16, BUG-17, BUG-18, BUG-19, BUG-23`，并**前置纳入 `BUG-26`（结项与模板提炼兼容新版 `premiere_project`）** 备好真课跨课复用逻辑（8-4 本身不结项）。
3. **阶段三（待阶段二验收后开启）**：统一已批准时间线、音频混音与渲染提速 — `BUG-04, BUG-11, BUG-12` + §7.5/§7.6。已拍板第三方插件策略：**离线 MP4 采用 FFmpeg 近似转场 + 成片报告显式列出 `known_differences`，近似质量用 PR 工程帧对照验证，最终仍以 Premiere 宿主验收为准**。
4. **阶段四**：局部重算、精修体验与额度保护 — `BUG-15, BUG-20, BUG-22` + §7.1–7.4 / §9。
5. **阶段五**：多课复用、两层模板治理、存储治理与大文件拆分 — `BUG-21, BUG-24, BUG-25` + §8 / §10。

---

## 二、阶段一目标

彻底修复以下 7 个交付可靠性与审核证据漏洞，确保离线 MP4 与 Premiere 工程图层顺序/定位/循环时钟正确、审核证据与实际配图严格绑定、成片回读能主动拦截错误产物、工程实际依赖完整提取、宿主验收预览能拦下无声或错误归属文件：

- **BUG-01（P0）**：动态侧板被全屏不透明背景遮挡
- **BUG-02（P0）**：撤销/换图后实际配图与视觉审核回执不一致
- **BUG-03（P1）**：跨幕同名/同 ID 人名条等动态素材误用首幕位置
- **BUG-05（P1）**：文字逐项出现切分片段时，循环动态底板/侧板从头跳播
- **BUG-07（P1）**：MP4 成片回读过于浅层，不足以拦截错误成片
- **BUG-08（P1）**：工程实际使用了第三方转场/效果插件，但 `host_review.dependencies` 为空
- **BUG-09（P1）**：无声或归属错误的预览文件可通过人工验收登记

---

## 三、改动文件路径

仅允许改动以下仓库内源码与测试文件（均位于 `shijing-workbench-git/` 下）：

### 后端源码
- `拾璟工作台/production_offline_movie.py`（BUG-01, BUG-03, BUG-05, BUG-07）
- `拾璟工作台/production_premiere_timeline.py`（BUG-01, BUG-03, BUG-05）
- `拾璟工作台/production_nle.py`（BUG-03）
- `拾璟工作台/production_layered_design.py`（BUG-02）
- `拾璟工作台/production_storyboard_job.py`（BUG-02）
- `拾璟工作台/production_service.py`（BUG-02, BUG-07/09 接口联动）
- `拾璟工作台/production_premiere_offline.py`（BUG-07, BUG-08, BUG-09）

### 前端源码
- `拾璟工作台/web/production_layers.js`（BUG-02：展示旧审图 vs 当前图差异与人工复核/恢复操作）
- `拾璟工作台/web/production.js`（BUG-07/08/09：展示成片回读状态/下载、完整依赖分类及预览核验提示）
- `拾璟工作台/web/production_layers.css`（仅在需要为差异对比卡片补充少量样式时改动）

### 测试文件
- `拾璟工作台/tests/test_offline_movie.py`（扩充 `T01, T02, T03` 及 BUG-07 成片回读反向故障注入）
- `拾璟工作台/tests/test_production_storyboard_job.py`（扩充 `T04, T06, T20`）
- `拾璟工作台/tests/test_agent_premiere_flow.py` 或新增 `拾璟工作台/tests/test_stage1_delivery_integrity.py`（覆盖 `T09, T10` 及跨模块端到端断言）

---

## 四、接口与数据结构约定

### 4.1 严格 Z 序合成、动态素材查找与循环时钟（BUG-01, BUG-03, BUG-05）

1. **连续静态合批（`production_offline_movie.py`）**：
   - 在 `_render_segment()` 内，对 `[first, last)` 期间所有活动图层，严格按 `scene['plan']['layers']` 原始顺序遍历：
     - 将**连续的静态非 `person` 图层**合并为一张 RGBA 透明 PNG（`batch-{index:04d}-{b:02d}.png`），按其在原顺序中的位置叠加。
     - 遇到 `moving_asset` 图层或 `person` 图层时打断当前静态批次，立刻按其真实顺序叠加到当前 FFmpeg 视频流，再开启下一静态批次。
   - 不再将所有 `lower_motion` 压在 `state-XXXX.png` 之下，也不再将所有 `upper` 动态素材压在 `foreground-XXXX.png` 之上。

2. **动态素材精确查找（`production_offline_movie.py`, `production_nle.py`, `production_premiere_timeline.py`）**：
   - `production_nle.py` 中每个非底板包装 clip 必须带 `clip_id`、`scene_id`、`layer_id`、`start`、`end`（整数帧）。
   - `production_premiere_timeline.py` 中 `board_tracks()` 生成的动态底板 clip 必须附带：
     ```json
     {
       "board_role": "side",
       "loop_span": {
         "first": 12,
         "end": 162,
         "cycle": 150,
         "origin_frame": 520
       }
     }
     ```
     单幕底板一并保留 `scene_id` 与 `layer_id`。
   - `_moving_inputs()` 接收 `scene_id`，按以下严格顺序匹配 `timeline['video'][*]['clips']`（令 `at = timeline.get('bodyOffset', 0) + round(scene_start * fps) + first`）：
     1. **精确分镜匹配**：`clip.get('scene_id') == scene_id` 且 `clip.get('layer_id') == layer['id']` 且 `clip.get('start', 0) <= at < clip.get('end', 0)`；
     2. **跨幕底板匹配**：`role` 非空且 `clip.get('board_role') == role` 且 `clip.get('start', 0) <= at < clip.get('end', 0)`；
     3. **旧夹具兼容回退**：仅当 `clip` 不含 `scene_id` 时，允许 `clip.get('layer_id') == layer['id']` **且** `clip.get('start', 0) <= at < clip.get('end', 0)` 匹配（绝对不允许绕过时段判断）。

3. **循环动态素材连续时钟（BUG-05）**：
   - 对于非 `once` 的循环动态素材，不再直接 `-stream_loop -1` 从 0 秒起播。
   - 若匹配到 `loop_span`（含 `first, end, cycle, origin_frame`），按全局帧计算相位：
     - `elapsed = max(0, at - origin_frame)`
     - `phase = elapsed % cycle`
     - 使用稳定有效区间 `[first, end)` 循环并从 `first + phase` 开始采样，保证同一幕多次文字出字切分 segment 时动态底板无缝连续，无首帧跳回。
   - 若无 `loop_span`（例如独立单测未构建 `board_tracks`），基于源视频时长（帧数 `src_frames`）与 `elapsed = max(0, first - begin)` 计算 `(elapsed % src_frames) / fps` 偏移起播，同样保证跨分段连续。

---

### 4.2 视觉审核证据强绑定与差异阻断（BUG-02）

1. **证据绑定结构（`storyboard_review['visual']['bindings']`）**：
   - 每次设计稿 `publish()` 与视觉审核落盘时，为每幕每张**教学配图图层**（`layer['kind'] == 'image'` 且 `not is_packaging_source(layer.get('source'))`）生成或维护绑定记录：
     ```json
     {
       "scene_id": "L11",
       "layer_id": 5,
       "source": "imagegen:...",
       "approved_path": ".../s011-l05.png",
       "approved_sha256": "e43212844ddf8d47...",
       "current_path": ".../s011-l05.png",
       "current_sha256": "e43212844ddf8d47...",
       "geometry": {"x": 120, "y": 180, "w": 840, "h": 540, "opacity": 1.0},
       "timing": {"reveal_at": 0.0, "visible_for": null},
       "status": "approved",
       "stale_reason": null,
       "manual_override": null
     }
     ```
   - 兼容存量无 `bindings` 字段的旧项目（如 8-4 当前 `project.json`）：运行时按 `receipt['visual']['items']` 自动推导基线绑定（将 `item['scene_ids']` 与当前对应分镜教学图片层按 `layer_id` / 槽位关联并比对真实文件 `file_sha()`）；只要当前实际教学图片层 `sha256` 与 `receipt['visual']['items']` 已审 `sha256` 不一致，立即判为 `stale` 并阻断！

2. **手工编辑 / 撤销 / 恢复历史联动（`sync_storyboard_manual_edit`）**：
   - 任何修改（`edit_layer` 换图/移位/改出场时间、`undo`、`restore_history`）调用 `sync_storyboard_manual_edit(store, project, lesson, scene, label)`（保持兼容旧 3 参数调用或提供默认参数）：
     - 重新计算该幕教学配图层的真实文件 `sha256`、几何与出场时间摘要；
     - 若图片 `sha256` 变更、几何变动超过容差（如位置/宽高改变）或 `reveal_at`/`visible_for` 改变，将该幕受影响绑定标为 `status: "stale"` 并写明 `stale_reason`（如「撤销恢复导致配图文件变更」「手工替换配图」「配图槽位或出现时间变更」），清空该幕 `approval` 与整课 `design_approval`，**绝不破坏其他未变化分镜的批准状态**；
     - 同步更新 `receipt['design_signature']` 前，不得把 `stale` 掩盖为已通过。

3. **门禁强制交叉核对（`require_current`）**：
   - 在 `production_storyboard_job.py:require_current()` 中：
     - 除现有磁盘文件完整性校验外，逐幕检查所有教学配图图层当前文件 `file_sha(layer['path'])` 是否与 `bindings`（或旧版 `receipt['visual']['items']`）中已批准（AI 审核或 `manual_override` 确认）的 `sha256` 一致；
     - 任一幕存在 `status == 'stale'`、或当前图片层 `sha256` 与已审记录不匹配、或出现未绑定审核记录的新教学图片 → 抛出明确 `ValueError`（含 `scene_id`、`layer_id` 与前后 SHA-256 前缀），阻断 `approve_scene`、整课确认与 `premiere_produce`。
     - 注意：`approve_scene` 允许在未改动其他幕的情况下针对单幕放行还是阻断？**必须确保**：仅当本幕存在 `stale`/不匹配时阻断本幕 `approve_scene`；整课确认与 `premiere_produce` 则要求**全课所有幕**均无 `stale`/不匹配，避免误伤未变动分镜的审核流程。

4. **人工确认替换差异接口（`production_service.py` + `web/production_layers.js`）**：
   - 新增动作 `confirm_visual_change`（参数：`scene_id`, `layer_id`, `expected_signature`, `current_sha256`, `note`）：
     - 校验 `scene_signature` 与磁盘真实 `file_sha` 一致，且 `note` 非空；
     - 写入该绑定的 `manual_override = {'confirmed_at': now(), 'previous_sha256': ..., 'accepted_sha256': current_sha256, 'accepted_path': ..., 'note': note}`，将 `status` 改为 `'human_approved'`，并记录到 `edit_log`；不自动跳过该幕的 `approve_scene`（仍需点通过本幕）。
   - 前端 `web/production_layers.js` 在分镜审核面板展示「配图与视觉审核回执不一致」告警卡片，并排显示**已审旧图（含 SHA-256 前缀）vs 当前实际图（含 SHA-256 前缀）**，提供「确认采用当前图片（留存核对意见）」按钮；审核通过按钮在存在未解决 `stale` 时禁用并说明原因。

---

### 4.3 独立成片回读报告与异常阻断（BUG-07）

- `production_offline_movie.py` 输出独立文件 `课节-V{version}-成片回读.json`，结构如下：
  ```json
  {
    "version": 1,
    "movie_path": "...",
    "movie_sha256": "...",
    "status": "passed",
    "target_fps": 30,
    "expected_frames": 13712,
    "actual_frames": 13712,
    "frame_delta": 0,
    "expected_duration": 457.067,
    "actual_duration": 457.067,
    "video": {"codec": "h264", "width": 1920, "height": 1080, "fps": 30.0, "start_time": 0.0},
    "audio": {"codec": "aac", "sample_rate": 48000, "channels": 2, "start_time": 0.0, "max_volume_db": -3.2, "mean_volume_db": -18.5},
    "checks": {
      "stream_format": true,
      "frame_rate": true,
      "frame_count": true,
      "audio_audible": true,
      "black_screen": true,
      "keyframe_visibility": true
    },
    "keyframe_samples": [
      {"scene_id": "L01", "role": "side_board", "at_seconds": 2.0, "diff_score": 18.4, "passed": true}
    ],
    "issues": []
  }
  ```
- 校验规则（通用，无课节硬编码）：
  1. 视频流：`h264`、`1920×1080`、实测帧率与 `target_fps` 误差 ≤ `0.05 fps`、实测总帧数与预期总帧数（含片头+正文+片尾）偏差 ≤ `2` 帧、时长偏差 ≤ `max(0.15s, 3/fps)`。
  2. 音频流：`aac`、`48000 Hz`、`2` 声道、`volumedetect` 检测正文区间 `max_volume > -60 dB`（防止静音成片，若预期音频源本身为全静音仅在显式允许静音测试标志时放行，默认强拦静音）。
  3. 黑屏检测：`blackdetect` 检查非片头/片尾转场处不得出现超过 2 秒的全黑画面。
  4. 关键画面抽帧可见性核验：自动识别本课中含「动态侧板（`board_role == 'side'` 且 `moving_asset`）位于不透明背景之上」的幕，以及含「人名条（`namebar` / `teacher_namebar`）」的幕，在对应有效时间窗口中点抽帧，核对目标包围盒区域存在有效视觉前景（例如动态侧板区域与纯静态背景差异显著，避免 BUG-01 复发；人名条区域与无名条底图差异显著，避免 BUG-03 错位）。
- 任一硬性 check 失败时，仍先落盘 `课节-V{version}-成片回读.json`（`status: "failed"`, `issues: [...]`）供排障，再抛出明确 `ValueError` 阻断交付登记。
- 成功时，在 `premiere_project['movie']` 下补充 `'report': {'path': str(movie_report_path), 'sha256': sha(movie_report_path), 'status': 'passed'}`，前端提供回读状态与下载链接。

---

### 4.4 工程实际依赖全量提取（BUG-08）

- 在 `production_premiere_offline.py` 中新增 `extract_project_dependencies(final_root, report, cases)`：
  - 扫描最终写入的 `.prproj` XML 中所有实际生效的：
    - `<VideoTransitionTrackItem>` / `<AudioTransitionTrackItem>` 的 `<MatchName>`（如 `AE.AE_Impact_Plateau_Wipe`、`Cross Dissolve`）
    - `<VideoFilterComponent>` / `<AudioFilterComponent>` 的 `<MatchName>`（排除通用基础内建组件如 `AE.ADBE Motion` / `AE.ADBE Opacity` / `AE.ADBE Volume`，保留显式效果如 `AE.ADBE Ultra Key` 及所有第三方滤镜）
  - 合并 `report.get('animation_entries', [])` 中带 `case_id` 的 `requires` 列表并按 `(kind, match_name)` 归并统计，生成完整明细 `report['project_dependencies']`：
    ```json
    {
      "kind": "transition",
      "match_name": "AE.AE_Impact_Plateau_Wipe",
      "category": "third_party",
      "source": "sample_transition",
      "count": 82,
      "scenes": ["L01", "L02", "..."],
      "requires_host_check": true
    }
    ```
  - 分类规则：
    - `builtin`：Premiere 原生内建效果/转场（如 `Cross Dissolve`、`AE.ADBE Cross Dissolve New`、`AE.ADBE Ultra Key`、`Dip to Black`、`Constant Power` 等明确白名单）。
    - `third_party`：已知第三方插件（如 `AE.AE_Impact_*`、`FilmImpact*` 等）或不在内置白名单中的非内建 `MatchName`。
    - `borrowed` / `fallback`：若来源为 `borrowed_transitions` 或 `source == 'fallback'`，附带 `source_type` 标注。
  - 写入 `host_review['dependencies']`：
    - 包含所有 `requires_host_check == True` 的第三方/未知依赖（以及原 `animation_entries` 声明的依赖），按 `(kind, match_name)` 聚合展示（附 `count`、涉及 `scenes` 与来源说明），每条默认 `status: 'unknown'`、`reason: '待人工打开目标宿主核对'`，**禁止为空**当工程实际使用了第三方插件时！
    - 同时保留 `record_host_review()` 对 `dependencies` 字段的一致性校验（核对 `kind`、`match_name`、`category` 等关键字段，兼容老数据带 `case_id/scene_id/layer_id/phase` 的记录）。

---

### 4.5 宿主人工验收预览强校验（BUG-09）

- 强化 `production_premiere_offline.py:record_host_review()`：
  1. **归属路径校验**：预览文件必须位于当前项目目录内，且优先要求位于本工程目录（`Path(artifact['pr_project']['path']).parent`）或其下子目录（允许显式位于该项目专属验收目录内，但绝不允许跨项目或指向系统/其他课节文件；若路径不在当前工程所属目录内直接拒绝，除非同属当前课节版本目录）。同时校验不能直接把系统自动生成的 `artifact['movie']['path']` 当成 Premiere 宿主导出预览冒充提交（对比 `sha256` 与路径，防止把离线 MP4 误填为宿主验收导出）。
  2. **音视频流与有声校验**：
     - 必须有视频流（`width > 0`, `height > 0`, `duration > 0`）；
     - 必须有音频流（`codec_type == 'audio'`）；
     - 使用 FFmpeg `volumedetect` 检测音频有效响度（`max_volume > -60.0 dB`），无声/全静音预览直接拒绝并提示「人工导出预览无有效声音，请在 Premiere 检查音轨后重新导出」。
  3. **版本与哈希绑定**：回执中记录 `preview: {'path', 'sha256', 'duration', 'width', 'height', 'fps', 'audio_codec', 'sample_rate', 'channels', 'max_volume_db', 'artifact_version': version, 'project_sha256': digest}`。
  4. 前端 `web/production.js` 更新宿主验收提示文案，明确标出“需在 Premiere 导出有声短段放至工程同目录，不可复用离线 MP4；需逐项核对第三方插件依赖状态”。

---

## 五、禁止范围

1. **禁止阶段二及以上的功能混入本分支**：不做 BUG-04/06/10–26 的无关重构，不修改非本计划清单内的无关业务文件。
2. **禁止任何 8-4 专用硬编码**：所有判断基于通用图层属性、XML `MatchName`、通用图片 SHA-256 绑定与通用帧时钟算法。
3. **禁止触碰红线文件与生产数据**：
   - 不直接修改运行目录 `D:\codex\codex-lvmu（SJ）\拾璟工作台\`；
   - 不修改/删除 `拾璟数据\`、`素材\`、`工具\` 中的真实项目数据及 8-4 现有 V1/V2/V3 文件；
   - 不修改 `tools/premiere-mcp/native-*.xml.gz`、`skeletons.json`、`v1.json`、`docs/HANDOFF.md`（交接文档待 Harris 验收通过后再更新）。
4. **禁止修改现有单测断言凑绿**：原有 691 项单测（690 通过 + 1 项批准跳过）必须保持通过。

---

## 六、验收标准（逐项打勾）

### 自动化与代码审查（Codex 自测 + Neon 复核）
- [ ] 全量单元测试通过：`python -B -m unittest discover -s tests -v` 无失败，总用例数较基线 691 只增不减，唯一跳过仍仅为 `test_reference_case_replay_is_calibration_not_accuracy_claim`。
- [ ] 新增并全部通过阶段一 8 项回归用例（含正向与反向故障注入）：
  - [ ] `T01`：不透明全屏背景 + 动态侧板 + 标题/正文 + 人物，抽帧实测侧板区域可见、层级正确。
  - [ ] `T02`：首尾两幕人名条同 `layer_id`、不同坐标，抽帧实测两幕各保留各自坐标不串位。
  - [ ] `T03`：同一幕多段文字出字切换状态时，循环动态素材跨分段画面连续不重置回 0 秒。
  - [ ] `T04`：跨设计会话撤销换图（同名文件不同 SHA-256），`require_current` 准确拦截；确认差异后放行，未变动分镜保留批准状态。
  - [ ] `T06`：手工替换图片层后旧视觉回执失效，未复核无法通过本幕或出工程。
  - [ ] `T09`：生成含第三方转场插件（如 `AE.AE_Impact_Plateau_Wipe`）的 `.prproj`，`host_review.dependencies` 自动提取非空且标为第三方待核。
  - [ ] `T10`：故障注入无声 MP4、无音轨 MP4、离线成片冒充文件或跨目录 MP4，人工验收登记全部拒绝；合法工程目录有声预览可通过。
  - [ ] `T20`：审核通过后在磁盘上篡改图片文件字节，SHA-256 变化立即被门禁拦截。
- [ ] 成片回读反向故障注入：构造缺音轨/静音/错帧数/侧板被遮挡的异常 MP4，验证 `verify_offline_movie()` 真正拦截并落盘失败报告。
- [ ] 前端语法检查 `node --check web/production.js`、`node --check web/production_layers.js` 全通过；`git diff --check` 零告警。

### 隔离副本逻辑复核（Neon 使用 8-4 只读副本实跑验证，绝不写生产库）
- [ ] 在临时隔离目录复制 8-4 项目数据，验证旧状态（第 11 幕实图 `f8eaaf5a...` ≠ 审核回执 `e4321284...`）被新门禁精准拦截。
- [ ] 在隔离副本中模拟人工核对第 11 幕差异后重新生成工程与成片，抽帧核对 `L01`（第 2/6/9 秒）、`L04`、`L06`、`L13`、`L16` 五幕动态侧板均可见且层级正确。
- [ ] 抽帧核对隔离副本首幕 `L01`（`177, 648`）与尾幕 `L16`（`272, 621`）人名条位置均正确不串位。
- [ ] 核对隔离副本产出的 `.prproj` 工程回读与 `host_review.dependencies`：包含全部实际第三方转场插件（如 `AE.AE_Impact_Plateau_Wipe × 82`）；核对独立 `成片回读.json` 通过并重算 `.prproj` 与 `.mp4` 的 SHA-256。

### Harris 实机核对清单（必须由 Harris 在 Premiere 26.0 人工完成，Neon 不代签）
- [ ] 在 Premiere 26.0 打开隔离副本生成的新版 `.prproj`，核对媒体链接完整、主序列与嵌套序列帧率与设定一致（30 fps）。
- [ ] 核对 5 幕动态侧板轨道层叠关系、首尾人名条位置、文字/原生形状可编辑性、讲师抠像/轮廓与不出镜片段关闭状态（Muted）。
- [ ] 对照工作台展示的 `host_review.dependencies` 第三方插件清单（如 `AE.AE_Impact_Plateau_Wipe`），在 Premiere 中确认实际渲染效果与装机状态。
- [ ] 从 Premiere 导出一段有声验收预览短段放至工程同目录，测试工作台人工验收登记逻辑（合法有声预览通过、无声/错归属预览被拒）。

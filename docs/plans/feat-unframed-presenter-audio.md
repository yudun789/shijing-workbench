# 计划 3：无框绿幕讲师与非立体声音频（P0-3）

> 对应阶段：P0 地基修复第 3 项（**Harris 已于 2026-12-04 确认执行，采用 §3.2 方案 A**：当样品工程完全不含任何单声道模板时，直接报中文 `ValueError` 拦截，绝不从立体声模板猜测构造未经验证的 Premiere XML；先跑 Codex 额度预检再在独立 worktree 分支调度 Codex 执行，严格不混入任何 P1 项）。
> 规划依据：资料空间《现行通用制作规则》基线 v1（2026-11-28）及 2026-12-01 帧率确认要求、`AGENTS.md`、`docs/HANDOFF.md` §4 / §6、`.agents/skills/review-codex/SKILL.md`，以及对 `production_premiere_offline.py`、`production_nle.py`、`production_premiere_layers.py` 和已登记样品 `李贺_1.prproj` 原生 XML（`AE.ADBE Ultra Key` 与单声道/立体声 `MasterClip`）的逐行核验。

---

## 1. 目标

1. **解除无框绿幕讲师硬中断，补齐原生 Ultra Key 与入/出场回读**：
   - 移除 `production_premiere_offline.py` 中对无框讲师（`layer['kind'] == 'person'`、`layer['opacity'] > 0`、`not layer.get('frame')`）的硬性 `ValueError` 拦截。
   - 在离线时间线构建阶段（`production_nle.py` `layered_video_tracks(..., nested=..., offline_native=True)`），为无框讲师片段补齐超级键取色（`offline_key_color`）、透明度（`opacity`）以及逐幕/逐层绑定信息，并在相邻无框讲师片段合并条件中增加抠像颜色与透明度一致性守卫，防止不同参数片段被误合并。
   - 在最终 `.prproj` 落盘后（`production_premiere_layers.py` `finish_graphics(..., strict_native=True)`），新增独立的文件级回读函数 `verify_unframed_presenters()`，直接解压 `.prproj` XML 核对每段无框讲师的嵌套序列指向、入/出场时码（`Start`/`End`/`InPoint`/`OutPoint` 与 `Enabled`）、原生 `AE.ADBE Motion`、`AE.ADBE Ultra Key`（`pid=3` `主要颜色`）及 `OPACITY`，并将回读清单写入 `课节-V{version}-工程回读.json`。
2. **打通非立体声音频（双单声道 `[1, 1]`、单声道 `[1]` 及多单声道 `[1]*N`）的媒体匹配与命名规则**：
   - 解除 `production_premiere_offline.py` `NativeTimeline.original_master()` 对多单声道原始媒体强行要求「与样品工程完全同名、同分辨率/帧率/时长、且必须含视频流」的硬锁。
   - 基于已实测的 Premiere 26.0 原生 XML 结构（`AudioStream/AudioChannelLayout`、`AudioClip/AudioChannelLayout`、`AudioClip/SecondaryContents`、`MasterClip/AudioComponentChains`、`MasterClip/AudioClipChannelGroups`），让 `NativeTimeline` 能从样品工程中任意合规单声道模板按目标通道数 `N`（覆盖 `[1]`、`[1, 1]`、`[1, 1, 1, 1]` 等 `streamChannels == [1] * N`，含带视频原片与纯音频外录 `.wav`）精确克隆/裁剪生成合法单声道媒体结构。
   - 统一媒体显示名规范化规则（处理 `841_0136.MXF.mxf` / `C0009.MP4.mp4` 这类双后缀命名与同名不同目录消歧），保证显示名清晰且 `Media/FilePath` 始终严格指向真实磁盘路径；并补齐非立体声音频媒体对象的文件级 XML 回读校验。

---

## 2. 改动文件路径

| 操作 | 路径 | 改动要点 |
| --- | --- | --- |
| MODIFY | `拾璟工作台/production_nle.py` | 在 `layered_video_tracks(..., nested=..., offline_native=True)` 中处理无框 `person` 图层（`opacity > 0` 且 `not layer.get('frame')`）：读取抠像设置 `layer.get('keying') or lesson.get('_premiere_keying') or keying_settings(project, lesson)`，校验并写入 `offline_key_color`、`presenter_keying`、`opacity` 与 `presenter_segments` 绑定记录；调整相邻无框讲师合并条件，仅当 `motion`、`offline_key_color`、`opacity` 均一致且无独立动画时合并，合并时累加 `presenter_segments` 列表以保留逐幕入/出场真源。 |
| MODIFY | `拾璟工作台/production_premiere_offline.py` | ① 移除 `produce_offline()` 第 580–583 行对无框 `person` 图层的硬中断；② 增强 `NativeTimeline.__init__`、`original_master()` 与 `asset()`：新增 `canonical_media_name()` 命名规范化与同名消歧，索引样品中的单声道链模板（`self.mono_master_types`），支持 `[1]`、`[1, 1]`、`[1]*N` 的精确原样匹配优先 + 通用单声道模板按通道数 `N` 适配（含纯音频单声道 `.wav`），对未验证混合声道（如 `[2, 2]`、`[6]`）明确报错拦截；③ 在 `verify_native_timeline()`（或配套 `verify_source_audio_media()`）中增加非立体声音频 XML 通道结构与文件路径回读；④ 在 `produce_offline()` 输出的 `课节-V{version}-工程回读.json` 的 `original_sources` 中补充 `stream_channels`、`audio_layout_mode`、`display_name`。 |
| MODIFY | `拾璟工作台/production_premiere_layers.py` | 新增 `verify_unframed_presenters(path, lesson, timeline, *, fps=None)` 并在 `finish_graphics(..., strict_native=True)` 中执行：解压最终 `.prproj` 逐段核对无框讲师的 `SequenceSource/Sequence`（须指向 `lecturer` 嵌套）、`Start`/`End`/`InPoint`/`OutPoint`（按 `frame_ticks(fps)` 精确匹配且 `Enabled != 'false'`）、`AE.ADBE Motion`（`DefaultMotion` 已清、位置/缩放一致）、`AE.ADBE Ultra Key`（`pid=3` 与 `serialized_key_color(color)` 一致）、非 1.0 时的 `OPACITY`、`opacity == 0` 哑片段不误挂 Ultra Key，以及设计稿中所有无框 `person` 图层的完整 1:1 覆盖；将回读明细写入 `counts['unframed_presenters']`。 |
| NEW | `拾璟工作台/tests/test_premiere_presenter_audio.py` | 专项测试（自包含合成 Premiere donor，**零仓库外路径依赖**）：① 无框绿幕讲师端到端 `produce_offline`（含多幕合并/不同参数分切、opacity<1、opacity==0 隐藏段、与带框讲师混排），验证 Ultra Key `pid=3`、Motion、Opacity 与入/出场 XML 实读；② 故障注入反向校验（缺取色/非法色值、篡改 Ultra Key 颜色、篡改无框讲师 Start/End 或 InPoint/OutPoint、删除 Ultra Key 组件、给隐藏段误加 Ultra Key 均被打回）；③ 非立体声音频测试（`[1, 1]` 双单声道视频、`[1]` 单声道视频、`[1]` 单声道纯音频 `.wav`、`[1, 1, 1, 1]` 四单声道、双后缀命名 `841_0136.MXF.mxf` 规范化、不同目录同名消歧、以及 `[2, 2]` / 无单声道模板样品时的明确报错拦截），全部基于 gzip 解压 XML 实读校验。 |
| NEW | `docs/reports/feat-unframed-presenter-audio-report.md` | Codex 执行交付报告（含 Codex 额度预检记录、改动清单、无框讲师与非立体声音频文件级 XML 回读证据、故障注入结果、全量单测计数及关键源码 SHA-256）。 |

---

## 3. 接口与数据结构约定

### 3.1 无框绿幕讲师时间线与回读契约

1. **时间线片段字段（`production_nle.py` `layered_video_tracks`）**：
   - 当 `nested` 为真、`offline_native=True`、`layer['kind'] == 'person'`、`layer['opacity'] > 0` 且 `not layer.get('frame')` 时：
     - 取色来源顺序：`settings = layer.get('keying') or lesson.get('_premiere_keying') or keying_settings(project, lesson)`；
     - 立即校验 `serialized_key_color(settings.get('color'))`（缺失或非 `0xRRGGBB` 直接报错，不拖到写 XML 阶段才失败）；
     - 片段 `row` 写入：
       ```python
       row.update(
           offline_key_color=settings['color'],
           presenter_keying={'color': settings['color']},
           opacity=layer['opacity'],
           presenter_segments=[{
               'scene': scene['id'],
               'layer': layer['id'],
               'start': row['start'],
               'end': row['end'],
               'in': row['in'],
               'out': row['out'],
               'opacity': layer['opacity'],
               'color': settings['color'],
           }],
       )
       ```
     - 相邻无框讲师片段合并守卫：在原有条件基础上，额外要求 `previous.get('offline_key_color') == row.get('offline_key_color')` 且 `previous.get('opacity', 1) == row.get('opacity', 1)`；合并时执行 `previous['presenter_segments'].extend(row['presenter_segments'])`。
   - **Ultra Key 参数边界**：与已通过 6.6 V4 验收的带框讲师保持一致，仅覆写已验证的 `pid=3`（`主要颜色`），其余抠像精调参数保持样品工程内宿主保存的默认值，不猜造 FFmpeg `chromakey` 参数到 Ultra Key 面板的未验证数值映射。

2. **文件级 XML 回读契约（`verify_unframed_presenters()`）**：
   - 独立读取最终 `.prproj` 文件并验证全部对象引用；
   - 收集设计稿中全部无框出镜讲师 `expected = {(scene['id'], layer['id']): layer for ... if kind=='person' and opacity>0 and not frame}`；
   - 遍历主序列讲师轨道全部片段：
     - 对 `row.get('presenter_segments')`（无框出镜片段）：
       1. `ClipTrackItem/TrackItem`：`Start == row['start'] * FRAME`、`End == row['end'] * FRAME`、`Enabled != 'false'`；
       2. `SubClip/Clip`：`InPoint == row['in'] * FRAME`、`OutPoint == row['out'] * FRAME`，且 `Source/SequenceSource/Sequence` 指向 `lecturer` 讲师粗剪嵌套序列；
       3. 组件链包含 `AE.ADBE Motion`（`DefaultMotion` 已清除、`位置` 误差 `<= 1e-10`、`缩放` 误差 `<= 1e-7`）与 `AE.ADBE Ultra Key`（`pid=3` 整数值 `== serialized_key_color(row['offline_key_color'])`）；若 `opacity != 1`，须含 `OPACITY` 且 `不透明度` 误差 `<= 1e-7`；
       4. 片段覆盖的 `presenter_segments` 必须连续衔接并完整覆盖 `[row['start'], row['end']]`，且每条 `(scene, layer)` 对应的设计图层入/出场帧数与 `scene['plan']['scene']` 一致；
     - 对 `not row.get('enabled', True)`（不出镜哑片段）：确认 `Enabled == 'false'` 且组件链**不含** `AE.ADBE Ultra Key`。
   - 校验已覆盖 `(scene, layer)` 集合与 `expected.keys()` 完全相等（无遗漏、无重复、无未授权片段）。
   - 返回列表写入回读报告 `report['unframed_presenters']`，每项包含：
     `track`, `clip`, `sequence`, `start_frame`, `end_frame`, `in_frame`, `out_frame`, `segments`, `motion`, `opacity`, `key`（`match_name`, `component`, `color`, `source: 'current_media'`）, `host_review: 'pending'`。

### 3.2 非立体声音频媒体匹配与命名契约

1. **命名规范化与消歧规则（`canonical_media_name`）**：
   - 针对归档或 Premiere 样品中常见的连续重复后缀（如 `841_0136.MXF.mxf`、`C0009.MP4.mp4`），定义：
     ```python
     def canonical_media_name(name: str) -> str:
         p = Path(name)
         while len(p.suffixes) >= 2 and p.suffixes[-1].casefold() == p.suffixes[-2].casefold():
             p = p.with_suffix('')
         return p.name
     ```
   - `MasterClip/Name`、`ClipProjectItem/ProjectItem/Name`、`Media/Title` 统一使用规范化显示名；若同一工程中存在多个不同绝对路径但规范化显示名冲突的媒体，按确定性规则消歧（如 `父目录名/文件名` 或 `文件名 (2)`），但 `Media/FilePath` 永远保持真实磁盘绝对路径 `str(path)`，绝不改写物理路径。
   - `self.source_masters` 同时以原文件名和 `canonical_media_name(name).casefold()` 建立索引。

2. **音频声道布局分类与 Premiere XML 结构适配**：
   - 由 `probe(file)` 得到的 `streamChannels`（每条音频流的声道数列表）按以下规则分类：
     - **立体声（`stereo`）**：`streamChannels == [2]`（或未指定 `streamChannels` 且 `channels == 2`）→ 沿用现有立体声模板路径。
     - **单声道 / 多单声道（`mono_tracks`）**：`streamChannels` 非空且全为 `1`（即 `streamChannels == [1] * N`，`N >= 1`，覆盖 `[1]` 单声道、`[1, 1]` 双单声道、`[1, 1, 1, 1]` 四单声道等）：
       1. 若在 `self.source_masters` 中命中规范化同名、且通道数/采样率/（若有视频）分辨率/帧率/时长全部一致的原样记录，直接优先复用原样；
       2. 否则从 `self.mono_master_types` 选取同媒体类型（`movie`；纯音频单声道 `.wav` 允许复用带音频的 `movie` 单声道模板并按 `chosen={'VideoClip': None, 'AudioClip': audio}` 剥离视频流）的合规单声道模板（优先同通道数 `N`，其次任意已核验单声道模板），按目标 `N` 精确调整以下 5 处结构：
          - `AudioStream/AudioChannelLayout`：`json.dumps([{'channellabel': 0}] * N)`
          - `AudioClip/AudioChannelLayout`：`json.dumps([{'channellabel': 0}] * N)`
          - `AudioClip/SecondaryContents`：保留或克隆恰好 `N` 个 `SecondaryContent`（`Index="0"..N-1`，`ChannelIndex = 0..N-1`，`Content` 指向本 `MediaSource`）
          - `MasterClip/AudioComponentChains`：保留或克隆恰好 `N` 个 mono `AudioComponentChain`（`Index="0"..N-1`）
          - `MasterClip/AudioClipChannelGroups`：`ClipChannelGroupVectorSerializer/ClipChannelVectors` 中保留或克隆恰好 `N` 个 `ClipChannelVectorSerializer`（`Index="0"..N-1`，`ChannelType = 0`），其下各挂 1 个 `ClipChannelSerializer`（`SourceClipIndex = 0`，`mSourceChannelIndex = i`）
       3. 非原样复用分支同样清除 `ImplementationID`、`ConformedAudioPath`、`PeakFilePath` 与历史缓存字段，并写入目标 `Duration`、`FrameRate`、`ConformedAudioRate`。
     - **其他未验证声道布局**（如 `[2, 2]`、`[6]`、`[1, 2]` 等混合/环绕声道）：明确抛出中文 `ValueError` 拦截，不猜测或静默降级。
   - **当样品工程完全不含任何单声道模板时的策略（Harris 已确认采用方案 A）**：
     - **已确认方案 A**：明确抛出中文 `ValueError('已登记样品工程缺少可复核的单声道音频媒体模板，请登记包含单声道轨的样品工程')` 拦截，绝不凭空硬编码或从立体声模板猜测未验证的 Premiere ClassID/GUID。

3. **非立体声音频 XML 回读校验**：
   - 在 `verify_native_timeline()` 中对所有含音频流的源媒体项（特别是 `original-*`）从最终 `.prproj` 实读并核对：
     - `Media/FilePath` 指向真实源文件路径；
     - `AudioStream/AudioChannelLayout` 与 `AudioClip/AudioChannelLayout` 均匹配目标声道布局；
     - 对 `mono_tracks`（`[1] * N`）：`MasterClip/AudioComponentChains` 数量 `== N`、`AudioClip/SecondaryContents` 数量 `== N` 且 `ChannelIndex == [0..N-1]`、`ClipChannelVectors` 数量 `== N` 且全部 `ChannelType == '0'`、`mSourceChannelIndex == [0..N-1]`；
     - 若被篡改（如通道数少 1、误写成立体声 `ChannelType == '1'` 或 `channellabel == 100`），回读立即抛出中文 `ValueError` 打回。

---

## 4. 禁止范围

- **禁止混入任何 P1 项**：不触碰 6.5 检测绕过与口径、椭圆回读、状态机残留、路由复用、骨架/动画库落差、1885/1916 状态核对。
- **禁止触碰红线文件**：不修改 4 个内置 Premiere XML 母版（`tools/premiere-mcp/native-*.xml.gz`）、`skeletons.json`、通用规则基线（`v1.json`/`current.json`）、以及 `docs/HANDOFF.md` §3 进度表。
- **禁止猜造未验证的 Premiere XML 参数或 ClassID**：不把 FFmpeg `chromakey` 的 `similarity`/`blend` 硬映射到未验证的 Ultra Key 参数；不凭空捏造未经宿主样品验证的音频 `ClassID`。
- **禁止外部路径依赖与测试造假**：新增 `test_premiere_presenter_audio.py` 不得引用 `重置盘点_20261125`、`李贺_1.prproj` 或任何仓库外本机路径；不得删除、跳过或弱化任何既有 563 项测试断言。

---

## 5. 验收标准

### 5.1 自动化测试与文件级核验（Codex 预检额度后执行 + Neon Code Review）

- [ ] **Codex 额度预检**：派发前先执行 `scripts/check-codex-quota.py`，确认 5 小时与每周余量充足，并在交付/审查报告中记录当时余量与重置时间；若余量不足则暂缓派发。
- [ ] **无框绿幕讲师端到端与文件级实读**：
  - [ ] 含无框 `person` 图层（`opacity == 1`、`0 < opacity < 1`、`opacity == 0` 隐藏段、连续同参数合并段、不同取色/位置分切段、以及与带框讲师混排）的课节调用 `produce_offline` 成功生成 `.prproj`（不再触发「离线抠像参数的原生回读尚待核验」拦截）；
  - [ ] 直接解压 `.prproj` XML 实读确认：所有无框讲师片段均正确指向 `lecturer` 嵌套、入/出场 `Start`/`End`/`InPoint`/`OutPoint` 与确认时间线严格按目标 fps（25/30）帧网格对齐、`AE.ADBE Motion` 位置缩放精确、`AE.ADBE Ultra Key` `pid=3` 实读色值一致、非 1.0 时 `OPACITY` 正确、隐藏段 `Enabled == 'false'` 且无 Ultra Key；
  - [ ] 回读报告 `课节-V*-工程回读.json` 正确记录 `unframed_presenters` 明细。
- [ ] **无框讲师故障注入 / 反向检查**：
  - [ ] 缺失抠像取色或非法色值调用 `produce_offline` 明确报 `ValueError`；
  - [ ] 篡改 `.prproj` 中无框讲师的 Ultra Key `pid=3` 颜色、入/出场 tick、删除 Ultra Key 组件、或给隐藏段误挂 Ultra Key，`verify_unframed_presenters()` 均明确报 `ValueError` 打回。
- [ ] **非立体声音频与命名规则实读核验**：
  - [ ] 分别用 `[1, 1]` 双单声道视频、`[1]` 单声道视频、`[1]` 单声道纯音频 `.wav`、`[1, 1, 1, 1]` 四单声道视频（使用与样品工程**不同**的文件名、不同时长/帧率，以及含双后缀 `841_0136.MXF.mxf` 与不同目录同名场景）生成 `.prproj`；
  - [ ] 直接解压 XML 实读确认：`AudioStream/AudioChannelLayout`、`AudioClip/AudioChannelLayout`、`SecondaryContents`、`AudioComponentChains`、`AudioClipChannelGroups` 全部精确匹配 `N` 通道单声道结构且对象引用零断链；显示名按规则规范化且 `Media/FilePath` 指向真实磁盘路径；
  - [ ] 反向检查：篡改单声道媒体的 `ChannelType` 或通道数，`verify_native_timeline()` 明确打回；传入未验证混合声道（如 `[2, 2]`）或使用不含任何单声道模板的样品工程，明确报 `ValueError` 拦截。
- [ ] **脱离外部目录的干净环境全量测试全绿**：在独立干净副本中跑全量单测，原有 563 项（562 通过 + 1 批准跳过）加新增 `test_premiere_presenter_audio.py` 全部通过，0 失败、0 报错、0 未跟踪 `制作修改复盘.md`。
- [ ] **代码审查结论**：Neon 按 `.agents/skills/review-codex/SKILL.md` 完成复核并给出 `PASS`。

### 5.2 Harris 实机核对项（Premiere 26.0，不由 Neon 代签）

- [ ] **Premiere 26.0 实机打开含无框绿幕讲师的 `.prproj`**：
  1. 确认讲师轨已自动挂载 `Ultra Key` 且主取色正确、人像绿幕正常抠除、位置缩放与出镜入/出场时点与设计稿一致；
  2. 确认无框讲师片段与隐藏段切换平滑无闪跳、与带框讲师混排正常；
  3. 导出一段有声预览短片，确认抠像边缘与音画同步正常。
- [ ] **Premiere 26.0 实机打开含 `[1, 1]` 双单声道 / `[1]` 单声道原始媒体的 `.prproj`**：
  1. 确认项目箱中源媒体显示名清晰、媒体链接正常（无脱机红屏、无声道静音或声道错位报错）；
  2. 确认在 Premiere「修改 → 音频声道」中显示为对应数量的 Mono 声道，播放与导出声音正常。

# 制作工作台 6 项通用体验与 Premiere 工程/成片升级计划（2026-12-11）

所有改动均为通用根因修复与通用功能完善，零课节特判，分两批实现并逐批审查回归，最后在真实浏览器与真实产物（含 8-4 新版 `.prproj` 与 `.mp4`）中逐项实测验收。

---

## 第一批（分支 `feat/ux-cuts-align-download-history`）：需求 1、2、3、6

### 需求 1：粗剪界面多选多个删减区间后一次性删减
- **现状根因**：`web/production.js` 的 `wireCutMarks()` 每次点击「剪掉所选区间」都直接发 `add_manual_cut(..., apply_immediately: true)`，触发一次 `rough_audio` → `rough_video` 重合成。
- **通用修复**：
  - 后端 `拾璟工作台/production_service.py`：`add_manual_cut` 新增支持 `ranges: [{start, end}, ...]` 批量区间列表（完全兼容单区间 `start/end`），在单次 `store.mutate` 内校验每段 ≥ 1 帧、按 `rounded_kept_spans` 映射回原片、去重并检查锁定与剩余时长，一次性写入 `l['cuts']`、仅自增一次 `input_version` 并仅触发一次 `rough_audio` 重合成。
  - 前端 `拾璟工作台/web/production.js`、`web/production_agent_workflow.js`、`web/production_agent_workflow.css`：
    - 在粗剪时间轴（视频/音频预览）增加待删区间暂存清单（绑定 `pid + lid + rough_audio.signature`）：标记/拖选区间后可点「加入待删清单」，在波形轨道上以高亮块同时标出全部待删区间，清单支持逐条移除与清空；
    - 点「一次性删剪（N 段）」把暂存清单（及当前已标记但未加入的有效区间）打包一次提交，只重合成一次；若仅标记单段直接点删剪也可一步完成。

### 需求 2：设计稿审核精修页补齐 Adobe 风格文本对齐与多选图层对齐
- **现状根因**：`web/production_layers.js` 仅支持单选图层且文字对齐隐藏为下拉框，缺少类 Adobe 的文本对齐图标栏与多选对齐/分布工具栏。
- **通用修复**：
  - 后端 `拾璟工作台/production_layered_design.py`、`拾璟工作台/production_service.py`：`edit_layer` 支持批量 `operations: [{id, patch}, ...]`（兼容单图层 `layer_id` + `patch`），复用 `patched_layers()` + `added_layer_issues()` + `commit_layer_edit()` + `refresh_layer_previews()` + `sync_storyboard_manual_edit()`，一次多选移动/对齐/批量设文本对齐记为单条历史记录，可一键撤销。
  - 前端 `拾璟工作台/web/production_layers.js`、`web/production_layers.css`：
    - 支持画布 `Shift/Ctrl/Cmd + 点击` 多选图层（选中图层统一 `.layer-selected` 高亮），并在右侧手动微调面板提供多选勾选/「全选文字」「取消多选」快捷操作；多选状态下拖拽画布可整体联动平移。
    - 参考 Adobe 文本与对齐工具栏样式，新增两行 SVG 图标按钮栏：
      1. **文本对齐栏**（选中图层含文字时可用）：左对齐、居中、右对齐，一键批量应用到全部选中文字图层并保持 `aria-pressed` 同步；
      2. **多选对齐与分布栏**（选中 ≥ 2 个图层时启用对齐，≥ 3 个时启用分布）：左对齐、水平居中、右对齐、顶对齐、垂直居中、底对齐、水平等距分布、垂直等距分布，基于选中图层联合外接框计算并一次原子提交。

### 需求 3：PR 制作界面下载文件名带课节名、版本号与 `.prproj` 等正确扩展名
- **现状根因**：`web/production.js` 的 `<a href="/api/production-media/..." download>` 未指定文件名，`app.py` 亦未下发 `Content-Disposition`，浏览器保存为无扩展名 16 位哈希导致 Premiere 无法打开；且 `production_service.media()` 未放行 `.json` 工程回读报告。
- **通用修复**：
  - `拾璟工作台/app.py`：`/api/production-media/<pid>/<key>` 支持 `?download=<filename>` 参数（严格清洗为安全单段文件名），下发 RFC 5987 `Content-Disposition: attachment; filename="..."; filename*=UTF-8''...`；`.prproj` 未传参数也默认带原文件名下载。
  - `拾璟工作台/production_service.py`：`media()` 允许 `.json`（用于下载工程回读报告）。
  - `拾璟工作台/web/production.js`：统一用 `downloadFilename(lessonName, version, ext, suffix)` 清洗 Windows 非法字符并生成如 `8-4 转向系统试验_v1.prproj`、`8-4 转向系统试验_v1.mp4`、`8-4 转向系统试验_v1.srt`、`8-4 转向系统试验_v1-工程回读.json`，同时写入 `<a download="...">` 与 `?download=...`。

### 需求 6：返回调整设计稿后仍可进入 PR 制作界面查看和下载历史版本（如 V1）
- **现状根因**：`production_workflow.py` 中 `output['open'] = design_ok`，一旦返回设计稿审核修改任意图层导致 `design_approval` 清空，`Premiere 制作` 标签页即被锁定，历史 V1 工程无法进入查看下载。
- **通用修复**：
  - `拾璟工作台/production_workflow.py`：当课节存在有效历史 `premiere_project` / `premiere_video` 产物时，保持 `steps['output']['open'] = True`；若 `not design_ok`，状态显示「可查看历史版本（N 版）」，提示设计稿有未确认改动、确认整课后可生成新版，同时历史版本始终可看可下；无历史产物时仍保持 `open = False`（不破坏原有工作流门禁单测）。
  - `拾璟工作台/web/production.js`：`premiereProjectOutput()` 始终按版本号倒序展示全部历史版本（标注「当前版本」或「历史版本 · 对应旧版设计稿」），每个版本均保留完整的 `.prproj` / `.mp4` / 回读报告 / `.srt` 下载链接，且调整后新生成的 V2 不会覆盖 V1。

---

## 第二批（分支 `feat/premiere-motion-mute-mp4`）：需求 4、5

### 需求 4：PR 工程复刻样片入场/出场效果 + 老师不出镜图层在工程里真正关闭
- **4A 样片入场/出场转场复刻**：
  - **现状根因**：
    1. `production_premiere_offline.py` 在无 `animation_plan` 时传入了真值空元组 `animation=({'entries': []}, {})`，导致 `production_premiere_layers.py` 的 `if reference and (not animation or group=='namebar' and not actions):` 永远为 `False`，除人名条外所有 ~140 个图层全部跳过样片转场！
    2. `production_premiere_timeline.py` 的 `board_tracks()` 生成的 `side`（侧板）片段未带 `layer_id`，在 `finish_graphics()` 被 `if 'layer_id' not in row: continue` 跳过，未能挂接样片 `('side', 'head'/'tail')` 转场。
    3. 当样片未单独登记 `picture` 静态图转场（仅登记了 `graphic`）时，`compatible_sample_edge()` 未回退到同端 `graphic` 样例，导致插图 `I001–I004` 无入出场效果。
  - **通用修复**：
    - `production_premiere_offline.py`：无动画计划条目时传 `animation=None`；
    - `production_premiere_layers.py`：在 `finish_graphics()` 中对任何没有显式 `actions` 的片段（含 `board_role == 'side'` 的侧板片段）按 `sample_motion` 复刻样片入场/出场转场；在 `compatible_sample_edge()` 中保留已有 `graphic/tail -> picture/tail` 严格配对测试不破坏的前提下，为缺失独立样例的 `picture` 组补充回退复用同端 `graphic` 转场（登记 `source: 'fallback'` 与明确依据）。
- **4B 老师不出镜图层自动不启用（在 Premiere 里真正关闭）**：
  - **现状根因**：实测真实 Premiere 工程（`刘洪伟_1.prproj`）中禁用片段（Shift+E 关闭）的 XML 节点为 `<ClipTrackItem><IsMuted>true</IsMuted></ClipTrackItem>`；现有代码写入了 Premiere 不识别的 `<ClipTrackItem><TrackItem><Enabled>false</Enabled></TrackItem></ClipTrackItem>`，导致工程在 Premiere 中打开时「讲师粗剪 · 不出镜」片段仍处于启用状态。
  - **通用修复**：
    - `production_premiere_offline.py`：`timeline_clip()` 在 `not row.get('enabled', True)` 时在 `<ClipTrackItem>` 写入 `<IsMuted>true</IsMuted>`（启用片段确保无 `IsMuted`）；
    - `production_premiere_layers.py`：`verify_unframed_presenters()` 改为校验 `ClipTrackItem/IsMuted == 'true'`（不出镜关闭）与 `!= 'true'`（出镜启用）；同步更新 `tests/test_premiere_presenter_audio.py`。

### 需求 5：生成 PR 工程时同步输出成片 MP4，可直接下载
- **通用实现**（新增独立模块 `拾璟工作台/production_offline_movie.py`，在 `production_premiere_offline.py` 的 `produce_offline()` 内调用）：
  - 利用本次 `build_timeline()` 已渲染好的透明图层 PNG、已降噪/响度归一的 `讲师完整收音.wav`、粗剪 `kept_spans`、本课采样的超级键绿幕色 `keying`、`cue_layers()` 精确出场时间以及项目片头/片尾/背景音乐：
    - 逐幕合成 1920×1080、目标帧率（25/30 fps）的视频段：无出镜讲师幕直接按 `cue_layers` 状态图（或动态全屏底板）渲染；含出镜讲师幕按 `kept_spans` 切出正机位片段并做绿幕抠像 + 位置缩放/出镜框合成，叠加背景层与按出场时间显隐的前景层（含侧板、正文、人名条）；
    - 拼接片头 + 正文视频与粗剪音频（可选混入背景音乐）+ 片尾，使用 `h264_nvenc`（不可用时自动回退 `libx264`）+ `aac 192k 48kHz stereo` + `+faststart` 输出 `课节-V{version}.mp4`；
    - 用 `probe()` 校验分辨率、音视频流和时长；将 `'movie': {'path', 'sha256', 'duration'}` 写入 `premiere_project` 产物并在 `web/production.js` 展示内嵌播放器与「下载成片 MP4」（命名为 `课节名_v{version}.mp4`）。
  - 兼容仅 mock `build_timeline` 且无真实正机位视频的轻量单测，并为 `render_offline_movie()` 补充真实合成与 `probe()` 验收单测。

---

## 验收标准
1. 全量单元测试（基线 680+）全部通过，`node --check` 检查所有改动 JS 零语法错误，`diff --check` 零告警。
2. 同步运行目录并重启服务后，逐项实测：
   - 需求 1：真实浏览器在 8-4 粗剪页标记多段区间加入待删清单并验证 UI/批量接口；
   - 需求 2：真实浏览器在 8-4 设计稿精修页验证文本左/中/右对齐按钮与多选图层对齐；
   - 需求 4 & 5：重新生成 8-4 新版 Premiere 工程（V2），XML 实测回读确认：① 图层入场/出场转场来自样片 `李贺_1.prproj`（含 `graphic`/`side`/`picture`/`namebar`）；② 全部「讲师粗剪 · 不出镜」片段带 `<ClipTrackItem><IsMuted>true</IsMuted></ClipTrackItem>`；③ 同步产出可播放、音画完整的 `课节-V2.mp4`；
   - 需求 3 & 6：真实浏览器与 HTTP 响应头验证下载文件名（`8-4 转向系统试验_v2.prproj`、`8-4 转向系统试验_v2.mp4`）、gzip `.prproj` 可正常解析打开；模拟修改设计稿进入待审核状态后仍可打开「Premiere 制作」界面查看并下载 V1/V2 工程与 MP4（测试完恢复设计稿原状或保留给用户）。

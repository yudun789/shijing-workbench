# 计划 2：帧率参数化（P0-2）

> 对应阶段：P0 地基修复第 2 项（**Harris 已于 2026-12-04 确认执行，采用方案 A**：在 `check_gate` 排队阶段与 `produce_offline()` 执行阶段双重拦截未确认的 25/30 fps；仅在 `test_production_layered_design.py` 的 `setUp` 夹具中补填 `{'fps': 30, 'fps_confirmed': True}`，不改任何测试断言；新增 `test_premiere_fps.py` 反向验证两道拦截。在干净分支由 Codex 执行，不混入 P0-3 及任何 P1 项）。
> 规划依据：资料空间《现行通用制作规则》2026-12-01 帧率确认要求（生成 Premiere 工程前须先向 Harris 确认 25/30 fps，按确认值生成，交付前核对主序列实际帧率）、`AGENTS.md`、`docs/HANDOFF.md`、`.agents/skills/review-codex/SKILL.md`，以及对仓库全线写死 30 fps / `FRAME` / `OUTPUT_RATE` 的逐文件盘点。

---

## 1. 目标

1. **全线工程生成帧率参数化（25 / 30 fps）**：将 V2 离线 `.prproj` 生成及关联时间线/媒体/转场/动画链路中写死的 `30`、`FRAME = SECOND // 30`、`OUTPUT_RATE = 30`、`fps=30`、`/30`、`*30`、音频 `frames * 1600`、底板抽样 `*3` 全部参数化为可确认、可传入的 `25` 或 `30` fps。
2. **真正读取并校验 `project['output']['fps']`**：打通项目输出设置 `project['output']['fps']` 的保存、确认状态（`fps_confirmed`）与消费链路，支持通过 `project['output']['fps']` 或任务参数 `options['fps']` / `produce_offline(..., fps=...)` 传入目标帧率；未确认或非法帧率（非整数 `25`/`30`）明确报错拦截。
3. **生成后强制回读主序列及嵌套序列实际帧率并校验**：在 `verify_native_timeline()` 与 `produce_offline()` 最终写入后，直接从 `.prproj` XML 实读 `VideoTrackGroup/TrackGroup/FrameRate`（以及原生文字/形状媒体流的 `FrameRate`/`MediaFrameRate`）的实际 tick 值，校验与目标帧率严格一致（`25 fps → 10160640000 ticks`，`30 fps → 8467200000 ticks`），并写入 `课节-V{version}-工程回读.json` 与产物记录。
4. **双帧率实测验收**：自动化与文件级回读分别生成 25 fps 与 30 fps 两份原生 `.prproj` 工程（含主序列、嵌套序列、转场/动画、原生文字/形状与时长换算），逐字节回读核对。
5. **更正 `docs/HANDOFF.md` 事实错误**：现行 `docs/HANDOFF.md` §4 第 60 行将「写死 `/30`」仅归属 V1 写错了（实测 V2 离线工程生成全线同样写死 30 fps）；在本计划修复落地验收通过后，同步更正该条目表述（不改动 §3 进度表中未完成项状态）。

---

## 2. 改动文件路径

| 操作 | 路径 | 改动要点 |
| --- | --- | --- |
| MODIFY | `拾璟工作台/production_premiere_layers.py` | 定义 `SUPPORTED_FPS = (25, 30)`、`validate_fps(fps)`、`frame_ticks(fps=30)`、`resolve_project_fps(project, *, explicit_fps=None, require_confirmed=False)`；保留 `FRAME = SECOND // 30` 作默认向后兼容；将 `sample_motion`、`inspect_sample_motion`、`cue_layers`、`Graphics`（含 `use_graphic` 的 `FrameRate`/`MediaFrameRate` 与 `transition`）、`finish_graphics`、`verify_presenter_frames`、`keep_background_during_transitions`、`complete_timeline` 全部按 `fps` 参数化。 |
| MODIFY | `拾璟工作台/production_premiere_offline.py` | `NativeTimeline.__init__(donor, *, fps=30)` 按 `self.frame = frame_ticks(self.fps)` 写入所有序列 `VideoTrackGroup/TrackGroup/FrameRate`、片段 `Start`/`End`/`InPoint`/`OutPoint`、媒体 `Duration`/`FrameRate` 及课程标记 `mStartTime.ticks`；`verify_native_timeline()` 回读并硬校验主序列与每个嵌套序列实际 `FrameRate` tick 与目标帧率一致，返回 `fps` 与 `frame_rate_ticks`；`produce_offline(..., fps=None)` 强制校验已确认的 25/30 fps，透传给 `resolve_plan`/`build_timeline`/`NativeTimeline`/`finish_graphics`，最终落盘前再重读主序列实际帧率写入工程回读报告与 artifact。 |
| MODIFY | `拾璟工作台/production_animation_cases.py` | `output_duration_frames(duration_ticks, fps=OUTPUT_RATE)` 严格校验正整数帧率；`prepare_plan(..., fps=OUTPUT_RATE)` 透传 `fps`；`resolve_plan(store, project, lesson, *, fps=None)` 在返回副本中按目标 `fps` 依据案例原始 `duration_ticks` 重算 `frames`（确保同一已确认动画意图切 25/30 fps 时保持物理时长一致且不篡改原持久化记录）；`_curves` 与 `apply_case(..., fps=OUTPUT_RATE)` 用 `frame_ticks(fps)` 替换全局 `FRAME`。 |
| MODIFY | `拾璟工作台/production_nle.py` | `presenter_spans`、`presenter_segments`、`unkeyed_source`、`motion_packaging`（含将 `fps` 纳入缓存 `key`）、`layered_video_tracks`、`production_transition_track`、`export_nle(..., fps=None)` 全部按 `target_fps = resolve_project_fps(d, explicit_fps=fps)` 参数化，替换所有 `30`、`fps=30`、`rate=30`、`/30`、`*30`。 |
| MODIFY | `拾璟工作台/production_premiere_timeline.py` | `frame(seconds, fps=30)`、`timecode(value, fps=30)`、`lecturer_sequence(..., fps=30)`、`sequence_markers(..., fps=30)`、`visible_board_range(coverage, duration, fps=30)`（将 `fps=10` 抽样倍率 `*3` 改为 `round(int(idx) * fps / 10)`）、`board_loop_span(..., fps=30)`、`board_tracks(..., fps=30)` 全部参数化。 |
| MODIFY | `拾璟工作台/production_premiere.py` | `build_timeline(..., fps=None)` 透传 `target_fps` 并在复用缓存校验时比对 `rate.fps == target_fps`；`background_at`、`review_native_frames`、`produce` 改读 `(timeline.get('rate') or {}).get('fps', 30)`。 |
| MODIFY | `拾璟工作台/production_audio.py` | `master_timeline(..., fps=30)` 用 `fps` 替换 `30`，并将 `frames * 1600` 改为 `frames * (48000 // fps)`（30 fps → 1600，25 fps → 1920，精确整除 48 kHz）。 |
| MODIFY | `拾璟工作台/production_backgrounds.py` | `make_motion_asset(..., fps=30)` 与 `segment_command(..., fps=30)` 用 `fps` 替换 `fps=30`、`-framerate 30`、`-r 30`。 |
| MODIFY | `拾璟工作台/production_namebars.py` | `prepare_overlay(..., fps=30)` 用 `fps` 替换 `30`，并将 `fps` 纳入缓存 `key`。 |
| MODIFY | `拾璟工作台/production_presenter_frame.py` | `render_video(..., fps=30)` 用 `fps` 替换 `r=30`、`fps=30`、`-framerate 30`，并将 `fps` 纳入缓存 `key`。 |
| MODIFY | `拾璟工作台/production_store.py` | `create()` 初始化 `output` 增补 `'fps_confirmed': False`（保留 `'fps': 30` 作为未确认初始值）。 |
| MODIFY | `拾璟工作台/production_service.py` | `action == 'settings'` 放行 `'fps'`（严格校验 `25`/`30`）与 `'fps_confirmed'`；`queue` / `check_gate` 按已确认方案 A 对 `premiere_produce` 强制校验已确认的 25/30 fps，并将 `target_fps` 记入 job。 |
| MODIFY | `拾璟工作台/production_pipeline.py` | `premiere_produce` 执行时向 `produce_offline` 透传 `fps=(j.get('options') or {}).get('fps')`；`export_nle` 执行时透传 `fps=(j.get('options') or {}).get('fps')`。 |
| MODIFY | `拾璟工作台/web/production.js` | 在 V2 `premiereOutput` 区域提供精简的 25/30 fps 选择与确认保存入口（调用 `settings` action），并在生成的工程卡片上显示实际确认的 `fps`（不改动其他页面结构）。 |
| MODIFY | `拾璟工作台/tests/test_production_layered_design.py` | 按已确认方案 A：仅在 `setUp` 测试夹具中为 `project['output']` 补填 `{'fps': 30, 'fps_confirmed': True}`，**不改动任何测试断言**。 |
| NEW | `拾璟工作台/tests/test_premiere_fps.py` | 专项测试：25 fps 与 30 fps 完整离线 `.prproj` 生成与回读核对（主序列/嵌套序列 `FrameRate` tick、转场/关键帧时长、原生文字/形状流帧率、音频采样数与时长换算、缓存隔离）、以及故障注入反向测试（非法帧率、未确认拦截、篡改 XML `FrameRate` 回读打回）。 |
| MODIFY | `docs/HANDOFF.md` | 仅更正 §4 第 60 行关于「写死 `/30` 只属 V1」的错误表述，说明 V2 曾同样写死且已于 P0-2 参数化为 25/30 fps 并回读校验；不改动 §3 进度表未完成项。 |
| NEW | `docs/reports/feat-fps-parameterization-report.md` | Codex 执行交付报告（含改动清单、25/30 fps 双工程回读证据、故障注入结果、全量测试逐项计数与关键文件 SHA-256）。 |

---

## 3. 接口与数据结构约定

### 3.1 帧率与 Tick 基础契约（`production_premiere_layers.py`）

```python
SECOND = 254016000000
SUPPORTED_FPS = (25, 30)
FRAME = SECOND // 30  # 仅保留作默认 30 fps 向后兼容常量

def validate_fps(fps) -> int:
    if type(fps) is not int or fps not in SUPPORTED_FPS:
        raise ValueError('目标帧率仅支持 25 或 30 fps')
    return fps

def frame_ticks(fps=30) -> int:
    return SECOND // validate_fps(fps)  # 30 -> 8467200000, 25 -> 10160640000

def resolve_project_fps(project, *, explicit_fps=None, require_confirmed=False) -> int:
    if explicit_fps is not None:
        return validate_fps(explicit_fps)
    output = (project or {}).get('output') or {}
    fps = output.get('fps')
    if require_confirmed:
        if fps is None or output.get('fps_confirmed') is not True:
            raise ValueError('生成 Premiere 工程前请先确认本次目标帧率（25 或 30 fps）')
        return validate_fps(fps)
    return validate_fps(fps) if fps is not None else 30
```

- **显式传参 vs `project['output']['fps']` 冲突保护**：在 `produce_offline(..., fps=None)` 中，若调用方既显式传了 `fps`、同时项目 `output` 又已有 `fps_confirmed=True` 且值不同，须以本次明确传入的 `fps` 为准，并将 `project_output_fps` 与 `target_fps` 一并记录在回读报告中（不静默篡改 `project.json`）。
- **整除与无漂移保证**：
  - `254016000000 % 25 == 0`（`10_160_640_000` ticks/frame），`254016000000 % 30 == 0`（`8_467_200_000` ticks/frame）；
  - `48000 % 25 == 0`（`1920` samples/frame），`48000 % 30 == 0`（`1600` samples/frame）。

### 3.2 帧率确认门禁与既有测试兼容（**Harris 已确认采用方案 A**）

当前既有测试 `test_production_layered_design.py:187` 使用 `test_project_layout_rules.fixture()`（其中 `'output': {}` 无 `fps` 键）直接调用 `self.action('workflow_task', step='output', kind='premiere_produce')` 验证排队（未执行 `produce_offline`）。

- **已确认方案 A（排队门禁 + 执行门禁双重拦截）**：
  - `production_service.py` 的 `check_gate(d, l, 'premiere_produce', options)` 与 `produce_offline()` **两者均**调用 `resolve_project_fps(d, explicit_fps=..., require_confirmed=True)`，未确认 25/30 fps 在排队和执行两处都直接报错拦截；
  - 仅在 `test_production_layered_design.py` 的 `setUp` 夹具中为 `project['output']` 补上 `{'fps': 30, 'fps_confirmed': True}`（仅补前置夹具字段，**原有测试断言一字不改**），并在 `test_premiere_fps.py` 新增反向用例验证未确认时 `workflow_task`/`premiere_produce` 排队阶段与 `produce_offline()` 执行阶段均被拦截。

### 3.3 数据结构变更（`project['output']`、工程回读报告与 artifact）

1. **`project['output']`**：
   - 新增布尔字段 `'fps_confirmed'`（新建项目默认 `False`；通过 `action='settings'` 保存 `'fps'` 为 `25` 或 `30` 后置为 `True`，除非请求显式传 `'fps_confirmed': False`）。
   - `output_signature = digest(project['output'])` 自动包含 `fps` 与 `fps_confirmed`，切换帧率后既有工程自动失效、不会误复用旧帧率工程。
2. **`verify_native_timeline()` 回读结果每条序列项**：
   - 新增 `'frame_rate_ticks': int`（从 `.prproj` XML `VideoTrackGroup/TrackGroup/FrameRate` 实读）；
   - 新增 `'fps': float`（`SECOND / frame_rate_ticks`，25.0 或 30.0）；
   - 若任意序列 `frame_rate_ticks != frame_ticks(expected_fps)`，立即抛出 `ValueError`。
3. **最终 `produce_offline()` 回读校验与 `课节-V{version}-工程回读.json`**：
   - 在 `finish_graphics()` 落盘 `pending` 后，独立重读 `.prproj` 文件，核对：
     1. 主序列及全部嵌套序列的 `VideoTrackGroup/TrackGroup/FrameRate == frame_ticks(target_fps)`；
     2. 原生文字/形状媒体流的 `FrameRate`、`MediaFrameRate`（凡存在该节点者）均为 `frame_ticks(target_fps)`。
   - 回读 JSON 顶层新增：
     - `'target_fps': target_fps`（`25` 或 `30`）
     - `'main_sequence_fps': actual_main_fps`（实读值）
     - `'main_sequence_frame_rate_ticks': actual_main_ticks`（实读 tick）
     - `'sequences'` 每项增加 `'fps'` 与 `'frame_rate_ticks'`。
   - 返回的 `premiere_project` artifact 新增 `'fps': target_fps`。

### 3.4 转场与动画时长换算约定

- 动画案例库以原始物理 tick（`duration_ticks`）保存案例时长；
- `resolve_plan(store, project, lesson, *, fps=target_fps)` 返回本次生成用的计划副本，将每条 `source == 'sample_case'` 记录的 `'frames'` 重算为 `output_duration_frames(duration_ticks, fps=target_fps)`（例：1 秒转场在 30 fps 下为 30 帧 = `254016000000` ticks，在 25 fps 下为 25 帧 = `254016000000` ticks）；
- 关键帧曲线 `_curves()` 与跨片段转场 `apply_case()` 均按 `frame_ticks(target_fps)` 对齐到目标帧网格，保证 25 fps 工程内无半帧 tick 偏移，且回读 `verify_application()` 逐点核对通过。

### 3.5 `docs/HANDOFF.md` 更正范围

- 仅更正 §4「已知坑点与技术债」第 60 行：
  - 将误导性的「V1 旧代码写死 /30 与桥接依赖」更正为明确区分两点：① 历史写死 30 fps 实际曾同时存在于 V1 与 V2 离线生成链路，现已于 P0-2 改为可确认的 25/30 fps 参数并实现主序列实际帧率回读校验；② V1 桥接依赖（`production_premiere.py` 的 `command('check', 180)`）及缺原始输入问题仍保留现状。
- 不修改 §3 精确进度清单中的任何通过/待办状态。

---

## 4. 禁止范围

- **禁止混入 P0-3（无框绿幕讲师与非立体声音频）**：不解除 `production_premiere_offline.py:563-566` 的无框 `person` 图层检查，不改 `original_master()` 的声道匹配逻辑。
- **禁止混入任何 P1 项**：不触碰 6.5 检测绕过与口径、椭圆回读、状态机残留、路由复用、骨架/动画库落差、1885/1916 状态核对。
- **禁止顺手重构无关模块的 30 fps 常量**：
  - 不修改 `production_storyboard_p1.py`（其第 15 行明确声明 `FPS = 30` 是独立于交付帧率的分镜预览时间基）、`production_storyboard_job.py`、`production_storyboard_visual.py`、`production_layered_design.py`、`production_agent_design.py`、`production_render.py`（旧 V1 渲染路径）、`openfilm_adapter.py` / `openfilm_runtime.mjs` / `tools/premiere-mcp/produce-lesson.mjs`（已退出生产流程的桥接脚本）。
- **禁止触碰红线文件**：不修改 4 个内置 Premiere XML 母版（`tools/premiere-mcp/native-*.xml.gz`）、`skeletons.json`、通用规则基线文件（`v1.json`/`current.json`）、以及 `docs/HANDOFF.md` §3 进度表。
- **禁止测试造假**：不删除、跳过或弱化任何既有 545 项测试的业务断言；不接受只数设计意图、不读 `.prproj` 实写字节的假校验。

---

## 5. 验收标准

### 5.1 自动化测试与文件级核验（Codex 自测 + Neon Code Review）

- [ ] **25 fps 与 30 fps 双工程端到端离线生成与实读核对**：在 `test_premiere_fps.py` 中基于同一课节（含主序列、讲师粗剪嵌套、动态底板嵌套、原生文字/形状、转场/关键帧动画与课程标记），分别以 `25 fps` 与 `30 fps` 调用 `produce_offline` 生成两份真实 `.prproj`：
  - [ ] 25 fps 工程直接解压 XML 实读：主序列与所有嵌套序列 `VideoTrackGroup/TrackGroup/FrameRate == 10160640000`（`25.0 fps`），原生文字/形状媒体流 `FrameRate`/`MediaFrameRate == 10160640000`，1 秒转场/关键帧实写 `25` 帧（`254016000000` ticks），片段 `Start`/`End`/`InPoint`/`OutPoint` 与 marker `mStartTime.ticks` 均为 `10160640000` 的精确整数倍，导出 `课节-V*-工程回读.json` 记录 `target_fps=25`、`main_sequence_fps=25.0`。
  - [ ] 30 fps 工程直接解压 XML 实读：主序列与所有嵌套序列 `VideoTrackGroup/TrackGroup/FrameRate == 8467200000`（`30.0 fps`），原生文字/形状媒体流 `FrameRate`/`MediaFrameRate == 8467200000`，1 秒转场/关键帧实写 `30` 帧（`254016000000` ticks），导出 `课节-V*-工程回读.json` 记录 `target_fps=30`、`main_sequence_fps=30.0`。
  - [ ] `project['output']['fps']` 真正生效：通过 `action='settings'` 分别设置 `fps=25` 与 `fps=30` 后不显式传 `fps` 调用工程生成，确认读出并生成对应 25/30 fps 工程，且 `output_signature` 变化。
- [ ] **时长换算与媒体辅助核验**：
  - [ ] `production_audio.master_timeline(..., fps=25)` 生成音频长度精确按 `48000 // 25 = 1920` samples/frame 截断（25 fps 与 30 fps 物理秒数一致）；
  - [ ] `production_premiere_timeline.visible_board_range(..., fps=25)` 按 `fps / 10` 准确换算；
  - [ ] `production_nle.motion_packaging`、`production_namebars.prepare_overlay`、`production_presenter_frame.render_video` 在 25 fps 与 30 fps 下各自生成独立缓存文件（不串用）且 ffprobe 实测流帧率与目标一致。
- [ ] **故障注入 / 反向检查（按 `docs/HANDOFF.md` §6）**：
  - [ ] 未确认帧率（`fps_confirmed=False` 或缺失）调用 `produce_offline`（及方案 A 下的 `premiere_produce` 排队）明确抛出 `ValueError` 拦截；
  - [ ] 传入非法帧率（`24`、`60`、`29.97`、`'25'`、`True`）调用 `settings` / `validate_fps` / `produce_offline` 均抛出 `ValueError` 拦截；
  - [ ] 将生成的 25 fps `.prproj` 中主序列或任一嵌套序列的 `VideoTrackGroup/TrackGroup/FrameRate` 手动篡改为 `8467200000`（30 fps），调用 `verify_native_timeline()` 明确抛出帧率不符 `ValueError`；
  - [ ] 25 fps 转场/关键帧在 `.prproj` 中篡改 1 tick，调用 `verify_application()` 明确打回。
- [ ] **全量测试全绿且零副作用**：在 `拾璟工作台/` 运行 `python -B -m unittest discover -s tests -v`，原有 545 项（544 通过 + 1 项批准退役跳过）加 `test_premiere_fps.py` 新增用例全部通过，0 失败、0 报错；测试后 `git status --porcelain` 无未跟踪副作用文件。
- [ ] **`docs/HANDOFF.md` 同步核对**：确认 §4 第 60 行已准确更正（且 §3 进度表未改写）。
- [ ] **代码审查结论**：Neon 按 `.agents/skills/review-codex/SKILL.md` 完成五项严格检查与文件级核验，无 P0 阻断，给出 `PASS`。

### 5.2 Harris 实机核对项（Premiere 26.0 + 浏览器入口，不由 Neon 代签）

- [ ] **Premiere 26.0 打开 25 fps `.prproj` 工程实机核对**：
  1. 序列设置确认主序列与所有嵌套序列时基为 **25.00 fps**；
  2. 媒体链接正常，无脱机/错位；
  3. 转场、动画关键帧时长与原生文字/形状/蒙版可编辑性正常；
  4. 导出一段有声预览短片，确认无音画漂移或报错。
- [ ] **Premiere 26.0 打开 30 fps `.prproj` 工程实机核对**：
  1. 序列设置确认主序列与所有嵌套序列时基为 **30.00 fps**；
  2. 媒体链接、转场/动画、图层可编辑性与有声预览导出均正常。
- [ ] **浏览器正常入口核对**（因修改了 `web/production.js`）：同步至运行目录后打开 `http://127.0.0.1:18744/production.html`，确认 V2 输出页可正常选择并保存 25/30 fps，控制台无 JS 报错。

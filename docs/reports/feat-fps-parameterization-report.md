# 帧率参数化（P0-2）执行与文件级核验报告

日期：2026-12-04  
工作区：独立 worktree `wt-fps`，分支 `feat/fps-parameterization`  
状态：代码与自动化核验完成，待 Neon 审查及 Harris 在 Premiere 26.0 实机核对；未提交、未推送、未同步运行目录。

## 依据与范围

- 已读资料空间《制作依据索引》；《现行通用制作规则》生效基线 **v1**（2026-11-28，SHA-256 `4d7a36e4d259fc788402d873eb16a022d6bf294b703d0110d39e24c4069d02a8`），以及 2026-12-01 的工程生成前由 Harris 确认帧率要求。
- 已读资料空间《拾璟工作台 V2 改造任务书》（2026-11-24，SHA-256 `8b9964476743447b6c3b9c8bd88e51067fe0f157803356e7da8e5f69376069f0`）、《V2 实施计划（已确认）》（SHA-256 `bbace6361c23323155b2f5e90f50fe9edae5a9b99caae0a2f769854776b0f71e`）、仓库 `docs/plans/feat-fps-parameterization.md` 和 `docs/HANDOFF.md`。本计划记录 Harris 于 2026-12-04 批准方案 A。
- P0-2 改动覆盖 `production_premiere_layers.py`、`production_premiere_offline.py`、`production_animation_cases.py`、`production_nle.py`、`production_premiere_timeline.py`、`production_premiere.py`、`production_audio.py`、`production_backgrounds.py`、`production_namebars.py`、`production_presenter_frame.py`、`production_store.py`、`production_service.py`、`production_pipeline.py`、`web/production.js`、`tests/test_production_layered_design.py`、新增 `tests/test_premiere_fps.py` 和 `docs/HANDOFF.md`。三份既有 `拾璟工作台/设计技能/` CRLF 差异文件未改。

## 实现与审查修复

项目输出设置保存严格的整数 `25` / `30` 与 `fps_confirmed`。排队时 `check_gate()`、执行时 `produce_offline()` 双重校验；可显式传入本次帧率，回读报告同时记录目标值和项目设置值，不改写项目设置。`production_pipeline.py` 将任务参数传至离线工程和 NLE；V2 输出页提供选择、确认及产物实际帧率显示。新项目默认 30 fps 但未确认。

工程链路以 `254016000000` ticks/秒为基准，25 fps 每帧 `10160640000` ticks，30 fps 每帧 `8467200000` ticks。序列、嵌套、片段时码、源入出点、标记、原生文字与形状、动画与转场均按目标帧网格写入。`verify_native_timeline()` 在写盘后回读主序列、嵌套序列、片段和标记；`finish_graphics()` 完成后再次从最终 `.prproj` 读取所有序列和图形媒体流并与确认值比较，回读结果写入 `课节-Vn-工程回读.json`。音频每帧按 48 kHz 的 1920 / 1600 样本截断；动态底板抽样、包装转码、讲师取景、人名条和缓存键均传递帧率。`docs/HANDOFF.md` §4 更正了 V2 离线链路曾写死 30 fps 的事实，未改 §3 进度表。

本轮审查单的五个编号均已纳入核对。当前 worktree 未保存该审查单原文；下表按实际落盘代码与专项测试归档修复证据，编号对应的原始措辞仍需 Neon 对照其审查记录复核。

| 编号 | 已落盘并核对的修复证据 |
| --- | --- |
| P0-1 | `cue_layers()` 在量化揭示帧前把目标 `fps` 传入 `anchor_layout_nodes()`；25 fps 与 30 fps 的揭示帧由专项测试分别核对为 1 与 2。 |
| P0-2 | `NativeTimeline` 对序列帧率、静帧媒体流、片段时码和标记使用目标帧格；最终工程再次实读全部序列及原生图形的 `FrameRate` / `MediaFrameRate`，与目标不符即报错。 |
| P1-1 | 动画时长从原始 `duration_ticks` 在生成副本中按目标 fps 重算，不修改已批准的持久化计划；关键帧曲线与 1 秒转场按对应帧格写入。 |
| P2-1 | 动态包装、人名条和讲师出镜框的缓存键含 fps，实际媒体流以 `ffprobe` 核对；音轨样本数按 25 / 30 fps 精确截断。 |
| P2-2 | 新增自包含合成 Premiere donor 的专项测试，覆盖真实 `.prproj` 解压实读、篡改序列帧率打回、非法/未确认帧率双门禁和实际 NLE 双帧率导出。 |

额外收尾：`test_premiere_fps.py` 的单测已移除向 `%TEMP%\shijing-fps-evidence\` 复制文件的副作用。单测只在 `self.folder` 中创建文件；下列证据由一次性独立核验命令调用相同合成 fixture，在测试清理临时目录之前复制所需的两份工程及 JSON。该核验命令不属于单测断言。

## 25 / 30 fps 双工程文件级实读

`source: fallback`：字段为输入 donor / 课节 / 媒体；值为 `tests/test_premiere_fps.py` 在 `self.folder` 自行合成的 Premiere XML、短视频及设计数据；原因是本 worktree 不具备可用于本轮双帧率实测的真实课节和 Premiere 宿主核对；用途仅为离线写入器、文件回读与反向检查的可重复证据，不能替代 Harris 的真实素材验收。两份工程使用同一构造逻辑和不同确认帧率，不引用 `重置盘点_20261125` 或 `李贺_1.prproj`。

一次性命令通过 `PremiereFpsTests.test_produce_offline_uses_confirmed_project_fps_and_reports_final_readback` 调用真实 `produce_offline()`，仅在命令层包装其返回值以导出文件。随后独立解压已导出的 `.prproj` 并实读 XML，且核对 JSON 内的工程 SHA-256 与文件重新计算值一致。证据目录：`%TEMP%\shijing-fps-evidence\`。

| 文件级项目 | 25 fps 工程实读 | 30 fps 工程实读 |
| --- | --- | --- |
| 主序列 `Main` | 25.0 fps；`10160640000` ticks/帧 | 30.0 fps；`8467200000` ticks/帧 |
| 讲师嵌套 `Nest` | 25.0 fps；`10160640000` ticks/帧 | 30.0 fps；`8467200000` ticks/帧 |
| 底板嵌套 `Plate` | 25.0 fps；`10160640000` ticks/帧 | 30.0 fps；`8467200000` ticks/帧 |
| 原生文字、形状的 `FrameRate` / `MediaFrameRate` | 两层各为 `10160640000` / `10160640000` | 两层各为 `8467200000` / `8467200000` |
| 实写转场长度 | 25 帧，`254016000000` ticks（1 秒） | 30 帧，`254016000000` ticks（1 秒） |
| 工程 JSON 回读 | `target_fps=25`；主序列 `25.0`；三序列；文字 1、形状 1、动画写入 1 | `target_fps=30`；主序列 `30.0`；三序列；文字 1、形状 1、动画写入 1 |

| `%TEMP%\shijing-fps-evidence\` 实测文件 | SHA-256 |
| --- | --- |
| `fixture-25.prproj` | `e4c103d8cc3209507d527a52625f461ad2a17b0b26d6620b40de4b9a5cc305ae` |
| `fixture-25-readback.json` | `4b4d11a529f38f1b859d62a9a68773f42e811405a570eb5f8b0c908d7c7d3806` |
| `fixture-30.prproj` | `636530636af3e069a70b81b57c608eeb696d4e892f7a6170fe3ab52efb9a2ed9` |
| `fixture-30-readback.json` | `08c6f21b195b574e35ce2cb6efadb2fdfdc9e5f9c496df5577f5178033987e25` |

专项反向测试还实测：25 fps 主序列或嵌套序列帧率被篡改为 30 fps 后回读拒绝；非法值 `24`、`60`、`29.97`、字符串 `'25'` 和布尔 `True` 被拒绝；未确认帧率在排队和执行阶段被拒绝；一秒转场及关键帧在两种帧格的时长核对通过。上述是合成 donor 的自动化结论。

## 测试与仓库状态

在 `拾璟工作台/` 设置 `SHIJING_TOOLS_DIR=D:\codex\codex-lvmu（SJ）\工具`，使用 `D:\codex\codex-lvmu（SJ）\工具\Qwen运行环境\Scripts\python.exe -B -m unittest discover -s tests -v`：**Ran 563 tests in 98.258s，562 通过、1 项批准跳过、0 失败、0 报错**。唯一跳过项为退役历史校准回放 `test_reference_case_replay_is_calibration_not_accuracy_claim`；完整输出留于证据目录 `full-tests.log`（SHA-256 `4ba2705d77105315753e360b665fa5eea1c62537c84e6a7165fa6a2f8b89c9b4`）。相对计划基线 545 项，本次 `test_premiere_fps.py` 新增 18 项。

`node --check 拾璟工作台/web/production.js` 退出码 0。`git -c core.whitespace=cr-at-eol diff --check` 退出码 0、无空白错误；Git 只提示原有三份设计技能 CRLF 差异文件的换行转换警告。`test_premiere_fps.py` 检索两条禁用路径引用均为 0。`git ls-files --others --exclude-standard` 在写报告前只列出新增专项测试；没有未跟踪 `制作修改复盘.md`。测试没有新增仓库内副作用文件。未执行 commit、push、运行目录同步，也未改动三份设计技能 CRLF 差异文件。

### 关键文件 SHA-256（本次工作区实测）

| 路径 | SHA-256 |
| --- | --- |
| `拾璟工作台/production_premiere_layers.py` | `e1a2fa3a964c6dc0dd3f346b635f10e15cf9ef196f7b13807ec4137505222faf` |
| `拾璟工作台/production_premiere_offline.py` | `c034e0ab47a969732db64b0cd141d5d670f04770fe3bb67a8178397e99464955` |
| `拾璟工作台/production_animation_cases.py` | `edb989d6d884934d7ccfd88a759bdc2c93c54ce191747d51445f8312928364f0` |
| `拾璟工作台/production_audio.py` | `681e2277dc1c47998684f1931885c50d31becfc379f0693ee776897ab96b0298` |
| `拾璟工作台/production_backgrounds.py` | `4df333f1e4f04f6782b1c82b37b6cc03c7e985b823f9bebd5895a4d35abe57d1` |
| `拾璟工作台/production_namebars.py` | `0bcba7612002db13dc5137fd5de30ba66a7a404650e21ceacd6abead300547f3` |
| `拾璟工作台/production_nle.py` | `17cbe90fe79ef8ff55e4b145bdcc6cd7f7f2dbcd0e93da24ea2a41fe352adf71` |
| `拾璟工作台/production_premiere.py` | `77f44f09040194d1a094364350f8422ab35d5e6a67fe07ab34b4460807d23cb3` |
| `拾璟工作台/production_premiere_timeline.py` | `c10dda8c79a858f87fe4504d848725846fd6782bbed867055ecad99058abd0b2` |
| `拾璟工作台/production_presenter_frame.py` | `ee8234724d93560452133bd7c6acae9cf0adefced94ee58be349d27470ba7519` |
| `拾璟工作台/production_service.py` | `2e89c68aeeeb59f56d634a68d031635ac64d904d1174272be7053f0e7cd1dbcd` |
| `拾璟工作台/production_pipeline.py` | `a5abd2eec074e7b6350bca2ba9c1d1996ac5d3cb023d60877e093a01e6ee0bc7` |
| `拾璟工作台/production_store.py` | `aaf414a6d78e8aa7b2cffa7b468d1edd006cf0aad66266f21db121a590dc1698` |
| `拾璟工作台/web/production.js` | `ba6a919843e0f409bdba3bb80f2e2eb223b66866e17c0b0cb18df2bf112d968a` |
| `拾璟工作台/tests/test_premiere_fps.py` | `572aafad8253165cadd0837df81f1bfe66c6f72ca29cf45fa65e88f6811ce8c6` |
| `拾璟工作台/tests/test_production_layered_design.py` | `f51335bb97496aec841fde5fd88a88e8c018268255e10d064da7fe55ef761838` |
| `docs/HANDOFF.md` | `a8e02f9e190ddece3d14fdccc62dfccf66206cd6e5961f2b107f6b28921e049c` |

## 待人工验收

Neon 需对照已批准计划、审查单原文及当前 `git diff` 给出 Code Review 结论。Harris 需在 Premiere 26.0 分别打开 25 / 30 fps 工程，以真实素材核对序列时基、媒体链接、插件与效果、轮廓裁切、图层可编辑性及有声预览导出。浏览器正常入口需在按仓库发布约束同步至运行目录后核对；本轮未同步，也未把合成 donor 文件视为宿主验收通过。

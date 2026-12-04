# P0-3 无框讲师与单声道音频：Neon 四项审查修复报告

日期：2026-12-04。工作树：`wt-p03`；分支：`feat/unframed-presenter-audio`。依据：资料空间《制作依据索引》、已批准 V2 实施计划、现行通用制作规则 v1（G01-01 至 G01-06；2026-12-01 帧率补充）、`docs/plans/feat-unframed-presenter-audio.md` 与 `docs/HANDOFF.md` §4/§6。此次只在指定 worktree 修改，未提交、推送或同步运行目录。

## 四项修复

| 审查项 | 修复与文件级证据 |
| --- | --- |
| P0-1 | `production_premiere_offline.py` 用顶层对象和 `ObjectRef` 严格解析 `SecondaryContentItem → SecondaryContent`、`AudioComponentChain`、`AudioClipChannelGroups → ClipChannelGroupVectorSerializer → ClipChannelVectorItem → ClipChannelVectorSerializer → ClipChannelItem → ClipChannelSerializer`。扩容时每个新通道独立克隆对象，`SecondaryContent/Content` 指向当前顶层 `AudioMediaSource`；缩容时递归清理失去引用的克隆对象。第 125 行由检查顶层标签 `MediaSource` 改为检查来源对象内部 `MediaSource/Media`，兼容 Premiere Pro 26.0 的顶层 `AudioMediaSource`。合成 donor 中音频片段及次级声道引用均指向 `AudioMediaSource`，视频片段指向 `VideoMediaSource`，两者内含 `MediaSource/Media`。最终 XML 回读同时检查两处 `AudioChannelLayout` 和三组引用链；2→4、4→2、4→1（含 `.wav`）及篡改反向检查通过。本次重导的 `presenter-mono.xml` 有 80 处 `ObjectRef`、8 条 `SecondaryContentItem` 和 8 条 `ClipChannelVectorItem`；`verify_references` 零断链、零重复 ID。 |
| P1-1 | `verify_unframed_presenters()` 按 `bodyOffset / fps` 计算每幕绝对起止帧，并分别与片段的 `start`、`end` 精确比较；非 1.0 透明度同时禁止残留 `DefaultOpacity`。 |
| P1-2 | 新增 25 fps、75 帧片头、`start=0.02` 半帧边界的 `produce_offline` 实读与 1 帧篡改反向检查；新增同课节无框与带框讲师混排端到端用例，回读报告的 `unframed_presenters` 与 `presenter_frames` 各 1 条。 |
| P2-1 | `production_premiere_offline.py` 工作副本转为 CRLF；实际字节检查孤立 LF 为 0。`git -c core.whitespace=cr-at-eol diff --check` 退出码 0，且该文件无 LF→CRLF 警告。既有 `设计技能/` 三文件的警告仍在，文件未触碰。 |

## 自测与限制

- 环境：`SHIJING_TOOLS_DIR=D:\codex\codex-lvmu（SJ）\工具`；执行 `D:\codex\codex-lvmu（SJ）\工具\Qwen运行环境\Scripts\python.exe -B -m unittest discover -s tests -v`。
- 全量结果：**575 项，574 通过，1 项批准跳过，0 失败，0 报错**。日志：`%TEMP%\shijing-p03-evidence\unittest.log`。专项文件现有 12 项，全部通过；原有测试断言未调整凑绿。`test_premiere_presenter_audio.py` 的临时文件均写在测试目录下的自动清理目录，不向 `%TEMP%` 写副作用文件，且不引用任何仓库外 donor 路径。0 未跟踪 `制作修改复盘.md`。
- `presenter-mono.prproj`、解压 XML 与 `readback.json` 使用当前 worktree 的自包含合成 donor 一次性重导。合成媒体只是占位字节，**仅作为 XML 文件级结构证据**，不能证明 Premiere 中媒体在线或有声播放。`host_review: pending`；正式课节目标帧率和 Premiere 26.0 实机媒体、效果、轮廓、图层及有声导出仍待 Harris 核对。`source: fallback`：字段为 donor/媒体/30 fps 夹具；值为下列合成证据；原因为隔离自动化自测；用途仅为 XML 结构核验，未写回生产观测或规则基线。
- 额度预检记录（本次派发前实时快照，由 Harris 提供）：5 小时剩余 **46.0%**，重置 **2026-12-04 10:09:08 PST**；每周剩余 **76.0%**，重置 **2026-12-11 00:01:21 PST**。本轮另运行 `scripts/check-codex-quota.py` 复查，结果为 5 小时 **43.0%**、每周 **75.0%**，两窗口均高于安全阈值；该结果发生在派发后，不替代上述派发前快照。

## SHA-256（落盘原件重算）

| 修改源码 | SHA-256 |
| --- | --- |
| `拾璟工作台/production_nle.py` | `959e1f27efe286d1ca4bfcab489b5854eca05591220bd7d0903280c7da90d920` |
| `拾璟工作台/production_premiere_offline.py` | `f876af68ab321c46debff01e9970864e2846553873e29558740c1f123adcd5e2` |
| `拾璟工作台/production_premiere_layers.py` | `7825ad90ebabba09e0345482cc1f6114d3932bce85b00f7c9f0320f150f35fdc` |
| `拾璟工作台/tests/test_premiere_presenter_audio.py` | `bfb68688af412568716b5f305d58d611fed9264a18c4006168a0c4f73c34ee2a` |

| `%TEMP%\shijing-p03-evidence\` 文件 | SHA-256 |
| --- | --- |
| `synthetic-donor.prproj` | `5689bac6b6b2fed58a25b125b789c6fd713b32447f5ac6257821e66fa963cb7f` |
| `presenter-mono.prproj` | `841d13c2f2efd7f02749880b504cfbe1c6502c487574013637252d10a9ad213e` |
| `presenter-mono.xml` | `636a0a4438112c444b33d0ec9a89a2de1eca31037f0388b2ff8ccb79ae874a16` |
| `readback.json` | `7dd54a73e08482097438a8247c65d617dbdc31f0fd9f71ac92fcd101353a2786` |
| `unittest.log` | `388fa4dc9105bd2ac54d9c42cafea38af0a9856a87d0a31ced2c2e7d81ca782a` |
| `original.mp4` | `690758e29609deeb256114e268bd1ede8c4e77eb2406044e4943433a52a8598d` |
| `841_0136.MXF.mxf` | `690758e29609deeb256114e268bd1ede8c4e77eb2406044e4943433a52a8598d` |
| `voice.wav` | `690758e29609deeb256114e268bd1ede8c4e77eb2406044e4943433a52a8598d` |
| `four.mp4` | `690758e29609deeb256114e268bd1ede8c4e77eb2406044e4943433a52a8598d` |

报告自身不列自引用哈希。未修改 `设计技能/` 三个既有差异文件、四个内置 Premiere XML 母版、`skeletons.json`、规则基线或 `docs/HANDOFF.md`。

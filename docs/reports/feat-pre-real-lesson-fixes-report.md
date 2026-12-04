# 交付验收报告：真课前 3 处规则修复（`feat/pre-real-lesson-fixes`）

- **日期**：2026-12-04
- **分支**：`feat/pre-real-lesson-fixes`（基于 `main` 提交 `8bdd404`）
- **计划真源**：`docs/plans/feat-pre-real-lesson-fixes.md`
- **制作依据**：本地 `拾璟数据/制作项目_v1/通用规则基线/v1.json`（SHA-256 `4d7a36e4d259fc788402d873eb16a022d6bf294b703d0110d39e24c4069d02a8`）+ 2026-12-04 用户确认的三处最新规则
- **验收结论**：**代码与自动化文件级回读核验 PASS**；宿主实机核验状态为 **`host_review: pending`**（待用户实机核对浏览器正常入口与 Premiere 26.0）
- **Git / 同步状态**：工作树变更保留在 `feat/pre-real-lesson-fixes`（未 `git commit`、未 `git push`、未执行 `sync-to-runtime.ps1`），待用户确认后再提交与同步。

---

## 1. 执行过程与 Codex 额度记录

| 阶段 | 5 小时额度剩余 | 周额度剩余 | 说明 |
| --- | --- | --- | --- |
| 派发前预检（`scripts/check-codex-quota.py`） | 40.0%（重置 2026-12-04 10:09:08 PST） | 75.0%（重置 2026-12-11 00:01:21 PST） | 满足派发阈值，派发 Codex CLI（会话 `01a241db-c3c5-72e3-a8b3-3a9d3b23f328`） |
| Codex 中断后复查 | 0.0% | 69.0% | Codex 完成 15 个计划源码文件改动及 `tests/test_camera_mxf.py` 后触发 5 小时额度上限 |
| 方案 A 接管完成 | — | — | 经用户批准采用方案 A：由 Neon 逐行审查 15 个文件 diff、修复审查发现的全部 P0/P1/P2 缺陷、补齐 `test_camera_mxf.py` 前端核验及 `test_sample_font_resolution.py` / `test_namebar_rules.py`、跑完全量回归与文件级 XML/SHA-256 核验 |

---

## 2. 三处改动落地摘要（严格限于计划 §2 范围）

### 2.1 正侧机位支持 `.MXF`
- 后端素材白名单与上传分块校验（`production_asset_imports.py`、`production_service.py`、`production_nle.py`）仅为 `main_video` 与 `side_video` 放行 `.mxf`/`.MXF`；其余槽位（`intro`、`outro`、`sample`、`namebar`、`teacher_namebar`、`full`、`side`、`person_background`、`transition` 等）保持不变并拒绝 `.mxf`。
- 媒体服务（`production_service.py` `/api/production-media/`）返回 `application/mxf` 并支持 `Range` 切片读取；粗剪、试听、无抠像原片预览与 Premiere 离线源媒体关联均可正常处理真实 `.MXF`。
- 前端选文件与拖拽（`web/production_assets.js`）仅对 `main_video` / `side_video` 放宽 `.mxf`。

### 2.2 字体解析规则（默认不上传，仅走样片工程检查单通路）
- 关联样片 `.prproj` 时自动调用 `course_fonts.inspect_sample_fonts()` 提取全部 `AE.ADBE Text` 的 PostScript 字体名，默认状态为 `assumed_available`（未提示缺字体 → 直接用）；`REQUIRED_MATERIALS` 不再要求上传 `font`。
- 设计草稿、分层渲染预览、离线 `.prproj` 生成均可直接写入样片 PostScript 字体名，不要求上传 `.ttf`/`.otf`。
- 仅当用户在 Premiere 实机打开样片工程看到缺字体提示、并在工作台勾选缺失字体（`action='sample_font_check'`）时，系统立即阻断 `require_sample_fonts_resolved` / `prepare` / `check_gate` / `produce_offline`，直至用户通过**上传字体**或**非系统盘本机字体库**（`工具/PR文字工程字体` 或环境变量 `SHIJING_FONT_LIBRARY_DIR`）补齐替代字体。
- 明确禁止扫描系统盘字体目录与 Windows 注册表：`course_fonts._library_roots()` 显式拒绝 `C:\Windows\Fonts`、其任意子目录以及父目录 `C:\Windows`，且全量 `git diff` 静态检索确认零 `winreg` / `HKLM` / `CurrentVersion\Fonts` 扫描代码。

### 2.3 人名条规则（位置与出入场从样片学，两种情况分流）
- `production_premiere_layers.inspect_sample_namebar()` 从样片 `.prproj` 实测学习底条位置尺寸（`bar_box`）、持续时长（`duration_seconds`）、出入场方式（轨道转场 `track_transition` / 参数关键帧 `keyframes` / 带透明通道视频 `video_alpha` / 硬切 `cut`）与姓名文字区域（`text_box`）；未从样片测得的字段诚实标记 `source: 'fallback'`。
- **情况一（公共无字人名条 `blank_shared_with_text`）**：底条存于 `project['shared']['namebar']`（`namebar_mode='blank_shared'`），讲师信息读取 `lesson['instructor']`（未填时回退 `project['instructor']`）；开场输出**底条 + 上方独立原生文字层（`AE.ADBE Text`）两层**，起止帧逐帧对齐，且同步写入样片学到的转场或关键帧曲线。
- **情况二（老师专属带字人名条 `teacher_asset`）**：素材严格挂在课节级 `lesson['assets']['teacher_namebar']`（绝不写入 `project['shared']`，不跨课节泄漏）；开场仅输出**单层**该老师人名条并套用样片学到的位置与出入场，强制禁止叠加姓名文字层。

---

## 3. Diff 审查发现并已修复的 P0/P1/P2 问题

1. **[P0] `production_premiere_layers.py` — `write_namebar_keyframes()` 参数/组件匹配与合并**：
   - 修复按 `match_name` 精确匹配组件（仅允许 `AE.ADBE Graphic Group` 承接 `AE.ADBE Motion`，杜绝 `AE.ADBE Opacity` 的 `ParameterID=1` 误写入 `Motion` 位置参数）。
   - 修复纯位图/媒体片段缺少目标组件时自动从 `reference_sources` 克隆 donor 组件（清空旧关键帧与 `<DefaultMotion/>`/`<DefaultOpacity/>`）。
   - 修复同一参数同时存在入场与退场关键帧时按 tick 合并排序，不再互相覆盖。
   - 修复 `verify_namebar_layers()` 按 `(tick, value)` 集合校验写入的关键帧，并把 `keyframe_curves` 回执保留在 `namebar_evidence` 中，支持落盘后独立复核与篡改检出。
2. **[P0] `production_premiere_layers.py` — `inspect_sample_namebar()` Alpha 与双段曲线识别**：
   - 修复 Premiere XML 透明通道判定同时识别 `AlphaType in {'1', '2'}` 与 `HasAlpha == 'true'`。
   - 修复单参数含 4 个及以上关键帧（覆盖入场+退场）时拆分为 `keys[:2]`（入场）与 `keys[-2:]`（退场），并记录 `match_name`。
   - 修复 `Graphics.__init__()` 在面对非纯数字 `ObjectID` 时安全过滤 `.isdigit()`。
3. **[P1] `course_fonts.py` — 系统盘父目录防护与损坏字体兜底**：
   - `_library_roots()` 使用双向 `is_relative_to` 同时拦截 `C:\Windows\Fonts`、其子目录与父目录 `C:\Windows`。
   - `sample_font_status()` 捕获损坏替代字体触发的 `(ValueError, OSError)`，避免项目加载崩溃。
4. **[P1] `production_premiere_layers.py` — `finish_graphics().font_for()` 优先级**：
   - 无显式 `font_id` 时保持原有 `project['shared']['font']` 优先兼容，再按 `title`/`body` 匹配样片字体。
5. **[P2] 前端回显与预览补齐**：
   - `web/production.js` 将 `teacher_namebar` 加入 `optional` 清单，并在 `sampleFontPanel()` 中为已保存的 `status.replacements` 正确回显 `selected` 状态。
   - `web/production_asset_management.js` 的视频海报预览同时支持 `namebar` 与 `teacher_namebar`。
   - 统一 `production_asset_imports.py`、`production_asset_management.py`、`production_storyboard_job.py` 的 CRLF 行尾，消除 `git diff --check` 警告。

---

## 4. 变更文件清单与落盘 SHA-256 核验

共修改 15 个计划文件（`+670 / -105` 行）、新增 3 个测试文件 + 本报告（**0 个范围外文件、0 个红线文件、0 个既有测试文件被改动**）：

| 状态 | 路径（相对 `shijing-workbench-git/`） | 落盘 SHA-256 |
| --- | --- | --- |
| M | `拾璟工作台/course_fonts.py` | `e94754c0df5719d353b522f359a3632ede4c6cd3bc6db15664e36a9300a41ab4` |
| M | `拾璟工作台/production_asset_imports.py` | `a486b6b87185b8cf86a2c1109e3fb174406f26670fb62316dac2c379b0ac88c3` |
| M | `拾璟工作台/production_asset_management.py` | `0a508214daa1d91c856df3517c94ad0658435fd47386dc3b7f036b7344732c8c` |
| M | `拾璟工作台/production_layered_design.py` | `cf436068bbb434647dc15a8d906560f420fa7c5a2b93d53d64985b76b2254fc7` |
| M | `拾璟工作台/production_namebars.py` | `df1c900b924c63d0038bff6ba19b36c95f42d31ab9797e44a17c883a5109bcbf` |
| M | `拾璟工作台/production_nle.py` | `ba1ef470be74b76f574c4c9bb76caca2f206278774fe9bc8de87865acc4d993f` |
| M | `拾璟工作台/production_premiere_layers.py` | `1ef204cc7c61e8fab976e6560f4f5f0efc2462cc355c838563b204c5914cc2d6` |
| M | `拾璟工作台/production_premiere_offline.py` | `6af791c896958b013326394a9b420fbf3892cccbc7bad79be6af6727d1520cb0` |
| M | `拾璟工作台/production_service.py` | `0340245b5f7dc22d188e03bfc04d14bbf8e046b492d6b3f331608b0fb47fee0b` |
| M | `拾璟工作台/production_storyboard_job.py` | `e0a4a135491e1388a1b1316b7eff45e599e31da9b19d83ed19d9a9eef804664f` |
| M | `拾璟工作台/production_workflow.py` | `af1a5544a306393d4c4660a54b06b09f288be6bcfee50554dc6901839dff1ca6` |
| M | `拾璟工作台/web/production.js` | `3efe90e7762ecc3dad1abc3bbffc233ee138c2006c9a95ad09bfbf5b771b140e` |
| M | `拾璟工作台/web/production_asset_management.js` | `d6afcfd10ac21099c7b79ba9a04202bb75b69c6e3f8c901c7ce57137ae2ef028` |
| M | `拾璟工作台/web/production_assets.js` | `2cd8ed5625adefc84c49b655e301c37eef4014c8d1611dc3023d841bd94c24eb` |
| M | `拾璟工作台/web/production_layers.js` | `c59ffe6a191cb0d948dabbd70df5bdd53d80dae6ee8cc96b951562d0d018e356` |
| A | `拾璟工作台/tests/test_camera_mxf.py` | `4c7e54a3b84b4e35b58daf677daa63d76d9bb20ea76eab31a0a12f1f43d60479` |
| A | `拾璟工作台/tests/test_sample_font_resolution.py` | `66441a8251cb8be7f4b7102a4f2e86d757ac62022cff213c2214ab7cfdb561d8` |
| A | `拾璟工作台/tests/test_namebar_rules.py` | `2d8684c89db6a3895d47ab46f68f23e7deb83e1ece8a221fd4c3369197ac8656` |

---

## 5. 自动化测试与文件级回读/反测证据

### 5.1 全量回归与语法/卫生检查
- **Python 全量单元测试**（`python.exe -B -m unittest discover -s tests -v`，耗时 `121.243s`）：
  - **总计 584 项**（原有基线 575 项 + 新增 9 项）
  - **通过 583 项，失败 0 项，错误 0 项**
  - **跳过 1 项**（仅限既有已批准跳过项 `test_reference_case_replay_is_calibration_not_accuracy_claim`，原因：`历史校准夹具退役`）
- **前端 JS 语法检查**（`node --check`）：4 个修改的 JS 文件全部 `exit 0`。
- **Git 卫生检查**：`git -c core.whitespace=cr-at-eol diff --check` 返回 `exit 0`；无未跟踪副产物文件。
- **系统盘字体扫描静态检查**：`git diff` 检索 `winreg|Windows\Fonts|HKLM|Software\Microsoft\Windows NT\CurrentVersion\Fonts` 命中 0 条。

### 5.2 三项新功能的独立文件级回读与反测明细
1. **`tests/test_camera_mxf.py`（3 项全过）**：
   - 通过 `ffmpeg` 生成真实 `.MXF` 媒体并走分块上传 `AssetImports` → `probe` → `/api/production-media/` → 粗剪试听 → 无抠像原片路径全链路验证。
   - 通过 Node VM 解析 `web/production_assets.js` 的 `EXTENSIONS`，与后端白名单共同反测验证：`intro`/`outro`/`sample`/`namebar`/`teacher_namebar`/`full`/`side`/`person_background`/`transition` 均拒绝 `.mxf`。
2. **`tests/test_sample_font_resolution.py`（3 项全过）**：
   - 无任何上传字体时生成真实离线 `.prproj`，独立解压 XML 并将主序列 `VideoClipTrackItem` 上全部 `AE.ADBE Text` 的 `StartKeyframeValue` 二进制解包，确认精确写入样片字体 `SampleTitleFont-Bold` 与 `SampleBodyFont-Regular`，且 `font_resolution` 诚实标注 `font_source='sample_project'`、`baseline_source='fallback'`。
   - **反测**：勾选缺字体 `SampleBodyFont-Regular` 且未提供替代后，`require_sample_fonts_resolved` / `prepare` / `check_gate` / `produce_offline` 四处全部报错阻断；补齐本地字体库或上传字体后放行并实测 XML 回读为替代字体 PostScript 名。
   - **系统盘拒绝反测**：`SHIJING_FONT_LIBRARY_DIR` 设为 `C:\Windows\Fonts`、`C:\Windows\Fonts\sub`、`C:\Windows` 均抛出 `禁止扫描系统盘字体目录`。
3. **`tests/test_namebar_rules.py`（3 项全过，含 2 组子测试与 XML 篡改反测）**：
   - `inspect_sample_namebar` 覆盖 4 类样片：轨道转场、4 关键帧入退场不透明度曲线、`AlphaType=1` 透明视频、无底条诚实回退（`observed=False, source='fallback'`）。
   - **情况一（公共无字人名条）**：分别以样片轨道转场与样片关键帧两种模式产出离线 `.prproj`，实测 XML 回读确认底条与 `AE.ADBE Text` 双层分轨、时段逐帧对齐（`180..300`，恰为学到的 4.0s = 120 帧）、转场节点或 4 个不透明度关键帧 `[0, 100, 100, 0]` 均同步落盘、文字层精确含讲师姓名；并执行**XML 篡改反测**（篡改文字层 `End` 1 帧、篡改 `Keyframes` 值为 `42`），`verify_namebar_layers` 均精确报错拦截。
   - **情况二（老师专属带字人名条）**：经 `AssetImports` 上传至第 1 课 `lesson['assets']['teacher_namebar']`，验证绝不写入 `project['shared']` 且不泄漏到第 2 课；反测叠加 `namebar_role='text'` 被 `verify_opening_namebar` 拒绝；离线 `.prproj` 回读确认单层输出、套用样片转场且 `native_readback['text'] == 0`。

---

## 6. 待人工实机核对清单（`host_review: pending`）

自动化回读已确认 XML/媒体字节与规则一致，但**不能替代真机验证**。请用户在同步/启动工作台后按以下清单逐项核对：

1. **浏览器正常入口（`http://127.0.0.1:18744/production.html`）**：
   - 在课节正/侧机位拖拽或选择真实老师 `.MXF` 素材，确认上传成功、粗剪试听播放正常；再尝试把同一 `.MXF` 拖入片头/片尾/人名条，确认被界面与接口拦截。
   - 不上传任何字体，仅关联真课样片 `.prproj`，确认界面显示已提取样片字体且默认“未提示缺字体 → 直接用”，可直接推进到设计阶段；再模拟勾选一个缺失字体，确认阻断生效、选本地库或上传替代字体后解除阻断。
   - 分别测试情况一（公共无字人名条 + 课节讲师信息）与情况二（课节级上传老师专属人名条），确认情况二切换另一课节时不会串课。
2. **Premiere 26.0 实机核对**：
   - 打开离线生成的 `.prproj`，检查 `.MXF` 正/侧机位媒体在线、音画同步且无脱机报错。
   - 检查文字层在“基本图形”面板中可直接编辑且字体正确（若本机缺该样片字体，确认按新流程回工作台勾选缺失字体并补提供后重出工程）。
   - 检查情况一人名条为底条 + 上方独立原生文字两层，位置与出入场和样片一致；情况二为单层老师人名条、无多余文字层。
   - 导出一小段核验视频，人工听音频同步并确认无杂音、画面与出入场无错位。

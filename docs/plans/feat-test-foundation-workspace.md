# 计划 1：测试底座与工作区关系（P0-1）

> 对应阶段：P0 地基修复第 1 项（**Harris 已于 2026-12-04 确认执行**，确认采用方案 A 统一 `AGENTS.md`，并确认 `production_revision_memory.py` 写入路径收口至 `store.directory / '制作修改复盘.md'`；在干净分支由 Codex 执行，不混入 P0-2、P0-3 及任何 P1 项）。
> 规划依据：资料空间《制作依据索引》（含《方法文件》《现行通用制作规则》v1 + 2026-12-01 帧率要求、《重置与验收记录》）、`docs/HANDOFF.md`、仓库根目录 `AGENTS.md`、`.agents/skills/review-codex/SKILL.md`，以及对干净检出副本的 536 项实跑盘点。

---

## 1. 目标

1. **干净检出直接跑通全量 536 项测试**：在 `d:\codex\codex-lvmu（SJ）\shijing-workbench-git` 干净检出（及任意外部目录配合环境变量）下运行 `python -B -m unittest discover -s tests -v`，达到 **535 通过 + 1 项已批准退役跳过（`test_reference_case_replay_is_calibration_not_accuracy_claim`）= 536 项全绿**，不改测试业务断言凑绿。
   - 解决 `core.py`、`decision_engine.py`（含 `course_fonts.py`）与 `production_nle.mjs` 写死 `parent.parent / '工具/...'` 导致干净检出缺少 `工具/` 依赖的问题（字体 331 项、ffmpeg/ffprobe 5 项含 `setUpClass`、openfilm `nle.mjs` 2 项）。
   - 解决 `measure_reference_typography.py` 经由 `production_media.fingerprint()` 触发 `within(ROOT)` 越界检查导致系统临时目录/外部样片报错的问题（1 项）。
   - 解决 Windows 默认 `core.autocrlf=true` 在干净检出时把 `拾璟工作台/设计技能/**` 转为 CRLF、导致 `design_skill_contract.py` SHA-256 校验失败的问题（29 项）。
   - 解决 `production_premiere.py` 在断点续跑已批准原生渲染前先硬检 gitignored 的 `tools/premiere-mcp/setup/payload/app/server/dist/index.js` 导致干净检出报错的问题（1 项）。
2. **消除测试向仓库目录写副作用文件**：修复 `production_revision_memory.py` 在 `project is None` 时将 `制作修改复盘.md` 写入 `store.directory.parent` 导致污染仓库根目录、`tests/` 和 `核验记录/` 的问题，并清理已误入 Git 跟踪的 2 份 `制作修改复盘.md`。
3. **明确仓库与本机运行目录的同步关系**：确立 `shijing-workbench-git` 为唯一源码真源、父级 `拾璟工作台` 为受控同步的本机运行目录，提供只读核对优先的单向发布同步机制，不覆盖运行目录中 79 个本机未跟踪文件。
4. **统一两份 `AGENTS.md`**：明确以仓库根目录 `shijing-workbench-git/AGENTS.md`（原 4,943 字节新版）为唯一权威版本，吸收父级工作区旧版（1,632 字节）中仍有效的 5 条实操约束，并将父级 `AGENTS.md` 收口为指向权威版的指针文件（或由 Harris 确认是否改为同步镜像），消除双份规则漂移。

---

## 2. 改动文件路径

### 2.1 仓库内修改（`shijing-workbench-git`）

| 操作 | 路径 | 改动要点 |
| --- | --- | --- |
| MODIFY | `拾璟工作台/core.py` | 保留 `ROOT = Path(__file__).resolve().parent.parent` 不变；新增 `resolve_tools_root()`、`TOOLS_ROOT`、`resolve_media_bin()`、`resolve_font_path()`；调整 `within(path, parent=ROOT)` 在使用默认 `parent` 时额外允许只读访问已解析的 `TOOLS_ROOT` 内部路径。 |
| MODIFY | `拾璟工作台/decision_engine.py` | 复用 `core.ROOT` 与 `core.resolve_font_path()` 替换本地硬编码 `ROOT / '工具/PR文字工程字体/ShijingCourseSC-Body.ttf'`；将改动前的 `ENGINE_REVISION`（`946885b2d6d786f92b8328a03dcef347f01ac36ccd50f65ec2e636876813686a`）加入 `COMPATIBLE_BINDING_REVISIONS` 保持既有规则绑定兼容。 |
| MODIFY | `拾璟工作台/course_fonts.py` | `RUNTIME_FONT` 改为引用 `core.resolve_font_path()`，与 `decision_engine.FONT` 同源。 |
| MODIFY | `拾璟工作台/production_nle.mjs` | 将 `工具/openfilm-0.2.6/node_modules/openfilm/studio/server` 定位改为按优先级读取 `process.env.SHIJING_TOOLS_DIR` → `<repo>/工具` → `<repo>/../工具`，缺失时抛出明确包含检索路径的错误。 |
| MODIFY | `拾璟工作台/production_nle.py` | 调用 `production_nle.mjs` 时保持行为不变；若已解析出 `TOOLS_ROOT` 且存在，经子进程环境 `SHIJING_TOOLS_DIR` 透传（不覆写用户显式设置的值）。 |
| MODIFY | `拾璟工作台/production_premiere.py` | `produce()` 中仅在未命中已批准 `checkpoint`（真正需要调用 Premiere MCP）时才校验 `setup/payload/app/server/dist/index.js` 存在性，不阻断 `test_resuming_approved_native_render_does_not_reopen_premiere`。 |
| MODIFY | `拾璟工作台/measure_reference_typography.py` | 增加本模块 `_file_fingerprint(path)` 替代直接调用带 `within(ROOT)` 限制的 `production_media.fingerprint()`，允许对仓库外/临时目录的样片与字体生成相同结构的文件指纹，同时不放宽 `production_media.fingerprint()` 对工作台其他路径的安全边界。 |
| MODIFY | `拾璟工作台/production_revision_memory.py` | 新增 `memory_path(store, project=None)`：`project is not None` 时返回 `store.folder(project['id']) / '制作修改复盘.md'`；`project is None` 时返回 `store.directory / '制作修改复盘.md'`（不再逃逸到 `store.directory.parent`）。`sync()` 改用 `memory_path()`。 |
| MODIFY | `拾璟工作台/tests/test_production_layered_design.py` | 按新契约将第 108 行路径检查由 `self.store.directory.parent/'制作修改复盘.md'` 更新为 `self.store.directory/'制作修改复盘.md'`，并**新增断言**确认 `self.store.directory.parent/'制作修改复盘.md'` 未被创建。 |
| MODIFY | `拾璟工作台/tests/test_production_workflow.py` | 按新契约将第 385、446 行路径读取由 `self.service.store.directory.parent/'制作修改复盘.md'` 更新为 `self.service.store.directory/'制作修改复盘.md'`，并**新增断言**确认 `self.service.store.directory.parent/'制作修改复盘.md'` 未被创建。 |
| NEW | `拾璟工作台/tests/test_workspace_foundation.py` | 新增针对本计划的专项回归与故障注入测试（工具路径解析与缺失报错、`within()` 越界防护、`measure_reference_typography` 外部临时目录边界、`production_revision_memory.sync()` 零父目录副作用）。 |
| NEW | `.gitattributes` | 锁定 `拾璟工作台/设计技能/** text eol=lf`，确保 Windows `core.autocrlf=true` 下干净检出不破坏 `设计技能/manifest.json` 的 13 个文件 SHA-256。 |
| DELETE | `拾璟工作台/tests/制作修改复盘.md` | 清除历史测试副作用误提交进 Git 的文件。 |
| DELETE | `拾璟工作台/核验记录/制作修改复盘.md` | 清除历史测试副作用误提交进 Git 的文件。 |
| NEW | `scripts/sync-to-runtime.ps1` | 只读核对优先（默认 `-DryRun`）的单向同步脚本：将 `shijing-workbench-git/拾璟工作台` 的 Git 跟踪文件同步至本机运行目录 `..\拾璟工作台`，保护运行目录未跟踪文件、同步前检测漂移并做 SHA-256 回读核验。 |
| MODIFY | `AGENTS.md` | 确认为唯一权威版本；合入父级旧版仍有效的 5 条实操约定，并补充仓库与本机运行目录同步规范。 |
| NEW | `docs/reports/feat-test-foundation-workspace-report.md` | Codex 执行交付报告（含改动清单、完整测试计数、故障注入实测结果、关键文件 SHA-256 与待 Harris 核对项）。 |

### 2.2 仓库外（父级工作区，已由 Harris 确认按方案 A 落地）

| 操作 | 路径 | 改动要点 |
| --- | --- | --- |
| MODIFY | `d:\codex\codex-lvmu（SJ）\AGENTS.md` | 收口为极简跳转指针页（约 15 行），明确声明唯一权威版本为 `shijing-workbench-git/AGENTS.md`，保留资料空间《制作依据索引》直链；不再维护第二份独立全文。（由调度侧在安全边界内同步更新，不放宽 Codex 仓库写边界） |

---

## 3. 接口与数据结构约定

### 3.1 `ROOT` 与 `TOOLS_ROOT` 分离约定（`core.py`）

- **`ROOT` 语义保持不变**：`ROOT = Path(__file__).resolve().parent.parent`（始终指向当前检出的仓库根或运行目录父目录）。
  - 绝不把 `ROOT` 改指 `parent.parent.parent`，防止干净检出跑测试时误读写本机生产目录的 `拾璟数据/`、`拾璟工作台/核验记录/` 或父运行目录的 `设计技能/`。
- **`resolve_tools_root()` 确定性解析顺序**：
  1. 若环境变量 `SHIJING_TOOLS_DIR` 非空：解析为 `Path(val).resolve()`；若目录不存在，**立即抛出 `ValueError(f'SHIJING_TOOLS_DIR 指向的工具目录不存在：{path}')`**（遵守红线：缺配置明确报错停下，不静默回退）。
  2. 否则若 `(ROOT / '工具').is_dir()`：返回 `(ROOT / '工具').resolve()`（本机运行目录布局）。
  3. 否则若 `(ROOT.parent / '工具').is_dir()`：返回 `(ROOT.parent / '工具').resolve()`（嵌套在工作区内的 `shijing-workbench-git` 干净检出布局）。
  4. 否则返回 `(ROOT / '工具').resolve()`（模块导入不崩溃；真实调用缺工具时明确报错缺失，不伪造）。
- **`resolve_media_bin()` 解析顺序**：
  1. 环境变量 `SHIJING_MEDIA_BIN` 非空：须为存在目录，否则抛 `ValueError`；
  2. `TOOLS_ROOT / 'ffmpeg-portable/ffmpeg-9.0.2-essentials_build/bin'`（若存在 `ffmpeg.exe` 或 `ffmpeg`）；
  3. `shutil.which('ffmpeg')` 所在目录（仅当同目录同时存在 `ffprobe` / `ffprobe.exe` 时采用，用于无 `工具/` 的独立 CI/干净环境）；
  4. 否则回落 `TOOLS_ROOT / 'ffmpeg-portable/ffmpeg-9.0.2-essentials_build/bin'`（保留 `Path` 类型，调用时缺失即明确失败）。
- **`resolve_font_path()` 解析顺序**：
  1. 环境变量 `SHIJING_FONT_PATH` 非空：须为存在文件，否则抛 `ValueError`；
  2. `TOOLS_ROOT / 'PR文字工程字体/ShijingCourseSC-Body.ttf'`（无论存在与否均返回该 `Path`，缺失时由调用方报错，不静默替换其他字体、不写回基线）。
- **`within(path, parent=None)` 边界规则**：
  - 使用哨兵默认值 `_DEFAULT_PARENT = object()`（保持签名向后兼容：`def within(path, parent=_DEFAULT_PARENT)`）：
  - 当调用方**显式传入 `parent`**（如 `within(file, self.workspace)`、`within(target, destination)`）：严格校验 `resolved.is_relative_to(Path(parent).resolve())`，不放宽。
  - 当调用方**未传 `parent`**（沿用默认工作区边界）：允许 `resolved.is_relative_to(ROOT.resolve())` **或** `TOOLS_ROOT.is_dir() and resolved.is_relative_to(TOOLS_ROOT.resolve())`；其余路径一律抛 `ValueError('文件必须位于本项目目录内')`。
  - 绝不允许越界访问 `ROOT.parent` 下的 `拾璟数据/`、`拾璟工作台/` 或其他无关目录。

### 3.2 `measure_reference_typography.py` 指纹接口约定

- 新增内部辅助函数 `_file_fingerprint(path) -> dict`：
  - 输入 `path`：`Path(path).resolve(strict=True)`；
  - 返回结构与 `production_media.fingerprint()` 完全一致：`{'path': str(p), 'bytes': s.st_size, 'mtime_ns': s.st_mtime_ns}`；
  - 不调用 `within(ROOT)`，仅在 `measure_reference_typography.collect()` 内用于记录 `sample` 与 `available_font` 的溯源指纹。
- `production_media.fingerprint()` 的 `within(path)` 安全检查保持不变。

### 3.3 `production_revision_memory.py` 写入路径契约

- 新增公开函数 `memory_path(store, project=None) -> Path`：
  - `project is not None`：`store.folder(project['id']) / '制作修改复盘.md'`（不变）；
  - `project is None`：`store.directory / '制作修改复盘.md'`（由 `store.directory.parent` 收口至 `store.directory` 内部）。
- `sync(store, project=None) -> Path`：原子写入 `memory_path(store, project)` 并返回该路径。
- 约束：
  - 任何 `ProjectStore(temp_dir)` 或 `ProductionService(..., temp_dir)` 调用 `save()` / `sync()` 均**不得在 `temp_dir` 之外创建任何文件**；
  - 生产环境默认 `ProjectStore()` 的汇总文件落在 `拾璟数据/制作项目_v1/制作修改复盘.md`（与 `online_ai.json`、`通用规则基线/` 同级）。
- **关于 3 处测试路径更新的说明**：`test_production_layered_design.py:108` 与 `test_production_workflow.py:385, 446` 原先读取 `store.directory.parent / '制作修改复盘.md'`，系随本次契约变更同步改为 `store.directory / '制作修改复盘.md'`，并补充反向断言 `assertFalse((store.directory.parent / '制作修改复盘.md').exists())`，原有内容断言一字不弱化。

### 3.4 `production_premiere.py` 断点续跑校验顺序约定

- `produce()` 中先定位 `checkpoint`（`premiere-*/premiere-ready.json`）与 `prepared`；
- 当命中已批准 `checkpoint`（走原生渲染交付续跑分支、不调用 Premiere MCP）时，**不要求** `tools/premiere-mcp/setup/payload/app/server/dist/index.js` 存在；
- 未命中 `checkpoint`、真正需要执行 `produce-lesson.mjs` 时，仍严格校验 `script.is_file()` 与 `dist/index.js` 存在，缺失即抛 `ValueError('本机 Premiere MCP 尚未安装')`。

### 3.5 `shijing-workbench-git` 与本机运行目录 `拾璟工作台` 同步约定

- **目录角色**：
  - `d:\codex\codex-lvmu（SJ）\shijing-workbench-git`：唯一源码真源（Git 跟踪源码、计划、文档、技能）。所有开发、测试、Review 均在此仓库的干净分支完成。
  - `d:\codex\codex-lvmu（SJ）\拾璟工作台`：本机运行目录（供 `启动拾璟制作.cmd` → `launch_production.ps1` 运行 `127.0.0.1:18744`）。禁止直接在此目录手改源码。
  - `d:\codex\codex-lvmu（SJ）\{拾璟数据, 素材, 工具}` 及运行目录中 79 个被 `.gitignore` 排除的本机文件（日志、PID、凭据、`online_ai.json`、`安装信息.json`、`ui-pro-max` 图片、桥接运行产物）：仅留本机，严禁入库，同步时严禁覆盖或删除。
- **单向发布同步流程（`scripts/sync-to-runtime.ps1`）**：
  - 参数：`-RuntimeDir`（默认 `..\拾璟工作台`）、`-Apply`（开关，**默认不传即只读 Dry-Run**）、`-Force`（仅在明确确认覆盖运行目录本地漂移时允许，默认遇到漂移直接阻断）。
  - 执行步骤：
    1. 校验 `shijing-workbench-git` 工作区干净（`git status --porcelain` 为空）并记录 `HEAD` commit SHA；
    2. 读取 `git ls-files 拾璟工作台/` 清单，逐文件比对仓库与运行目录 SHA-256；
    3. 检查运行目录相对上一个已同步清单（记录于运行目录 `.sync-manifest.json`，该文件加入 `.gitignore` 语义不入库）是否存在手工漂移；有漂移且未传 `-Force` 则中止并打印漂移文件清单；
    4. `-DryRun` 仅输出差异汇总（新增/更新/未变更/运行目录保留未跟踪项数量）；
    5. `-Apply` 时检测 18744 端口是否运行中（若运行中则提示先停服，避免写锁冲突或新旧代码混跑），复制变更文件，写入运行目录 `.sync-manifest.json`（含 `commit`、`synced_at`、每文件 `sha256`），并回读重算全部目标文件 SHA-256 核对一致。

### 3.6 两份 `AGENTS.md` 统一约定

- **权威版本**：以 **`shijing-workbench-git/AGENTS.md`（原 4,943 字节新版）** 为唯一权威版本。
- **需从父级旧版（1,632 字节）合入权威版的 5 条有效内容**：
  1. 数据目录划分与所有权保护：源码在 `拾璟工作台`，项目/任务/学习数据在 `拾璟数据`，原始素材在 `素材` 及登记目录；改动应用用测试数据；真实课节重置/迁移/归档前先核对所有权。
  2. 状态真源与规则优先级：制作状态/批准版本/发布记录以 Windows 本机工作台为准；课节 Codex 会话由工作台生成 `WORK.md`、素材索引和回传命令；规则按「执行安全要求 > 当次用户意见 > 当前项目规则 > 通用规则」顺序处理，项目样片提供风格参考。
  3. Premiere 工程结构底线：保留完整讲师源素材和可编辑图层；讲师粗剪、主合成、底板嵌套和课程标记分别核对；工程及新版本序列使用一致的 `-Vn` 后缀。
  4. 界面与交付保护：修改界面时同时检查浏览器正常入口；用原项目和真实素材验收播放或成片前保留已有交付版本。
  5. 资料空间直链与离线兜底：保留 `[制作依据索引](https://chatgpt.com/space/page_6b06b03f2b208191b4416c3374bd8bc2)` 直链；新任务开工先简报已读版本、本阶段验收项和缺少的依据；资料空间暂时不可访问时使用已核对 SHA-256 的本机原件并逐项说明未复核项。
- **新增一节**：仓库（`shijing-workbench-git`）与本机运行目录（`拾璟工作台`）的单一真源与单向同步约定（见 3.5）。
- **父级 `d:\codex\codex-lvmu（SJ）\AGENTS.md` 处理**：收口为极简指针页（约 15 行），明确声明唯一权威文件为 `shijing-workbench-git/AGENTS.md` 并保留资料空间直链，避免双份全文长期分叉。

---

## 4. 禁止范围

- **禁止混入 P0-2（帧率参数化）**：不修改任何 `/30`、`fps=30`、`project['output']['fps']` 逻辑，不修改 `docs/HANDOFF.md` 中关于 `/30` 的描述。
- **禁止混入 P0-3（无框绿幕讲师与音频）**：不修改 `produce_offline`、Ultra Key、无框 `person` 图层、非立体声音频匹配逻辑。
- **禁止混入任何 P1 项**：不触碰 6.5 检测绕过与口径、椭圆回读、状态机残留、路由复用、骨架/动画库落差、1885/1916 状态核对。
- **禁止顺手重构**：
  - 不修改 `production_render.py` 中的 `NODE` 路径及其他未列入清单的脚本（`reference_semantics.py`、`semantic_service.py`、`semantic_worker.py`、`openfilm_adapter.py` 等）；
  - 不修改 4 个内置 Premiere XML 母版（`tools/premiere-mcp/native-*.xml.gz`）；
  - 不修改公共骨架库 `skeletons.json` 及任何已批准通用规则基线文件（`v1.json` / `current.json`）；
  - 不修改 `docs/HANDOFF.md` 的进度与决策记录（本计划落地并验收通过后再按流程更新）。
- **禁止测试造假**：
  - 不得删除、跳过或弱化任何既有 536 项测试中的业务断言；
  - 唯一允许保留的跳过用例仍仅为已批准退役的 `test_reference_case_replay_is_calibration_not_accuracy_claim`；
  - 缺失外部工具时必须明确报错，禁止静默降级到系统默认字体或假数据。
- **禁止改动本机生产数据与运行目录业务数据**：不得修改 `d:\codex\codex-lvmu（SJ）\拾璟数据/`、`素材/`、`工具/` 下的任何文件；未经 Harris 批准，不得执行 `-Apply` 覆盖运行目录 `d:\codex\codex-lvmu（SJ）\拾璟工作台`。

---

## 5. 验收标准

### 5.1 自动化测试与干净工作区核验（Codex 自测 + Neon Code Review）

- [ ] **干净检出 536 项全绿**：在 `shijing-workbench-git` 干净工作树（以及用 `git archive` 导出到独立临时目录并设置 `SHIJING_TOOLS_DIR=d:\codex\codex-lvmu（SJ）\工具` 的全新检出副本）中，于 `拾璟工作台/` 目录运行：
  `python -B -m unittest discover -s tests -v`
  日志尾行与逐项计数核对一致：原有 536 项 **535 通过 + 1 项已批准退役跳过**，加上本次新增 `test_workspace_foundation.py` 全部通过，**0 失败、0 报错**。
- [ ] **测试运行零副作用文件**：全量测试跑完前后在 `shijing-workbench-git` 执行 `git status --porcelain`，输出严格为空（无新增未跟踪的 `制作修改复盘.md`，无修改 `tests/` 或 `核验记录/`）。
- [ ] **历史副作用文件已清除**：`git ls-files "*制作修改复盘*"` 返回空。
- [ ] **Windows CRLF 防护实测**：用 `git archive --format=zip HEAD` 解压到临时目录，逐一重算 `拾璟工作台/设计技能/manifest.json` 登记的 13 个文件 SHA-256，全部与 `manifest.json` 一致（`crlf=0`），`design_skill_contract.policy()` 返回成功。
- [ ] **反向检查 / 故障注入（按 `docs/HANDOFF.md` §6）**：
  - [ ] 将 `SHIJING_TOOLS_DIR` 设为不存在路径，验证立即抛出 `ValueError`（不静默回退到父目录）；
  - [ ] 传入 `ROOT.parent / '拾璟数据/foo.txt'` 给 `within()`，验证仍抛出 `ValueError('文件必须位于本项目目录内')`（权限未向 `ROOT.parent` 泄露）；
  - [ ] 传入 `TOOLS_ROOT / 'PR文字工程字体/ShijingCourseSC-Body.ttf'` 给 `within()`，验证通过；显式传 `within(font_path, temp_dir)` 验证仍被拦截；
  - [ ] `measure_reference_typography.collect()` 传入系统 `%TEMP%` 外部目录样本文件正常产出 `字号候选与测量依据.json`，且 `production_media.fingerprint()` 对仓库外路径仍抛 `ValueError`；
  - [ ] `production_revision_memory.sync(ProjectStore(temp_dir))` 仅在 `temp_dir / '制作修改复盘.md'` 生成文件，且 `temp_dir.parent / '制作修改复盘.md'` 不存在；
  - [ ] `production_premiere.produce()` 在无 `checkpoint` 且无 `dist/index.js` 时仍明确抛出 `ValueError('本机 Premiere MCP 尚未安装')`。
- [ ] **同步脚本只读核对验证**：运行 `powershell -File scripts/sync-to-runtime.ps1`（默认 `-DryRun`），输出完整差异报告且对本机运行目录 `..\拾璟工作台` 零写入；确认运行目录 79 项未跟踪本机文件均在保留清单内不受影响。
- [ ] **两份 `AGENTS.md` 核对**：核对新版 `shijing-workbench-git/AGENTS.md` 已完整包含旧版 5 条有效要求且无规则冲突；父级 `AGENTS.md` 已按 Harris 确认方案统一。
- [ ] **代码审查结论**：Neon 按 `.agents/skills/review-codex/SKILL.md` 对照本计划与 `git diff` 完成五项严格检查，无 P0 阻断项，给出 `PASS`。

### 5.2 Harris 实机核对项（Premiere / 本机运行环境）

- [ ] **Premiere 实机核对**：**本计划不涉及 `.prproj` 生成、母版、图层或音视频导出改动，无需 Premiere 实机核对。**
- [ ] **本机确认项（需 Harris 确认）**：
  1. 确认父级 `d:\codex\codex-lvmu（SJ）\AGENTS.md` 采用「极简指针页（指向 `shijing-workbench-git/AGENTS.md`）」还是「由 `sync-to-runtime.ps1` 保持全量镜像同步」；
  2. 确认本计划变更后，在 Codex 完成且 Neon Review PASS 后，是否立即执行 `scripts/sync-to-runtime.ps1 -Apply` 同步至本机运行目录 `拾璟工作台` 并验证 `http://127.0.0.1:18744/production.html` 正常启动。

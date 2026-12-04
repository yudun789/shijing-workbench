# P0-1 测试底座与工作区关系交付报告

执行分支：`feat/test-foundation-workspace`。本报告记录当前未提交工作区的实测结果；未执行 `git commit`、`git push` 或运行目录 `-Apply`。

## Neon REQUEST CHANGES 修订（2026-12-04）

- **P0 编码**：`scripts/sync-to-runtime.ps1` 在调用 Git 前保存 `[Console]::OutputEncoding` 和 `$OutputEncoding`，在外层 `try/finally` 中切到 UTF-8 并恢复原值；`git status --porcelain` 增加 `core.quotepath=false`，中文路径按 UTF-8 解码。保留脚本的 UTF-8 BOM 供 Windows PowerShell 5.1 解析。
- **P1 文档**：`AGENTS.md` 的三条同步规范移至核心规范全部条目之后、红线之前；测试说明改为基线 536 项、本计划新增 9 项、现行 545 项。
- **P2 行尾**：仅把 `decision_engine.py`、`production_nle.py`、`production_premiere.py`、`tests/test_production_layered_design.py`、`tests/test_production_workflow.py` 恢复为 CRLF，语义内容不变。五文件的 `git diff --numstat` 依次为 `3/3`、`12/3`、`6/6`、`2/1`、`4/2`，不再有 5,426 行换行噪音。`decision_engine.py` 中的旧兼容绑定 `946885b2d6d786f92b8328a03dcef347f01ac36ccd50f65ec2e636876813686a` 仍在。
- **CP936 实测**：在独立临时 Git 克隆中复制本次脚本，显式将 PowerShell 5.1 的两个输出编码设为 CP936。Dry-Run 退出码 0、中文路径可读、运行目录零写入；Apply 退出码 0、457 个跟踪文件写入并逐个 SHA-256 回读一致；修改目标文件后 Drift 退出码 1、报告 `漂移 decision_engine.py` 并阻断；修改克隆中的中文路径后脏工作区门禁退出码 1，错误准确显示 `拾璟工作台/设计技能/manifest.json`。四次结束后两个编码均恢复 CP936。该 Apply 仅作用于系统临时目录，真实运行目录未写入。

## 改动文件

| 操作 | 文件 | 内容 |
| --- | --- | --- |
| 修改 | `拾璟工作台/core.py` | 工具、媒体和字体路径解析；`within()` 默认与显式边界分离 |
| 修改 | `拾璟工作台/decision_engine.py`、`拾璟工作台/course_fonts.py` | 共用 `core` 的根目录和字体路径，兼容旧规则绑定版本 |
| 修改 | `拾璟工作台/production_nle.mjs`、`拾璟工作台/production_nle.py` | OpenFilm 搜索顺序及子进程工具目录透传 |
| 修改 | `拾璟工作台/production_premiere.py` | 已批准 checkpoint 优先于 MCP 安装检查和调用 |
| 修改 | `拾璟工作台/measure_reference_typography.py` | 外部临时样片的专用探测、取帧与指纹；未放宽通用媒体函数 |
| 修改 | `拾璟工作台/production_revision_memory.py` | 复盘汇总文件写入 `store.directory` |
| 修改 | `拾璟工作台/tests/test_production_layered_design.py`、`拾璟工作台/tests/test_production_workflow.py` | 同步路径断言，并断言父目录无副作用文件 |
| 新增 | `拾璟工作台/tests/test_workspace_foundation.py` | 9 项路径、缺失配置、外部样片、复盘及 MCP 反向测试 |
| 新增 | `.gitattributes` | `拾璟工作台/设计技能/** text eol=lf` |
| 新增 | `scripts/sync-to-runtime.ps1` | 默认只读、干净工作区门禁、漂移检测、SHA-256 核对及端口检查；UTF-8 BOM 兼容 Windows PowerShell 5.1，并修复 CP936 下 Git 中文路径解码 |
| 修改 | `AGENTS.md` | 合入父级旧版 5 条有效规则与单向同步规范 |
| 删除 | `拾璟工作台/tests/制作修改复盘.md`、`拾璟工作台/核验记录/制作修改复盘.md` | 清理误跟踪的历史副作用文件 |
| 新增 | 本报告 | 交付证据与未完成核对项 |

未修改 `docs/HANDOFF.md`、4 个 Premiere XML 母版、`skeletons.json`、通用规则基线或仓库外生产文件；临时测试副本已清理。

## 全量测试

指定的 `C:\Users\admin\AppData\Local\Python\bin\python.exe` 在当前沙箱中不可访问；使用具备 NumPy 与 Pillow 的真实解释器 `D:\codex\codex-lvmu（SJ）\工具\Qwen运行环境\Scripts\python.exe`。在 `拾璟工作台/` 目录执行：

```powershell
& 'D:\codex\codex-lvmu（SJ）\工具\Qwen运行环境\Scripts\python.exe' -B -m unittest discover -s tests -v
```

修订后全量日志：`C:\Users\admin\AppData\Local\Temp\shijing-p01-unittest-revision-final.log`。逐项结果为 **544 `ok` + 1 `skipped` = 545 项**；其中旧有 536 项为 535 通过、1 项批准退役跳过，新增 9 项全部通过。退出码 0，0 失败、0 报错。逐项日志重新计数为 544 行 `... ok`、1 行 `... skipped`；unittest 结果尾行：

```text
----------------------------------------------------------------------
Ran 545 tests in 96.257s

OK (skipped=1)
```

唯一跳过项仍为 `test_reference_case_replay_is_calibration_not_accuracy_claim`。跑完后 `git status --short` 无未跟踪的 `制作修改复盘.md` 或测试临时目录；仅显示本计划要求的修改、新增及两项删除。`git -c core.whitespace=cr-at-eol diff --check` 无错误（按原有 CRLF 行尾核对）；`node --check 拾璟工作台/production_nle.mjs` 通过。

## 故障注入与反向检查

- `SHIJING_TOOLS_DIR`、`SHIJING_MEDIA_BIN`、`SHIJING_FONT_PATH` 指向不存在路径均抛 `ValueError`；已配置路径按优先级解析。
- `within(ROOT.parent / '拾璟数据/foo.txt')` 被拒绝；已存在工具目录内字体路径通过；显式 `within(font_path, temp_dir)` 被拒绝；工具目录不存在时不额外开放边界。
- 系统临时目录中的真实 MP4 经 ffprobe/ffmpeg 完成取帧并写出 `字号候选与测量依据.json`；对同一路径调用 `production_media.fingerprint()` 仍抛 `ValueError`。
- `sync(ProjectStore(temp_dir))` 仅生成 `temp_dir / '制作修改复盘.md'`，父目录同名文件不存在。
- 无 checkpoint 且 MCP `dist/index.js` 缺失时，`produce()` 仍抛 `ValueError('本机 Premiere MCP 尚未安装')`；既有 checkpoint 续跑测试在全量测试中通过。
- `git archive --worktree-attributes --format=zip HEAD` 生成的临时包内，`设计技能/manifest.json` 登记的 **13/13** 个文件 SHA-256 匹配，`crlf=0`；当前工作区同为 **13/13** 匹配、`crlf=0`，`design_skill_contract.policy()` 成功。普通 `git archive HEAD` 仍为 **0/13** 匹配，因为新 `.gitattributes` 尚未提交；提交后须由 Neon 复测普通 HEAD 归档。

## 关键文件 SHA-256（修订后实测）

| 文件 | SHA-256 |
| --- | --- |
| `.gitattributes` | `0e35f6dbaa3fc9a667cc20f682e9a2e9e35392105bf6a958789cbe93994c2d5c` |
| `AGENTS.md` | `531efc03adc03c6fc411cb020509d34b52c1043a05cb6391a9ff58ef0aca02e8` |
| `scripts/sync-to-runtime.ps1` | `9b53acb76d79c7c609cae024d42ac974d3c4159e5478fadd5d3e156b9af8dd05` |
| `拾璟工作台/core.py` | `776ee8506af9e7d283560601025d091c77f00874119b36d711f87f77597e0df3` |
| `拾璟工作台/course_fonts.py` | `d147bc8546c3b29b5ab9d24b15703cf19b8367397e7723588b5202c31d18e331` |
| `拾璟工作台/decision_engine.py` | `36dbbaf0fda1ed082a693b7a368179e54c423bf53f3eaa1503b9517d44ef82e2` |
| `拾璟工作台/measure_reference_typography.py` | `4acd7c053fcbe4243178f4f7893c5ee814ae11b46cde06d8a8258b51703cb6bc` |
| `拾璟工作台/production_nle.mjs` | `aecbef8b99b2bdd8de3f97c08b0451eadd64391feb381df18fdbb87a268402c6` |
| `拾璟工作台/production_nle.py` | `693d2f8a4846b8bd9fd41ba94eede4d923544389a0d66d8239b532a525d931c7` |
| `拾璟工作台/production_premiere.py` | `8a1197fdc4c0409350f77dc5f38db61ffed9449772306bc5e088fbdd5ecdb648` |
| `拾璟工作台/production_revision_memory.py` | `8fa696b81c9c29ec3e7cc713e3d16491fbb61187b9815371485025edd6851f3e` |
| `拾璟工作台/tests/test_production_layered_design.py` | `b5dbc9f79aff708066e0b6a3be3f1b1527d9c85a1c1bb8445299a690a8cfe420` |
| `拾璟工作台/tests/test_production_workflow.py` | `462b0e105ac22beb4754314c5b1bec7f687d15e92d9cb1cff8d5f5e071d6051c` |
| `拾璟工作台/tests/test_workspace_foundation.py` | `6cc490a47e396770f6dde579d20a54af9bf7c6a7ef2d93f8c8f36f5d2aa9a7b6` |

## 同步 Dry-Run

`powershell -NoProfile -File scripts/sync-to-runtime.ps1` 在本机默认执行策略下被 PowerShell 拦截。使用 `-ExecutionPolicy Bypass` 后，脚本正常解析并在第一道 **Git 工作区不干净** 门禁终止；这是按计划保留未提交改动的预期结果，运行目录零写入。故当前不能诚实宣称脚本已对真实运行目录输出完整的正式 Dry-Run 差异报告。修订后的完整 Dry-Run、Apply 与 Drift 阻断已在上述独立临时 Git 克隆中完成。

上次交付时，为预览差异，另以只读 SHA-256 脚本比较当时拟发布的 456 个源码文件与运行目录：**新增 1、更新 10、未变更 445**。运行目录现有 6,280 个文件；以当前 Git 跟踪清单计，未跟踪保留文件为 **5,823** 个，未发现 `.sync-manifest.json`。这只是提交前只读预览，不等同于同步脚本的干净工作区运行结果，也没有覆盖或删除任何运行目录文件。计划提及的 79 项本机文件与该次递归实数不一致，待 Harris 核对口径；本轮未重新盘点真实运行目录。

## 待 Neon / Harris 核对

1. Neon 对照计划与 `git diff` 完成 Code Review；在提交后复测普通 `git archive HEAD` 的 13 个 LF 文件、`git ls-files '*制作修改复盘*'` 为空及干净工作区正式 Dry-Run。当前不提交是本次明确要求，因此这三项尚不能按提交后状态验收。
2. 父级 `..\AGENTS.md` 按本次指令保持只读，需由调度侧按已确认方案收口为指针页。
3. Harris 确认 Neon PASS 后是否执行 `-Apply` 并验证 `127.0.0.1:18744/production.html`；本次未执行。P0-1 不涉及 `.prproj`、图层或音视频导出改动，无 Premiere 实机核对项。

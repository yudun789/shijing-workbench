# 实施计划：配图锚点气口容差修复与 3 项工作台体验优化

> 状态：**Harris 已于 2026-12-05 明确确认本计划，授权在干净分支 `feat/anchor-tolerance-and-ux` 由 Codex 一次执行全部实现与测试。**
> - **Codex 额度预检快照（派发前实测）**：5 小时窗口剩余 **100.0%**（重置 2026-12-05 03:33:55 太平洋标准时间，已过重置时间预计已刷新），每周窗口剩余 **53.0%**（重置 2026-12-11 00:01:21 太平洋标准时间，5 天 15 小时 2 分）；均远高于阈值（5 小时 20% / 每周 10%），结论：**可派发 Codex**。日志来源：`C:\Users\admin\.codex\sessions\2026\12\04\rollout-2026-12-04T22-33-47-01a244e8-9398-7a33-a28f-1a4c94cf4b2d.jsonl`（记录时间 `2026-12-05T06:55:15.710Z`）。
> - **制作依据**：本地 `拾璟数据/制作项目_v1/通用规则基线/v1.json`（2026-11-28 批准，G01-01 至 G01-06，实算 SHA-256 `4d7a36e4d259fc788402d873eb16a022d6bf294b703d0110d39e24c4069d02a8`）；仓库权威宪法 `AGENTS.md` 与 `docs/HANDOFF.md`。在线资料空间页本次未直连（本次改动不涉及通用制作规则或 Premiere 母版修改）。
> - **测试基线**：`main` @ `d1098d0`，全量 **607 项（606 通过，1 项已批准跳过，0 失败）**。

---

## 1. 目标说明

将两件事合在一起、不混入其他改动，由 Codex 一次完成：

1. **第一件：配图锚点与跳帧点撞车（8-4 真课当前卡点）**
   - 8-4 第 7、9、13 幕为盖住删剪跳帧，起帧压在 `join-3845`、`join-6051`、`join-10203`，开场配图 `anchor_frame` 也写成起帧，但这 3 处落在两句台词间 0.3 秒（9 帧）的换气静音段内（3845→「首」3854、6051→「其」6060、10203→「最」10212），被现行零容差校验以「配图锚点没有对应到剪后口播」阻断。
   - **修法**：
     - `拾璟工作台/production_storyboard_p1.py`：保持 `anchor_frame` 落在当前幕 `[start, end)` 内且真正接近口播的前提，允许紧邻剪后口播词元 **±0.5 秒（15 帧）** 内的换气静音点帧；超过 0.5 秒的纯静音段仍照常拦截。
     - `拾璟工作台/production_storyboard_job.py`：`PLAN` 提示词明确写清 `anchor_frame` 优先选 `words` 中该词播报的起帧。
2. **第二件：3 项体验优化（同批落地）**
   - **第 1 项（两层模板库 → 批量提炼）**：检测到已导入本项目样片成片（`shared.sample`）及样片工程（`shared.sample_project`）时，提供「一键使用本项目已导入样片提炼」按钮并在首次提炼且无手工草稿时自动预填路径，无需手工粘贴；保留手工多组（1–10 对含可选 UID）批量能力；严格走已有 `store.owned_path` 与 SHA-256 路径校验口径，不绕过任何边界校验。
   - **第 2 项（生成设计稿前防浪费提示 + 生成失败后队列引导）**：生成前预检皮肤/配图风格是否已批准，未批准时前后端双重立刻拦截并给引导链接直达「项目规则 → 两层模板库 → 项目皮肤」，不启动 Agent 调用；`storyboard` 任务生成失败时，队列与生成入口不贴原始 traceback，已知原因映射一句大白话说明与跳转按钮，未知原因给通用白话提示。仅改生成设计稿入口与队列展示这一路。
   - **第 3 项（清理界面残余「Codex」固定文案）**：统一改为显示「Agent 设置」中实际配置的后端/型号（如 `Antigravity（gemini-4-neon）`），或中性文案「分析 Agent / 设计 Agent」；并修复 `production_project_rules.js` 中 `report?.agent_backend === 'codex'` 的残余硬编码判断。保留「Agent 设置」下拉框中真实的 `Codex CLI` / `Codex CLI 原生生图` 选项，以及旧版手工会话实际拉起 `codex://threads/...` 协议链接与既有单测断言的 legacy 报错。

---

## 2. 改动文件路径

| 序号 | 操作 | 路径（相对 `shijing-workbench-git/`） | 改动要点 |
| --- | --- | --- | --- |
| 1 | MODIFY | `拾璟工作台/production_storyboard_p1.py` | 新增 `ANCHOR_BREATH_TOLERANCE_FRAMES = 15` 与 `anchor_near_speech(anchor_frame, words)`；`prepare_plan()` 保持 `start <= anchor_frame < end` 前提，允许紧邻剪后口播词元 ±0.5 秒（15 帧）内气口，超过 0.5 秒仍抛 `ValueError('配图锚点没有对应到剪后口播')`。 |
| 2 | MODIFY | `拾璟工作台/production_storyboard_job.py` | ① `PLAN` 提示词明确 `anchor_frame` 优先选 `words` 中该词播报的起帧；② 新增 `check_skin_approval(store, project)`，在 `check_request(project, lesson, options, store=None)` 及 `execute()` 顶部拦截未批准项目皮肤/配图风格（零 Agent 调用）；③ 新增 `storyboard_failure_guidance(error, has_existing_design=False)`，映射已知原因白话说明与跳转目标并清洗未知原因/原始 traceback。 |
| 3 | MODIFY | `拾璟工作台/production_template_library.py` | 新增 `imported_sample_pair(store, pid, project=None)` 并在 `overview(store, pid)` 返回 `'imported_sample_pair'`，经 `store.owned_path` + `.is_file()` + 合法后缀校验，不绕过边界。 |
| 4 | MODIFY | `拾璟工作台/production_service.py` | ① `state()` 透出 `'agent_settings'`（读取异常安全降级为 `None`）；② `queue()` 中 `template_study` 增加入队前轻量 `owned_path`/扩展名校验、`storyboard` 传 `store=self.store` 预检皮肤；③ `_loop()` 仅针对 `storyboard` 失败落盘 `failure_guidance` 与清洗后白话 `error`/`message`（原始文本留存 `raw_error`）。 |
| 5 | MODIFY | `拾璟工作台/production_workflow.py` | 清理 L204、L207 流程提示中的残余固定「Codex」文案，改为中性「分析 Agent / 设计 Agent」文案。 |
| 6 | MODIFY | `拾璟工作台/web/production_project_rules.js` | ① 增加 `#template-study-section` 与 `#template-skin-section` 锚点 ID；② 根据 `library.imported_sample_pair` 提供「一键使用本项目已导入样片提炼」（`#template-study-use-imported`）与「带入下方批量框」（`#template-study-prefill`），首提炼且无手工草稿时自动预填，保留手工多组批量能力；③ 清理 `sampleTypographyMarkup`、`agentSampleRulesMarkup` 残余「Codex」文案，修正 L153 `report?.agent_backend==='codex'` 硬编码。 |
| 7 | MODIFY | `拾璟工作台/web/production.js` | ① 新增 `agentRouteLabel`、`storyboardSkinReady`、`storyboardFailureGuidance`、`goToGuidanceTarget`、`wireGuidanceLinks`；② 生成设计稿入口（`roughDesignAction` / `prepareLayerSession`）预检皮肤未批准立刻拦截并展示防浪费提示 +「前往项目皮肤」按钮，不发任务请求；③ 队列卡片与粗剪入口对 `storyboard` 失败展示清洗后白话与跳转按钮（含历史旧任务 traceback 兜底过滤）；④ 清理 `kinds.agent_keying`、素材候选说明、`typographyEditor` 残余「Codex」文案，轮询同步 `agent_settings` 修订号。 |
| 8 | MODIFY | `拾璟工作台/web/production_agent_workflow.js` | 清理 `kinds.common_rules`、`commonRulesMarkup`、`queue` 制作分工面板、`productionAINotice` 中的残余「Codex」文案，改用实时配置 `agentRouteLabel` 或中性文案。 |
| 9 | MODIFY | `拾璟工作台/web/production_queue_context.js` | `codexSessionQueue` 标题改为「课节 Agent 会话」（保留 `#codex-sessions` DOM ID）。 |
| 10 | MODIFY | `拾璟工作台/web/production_agent_settings.js` | 保存 Agent 设置成功后立即同步 `state.agent_settings` 并调用 `render()` 刷新界面配置标签。 |
| 11 | MODIFY | `拾璟工作台/web/production_settings.js` | `refreshQueueTasksWhileEditing()` 替换队列面板后调用 `wireGuidanceLinks(next)` 保持跳转按钮绑定。 |
| 12 | MODIFY | `拾璟工作台/web/production.html` | 仅更新本次改动脚本的 `?rev=` 查询参数防浏览器缓存；保留「Agent 设置」真实 `Codex CLI` 下拉选项。 |
| 13 | MODIFY | `拾璟工作台/tests/test_production_storyboard_p1.py` | 新增配图锚点 ±0.5 秒（15 帧）气口容差边界与跨幕/超静音反测。 |
| 14 | MODIFY | `拾璟工作台/tests/test_production_storyboard_job.py` | 新增 `PLAN` 提示词词元起帧约束、皮肤未批准零 Agent 调用反测、`storyboard_failure_guidance` 映射与 traceback 清洗单测。 |
| 15 | MODIFY | `拾璟工作台/tests/test_production_template_library.py` | 新增 `imported_sample_pair` 识别与 `template_study` 越界路径拦截反测。 |
| 16 | NEW | `拾璟工作台/tests/test_storyboard_ux_improvements.py` | 综合测试：`state()` 透出 `agent_settings`、`storyboard` 未预期 traceback 失败落盘清洗、前端 JS 语法（`node --check`）与残余固定「Codex」文案清理核对。 |
| 17 | NEW | `docs/reports/feat-anchor-tolerance-and-ux-report.md` | Codex 执行交付报告（含额度预检快照、全量测试计数、逐文件落盘 SHA-256 与反测结果）。 |

---

## 3. 接口与数据结构约定

### 3.1 配图锚点气口容差（`production_storyboard_p1.py`）
- 常量：`ANCHOR_BREATH_TOLERANCE_FRAMES = 15`（30 fps 下 0.5 秒）。
- 函数：`anchor_near_speech(anchor_frame, words)`：
  - `words` 为空时返回 `True`；
  - 否则以 `anchor_time = anchor_frame / FPS`、`tolerance = ANCHOR_BREATH_TOLERANCE_FRAMES / FPS`、`eps = 1e-6` 判定 `any(w['start'] - tolerance - eps <= anchor_time <= w['end'] + tolerance + eps for w in words)`。
- 仍须满足 `start <= item['anchor_frame'] < end`，不放宽幕边界。

### 3.2 已导入样片对摘要（`production_template_library.overview`）
- 返回键 `imported_sample_pair`：
  - 就绪：`{'ready': True, 'has_video': True, 'has_project_file': True, 'label': <str 1..120>, 'video': <str>, 'video_name': <str>, 'project_file': <str>, 'project_name': <str>}`；
  - 未就绪：`{'ready': False, 'has_video': <bool>, 'has_project_file': <bool>}`。
- 路径必须经 `store.owned_path(pid, path)`、`.is_file()` 与合法后缀校验。

### 3.3 皮肤预检与失败引导（`production_storyboard_job.py` / `production_service.py`）
- 皮肤就绪口径：复用 `style_identity(approved_skin)`——`approved_skin` 非空且 `image_style in {'写实为主', '统一插画', '以现有课件或实拍为主'}`（`'统一插画'` 时须有非空 `image_style_description`）。
- 失败引导结构 `job['failure_guidance']`：
  `{'code': str, 'summary': str, 'action_label': str, 'action_target': 'project_skin'|'template_library'|'agent_settings'|'cuts'|'materials'|'design'}`。
- `storyboard` 失败时：`job['raw_error']` 留存原始异常字符串供排障；`job['error']` 与 `job['message']` 写入清洗后白话 `guidance['summary']`，绝不含 `Traceback (most recent call last):` 或堆栈帧。

### 3.4 实时 Agent 配置透出（`production_service.state`）
- 新增 `'agent_settings'` 字段，结构与 `/api/agent-settings` 返回一致（`{'revision': int, 'routes': {'analysis': ..., 'design': ...}, 'image_generation'?: ...}`），读取异常时返回 `None`。
- 前端展示格式：已配置时显示 `<后端显示名>（<model>）`（`antigravity`→`Antigravity`、`codex`→`Codex`）；未配置时回退中性文案 `分析 Agent` / `设计 Agent`。

---

## 4. 禁止范围

1. 禁止混入本计划清单以外的任何文件改动、无关重构或非 `storyboard` 任务的报错逻辑修改。
2. 禁止修改任何既有测试断言凑绿。
3. 禁止绕过 `start <= anchor_frame < end`、`store.owned_path`、SHA-256 或项目皮肤批准门禁。
4. 禁止触碰红线文件（`v1.json`、4 个内置 Premiere XML 母版、`skeletons.json`），禁止直接手改运行目录 `拾璟工作台/`，禁止修改或污染 `拾璟数据/` 中 8-4 真实课节数据。

---

## 5. 验收标准

### 5.1 自动化测试与代码核验（Codex 交付 + Neon 复核）
- [ ] **气口容差通过（含 8-4 现场）**：9 帧（0.3 秒，复现 3845→3854 / 6051→6060 / 10203→10212）及精确边界 ±15 帧（±0.5 秒）内换气静音帧通过 `prepare_plan()`。
- [ ] **超容差纯静音反测拦截**：距词元超过 0.5 秒（词前 16 帧、词后 16 帧）仍报 `配图锚点没有对应到剪后口播`。
- [ ] **跨幕越界反测拦截**：落在当前幕 `[start, end)` 外（即使距邻幕词元 ≤ 0.5 秒）仍报 `配图口播锚点须落在该幕实际时间内`。
- [ ] **提示词同步**：`agent_instruction('storyboard_plan')` 明确写清 `anchor_frame` 优先选 `words` 中该词播报的起帧。
- [ ] **已导入样片自动带入**：同时导入样片成片与样片工程时 `imported_sample_pair.ready` 为 `True`；仅缺其一时 `ready` 为 `False`；前端提供一键提炼、首提炼自动预填，并保留手工多组批量能力。
- [ ] **路径边界校验反测**：越界路径（其他项目数据目录或工作区外路径）提交 `template_study` 在入队与 `register()` 均被拒绝。
- [ ] **皮肤未批准防浪费拦截（零 Agent 调用）**：皮肤未批准或 `image_style='待后续确认'` 时前后端均立刻拦截，`local_agent.invoke` 调用次数为 `0`，前端提供直达「项目规则 → 两层模板库 → 项目皮肤」跳转。
- [ ] **失败引导与 traceback 清洗反测**：覆盖已知原因映射与多行 `Traceback` 未知异常，`storyboard` 落盘与前端展示均无原始 traceback，且历史旧任务同样清洗并提供跳转按钮。
- [ ] **作用域隔离**：非 `storyboard` 任务的队列报错与既有逻辑不受影响。
- [ ] **残余「Codex」清理与实时配置**：`/api/production-state` 暴露 `agent_settings`；保存 Agent 设置即时刷新界面；日常流程残余固定「Codex」文案清理完毕；`agent_backend === 'codex'` 硬编码修复；「Agent 设置」真实 `Codex CLI` 选项保留。
- [ ] **语法与全量回归**：改动 `web/*.js` 均通过 `node --check`；`python -B -m unittest discover -s tests -v` 全量 `607 + N` 项通过（仅既有 1 项批准退役跳过，0 失败、0 错误）；`git -c core.whitespace=cr-at-eol diff --check` 零告警；交付报告附逐文件落盘 SHA-256。

### 5.2 Harris 实机核对（审查 PASS 并经 `scripts/sync-to-runtime.ps1` 同步运行目录后）
- [ ] 浏览器打开 `http://127.0.0.1:18744/production.html`：验证「两层模板库 → 批量提炼」一键带入已导入样片且手工多组仍可用。
- [ ] 在未批准皮肤项目点击「完成粗剪，生成设计稿」确认立刻拦截并直达「项目规则 → 两层模板库 → 项目皮肤」；在「队列与费用」确认失败的 `storyboard` 任务只显示白话说明与跳转按钮，无原始 traceback。
- [ ] 检查素材、项目规则、设计稿审核、队列页，确认残余固定「Codex」文案已替换为当前「Agent 设置」配置或「分析 Agent / 设计 Agent」。
- [ ] 复跑 8-4 真课「生成与审核设计稿」，确认第 7、9、13 幕换气气口不再因锚点校验阻断。
- [ ] *（无 Premiere 26.0 实机核对项：本次不涉及 `.prproj` 离线生成。）*

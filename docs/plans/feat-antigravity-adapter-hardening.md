# 实施计划：8-4 真课设计稿生成失败排查与 Antigravity ACP 适配器容错加固

> 状态：**Harris 已于 2026-12-04 明确确认本计划，授权在干净分支 `feat/antigravity-adapter-hardening` 派发 Codex 执行。**
> - **Codex 额度预检快照（派发前实测）**：5 小时窗口剩余 **100.0%**（重置 2026-12-04 10:09:08 PST，已过重置时间预计已刷新），每周窗口剩余 **69.0%**（重置 2026-12-11 00:01:21 PST，6 天 1 小时 31 分）；均远高于阈值（5 小时 20% / 每周 10%），结论：**可派发 Codex**。日志来源：`C:\Users\admin\.codex\sessions\2026\12\04\rollout-2026-12-04T08-20-56-01a241db-c3c5-72e3-a8b3-3a9d3b23f328.jsonl`。
> - **制作依据**：本地 `拾璟数据/制作项目_v1/通用规则基线/v1.json`（2026-11-28 批准，G01-01 至 G01-06，实算 SHA-256 `4d7a36e4d259fc788402d873eb16a022d6bf294b703d0110d39e24c4069d02a8`）；仓库权威宪法 `AGENTS.md` 与 `docs/HANDOFF.md`。在线资料空间页本次排查未直连（本次改动仅涉及 Agent 适配器容错、ACP 诊断、提示词负载与队列展示，不改制作规则）。
> - **测试基线**：`main` @ `be75ac4`，全量 **584 项（583 通过，1 项已批准跳过，0 失败）**。

---

## 1. 目标与现场根因

解决「汽车实验学 / 8-4 转向系统试验」第一遍真课在「生成与审核设计稿」阶段连续失败、堵住真课全流程的问题，并加固 Antigravity / Codex 适配器容错与队列状态准确性：

1. **后端核对与「等待在 Codex 中开始」修复**：
   - 经 `agent_routing.json`、`agent-logs/反重力规划.jsonl` 与两次 `agent-session.json` 确认，实际设计调用均走 `antigravity · gemini-4-neon · high`（CLI `1.5.20`，`antigravity_acp_session_readback`），未走 Codex。
   - 界面显示「设计稿会话 · 等待在 Codex 中开始」是 `production_activity.collect()` 未排除带 `storyboard_job` 的自动化会话所致；同步在 `storyboard` 任务记录 `execution_path`。
2. **修复 8-4 真课超时与空响应问题**：
   - `attempt-01`（365.9 秒）因 `design` 任务写死 360 秒超时失败，而 8-4 真课长 429.7 秒（12,892 帧、12 张图、提示词 64.5 KB）。将 `storyboard_plan` / `storyboard_review` 默认等待上限提升至 900 秒（同时支持可选 `design_timeout_seconds`，保持 `plan_design` 未配置时仍为 360 秒），并在 `curated_payload()` 中压缩 `words` 为短语时间窗、去掉规则 `evidence` 哈希与 `namebar_config` 本机绝对路径（不改 `lesson-context.json` 及程序校验输入）。
   - `attempt-02`（138.6 秒）为 ACP 返回 `stopReason == 'end_turn'` 但收集到 0 字节文本，适配器直接抛裸 `JSONDecodeError` traceback。补充 ACP 全量诊断轨迹（`--log-file`、`--include-default-customizations=false`、`agent-acp-trace.json`、`StdioRpc` 拒权记录），在隔离目录实测抓取 8-4 真实负载的 ACP 轨迹以验证 `mode`（`plan` vs `default`）表现，并在 `PLAN` / `REVIEW` 提示词中明确禁止调用工具/读写文件。
3. **适配器清晰报错与有界自动重试**：
   - 仅对**同后端、同型号、同推理档位**在「空回答」或「非合法 JSON」时自动开新会话重试（默认最多共 2 次尝试，即自动重试 1 次）。
   - **绝不静默切换后端/型号/推理强度**；遇到 `AgentRouteError`、鉴权/额度上限、超时或非 `end_turn` 失败时立即明确报错停下，绝不重试。
   - 失败时输出结构化 `AGENT_ERROR[<reason>]: <中文诊断>`，队列界面绝不暴露原始 Python `Traceback`。

---

## 2. 改动文件路径

| 序号 | 操作 | 路径（相对 `shijing-workbench-git/`） | 改动要点 |
| --- | --- | --- | --- |
| 1 | MODIFY | `拾璟工作台/agent_stdio.py` | `StdioRpc` 增加可选 `on_deny` 回调，记录服务端发起并被客户端拒绝的请求摘要，保持现有拒权行为不变。 |
| 2 | MODIFY | `拾璟工作台/antigravity_agent_adapter.py` | ① 启动 `agy acp` 传入 `--log-file <work/agent-acp.log>` 与 `--include-default-customizations=false`；② 完整采集 ACP 事件计数、思考字符数、文本块（兼容 dict/list content）、被拒工具请求、完整 `session/prompt` 返回与耗时，写入 `agent-acp-trace.json`；③ 对空回答/无效 JSON 提供同后端同型号同档位有界重试（默认最多 2 次，留存逐次原始输出与轨迹）；④ 失败时输出结构化 `AGENT_ERROR[<reason>]: <中文诊断>`，绝不抛原始 Python traceback；⑤ 经 Step 1 真机隔离实测确认 `mode`（`plan` vs `default`）稳定值。 |
| 3 | MODIFY | `拾璟工作台/codex_agent_adapter.py` | 对齐结构化退出协议：超时、空回答或无效 JSON 时输出 `AGENT_ERROR[<reason>]: <中文诊断>`，替代裸 traceback；不改变既有 `salvage_answer` / `AgentRouteError` / 校验逻辑。 |
| 4 | MODIFY | `拾璟工作台/agent_routing.py` | 支持可选 `design_timeout_seconds` 字段（沿用 `validate_timeout`，路由保存时保留），未配置时默认仍为 `DEFAULT_ADAPTER_TIMEOUT = 360`。 |
| 5 | MODIFY | `拾璟工作台/local_agent.py` | ① 新增 `AgentAdapterError(RuntimeError)` 携带 `reason`，解析 `AGENT_ERROR[reason]: message`；② 兜底清洗未预期 stderr 中的原始 `Traceback`（完整日志仍存 `agent-cli-stderr.txt` / `agent-error.txt`）；③ `invoke()` 增加可选 `adapter_timeout=None` 参数，支持读取 `design_timeout_seconds`；④ `classify_failure()` 优先读取 `AgentAdapterError.reason`。 |
| 6 | MODIFY | `拾璟工作台/production_storyboard_job.py` | ① `PLAN` 与 `REVIEW` 提示词补充「仅用文本消息直接返回单个完整合法 JSON，不要调用任何工具或读写文件」；② `curated_payload()` 聚合 `words` 为短语时间窗、精简 `rules.common` 剔除 `evidence` 哈希、剔除 `namebar_config` 本机路径/指纹、修复 `fonts` 空字典（不动原始 `lesson-context.json` 及程序校验输入）；③ `storyboard_plan` / `storyboard_review` 默认等待上限 900 秒（可被 `design_timeout_seconds` 覆盖）；④ 向 `job['execution_path']` 写入当前实际后端路径摘要。 |
| 7 | MODIFY | `拾璟工作台/production_activity.py` | `collect()` 跳过带 `storyboard_job` 标记的 `layered_session`，消除「等待在 Codex 中开始」误导显示。 |
| 8 | NEW | `拾璟工作台/tests/test_antigravity_adapter_resilience.py` | 专项单测与故障注入反测。 |
| 9 | NEW | `docs/reports/feat-antigravity-adapter-hardening-report.md` | Codex 执行交付报告（含额度预检快照、8-4 隔离实测 ACP 轨迹结论、落盘 SHA-256、反测结果与全量测试计数）。 |

---

## 3. 接口与数据结构约定

### 3.1 结构化退出协议
- 既有路由错误保持不变：`AGENT_ROUTE[<reason>]: <message>` → `AgentRouteError`（永不重试）。
- 新增适配器错误：`AGENT_ERROR[<reason>]: <message>`（`invalid_response` / `timeout_without_salvage` / `usage_limit` / `agent_failed`）→ `AgentAdapterError(reason, message)`（继承 `RuntimeError`）。
- 兜底清洗：非结构化异常退出时，原始 stderr 落盘 `agent-cli-stderr.txt` / `agent-error.txt`，上层异常消息剥离 `Traceback (most recent call last):` 多行堆栈并指引查看日志文件。

### 3.2 ACP 诊断轨迹（`<work>/agent-acp-trace.json`）
记录 `task`, `backend`, `requested_model`, `selected_model`, `reasoning_effort`, `cli_version`, `max_attempts` 及每次尝试的 `attempt`, `session_id`, `mode`, `elapsed_seconds`, `stop_reason`, `event_counts`, `thought_chars`, `message_chars`, `denied_requests`, `raw_file`, `outcome`, `error`；每轮原始回复分别留存 `agent-response.antigravity.attempt-0N.txt` 及最终 `agent-response.antigravity.txt`。

### 3.3 有界自动重试约定
- 触发条件：**仅** `stopReason == 'end_turn'` 后返回空文本或 `parse_answer` 无法解析为合法 JSON 对象。
- 上限：默认 `max_attempts = 2`（最多自动重试 1 次），必须在剩余时间预算内，使用**完全相同的 `backend`、`model`、`reasoning_effort`** 开启全新 ACP 会话，并在重试提示词末尾附加纯 JSON / 禁工具提醒。
- 严禁重试：`AgentRouteError`、鉴权失败、额度/用量上限、`RpcError` 超时、非 `end_turn` 中断。

### 3.4 `curated_payload()` 提示词瘦身约定
- `words`：相邻间隔 `<= 0.35s`（`<= 11` 帧）且单组长度 `<= 12` 字的连续词元聚合为 `[start_frame, end_frame, text]`。
- `rules.common`：仅保留 `id`, `title`, `category`, `instruction`, `condition`, `check`, `exception`, `confidence`, `source_version`（剔除 `evidence` 哈希明细）。
- `namebar_config`：仅保留 `mode`, `status`, `scope`, `source`, `requires_text_layer`, `lecturer`, `reference` 及 `motion` 中的 `{duration, full_canvas}`（剔除本机绝对路径与 `fingerprint`）。
- `fonts`：保留非空的 `family`, `name`, `role`, `postscript_name`, `role_hint`。

---

## 4. 禁止范围

1. 禁止修改任何既有测试断言凑绿（`test_agent_routing.py` 等既有测试必须零改动全过）。
2. 禁止静默切换后端、型号或推理强度；禁止对配置/型号/鉴权/额度/超时错误自动重试。
3. 禁止削弱或绕过任何程序侧校验、规则检查与工程门禁。
4. 禁止触碰红线文件（`v1.json`、4 个 Premiere XML 母版、`skeletons.json`），禁止直接手改运行目录 `拾璟工作台/`，禁止修改或污染 `拾璟数据/` 中 8-4 真实课节数据。

---

## 5. 验收标准

### 5.1 隔离实测与自动化验收（Codex 交付 + Neon 复核）
- [ ] **Step 1 真机隔离 ACP 诊断**：在临时目录复制 8-4 失败任务输入（只读引用图片，不改 `拾璟数据`），用真实 `agy.exe 1.5.20`（`gemini-4-neon · high`）抓取完整 `agent-acp-trace.json` 与 `agent-acp.log`，明确记录原始/瘦身后耗时、事件计数、`denied_requests`、`mode` 对比结论，并证实瘦身与加固后能稳定产出可解析的合法 `storyboard_plan` JSON。
- [ ] **空回答重试成功**：第 1 次 ACP 空文本 `end_turn`、第 2 次合法 JSON → 同配置自动重试成功，`agent-acp-trace.json` 记录 2 次尝试。
- [ ] **非法 JSON 重试耗尽清晰报错**：连续 2 次空/非法 JSON → 退出 `AGENT_ERROR[invalid_response]: ...`，无 `Traceback` / 裸 `JSONDecodeError`，归类 `invalid_response`。
- [ ] **禁越界重试反测**：`AgentRouteError`、超时、额度上限各仅调用 1 次、绝不重试、绝不换后端。
- [ ] **ACP 拒权与异形内容追踪**：模拟 `session/request_permission`、`agent_thought_chunk`、`tool_call`、`list` 型 `content` → 轨迹与文本收集准确无误。
- [ ] **提示词瘦身与无副作用检查**：`curated_payload()` 显著缩减体积、不含规则 `evidence` 哈希与本机路径、不修改原 `payload` / `lesson-context.json`。
- [ ] **超时配置兼容**：`design_timeout_seconds` 可选持久化；未配置时 `plan_design` 保持 360s，`storyboard_plan` / `storyboard_review` 默认 900s。
- [ ] **队列文案修复反测**：带 `storyboard_job` 的会话不进入 `production_activity.collect()`；手工 Codex 会话与 `premiere_revision` 保持原有流转。
- [ ] **全量测试与卫生**：`python -B -m unittest discover -s tests -v` 全量 `584 + N` 项通过（仅既有 1 项批准退役跳过，0 失败、0 错误），`git diff --check` 零告警，落盘文件逐一重算 SHA-256。

### 5.2 Harris 实机核对（同步运行目录 `scripts/sync-to-runtime.ps1` 后）
- [ ] 浏览器打开 `http://127.0.0.1:18744/production.html`，确认 8-4 任务队列不再误显示「设计稿会话 · 等待在 Codex 中开始」。
- [ ] 点击 8-4「继续」或重新发起「生成与审核设计稿」，确认任务卡片显示实际后端路径（`antigravity · gemini-4-neon · high`），并顺利跑通生成进入设计稿审核页。
- [ ] *（无 Premiere 26.0 实机核对项：本任务不涉及 `.prproj` 离线生成改动。）*

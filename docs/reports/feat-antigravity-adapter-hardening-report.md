# 8-4 反重力 ACP 加固执行报告

**保留 `mode='plan'`，采用瘦身提示词，分镜默认等待 900 秒。** 原提示词下，`plan` 首轮返回 14 幕，`default` 遇到工具拒权后空答。瘦身后的两种模式首轮均成功，耗时差 3.422 秒。保留 `plan` 的依据是它在两种负载下均完成作答，并在独立正常入口复验时再次成功。

同一份 8-4 输入、同 12 张原图、`gemini-4-neon · high` 的两次瘦身 `plan` 实测分别用时 576.156 秒与 434.641 秒，首轮返回 15 幕与 13 幕。两次均以 `end_turn` 结束、零拒权，原始回复可直接解析为 JSON，`plan.scenes` 与 `draft.scenes` 一一计数相符。所有成功样本的耗时均超过原 360 秒预算。复验通过 `local_agent.invoke` 启动生产适配器，回读请求中超时为 900 秒、轨迹上限为两轮、实际只用一轮，作业日志状态为 `done`。这里验收的是会话、传输和分镜 JSON 合同。画面质量、渲染门禁及真课审核页仍按 §5.2 核对。

## 依据与额度

- 执行分支 `feat/antigravity-adapter-hardening`，开工 HEAD `1a457a3`、工作区干净。按 Harris 于 2026-12-04 批准的实施计划 §2、§3 和 §5.1 执行。
- 核对了制作依据索引、方法文件登记页、现行通用制作规则、仓库 `AGENTS.md` 与 `docs/HANDOFF.md`。V2 任务书和 V2 实施计划本机 SHA-256 分别为 `8b9964476743447b6c3b9c8bd88e51067fe0f157803356e7da8e5f69376069f0`、`bbace6361c23323155b2f5e90f50fe9edae5a9b99caae0a2f769854776b0f71e`。G01-01 至 G01-06 采用 Harris 于 2026-11-28 批准的 v1；本机与资料空间登记指纹均为 `4d7a36e4d259fc788402d873eb16a022d6bf294b703d0110d39e24c4069d02a8`。
- 计划记录的派发前 Codex 快照为 **5 小时 100.0%、每周 69.0%**。重置时间分别为 12-04 10:09:08 PST 和 12-11 00:01:21 PST。
- 开工用指定 Python 重跑 `scripts/check-codex-quota.py`，5 小时 **99.0%**（12-05 03:33:55 PST 重置），每周 **68.0%**（12-11 00:01:21 PST 重置）。两项均高于 20% / 10% 阈值。记录时间 2026-12-05T06:34:07.024Z，日志 `rollout-2026-12-04T22-33-47-01a244e8-9398-7a33-a28f-1a4c94cf4b2d.jsonl`。

## Step 1 真机隔离诊断

证据根目录为 `C:\Users\admin\AppData\Local\Temp\shijing-acp-84-9de1d7c5b3d145529ae6d6b86bc98bb0`。各用例子目录保留请求副本、实际提示词、逐轮原始文本、完整 `agent-acp-trace.json`、原生 ACP 日志及成功时的响应文件。

- 从 `attempt-02/反重力规划` 复制的请求 SHA-256 为 `eb6f0e830cb0823967c98f9b54e724d41e20cf2aaa33158260c899f22cfe492b`。按原路径只读载入 12 张图片；输入请求与 12 张原图的逐文件指纹已回读核对，清单见 `input-sha256.json`。诊断副本将旧请求的 360 秒预算改为计划批准的 900 秒。
- 可执行文件为本机 `工具/antigravity-cli/agy.exe`，回读版本 1.5.20。模式和模型均经 ACP 配置回读。实测 `--sandbox --disable-telemetry --include-default-customizations=false --log-file <路径>` 可用，拒权行为继续生效。
- 对照组使用 64,515 字节原提示词，按分支 HEAD 基线代码从请求重新构造后逐字节一致，SHA-256 为 `3896c9a4c25c28cffe1b5b9b65e7eda3c581cf4774a2593a9b8ba366a9665f65`。瘦身版为 27,398 字节，减少 57.5%。1,294 个词元合为 141 个时间窗，最长 12 字。8 个字体 ID 均包含 PostScript 名。原始业务输入保留全部字段。
- 2 × 2 对照固定单次尝试，以便区分模式和提示词的首轮表现。对照会话有时间重叠，耗时用于描述本机观察。首次准备隔离脚本时 CLI 路径少取一级目录，本机前置校验终止于进程启动之前；纠正路径后的实测见表。

| 用例/轮次 | 模式 | 提示词字节 | 秒 | stopReason | 思考字符 | 正文字符 | 拒权次数 | 读回结果 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| confirm-plan/1 | plan | 27398 | 434.641 | end_turn | 20830 | 67151 | 0 | 合同通过，13 幕 |
| orig-default/1 | default | 64515 | 83.266 | end_turn | 4275 | 0 | 1 | invalid_response |
| orig-plan/1 | plan | 64515 | 628.672 | end_turn | 26111 | 74568 | 0 | 合同通过，14 幕 |
| slim-default/1 | default | 27398 | 572.734 | end_turn | 22201 | 81368 | 0 | 合同通过，16 幕 |
| slim-plan/1 | plan | 27398 | 576.156 | end_turn | 25877 | 87726 | 0 | 合同通过，15 幕 |

### ACP 事件与用量

| 用例/轮次 | 事件计数（未列出的事件为零） | 输入 token | 输出 token | 思考 token | 总 token |
| --- | --- | --- | --- | --- | --- |
| confirm-plan/1 | config_option_update=3, current_mode_update=1, available_commands_update=4, usage_update=2, agent_thought_chunk=66, session_info_update=1, agent_message_chunk=969 | 35657 | 59179 | 35013 | 94836 |
| orig-default/1 | config_option_update=3, available_commands_update=4, usage_update=2, session_info_update=1, agent_thought_chunk=13, tool_call=1, tool_call_update=3 | 62067 | 7706 | 6495 | 69773 |
| orig-plan/1 | config_option_update=3, current_mode_update=1, available_commands_update=4, usage_update=2, session_info_update=1, agent_thought_chunk=81, agent_message_chunk=725 | 62952 | 75700 | 47577 | 138652 |
| slim-default/1 | config_option_update=3, available_commands_update=4, usage_update=2, session_info_update=1, agent_thought_chunk=64, agent_message_chunk=1188 | 34842 | 64209 | 34682 | 99051 |
| slim-plan/1 | config_option_update=3, current_mode_update=1, available_commands_update=4, usage_update=2, session_info_update=1, agent_thought_chunk=78, agent_message_chunk=857 | 35546 | 75461 | 44144 | 111007 |

原提示词 `default` 组出现一次 `session/request_permission`（`execute`）。日志记录 `approved=false`，随即结束流，正文为零。其余三组对照的拒权次数均为零。

Token 数取自原始 `session/prompt` 返回；思考 token 属于后端输出统计的明细。轨迹保留完整返回对象、事件计数和拒权请求摘要。

| 用例/轮次 | 会话 ID | 轨迹 SHA-256 | 原生日志 SHA-256 |
| --- | --- | --- | --- |
| confirm-plan/1 | c6c877d1-5956-4161-b302-803491f98f56 | 55dfbcaec96db3a4ae67ded2b7be582af4a77cdb1fdc5a33ea6b0771b2838e23 | 27d887eaadf4df3c730555c845c46c2a2b4c94f8d77a90d733e3f7754fc758b6 |
| orig-default/1 | 29f3016b-784d-4aaa-bf6b-e14aae59bbe3 | 9d04a65ec4bde57804647606fa32b13f22157a075c42441a55cc197da813979f | 05c0bd1a7e29fba9e5591034e3dd647d3d649164f63654b262dea5748175e0e2 |
| orig-plan/1 | 88d8d90d-3f66-43c6-953d-7e227861950e | 2283856029860dfc8202f2977f45dc70deb51479e6ba7413004732420da3cc77 | 15b73fe271b9cb1942ebf2537edb82a3681b07d360ee1f355ee875d87a62bae6 |
| slim-default/1 | f15fe0e1-652e-4a40-a55c-6ad530692833 | aca1a87dde248aa0d200db8775935766477946437ea0841b202952e14874e0ea | 00760f4526e6c77587b221f2584afb9e0f5a90fe4f10d03993ad002297c0bd60 |
| slim-plan/1 | 32e9e6ed-5430-4faf-bff8-7deae53f15af | 97eeb7605a78c825e3d0a851f94a88016c9029b6fdabb6c24d58cef1873630e7 | 23660e64bd61477d03737ad113f42409526baf113e539d96380896a928c2f41f |

## 适配器与队列

仅在 `end_turn` 且回答为空、不可解析或不是对象时允许再开一个新会话，沿用相同路由、型号、强度与剩余时间预算。每轮保留原始正文、诊断和原生日志。版本或任务不符的 JSON 对象直接报错。Codex 继续使用既有超时抢救逻辑。两端 CLI 输出结构化退出行，父进程解析 reason；原始 stderr 保存在任务日志。分镜规划与审核默认 900 秒，常规设计默认 360 秒，保存过的设计超时可覆盖默认值。

自动分镜任务登记执行路径，队列按 `storyboard_job` 过滤自动设计会话，手工设计会话和 Premiere 修订继续单独显示。

## 自动化回归与反向检查

在仓库 `拾璟工作台/` 下使用 `C:\Users\admin\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe`，保留逐项 unittest 输出 `special.log`、`full.log`。下表同时核对测试名称、逐项状态和末行总数。

| 范围 | 执行 | 通过 | 跳过 | 失败 | 错误 |
| --- | --- | --- | --- | --- | --- |
| 专项 | 22 | 22 | 0 | 0 | 0 |
| 全量 | 606 | 605 | 1 | 0 | 0 |

全量基线 584 项，新增 22 项。唯一跳过为 `test_reference_case_replay_is_calibration_not_accuracy_claim`。专项命令为 `-B -m unittest tests/test_antigravity_adapter_resilience.py -v`，全量命令为 `-B -m unittest discover -s tests -v`。

| 新增用例与故障注入 | 结果 |
| --- | --- |
| test_authentication_failure_never_retries | 通过 |
| test_cancelled_even_with_valid_json_never_retries | 通过 |
| test_codex_empty_invalid_and_unsalvaged_timeout_use_structured_exit | 通过 |
| test_empty_end_turn_then_valid_in_fresh_identically_configured_session | 通过 |
| test_exhausted_shared_deadline_never_opens_session_two | 通过 |
| test_invalid_json_and_array_exhaust_exactly_two_attempts | 通过 |
| test_legacy_traceback_is_hidden_and_full_stderr_survives_in_both_files | 通过 |
| test_list_content_and_permission_and_usage_are_traced | 通过 |
| test_model_drift_with_empty_end_turn_never_retries | 通过 |
| test_native_quota_with_empty_end_turn_never_retries | 通过 |
| test_nonfinite_json_number_retries_then_saves_valid_object | 通过 |
| test_plain_text_quota_at_end_turn_never_retries | 通过 |
| test_prompt_reduction_keeps_frame_boundaries_fonts_and_original_file | 通过 |
| test_queue_ignores_auto_design_and_preserves_manual_and_revision | 通过 |
| test_route_failure_never_retries | 通过 |
| test_rpc_quota_never_retries | 通过 |
| test_rpc_timeout_never_retries | 通过 |
| test_stdio_denies_server_requests_over_actual_pipe | 通过 |
| test_storyboard_job_records_resolved_backend_before_planning | 通过 |
| test_structured_reason_wins_and_existing_cli_stderr_is_preserved | 通过 |
| test_timeout_defaults_and_saved_design_override_reach_normal_entry | 通过 |
| test_wrong_task_object_never_retries | 通过 |

真实 stdio 管道反测检查客户端给权限请求返回 cancelled、给文件读取请求返回 -32601；适配器注入覆盖空答、非对象、非法 JSON 数值、错任务、模型漂移、鉴权、额度、超时、取消和剩余预算耗尽。另对两种适配器的真实 Python 进程分别注入损坏请求与缺路由，四次均退出 1、stderr 只有一行结构化错误，记录见 `exit-checks/`。以超过 4 KB 的多行 traceback 验证队列消息已清洗，两个日志仍保有完整原文。

## 落盘指纹与交接

| 相对于仓库的路径 | SHA-256 |
| --- | --- |
| 拾璟工作台/agent_stdio.py | c2d64ad7afd1bc846627469612e05b0365a3acf71f4b953a1e41a1dfca6067cb |
| 拾璟工作台/antigravity_agent_adapter.py | bacaa46da95da7ae7c82b528b5581588f25ee5b884d2549654301fb2e6bc9e7c |
| 拾璟工作台/codex_agent_adapter.py | 4a2d6c32ee94d8a1f85b280fc68a038f751b1c5e4b3195c51a06364215453b13 |
| 拾璟工作台/agent_routing.py | 3e6db910369851fb0c5940555a1b037cd981d7eec4c67fa74ecbdb32369a8b87 |
| 拾璟工作台/local_agent.py | 2bd665e00a656696708253c04acfce980d128e3ba754da5860893b950d5ac621 |
| 拾璟工作台/production_storyboard_job.py | c59e4e3249973af59574fba4c04c3f4c4b3cd1449abdbba5bd2fb49ab60977b8 |
| 拾璟工作台/production_activity.py | 8041de7b8192062f0da275fd87752e18b5e45d95adc9167d8556c62225835b35 |
| 拾璟工作台/tests/test_antigravity_adapter_resilience.py | 60311697c89cddab6e0a3f728eee810c7b1386ea6c553446dc9cbbf27edeea51 |

报告自身的最终字节指纹收录于同一证据目录的 `sha256.json`（共九项）及交付消息。可用 `Get-FileHash -Algorithm SHA256 -LiteralPath docs/reports/feat-antigravity-adapter-hardening-report.md` 与外部清单比对。把该值写回本报告会改变其字节及指纹。

仓库卫生验收使用 `git -c core.whitespace=cr-at-eol diff --check`，另核对两个新增文件。工作区留在执行分支等待 Neon 审查。Harris 的 §5.2 浏览器真课队列与审核页验收待审查、另行同步后进行。

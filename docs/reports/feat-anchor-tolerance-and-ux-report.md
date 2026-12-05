# 配图锚点气口容差与工作台体验优化执行报告

## 依据与范围

- 分支：`feat/anchor-tolerance-and-ux`；执行基线 HEAD：`8190279`；开工时工作区干净。已读 `AGENTS.md`、`docs/HANDOFF.md`、已批准计划 `docs/plans/feat-anchor-tolerance-and-ux.md` 全文，以及资料空间《制作依据索引》《方法文件版本指纹》《现行通用制作规则》。线上现行规则为 Harris 于 2026-11-28 批准的 v1、G01-01 至 G01-06，规则页登记 `v1.json` SHA-256 为 `4d7a36e4d259fc788402d873eb16a022d6bf294b703d0110d39e24c4069d02a8`。本轮未修改规则、方法文件、Premiere 母版或真实课节。
- `source: fallback`：字段 `本机 v1.json 实际哈希`；值采用计划与资料空间规则页共同登记的上述 SHA-256；原因是本轮禁止触碰同级真实数据目录，未重新读取本机原件；用途仅为依据版本标识，**不作为本轮文件级实测**。四份方法原文的文件字节亦未在本轮重算，版本指纹取自资料空间《方法文件版本指纹》页。本轮实施直接以已批准计划为准。
- 额度预检：2026-12-05 运行 `scripts/check-codex-quota.py`，5 小时剩余 **99.0%**（重置 2026-12-05 14:05:53 PST），每周剩余 **53.0%**（重置 2026-12-11 00:01:21 PST）；阈值分别为 20% / 10%，结论可执行。来源：`C:\Users\admin\.codex\sessions\2026\12\05\rollout-2026-12-05T09-05-43-01a2472b-22f6-7842-a4d8-6ed60c84a9c8.jsonl`，记录时间 `2026-12-05T17:06:04.577Z`。
- 首轮 Code Review 修复前复检：5 小时剩余 **65.0%**（重置 2026-12-05 14:05:53 PST），每周剩余 **47.0%**（重置 2026-12-11 00:01:21 PST），均高于阈值。来源：`C:\Users\admin\.codex\sessions\2026\12\05\rollout-2026-12-05T09-29-38-01a24741-05bd-7323-8bd5-d8f872d24228.jsonl`，记录时间 `2026-12-05T17:30:04.548Z`。

## 改动与故障注入

1. 配图锚点：新增 `ANCHOR_BREATH_TOLERANCE_FRAMES = 15` 与 `anchor_near_speech()`，`prepare_plan()` 先执行原有当前幕 `[start, end)` 检查，再允许距剪后词元首尾不超过 15 帧的气口。PLAN 提示词要求优先使用 `words` 中该词播报起帧。反测：3845→3854、6051→6060、10203→10212 三处 9 帧间隙及 ±15 帧边界通过；词前/词后 16 帧仍拒绝；当前幕终点 120 帧即使紧邻词元仍拒绝。
2. 模板库：`overview()` 增加 `imported_sample_pair`，只在样片视频与 `.prproj` 工程均通过 `store.owned_path`、文件存在和后缀检查时就绪。前端一键提炼、手动带入和无草稿首提炼自动预填共用现有 `template_study` 提交路径；保留 1–10 对及可选 UID 手工输入。入队增加轻量路径与后缀预检，`register()` 原 SHA-256 重算机制未改。反测：只导入单件时不就绪；其他项目路径在入队及 `register()` 均拒绝；既有错误 SHA-256 断言仍通过。
3. 皮肤与失败引导：生成入口和后端 `check_request()` / `execute()` 顶部按 `style_identity()` 口径预检批准皮肤，未就绪在 Agent 调用前拒绝。`storyboard` 失败保留 `raw_error`，落盘 `error` / `message` 为白话摘要及结构化跳转；前端队列、粗剪入口和旧任务历史显示同样过滤 traceback。反测：未批准皮肤时 `invoke` 为零次；多行未知 traceback 的原始文本仅保留在 `raw_error`，用户字段与前端引导不含堆栈；非 `storyboard` 的 `inspect` 任务原报错保持原样。
4. 实时文案：`state()` 提供与 `/api/agent-settings` 相同的 `agent_settings`，读取异常为 `None`；保存后立即刷新，轮询按修订号刷新。清理计划指定日常界面的固定「Codex」措辞，修正 `report?.agent_backend==='codex'` 限制。真实 Codex CLI 选项、旧版手工会话 `codex://threads/...` 链接及其文案保留。`production.html` 只更新本次修改脚本的缓存修订号。
5. 首轮复审修复：正常 `storyboard` 队列项恢复阶段消息；项目皮肤锚点缺席时滚动至批量提炼；前后端失败引导补齐额度、配置、超时或格式原因并先隔离原始 traceback；规则页空报告安全降级且单件样片提示缺项；已导入样片的默认标签优先取样片显示名。未改变其他任务的失败处理。

## 自动验收

- 基线 607 项（606 通过、1 项已批准跳过）。首轮新增 11 项；复审修复新增 4 项；最终全量 **622 项（621 通过、1 项已批准跳过、0 失败、0 错误）**。命令：`& "C:\Users\admin\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" -B -m unittest discover -s tests -v`，工作目录 `拾璟工作台/`。
- 新增用例：
  1. `test_anchor_breath_nine_frames_and_exact_fifteen_frame_boundary`
  2. `test_anchor_breath_sixteen_frames_rejected_before_and_after_word`
  3. `test_anchor_breath_cannot_cross_scene_boundary`
  4. `test_plan_instruction_prefers_word_start_frame`
  5. `test_unapproved_skin_stops_before_agent_invoke`
  6. `test_failure_guidance_maps_known_and_strips_unknown_traceback`
  7. `test_imported_sample_pair_requires_both_owned_files`
  8. `test_template_study_queue_and_register_reject_other_project_path`
  9. `test_state_exposes_agent_settings_and_handles_read_error`
  10. `test_storyboard_unexpected_traceback_is_cleaned_on_disk_only_for_storyboard`
  11. `test_changed_javascript_syntax_and_fixed_codex_copy`
  12. `test_failure_guidance_maps_agent_quota`
  13. `test_failure_guidance_maps_unavailable_model_and_cli`
  14. `test_failure_guidance_maps_timeout_and_invalid_response`
  15. `test_failure_guidance_ignores_keywords_in_raw_traceback_paths`
- 更新既有 `test_imported_sample_pair_requires_both_owned_files`：断言默认视频名、样片显示名及空白显示名回退标签。
- `node --check`：`production.js`、`production_agent_workflow.js`、`production_project_rules.js`、`production_queue_context.js`、`production_agent_settings.js`、`production_settings.js` 均为 0 语法错误。
- `git -c core.whitespace=cr-at-eol diff --check`：退出码 0、无空白或换行告警。
- 未运行 `sync-to-runtime.ps1`，未合并 `main`。浏览器运行目录与 8-4 真课第 7、9、13 幕复跑属于计划 §5.2 的 Harris 后续实机核对；本轮未触碰真实课节数据，也无 Premiere 工程验收项。待 Neon 对照计划与 `git diff` 做 Code Review。

## 修改及新增文件实算 SHA-256

以下为本分支工作区落盘字节的 `Get-FileHash -Algorithm SHA256` 结果，不含本报告自身。

| 文件 | SHA-256 |
| --- | --- |
| `拾璟工作台/production_service.py` | `949faaa55c461c9aa710ce5a77ecaf832aba7908f813d3bff74318bd6eab643c` |
| `拾璟工作台/production_storyboard_job.py` | `02833d84c344f18735d42273e17e8ed89ddb48590f6487817f39d20d58fd54e5` |
| `拾璟工作台/production_storyboard_p1.py` | `7aa032fa7514ef45e5b09567ffcfa07ab44d7a973adbd6668e3a518eb8501b43` |
| `拾璟工作台/production_template_library.py` | `2e8485fc5f82d2a5e738c066a6c2853aa321e7201cb79762d9c22597b1c1cd46` |
| `拾璟工作台/production_workflow.py` | `7e158031199bf3227b353c72df2866dbfc6e2baddeb93ce3fe358aa2f648c360` |
| `拾璟工作台/tests/test_production_storyboard_job.py` | `dd05542457b3be78b6d4de963c50c1d8d5250a83161e296c06ae082ec874d6eb` |
| `拾璟工作台/tests/test_production_storyboard_p1.py` | `6ba7893d82bfb6282ae0140a06d85de211ef6ef7eb045206f68f79ad7e36f2fc` |
| `拾璟工作台/tests/test_production_template_library.py` | `7b072f1a5f0e6114be6eb8681715d96170ac2c257e17943805a15575bf2a0f36` |
| `拾璟工作台/web/production.html` | `9feb1753870a47168db185c9e53c336c4598b74bdafca80a6be6df71091843a8` |
| `拾璟工作台/web/production.js` | `0de5b48e2bfdf5311ffc9db0a6e69e08b9daa0bd9911d719c07a34ba1eadc31c` |
| `拾璟工作台/web/production_agent_settings.js` | `f593b16de24fbcb896947674bc8ec60310736a81a85663d9868a1487b9eceaa0` |
| `拾璟工作台/web/production_agent_workflow.js` | `684398a2a9b198fcac7a3d796469a6bea8374b67acc6db2a72540a2aae846b53` |
| `拾璟工作台/web/production_project_rules.js` | `0a46ef7c54b40d621b0f180d3e1f4946d91b88a8327a2c405e8a4b55ec79f249` |
| `拾璟工作台/web/production_queue_context.js` | `fd016550d73dad2653713e8d642b50e434288d5d482e6318241bfe232354fa7b` |
| `拾璟工作台/web/production_settings.js` | `88f45d89ad1931c7827bc9890e81102d4cc854b41a9278a58b3c119f05c770dd` |
| `拾璟工作台/tests/test_storyboard_ux_improvements.py` | `c41c15601b148d65e13981873741b7eb0f83b27a87f0b0f237dff4752b177b6f` |

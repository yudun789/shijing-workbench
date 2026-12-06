# 渲染打回落盘复用、`reveal_at` 提示词补清与分镜校验报错直显：交付与审查报告

## 依据与范围

- 分支：`feat/render-reject-reuse-and-reveal-guidance`；基线 `main` @ `32906a8`（计划文档）/`f4f8639`（上一轮代码），基线全量 629 项（628 通过、1 项批准跳过）。
- 依据：`docs/plans/feat-render-reject-reuse-and-reveal-guidance.md`（Harris 2026-12-05 批准）、`AGENTS.md`、`docs/HANDOFF.md`；本小单不修改通用制作规则、Premiere 母版或真实课节数据。
- 额度预检（派发前实测）：5 小时窗口剩余 **100.0%**（已过重置时间预计已刷新），每周窗口剩余 **41.0%**（重置 2026-12-11 00:01:21 PST），结论：可派发 Codex。日志来源：`C:\Users\admin\.codex\sessions\2026\12\05\rollout-2026-12-05T11-02-07-01a24795-b930-7760-a18b-093cf77c0604.jsonl`。
- 执行说明：全部 4 个代码与测试文件的改动均由 Codex 完成；Codex 写报告前因本机 Windows 沙箱进程再次触发错误 `1909`（`CreateProcessWithLogonW failed: 1909`）中止，由 Neon 独立完成全量 635 项回归测试、`node --check`、SHA-256 实算核验与本验收记录归档（零代码手改）。

## 改动与反测

1. `拾璟工作台/production_storyboard_job.py`：
   - `PLAN` 提示词补清：未在口播中逐字出现的概括性分组小标题/标签，必须显式填写 `reveal_at`（秒），且不得晚于下方对应条目，避免自动词匹配造成实际出字倒序。
   - `execute()`：`check_before_images()` 与 `render_session()` 抛 `ValueError` 且 `target is None` 时，写入 `storyboard-rejected.json`（含 `plan`, `draft`, `feedback`, `stage`），使下次点「继续」时设计 Agent 收到上一版草稿与具体报错、定向修复并复用已生成配图；整课发布成功后清理过期的 `storyboard-rejected.json`。
   - `attach_images()`：安全读取 `((previous.get('draft') or {}).get('storyboard_p1') or {}).get('image_receipts', {})`，兼容前置校验打回时无 `storyboard_p1` 的 `prior` 并继续命中 `image-jobs/*/attempt-*/生图回执.json` 缓存。
   - `storyboard_failure_guidance()`：干净单行中文业务 `ValueError` 长度上限放宽至 240 字，并优先透出 `第 N 幕` / `实际出字倒序` / `出场顺序` / `reveal_at` 分镜校验报错，不被 `'口播'` 误吞进粗剪提示；含 `Traceback`、路径、异常类前缀或非 `ValueError` 异常仍严格屏蔽。
2. `拾璟工作台/web/production.js` & `拾璟工作台/web/production.html`：
   - `storyboardFailureGuidance()` 同步支持 240 字干净单行中文分镜校验原因优先透出（含对已落盘 `code==='cuts'` 旧任务的真实原因直显），严格拦截 `Traceback`/路径/异常类前缀；更新 `production.js` 缓存修订号为 `?rev=9-render-reject-guidance`。
3. `拾璟工作台/tests/test_production_storyboard_job.py`：
   - 新增 6 项测试：
     1. `test_plan_instruction_requires_reveal_at_for_conceptual_labels`
     2. `test_validation_failures_save_json_rejection_for_whole_lesson`
     3. `test_attach_images_reuses_attempt_cache_with_prior_missing_storyboard_p1`
     4. `test_successful_publish_removes_stale_rejection`
     5. `test_failure_guidance_prioritizes_reveal_order_without_leaking_unsafe_details`
     6. `test_historical_cuts_guidance_uses_clean_raw_validation_detail`

## 自动验收与 SHA-256

- 全量单测（Neon 独立运行）：**635 项（基线 629 + 新增 6）= 634 通过、1 项既有批准跳过、0 失败、0 错误**（耗时 120.938s，退出码 0）。
- `node --check 拾璟工作台/web/production.js`：通过；`git -c core.whitespace=cr-at-eol diff --check`：零告警。
- Neon Code Review 结论：**PASS**（无 P0 / P1）。

| 修改文件 | SHA-256 |
| --- | --- |
| `拾璟工作台/production_storyboard_job.py` | `d1ed7b787141e86e62ee278333c10ce2f1826885597fdd99833352e601229dba` |
| `拾璟工作台/web/production.js` | `c4dd9ca4077f94742bbeec080c2b0cc26df315a1e1219c35b9d6dce0b666e305` |
| `拾璟工作台/web/production.html` | `cf3f95e7401ddc63b0a3a6933a1f2a1b3a5ce29dd7b2625a48d96d12f947fcfe` |
| `拾璟工作台/tests/test_production_storyboard_job.py` | `e9bf359f7251937beeb48553d8d565c69fe991180ed2fe47e3876f8a49d08f6f` |

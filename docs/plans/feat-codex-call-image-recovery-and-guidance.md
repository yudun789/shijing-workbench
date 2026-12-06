# 实施计划（极简小单）：兼容 Codex CLI 新版生图文件名、生图失败独立归类与文档生图模型更新

> 状态：**Harris 已于 2026-12-05 明确确认本小单，并指定生图模型统一为 `gpt-6.2-sol`（不再使用 Astra），授权在干净分支 `feat/codex-call-image-recovery-and-guidance` 由 Codex 一次执行。**
> - **Codex 额度预检快照（派发前实测）**：5 小时窗口剩余 **79.0%**（重置 2026-12-06 02:42:13 PST，3 小时 12 分），每周窗口剩余 **38.0%**（重置 2026-12-11 00:01:21 PST，5 天 0 小时 31 分）；均高于阈值（5 小时 20% / 每周 10%），结论：**可派发 Codex**。日志来源：`C:\Users\admin\.codex\sessions\2026\12\05\rollout-2026-12-05T22-35-24-01a24a10-683d-7223-a090-c6f5209c0754.jsonl`。
> - **测试基线**：`main` @ `808064d`，全量 **635 项（634 通过，1 项已批准跳过，0 失败）**。

---

## 1. 目标说明

1. **兼容新版 Codex CLI 生图文件名**（`production_storyboard_images.py`）：
   - Codex CLI `0.167.0-alpha.3.2` 内置 `image_gen` 工具在唯一会话目录 `generated_images/<thread_id>/` 下生成的文件名为 `call_<alnum>.png`（如 `call_YhbX4StVEjxjYDgu1e1xnbhI.png`），而现行正则仅匹配旧格式 `exec-<UUID>.png`。
   - 将文件名提取正则扩展为 `r'\b(?:exec-[0-9a-f-]{36}|call_[0-9A-Za-z_-]{8,64})\.png\b'`，仍严格锁定只允许回收本次 `thread.started` 唯一会话目录内的单个原生 PNG（`path.parent == session_root and path.is_file()`），绝不放松目录边界校验。
2. **生图失败独立归类，不再误判为设计 Agent 配置错误**（`production_storyboard_job.py` + `web/production.js`）：
   - 当 `raw_error` 包含 `'生图未通过'` 或 `'Codex 生图'`（但不含 `Traceback` / 路径）时，优先归类为 `image_generation`（白话摘要清楚说明分镜配图生成未通过并附带干净原因，跳转目标 `agent_settings`），不再因为文本里的 `CLI` 三字母被误判成「设计 Agent 配置不可用，请检查 Agent 设置」。
3. **更新文档中的生图模型约定**（`AGENTS.md`、`docs/HANDOFF.md`）：
   - 按 Harris 明确指令，将 `AGENTS.md` 第 28 行与 `docs/HANDOFF.md` 第 13 行的生图执行模型由 `GPT-6.2 Astra + high` 更新为 `gpt-6.2-sol + high`。

---

## 2. 改动文件路径

| 序号 | 操作 | 路径（相对 `shijing-workbench-git/`） | 改动要点 |
| --- | --- | --- | --- |
| 1 | MODIFY | `拾璟工作台/production_storyboard_images.py` | L26 正则扩展兼容 `exec-<UUID>.png` 与 `call_<alnum>.png`，保持唯一会话目录边界校验不变。 |
| 2 | MODIFY | `拾璟工作台/production_storyboard_job.py` | `storyboard_failure_guidance()` 在 `agent_config` 之前新增 `image_generation` 分支，准确处理 `Codex CLI 生图未通过：...`，不被 `CLI` 误归设计 Agent 配置错误；含 `Traceback` / 路径仍严格屏蔽。 |
| 3 | MODIFY | `拾璟工作台/web/production.js` | `storyboardFailureGuidance()` 同步在 `agent_config` 之前识别 `Codex CLI 生图未通过` / `Codex 生图`（含历史旧任务 `saved.code==='agent_config'` 但 `raw_error` 实为生图未通过的展示修正）。 |
| 4 | MODIFY | `拾璟工作台/web/production.html` | 更新 `production.js` 的 `?rev=` 缓存修订号。 |
| 5 | MODIFY | `拾璟工作台/tests/test_production_storyboard_job.py` | 新增测试：① `generated_image()` 兼容会话内 `call_<id>.png` 且拒绝会话目录外 `call_<id>.png`；② `storyboard_failure_guidance()` 将 `Codex CLI 生图未通过：...` 归类为 `image_generation` 而非 `agent_config`（且含路径/`Traceback` 仍严格屏蔽）。 |
| 6 | MODIFY | `AGENTS.md` | L28 生图执行模型改为 `gpt-6.2-sol + high`。 |
| 7 | MODIFY | `docs/HANDOFF.md` | L13 生图执行模型同步改为 `gpt-6.2-sol + high`。 |
| 8 | NEW | `docs/reports/feat-codex-call-image-recovery-and-guidance-report.md` | 交付与审查报告（含额度预检快照、全量测试计数 `635 + N`、改动文件实算 SHA-256）。 |

---

## 3. 禁止范围

1. 禁止改动清单以外任何业务文件或既有测试断言。
2. 禁止放松 `generated_image()` 的唯一 `thread_id` 与 `path.parent == session_root` 边界检查。
3. 禁止触碰通用制作规则 `v1.json`、Premiere XML 母版、`skeletons.json` 及真实课节数据。

---

## 4. 验收标准

- [ ] `generated_image()` 对会话目录内的 `call_YhbX4StVEjxjYDgu1e1xnbhI.png` 与 `exec-<UUID>.png` 均能唯一回收；对会话目录外文件或缺失文件均抛 `ValueError` 拦截。
- [ ] `storyboard_failure_guidance(ValueError('Codex CLI 生图未通过：Codex 生图未指明该会话中唯一提交的原图'))` 返回 `code == 'image_generation'` 且摘要说明分镜配图生成未通过（非 `设计 Agent 配置不可用`）；前端同口径并兼容历史 `agent_config` 旧任务。
- [ ] `AGENTS.md` 与 `docs/HANDOFF.md` 生图模型均已更新为 `gpt-6.2-sol + high`。
- [ ] `web/production.js` 通过 `node --check`；全量单测 `635 + N` 项全过（仅既有 1 项批准跳过，0 失败）；`git -c core.whitespace=cr-at-eol diff --check` 零告警；报告中修改文件实算 SHA-256 一致。

# 交付与二方审查报告：兼容 Codex `call_*.png` 生图回收、生图失败独立分类与文档型号更新

- **分支 / 基线**：`feat/codex-call-image-recovery-and-guidance`（基于 `main` 提交 `312ec4e`）
- **计划文档**：`docs/plans/feat-codex-call-image-recovery-and-guidance.md`
- **派发前 Codex 额度快照**（`scripts/check-codex-quota.py`）：
  - 会话日志：`C:\Users\admin\.codex\sessions\2026\12\05\rollout-2026-12-05T22-35-24-01a24a10-683d-7223-a090-c6f5209c0754.jsonl`
  - 5 小时窗口：剩余 `79.0%`（重置时间 `2026-12-06 02:42:13 PST`）
  - 每周窗口：剩余 `38.0%`（重置时间 `2026-12-11 00:01:21 PST`）
  - 判定：满足安全阈值（5 小时 ≥ 20%，每周 ≥ 10%），允许派发。
- **执行方**：Codex CLI（会话 `01a24a43-48eb-7d72-a039-90b661c28de6`）完成全部 7 处计划文件改动与全量测试；行尾复检阶段触发本机 Windows `CreateProcessWithLogonW failed: 1909` 后按指令立即停机，由主控 Neon 独立完成逐行代码审查、全量回归复跑与本报告归档。
- **二方审查结论**：**PASS（通过）**

## 1. 改动范围核对（严格命中计划内 7 个文件）

1. `拾璟工作台/production_storyboard_images.py`
   - `generated_image()` 文件名白名单正则扩展为 `\b(?:exec-[0-9a-f-]{36}|call_[0-9A-Za-z_-]{8,64})\.png\b`，同时兼容旧版 `exec-<UUID>.png` 与新版 Codex CLI `call_<alnum>.png`；
   - 保留单 `thread.started` 会话校验、UUID 格式校验、单文件名约束及 `path.parent == session_root and path.is_file()` 目录逃逸拦截。
2. `拾璟工作台/production_storyboard_job.py`
   - `storyboard_failure_guidance()` 在 `agent_config` 分支前新增 `image_generation` 分支：仅当 `clean_detail` 成立且包含 `生图未通过` 或 `Codex 生图` 时，输出 `code='image_generation'`、`分镜配图生成未通过：{reason}。请检查生图设置后重试。`、`前往 Agent 设置`；
   - 含堆栈、异常类名或本机路径的不安全信息继续被拦截，不外泄。
3. `拾璟工作台/web/production.js` & `拾璟工作台/web/production.html`
   - `storyboardFailureGuidance(job)` 在采用已保存的 `saved` 指引之前，对干净 `raw_error` 命中 `生图未通过|Codex 生图` 的条目直接修正为 `image_generation` 提示，解决历史任务（含 `saved.code === 'agent_config'`）在页面仍误显示「设计 Agent 配置不可用」的问题；
   - 同步递增 `production.html` 中 `/production.js?rev=10-image-recovery-guidance` 缓存破坏参数。
4. `AGENTS.md` & `docs/HANDOFF.md`
   - 生图执行默认型号统一更新为 `Codex CLI（gpt-6.2-sol + high）`。
5. `拾璟工作台/tests/test_production_storyboard_job.py`
   - 新增 3 项单元测试（零篡改既有断言）：
     - `test_cli_recovery_accepts_call_name_only_inside_reported_session`
     - `test_image_generation_guidance_precedes_cli_configuration_and_hides_unsafe_details`
     - `test_historical_agent_config_image_failure_guidance_is_corrected_in_browser`

## 2. 独立验证证据

- **静态与格式检查**：
  - `git status --short --branch`：仅计划内 7 个已跟踪文件改动，无范围外文件；
  - `git -c core.whitespace=cr-at-eol diff --check`：退出码 `0`；
  - `node --check 拾璟工作台/web/production.js`：退出码 `0`。
- **单元测试验证**（基线 `635` → 本次 `638`，净增 `3`）：
  - Codex 实测：`Ran 638 tests in 115.251s — OK (skipped=1)`；
  - Neon 独立定项复跑（`tests.test_production_storyboard_job` + `tests.test_storyboard_ux_improvements`）：`Ran 27 tests in 0.522s — OK`；
  - Neon 独立全量复跑（`unittest discover -s tests`）：`Ran 638 tests in 122.143s — OK (skipped=1)`（637 passed，1 项已批准退役 skip，0 failures）。
- **红线核查**：
  - 未触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json` 及 `拾璟数据/` 真实课节数据；
  - 未直接手改运行目录 `拾璟工作台/`。

## 3. 交付文件 SHA-256 校验清单（独立实算）

| 文件 | SHA-256 |
| --- | --- |
| `AGENTS.md` | `5867fac1adf8da9b45563a5cf5c396adecf98346342c5a71bfa307bfc38b3b7a` |
| `docs/HANDOFF.md` | `7551677ba74137e1254384fed5865c70eefd94d9c3bc4ae8eede02becf02f956` |
| `拾璟工作台/production_storyboard_images.py` | `714241626a94f3316542467c46e1636cbb694c2c9b37ff970117bf45d9a8c484` |
| `拾璟工作台/production_storyboard_job.py` | `615f05ea462b2fd5a9211f9b8ab1403138cf05f8b18761362e7c3b4c30d4723d` |
| `拾璟工作台/web/production.js` | `d269281673ed8d10f560e27f729755b505aa47db4679c2aab19c26aa94ecc067` |
| `拾璟工作台/web/production.html` | `7fa9f05e53aa2984bf3ef48c41c6a48afe0218081ed902c3d1c6e1bac7e7ede2` |
| `拾璟工作台/tests/test_production_storyboard_job.py` | `cf8acd28c37990433de8a7ca39594d80b246dc86ed500a6ff11ab02a70db59b3` |

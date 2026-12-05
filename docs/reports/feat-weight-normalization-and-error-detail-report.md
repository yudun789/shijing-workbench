# 字重规范化与校验原因透出：Codex 交付报告

## 依据与范围

- 分支：`feat/weight-normalization-and-error-detail`；基线 `main` @ `9acbe84`，全量 622 项（621 通过、1 项批准跳过）。
- 已读：资料空间《制作依据索引》、现行通用制作规则 v1（G01-01 至 G01-06）、V2 改造任务书（2026-11-24，SHA-256 `8b9964476743447b6c3b9c8bd88e51067fe0f157803356e7da8e5f69376069f0`）、V2 实施计划（SHA-256 `bbace6361c23323155b2f5e90f50fe9edae5a9b99caae0a2f769854776b0f71e`）、本仓库 `docs/HANDOFF.md`、`AGENTS.md` 与本小单已批准计划。无缺失依据；本小单不生成 Premiere 工程，无须实机核对。
- 额度预检：`scripts/check-codex-quota.py` 实测 5 小时剩余 **53.0%**，重置 **2026-12-05 14:05:53 PST**；每周剩余 **46.0%**，重置 **2026-12-11 00:01:21 PST**；结论可执行。来源日志：`C:\Users\admin\.codex\sessions\2026\12\05\rollout-2026-12-05T10-05-48-01a24762-2444-7621-b20b-f3bc7c156d1c.jsonl`，记录时间 `2026-12-05T18:06:24.482Z`。

## 改动与反测

- `checked_weight` 将标准 CSS 字重名和纯数字字符串转为 100–900 数字，再经原 `checked_number` 边界校验；`checked_layer` 使用该函数。`superbold`、空串、50、1000、布尔值仍报 `字重超出允许范围`。
- 分镜 `PLAN` 明示 `weight（100–900 数字，如 400/500/700）`。后端仅在 `unknown` 且原始对象是 `ValueError`、原因是长度不超过 120 的干净单行中文时附上具体原因；路径、traceback、异常类前缀和其他异常仍返回通用摘要。
- 前端对已落盘 `failure_guidance.code='unknown'` 的历史任务，先安全检查 `raw_error`，再展示干净的中文校验原因。直接调用反测覆盖 `字重超出允许范围`、`C:\secret\a.py 失败`、`RuntimeError: 字重超出允许范围` 和含 `Traceback` 的多行错误；只有第一项透出具体原因。`production.html` 已更新 JS 缓存修订号。
- 新增 4 个测试：`test_checked_weight_normalizes_css_names_and_numeric_strings`、`test_checked_weight_rejects_invalid_names_bounds_and_bool`、`test_plan_instruction_requires_numeric_weight`、`test_failure_guidance_exposes_only_clean_value_error_detail`。未修改既有断言。
- 全量单测：**626 项 = 622 + 4**，**625 通过、1 项既有批准跳过、0 失败**。`test_storyboard_ux_improvements.py` 全部通过。`node --check 拾璟工作台/web/production.js` 通过；`git -c core.whitespace=cr-at-eol diff --check` 零告警。

## 文件 SHA-256（按最终落盘字节实算）

| 修改文件 | SHA-256 |
| --- | --- |
| `拾璟工作台/production_layered_design.py` | `a0126d00ce1337907b9f3e143cb3590bf6a63c2e4f982fb2ff714e67822f3539` |
| `拾璟工作台/production_storyboard_job.py` | `c063f7de34b653548e4b87f6439f5a31afbf7e003cde338563a222ac11f63710` |
| `拾璟工作台/web/production.js` | `12808c4f127b012835934e8d857862b3614958499e4aab82f6fe68e19877a562` |
| `拾璟工作台/web/production.html` | `b67769db52e206226f1f1c96da608ddfcfa7ac158ee69e5697b33372f233e72f` |
| `拾璟工作台/tests/test_production_layered_design.py` | `a7ae0e4e1dff2b8ffe3ed93d68b5f6489832817e24f1b45e6bc6758e8f3f7072` |
| `拾璟工作台/tests/test_production_storyboard_job.py` | `4efa7a63789ea4aead1c7004efad5056cdfa3b054863edb9f0291d1c0b0ea7a0` |

改动保留在当前分支工作区，待 Neon 对照计划和 `git diff` 复审。未合并 `main`，未运行运行目录同步。

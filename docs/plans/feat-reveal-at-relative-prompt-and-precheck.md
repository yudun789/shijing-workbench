# 极简小单：明确 `reveal_at` 相对秒数语义并前移至生图前门禁校验

## 背景与根因
在 8-4 真课复跑中，Codex `gpt-6.2-sol` 全部 12 张配图均已正常生成并回收落盘，但在 `render_session` 阶段因 `本幕出场秒数超出允许范围` 阻断。核对实盘 `draft.json` 后发现：
1. `production_storyboard_job.py` 的 `PLAN` 提示词仅写 `必须显式填写 reveal_at（秒）`，未写明是**相对本幕起点 `start` 的秒数（从 `0` 开始）**，设计 Agent 按上下文 `start`/`words` 惯例将全课 16 幕所有 `reveal_at` 均填成了整课绝对秒数（如第 2 幕填 `12.133～29.6`）；
2. 生图前门禁 `check_before_images()` 未校验 `reveal_at` 合法性与区间，导致生完图后才在 `render_session` 阶段报不含幕号与相对秒数说明的笼统错误。

## 改动范围（严格限于以下 3 个文件 + 1 份报告）
1. `拾璟工作台/production_layered_design.py`
   - 新增公共校验函数 `checked_reveal_at(value, kind, start, end, scene_index=None)`：
     - 仅允许 `kind in ('image', 'text')`，否则仍报 `ValueError('只可为文字或配图指定本幕出场时间')`；
     - 校验 `type(value) in (int, float) and isfinite(value) and 0 <= value <= max(0, end - start - 1/30)`；
     - 越界或非数值时抛出清晰中文 `ValueError`（不含 ASCII `/`、`\`、`:` 以保证通过前后端 `clean_detail` 展示），包含具体幕号（若提供）、当前值（若为有限数值）、本幕允许区间（`0～{limit:.2f} 秒`）以及「须填写相对本幕起点的秒数而非整课绝对秒数」提示；
     - 返回 `round(value, 3)`。
   - 在 `build_scenes()` 原 `reveal_at` 校验位置（约 L984-L987）改用 `checked_reveal_at(raw['reveal_at'], layer['kind'], start, end, scene_index=index)`。
   - 不做静默自动将绝对秒数减去 `start` 的隐式换算（避免掩盖绝对秒数恰好小于幕长时的歧义误填）。
2. `拾璟工作台/production_storyboard_job.py`
   - 在 `PLAN` 提示词（L26）中**保留既有断言子串**（`未在口播中逐字出现的概括性分组小标题/标签`、`必须显式填写 reveal_at（秒）`、`不得晚于下方对应条目`），并在其后紧跟明确说明：
     `所有 reveal_at 均为相对本幕起点 start 的秒数（从 0 开始，范围 0 至本幕时长减 1 帧，禁止填写整课绝对秒数）。`
   - 在 `check_before_images(draft, locked, context, timing)` 中调用 `checked_reveal_at`，对每幕每层含 `reveal_at` 字段提前校验（使用该幕起止时间 `start` 与下一幕 `start` 或 `timing['duration']`，并传入 1-based `scene_index`），确保在 `attach_images()` 之前阻断并将带幕号和相对秒数说明的反馈写入 `storyboard-rejected.json`。
3. `拾璟工作台/tests/test_production_storyboard_job.py`
   - 不修改任何既有测试断言；
   - 新增单元测试覆盖：
     - `PLAN` 提示词明确说明 `reveal_at` 为相对本幕起点秒数、禁止整课绝对秒数；
     - `check_before_images()` 在生图前拦截越界 `reveal_at`（如第 2 幕填入整课绝对秒数 `29.6`）以及非 `text`/`image` 图层的 `reveal_at`，错误信息含幕号与相对秒数提示且通过 `storyboard_failure_guidance()` 干净展示（不被拦截为泛化兜底）；
     - 合法的相对秒数 `reveal_at` 通过 `check_before_images()` 与 `checked_reveal_at()`。
4. `docs/reports/feat-reveal-at-relative-prompt-and-precheck-report.md`
   - 交付与二方审查报告（含派发前额度快照、测试结果与 SHA-256 清单）。

## 验收标准
- `git -c core.whitespace=cr-at-eol diff --check` 退出码 `0`；
- 全量单元测试 `unittest discover -s tests` 通过，总数在基线 `638` 上净增，零失败，零篡改既有断言；
- 改动仅限计划内文件，严禁触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json`、`拾璟数据/` 及运行目录 `拾璟工作台/`。

# 极简小单：修正渐进出字终态图文比校验、补齐侧板与图文比提示词并回传逐幕阻断明细

## 背景与根因
8-4 真课复跑已跑通全课 16 幕构建、出字顺序校验与预览图渲染，进入 `storyboard-checks.json` 最终质检门禁后被 2 类问题阻断，核对源码后确认 3 处精准缺口：
1. `production_storyboard_p1.py` 的 `check_rendered()` 在分条渐进出字的每个中间 `reveal_at` 帧上都执行 `ratio_basis` / `ratio_range` 校验，用 `配图面积 ÷ 当前已出现正文面积` 去比对样片**终态**实测区间（如 `full/1 = [0.2297, 0.3715]`），导致 `t=0` 无正文误报 `ratio_basis`、出 1～2 条要点时误报 `ratio_range`；
2. `production_storyboard_job.py` 的 `PLAN` 提示词既未写明 `side` 侧板每幕最多 1 个 `role:body` 图层（导致 L04/L06/L13 触发 `side_copy`），也未写明图文比公式是 `配图面积之和 ÷ 正文外接框面积` 而非 `配图 ÷ 整屏画布`（导致 L07/L09/L11/L14 终态图文比 `0.505 > 0.3715`）；
3. `render_session()` 阻断时仅在 `storyboard-rejected.json` 写入首条错误和「见 `storyboard-checks.json`」，但设计 Agent 禁止读文件，重试时看不到其它阻断幕的完整明细。

## 改动范围（严格限于以下 4 个文件 + 1 份报告）
1. `拾璟工作台/production_storyboard_p1.py`
   - `measure_state(row, layers, planned, frame, issues, sid, *, check_ratio=True)` 新增默认 `check_ratio=True` 参数：始终计算并返回 `image_to_body`、`ratio_target`、`body_area` 等字段；仅在 `check_ratio=True` 时向 `issues` 写入 `ratio_basis` 与 `ratio_range` 阻断；
   - `check_rendered()` 遍历排序后的状态帧 `frames` 时，逐帧继续执行尺寸/网格/侧板条数/图数容量校验，但仅在**完整布局态**传入 `check_ratio=True`：
     - 本幕最后一帧（`i == len(frames) - 1`）；或
     - 下一状态帧属于 `mid_changes` 变化帧；或
     - 下一状态帧的可见教学配图集合（`{l['id'] for l in teaching_layers(...)}`）发生变化。
     中间纯正文渐进出字帧传入 `check_ratio=False`，不再误报。
2. `拾璟工作台/production_storyboard_job.py`
   - 在 `PLAN` 提示词中**完整保留所有既有测试断言子串**，并明确补充：
     - 图文比定义：`比例（image_to_body = 教学图面积之和 ÷ 同幕全部正文与标签外接框面积，不是配图占画布面积比）须在该项目版式计数的实测区间内`；
     - 侧板限制：`side 侧板每幕最多 1 个 role:body 图层（简短一组正文提示，多行可合并在同一 body 图层内，多条较长要点应拆幕或换用 full 全屏板）。`
   - 新增辅助函数 `rejection_feedback(exc, folder)`：当 `render_session()` 抛出 `ValueError` 且 `folder / 'storyboard-checks.json'` 存在 `status == 'blocked'` 与非空 `issues` 时，将按 `(scene, code, detail)` 去重后的逐幕阻断摘要（最多 20 条，含幕号/场景 ID、错误码、detail 与建议）拼入 `storyboard-rejected.json['feedback']`，保持对外抛出的 `ValueError` 文案简洁不变。
3. `拾璟工作台/tests/test_production_storyboard_p1.py` & `拾璟工作台/tests/test_production_storyboard_job.py`
   - 严禁修改任何既有测试断言；
   - 新增单元测试覆盖：
     - 渐进出字分镜（`t=0` 出图、后续分条出正文）在终态图文比合格时通过 `check_rendered()`（不因中间帧无正文或部分正文误报 `ratio_basis`/`ratio_range`），终态超区间或终态无正文仍正确阻断；
     - `PLAN` 提示词包含 `image_to_body` 公式与 `side` 侧板单 `body` 限制；
     - `render_session()` 阻断时 `storyboard-rejected.json['feedback']` 自动附带去重后的 `storyboard-checks.json` 逐幕明细。
4. `docs/reports/feat-storyboard-ratio-complete-state-and-feedback-report.md`
   - 交付与二方审查报告（由主控独立复核后归档）。

## 验收标准
- `git -c core.whitespace=cr-at-eol diff --check` 退出码 `0`；
- 全量单元测试 `unittest discover -s tests` 在基线 `648` 上净增且 `0` 失败、零篡改既有断言；
- 严禁触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json`、`拾璟数据/` 及运行目录 `拾璟工作台/`。

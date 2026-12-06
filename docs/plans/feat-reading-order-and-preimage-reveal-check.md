# 极简小单：修复同行阅读序排序、要求分条正文同填 `reveal_at` 并前移实际出字倒序校验

## 背景与根因
8-4 复跑中 16 幕均已填成相对 `reveal_at` 且 4 张生成配图 100% 命中缓存复用，但在 `render_session` 阶段报第 2 幕「实际出字倒序」。核对全课 16 幕实盘后确认两处连锁根因：
1. `production_layered_design.py` 中 `validate_spoken_order()` 与 `validate_effective_reveal_order()` 按裸 `(y, x)` 排序，无同行容差：当同行左侧标签/编号（如 `x=220, y=296, h=36, 0.3s`）与右侧正文（如 `x=496, y=292, h=60, 1.7s`）因垂直居中顶部相差 4～8px 时，右侧正文被误排到左侧标签之前并误报「上下倒序」（全课 7 幕 / 21 行受影响）。
2. `PLAN` 提示词仅要求给分组小标题/标签填 `reveal_at`，未要求给分条正文（`body`）同填 `reveal_at`，导致留空正文退回 `rule_execution.py` 的 2 字短词自动匹配，命中全幕最早无关出现点（或未命中回退 `0.0s`），造成全课 13 处「左标签晚于右侧正文」的实际出字倒序；且 `validate_effective_reveal_order()` 仅在 `render_session()` 运行，未前移到生图前门禁。

## 改动范围（严格限于以下 4 个文件 + 1 份报告）
1. `拾璟工作台/production_layered_design.py`
   - 新增公共阅读序辅助函数 `reading_order_text_layers(layers)`：
     - 先按 `(layer['y'], layer['x'])` 排序后按行聚类；
     - 某图层与已有行归为同一行的条件：与该行所有已有成员横向不重叠（双方都有数值 `w` 时满足 `a_right <= b_left + 16 or b_right <= a_left + 16`，缺 `w` 时满足 `a['x'] != b['x']`），且与该行锚点 `row[0]` 纵向对齐或重叠（`abs(b['y'] - a['y']) <= 24`，或双方都有正数值 `h` 且纵向重叠 `>= min(a_h, b_h) * 0.5`）；
     - 同行内按 `(layer['x'], layer['y'])` 从左到右排序，行间保持自上而下顺序。
   - `validate_spoken_order()` 与 `validate_effective_reveal_order()` 统一调用 `reading_order_text_layers()` 替代裸 `(layer['y'], layer['x'])` 排序；保留既有报错文案格式。
2. `拾璟工作台/production_storyboard_job.py`
   - 在 `PLAN` 提示词（L26）中**完整保留所有既有测试断言子串**，追加明确规则：
     `分条出现的正文（body）与对应标签（label）也须显式填写相对本幕起点的 reveal_at，按阅读顺序（同行从左到右、多行自上而下）单调不减（同行左侧标签与右侧正文可填相同或递增秒数），避免正文留空退回短词自动匹配导致提前出字或倒序。`
   - 在 `check_before_images(draft, locked, context, timing)` 中：
     - 收集轻量 `preview_scenes`（保留每层校验后的 `id/kind/role/text/x/y/w/h/source/decoration` 及通过校验的 `reveal_at`、以及有效的 `cue_with`）；
     - 在 `validate_spoken_order()` 之后立即调用 `validate_effective_reveal_order(preview_scenes, timing.get('words') or [])`，在 `attach_images()` 之前拦截实际出字倒序。
3. `拾璟工作台/tests/test_production_layered_design.py` & `拾璟工作台/tests/test_production_storyboard_job.py`
   - 严禁修改任何既有测试断言；
   - 新增单元测试覆盖：
     - 同行左侧标签（`y=296, h=36, reveal_at=0.3`）与右侧正文（`y=292, h=60`，高出 4px，出字 `1.7s`）同时通过 `validate_spoken_order()` 与 `validate_effective_reveal_order()`；
     - 同行左侧标签晚于右侧正文（如左 `9.0s`、右 `1.7s`）及同列真上下倒序仍被正确拦截；
     - `PLAN` 提示词明确要求分条 `body` 与 `label` 同填相对 `reveal_at`；
     - `check_before_images()` 结合 `timing['words']` 在生图前拦截实际出字倒序。
4. `docs/reports/feat-reading-order-and-preimage-reveal-check-report.md`
   - 交付与二方审查报告（由主控独立核验后归档）。

## 验收标准
- `git -c core.whitespace=cr-at-eol diff --check` 退出码 `0`；
- 全量单元测试 `unittest discover -s tests` 在基线 `642` 上净增且 `0` 失败、零篡改既有断言；
- 严禁触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json`、`拾璟数据/` 及运行目录 `拾璟工作台/`。

# 极简小单：包装实测中性化登记人名条、修正渲染校验误归类为缺样片并细化深底提示词

## 背景与根因
8-4 真课复跑中全课 16 幕已有 13 幕全部通过（含全部图文比、侧板、讲师头顶与跳帧覆盖校验），仅余 3 幕在 `visual_audit` 阶段暴露出两处通用程序 Bug 与 1 处深底色块质检提示：
1. `production_storyboard_visual.py` 的 `check_states()` 在构建纯包装渲染图时，仅将 `person` 与教学配图置为样片主色中性图（`neutral_picture`），未对强制叠加的课程专属/公共人名条图层（`source_role(source) in {'namebar', 'teacher_namebar'}` 或 `namebar_role == 'bar'`）做同样的中性化处理；导致所有带自定义人名条的课程开场与结尾幕都会被人名条自身配色拉高 `off_palette_share`（8.7% > 4.2%）与 `dark_share`，且设计 Agent 无法修改外部人名条像素。
2. `production_storyboard_job.py` 与 `web/production.js` 的失败指引分类中，`渲染包装偏离同类样片的实读配色。逐点记录见 storyboard-checks.json` 因包含「样片」二字，落入 `sample_missing` 分支，在界面误提示「项目样片或模板依据需要补齐，请检查两层模板库」，掩盖了真实的渲染包装校验原因。
3. 第 3 幕因并列 6 个深蓝实底标签（`#1C4B8C`）导致深底占比 3.94% > 3.08%，在 `PLAN` 中补充通用约束，避免多标签页面批量使用深色实底。

## 改动范围（严格限于以下 6 个文件 + 1 份报告）
1. `拾璟工作台/production_storyboard_visual.py`
   - 在 `check_states()`（L164、L195）导入 `source_role`，当图层满足 `layer['kind'] == 'person' or layer['id'] in actual_teaching or source_role(layer.get('source')) in {'namebar', 'teacher_namebar'} or layer.get('namebar_role') == 'bar'` 时，统一调用 `neutral_picture(layer['path'], profile['palette'][0], root)`（保留真实 Alpha 通道与遮挡关系，避免不可改像素的登记人名条污染包装配色与深底统计）。
2. `拾璟工作台/production_storyboard_job.py`
   - `PLAN`（L27）保留既有文字并在「勿用大面积深色替代」后补充：`（多个并列标签或卡片避免批量填充深色实底，以免渲染深底占比超标）`。
   - `storyboard_failure_guidance()`（L59）扩展前端直透校验匹配正则为：`r'第\s*\d+\s*幕|实际出字倒序|出场顺序|reveal_at|storyboard-checks\.json|渲染包装|讲师头顶|图文比|侧板应使用'`，确保渲染质检阻断优先透出真实校验原因，不再被后续 `样片` 关键词误判为 `sample_missing`（不安全路径/Traceback 仍由 `clean_detail` 拦截）。
3. `拾璟工作台/web/production.js` & `拾璟工作台/web/production.html`
   - `storyboardFailureGuidance(job)`（L34）同步扩展相同匹配正则，位于 `saved` 之前以自动纠正历史已被存成 `sample_missing` 的渲染质检任务展示，同时维持对不安全路径/Traceback 的拦截；
   - `production.html` 递增脚本版本至 `/production.js?rev=11-visual-audit-guidance`。
4. `拾璟工作台/tests/test_production_storyboard_visual.py` & `拾璟工作台/tests/test_production_storyboard_job.py`
   - 严禁修改任何既有测试断言；
   - 新增单元测试覆盖：
     - `check_states()` 对 `teacher_namebar` / `namebar` 图层执行中性化处理（高饱和异色人名条不再触发 `skin_palette` / `skin_dark_area` 误报），而 Agent 自绘异色/深色 `rect` 包装仍被严格拦截；
     - `storyboard_failure_guidance()` 与前端 `storyboardFailureGuidance()` 对 `渲染包装偏离同类样片的实读配色。逐点记录见 storyboard-checks.json`（含历史 `saved.code === 'sample_missing'`）正确归类透出真实原因、不误报 `sample_missing`，且含路径/Traceback 时仍被脱敏；
     - 真正的缺样片错误（如 `缺少项目样片，请先补齐`）仍归类为 `sample_missing`。
5. `docs/reports/feat-visual-audit-namebar-neutral-and-guidance-report.md`
   - 交付与二方审查报告（由主控独立复核后归档）。

## 验收标准
- `git -c core.whitespace=cr-at-eol diff --check` 退出码 `0`；
- `node --check 拾璟工作台/web/production.js` 退出码 `0`；
- 全量单元测试 `unittest discover -s tests` 在基线 `657` 上净增且 `0` 失败、零篡改既有断言；
- 严禁触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json`、`拾璟数据/` 及运行目录 `拾璟工作台/`。

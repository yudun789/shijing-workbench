# 极简小单：修复无框讲师悬空截断校验与排版口径、约束同课生图画风统一并修正审核打回误归类

## 背景与根因
8-4 真课复跑已 0 阻断通过 `storyboard-checks.json`（`status: passed, issues: 0`）并进入最终 AI 视觉审核（`storyboard_review`），被审核 Agent 退改并暴露出 3 处对所有课节均通用的系统级根因：
1. **无出镜框讲师悬空截断（通用根因）**：绿幕讲师抠像 PNG 均为 `1920×1080`（16:9，半身讲师底边贴齐 `y=1079`），渲染采用 `preserveAspectRatio="xMidYMid meet"`（`contain`）；`PLAN` 未说明该机制导致设计 Agent 按直觉填窄竖框（如 `720×1020`），讲师被缩至 `37.5%` 并悬空 300px 截断，且 `production_storyboard_visual.py` 的 `measure_head()` 只检查头顶留白未拦截半身底边悬空。
2. **同课多图风格割裂（通用根因）**：`PLAN` 未要求同课全部 `origin:generated` 配图的 `composition` 保持完全一致的画风、渲染媒介与底色描述，导致同课多图各自写不同风格词（三维渲染与纯白底二维扁平混用）被视觉审核打回。
3. **审核打回被误归类为缺样片（通用根因）**：`execute()` 抛出的 `设计 Agent 打回本版，按审核意见退改重算：...` 通常超过 240 字且含 `S04/S05` 类斜杠，未通过 `clean_detail`，在 `storyboard_failure_guidance()` 与前端 `storyboardFailureGuidance()` 中因含「样片」二字落入 `sample_missing` 分支，界面误提示「前往两层模板库」。

## 改动范围（严格限于以下 6 个文件 + 1 份报告）
1. `拾璟工作台/production_storyboard_visual.py`
   - 新增辅助函数 `silhouette_bottom(path)`（沿用 `crown_box()` 的 `alpha >= 160` 与连续 3 行实体轮廓判定，返回最末实体行号或 `None`）；
   - 在 `measure_head(layer, rendered)` 中，针对无出镜框（`not layer.get('frame')`）的讲师图层：当源前景底边已触底（`raw_bottom >= source_info['size'][1] - 2`）且渲染后前景底边悬空超过 20px（`actual_bottom < 1080 - 20`）时，返回 `status='floating'`、附带 `source_bottom`/`rendered_bottom` 及清晰中文原因 `'无出镜框的半身讲师底边悬空截断，请保持宽屏比例并将讲师图层贴齐画布底边'`（不含 ASCII `/`、`\`、`:`）。
2. `拾璟工作台/production_storyboard_job.py`
   - `PLAN`（L22、L25）完整保留所有既有测试断言子串，新增两条通用规范：
     - 同课生成图风格统一（L22）：`同课所有 origin:generated 配图的 composition 必须使用完全一致的画风、渲染媒介、底色与光照描述（例如全部统一为洁净浅色底三维工程渲染，或全部统一为扁平矢量图解），严禁同课内混用三维渲染与纯白底扁平图导致跨图风格割裂。`
     - 无框讲师 16:9 贴底规范（L25）：`kind:person 未加出镜框（frame）时底层素材为 1920×1080 全幅抠像并按 contain 缩放，严禁填窄竖框（如 720×1020 会导致人物缩小并悬空截断）；侧板右置讲师须保持 16:9 比例并贴齐画布底边（y+h=1080，如 x:500..620, y:0, w:1920, h:1080，允许 x+w 超出 1920 仅将透明留白移出画外），使人物比例和底边衔接与同类样片一致。`
   - `storyboard_failure_guidance()`：
     - 优先识别以 `设计 Agent 打回本版` 开头的审核退改报错（在 `sample_missing` 之前）：对不安全内容（`Traceback`、异常类名 `Error:`/`Exception:`、反斜杠或 Windows 盘符路径、Unix 系统路径或代码文件后缀、控制字符）做严格拦截并回退为安全通用提示；安全内容允许 `S03/S08` 这类普通斜杠，截断至 200 字内并归类为 `code='review_rejected'`、`summary=f'设计审核退改：{brief}。请点「继续」按审核意见自动重算。'`、`action_target='design' if has_existing_design else 'cuts'`；
     - 渲染校验直透正则补充 `讲师底边|悬空截断`。
3. `拾璟工作台/web/production.js` & `拾璟工作台/web/production.html`
   - `storyboardFailureGuidance(job)` 同步实现 `review_rejected` 优先识别（位于通用 `/` 拦截与 `saved` 之前，自动纠偏历史已被存为 `sample_missing` 的审核打回任务，同时严格拦截 Traceback/路径/异常类名/控制字符），并同步补充 `讲师底边|悬空截断`；
   - `production.html` 递增脚本版本至 `/production.js?rev=12-review-rejected-guidance`。
4. `拾璟工作台/tests/test_production_storyboard_visual.py` & `拾璟工作台/tests/test_production_storyboard_job.py`
   - 严禁修改任何既有测试断言；
   - 新增单元测试覆盖：
     - 半身触底源前景在无框窄竖框渲染后底边悬空被 `measure_head()` 拦截为 `floating`，贴底宽屏渲染正常 `passed`，非触底全身主体不误报；
     - `PLAN` 提示词包含无框 16:9 贴底讲师规范与同课生图画风一致规范；
     - 后端 `storyboard_failure_guidance()` 与前端 `storyboardFailureGuidance()` 正确归类长文本含 `S04/S05` 斜杠的 `设计 Agent 打回本版` 为 `review_rejected`（含历史 `saved.code === 'sample_missing'` 纠偏），且对含路径/Traceback 的不安全审核文本做安全脱敏。
5. `docs/reports/feat-presenter-bottom-anchor-style-and-review-guidance-report.md`
   - 交付与二方审查报告（由主控独立复核后归档）。

## 验收标准
- `git -c core.whitespace=cr-at-eol diff --check` 与 `node --check 拾璟工作台/web/production.js` 退出码均为 `0`；
- 全量单元测试 `unittest discover -s tests` 在基线 `663` 上净增且 `0` 失败、零篡改既有断言；
- 严禁触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json`、`拾璟数据/` 及运行目录 `拾璟工作台/`。

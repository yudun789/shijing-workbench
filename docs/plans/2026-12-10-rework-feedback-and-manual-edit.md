# 设计稿退改反馈合并、退改解锁与人工手动微调计划（2026-12-10）

## 问题与通用根因

1. **退改重算点击「继续」原地打转**：
   - 根因：`production_storyboard_job.py` 的 `plan_proposal()` 使用 `job['options'].get('feedback') or (previous or {}).get('feedback')`。退改任务自带非空的用户 `options['feedback']`，导致上轮校验或视觉审核写入 `storyboard-rejected.json` 的退改意见被 `or` 短路吞掉，后续点「继续」永远收不到审核打回细节；单幕退改重试时亦未携带 `storyboard-rejected.json` 的反馈。
2. **退改任务卡住或取消后整课永久锁死，无法逐幕通过或确认整课**：
   - 根因：`rework_storyboard` 写入 `lesson['storyboard_rework']` 后，会禁用所有画面的「通过当前画面」和「确认整课设计稿」，并阻断 `require_current()`；而 `production_service.py` 取消任务（`action='job', operation='cancel'`）只改任务状态为 `cancelled`，从未清理 `lesson['storyboard_rework']`，设计稿审核页也缺少取消退改入口。
3. **设计稿审核页无法对新版分镜（`storyboard_p1`）手动调节**：
   - 根因：
     1. 前端 `web/production_layers.js` 在 `scene()?.plan.storyboard_p1` 时切到只读静态图的 `storyboardWorkspace(s)`，未复用可拖拽 SVG 画布和图层属性面板；图片替换仅限 `ppt:*`/`figure`，不支持替换 `illustration:*` 配图或上传新图。
     2. 后端 `production_service.py` 硬拦截了 `storyboard_p1` 的 `edit_layer`/`undo`/`restore_history`。
     3. 后端 `production_storyboard_job.py` 的 `require_current()` 校验 `receipt['design_signature'] == current_design_signature(lesson)`；允许人工微调后需同步更新 `storyboard_review` 的人工修订回执与签名，同时保持磁盘证据、素材指纹和 `library_digest` 的防篡改门禁不变。

## 通用修复范围（零课节特判）

### 1. 合并退改反馈（`拾璟工作台/production_storyboard_job.py`）
- 新增 `combined_feedback(user_feedback, prior_feedback)`：当人工退改意见与上轮校验/视觉审核退改意见同时存在且不同时，合并两段信息传给 `plan_proposal()`；仅有一项时原样返回。
- `execute()` 在 `rejected.is_file()` 时：整课继续沿用 `prior = {**read(rejected), 'folder': folder}`；单幕退改（`target is not None`）时把 `rejected` 的 `feedback` 透传给 `plan_proposal()`，不覆写单幕基线 `plan`/`draft`。
- `check_before_images` / `render_session` 失败时，单幕退改同样保留可复用的失败 `feedback` 供重试读取。

### 2. 取消退改清理锁定状态（`拾璟工作台/production_service.py`、`拾璟工作台/web/production_layers.js`、`拾璟工作台/web/production_workbench.js`）
- `production_service.py`：
  - `action='job'` 执行 `operation='cancel'` 时，若该任务是 `storyboard` 且对应课节的 `storyboard_rework.job_id == job['id']`，同步清除 `lesson['storyboard_rework']` 并保存项目。
  - 新增 `action='cancel_storyboard_rework'`：将当前课节关联的退改任务（若存在且未终态）标为 `cancelled`，并清除 `lesson['storyboard_rework']`，确保即使任务文件已取消或缺失也能解除锁定。
- 前端：在 `storyboardCourseTools(l)`（总览页）和 `storyboardWorkspace(s)`（逐幕页）当存在 `storyboard_rework` 时提供「取消本次退改」按钮，调用 `cancel_storyboard_rework` 恢复当前版本的可审核/可微调状态。

### 3. 开启 `storyboard_p1` 人工手动微调与配图替换（`拾璟工作台/production_service.py`、`拾璟工作台/production_layered_design.py`、`拾璟工作台/app.py`、`拾璟工作台/web/production_layers.js`、`拾璟工作台/web/production_layers.css`、`拾璟工作台/web/production.html`）
- `production_layered_design.py`：
  - 新增 `is_packaging_source(source)`（识别 `background`/`full`/`side`/`namebar`/`teacher_namebar` 及其带冒号变体）和 `sync_storyboard_manual_edit(lesson, scene, label)`（同步更新 `storyboard_review['design_signature']` 并记录 `manual_edits` 计数与时间戳，不触碰 `manifest`/`plan`/`draft`/`visual`/`rendered_preview` 磁盘证据）。
  - 扩展 `replacements(lesson)`：汇总本课 `media_library` 静图、`manual_layer_images` 手动上传配图、以及本课分镜中已有非包装内容图（含 `ppt:*`、`illustration:*`、`library:*`、`figure` 等，校验文件存在）。
- `production_service.py` & `app.py`：
  - 移除 `production_service.py` 对 `storyboard_p1` 场景 `edit_layer`/`undo`/`restore_history` 的硬拦截；改为在存在未取消的 `lesson['storyboard_rework']` 时拒绝手动修改并提示先取消退改或等待新版回传。
  - 在 `edit_layer`、`undo`、`restore_history` 完成后调用 `sync_storyboard_manual_edit(l, s, ...)`，确保人工调整后可通过当前画面、确认整课设计稿并进入 Premiere 制作。
  - 新增 `POST /api/production-layer-image` 与 `production_service.upload_layer_image(...)`：接收 `application/octet-stream`（上限 20MB），校验扩展名、Pillow 图像合法性与像素上限（`<= 1920*1080*8`），写入 `store.folder(pid)/manual-layer-images/<lid>/<uid><ext>`，登记到 `lesson['manual_layer_images']`（不修改 `lesson['assets']['library']`，避免触发 `library_digest` 失效），立即应用到目标非包装图片图层并调用 `sync_storyboard_manual_edit`。
- 前端 `web/production_layers.js` / `web/production_layers.css` / `web/production.html`：
  - 升级 `storyboardWorkspace(s)`：将静态预览图替换为可交互 SVG 画布 `#layered-canvas`（支持直接点击选中与拖拽移动任意图层，含文字、配图、人名条、装饰和讲师），并在右侧面板集成图层选择器 `#layer-picker`、属性编辑表单 `#layer-fields`（坐标、尺寸、文字/字号/对齐/颜色、出场时间、出镜框、配图替换下拉与「上传本地图片替换」按钮）、`#layer-undo`，同时完整保留「通过当前画面」「退改这张画面」「取消本次退改」以及折叠的「版式和配图依据」「配图视觉复核」「粗剪跳帧核对」与修改历史面板。
  - `layerName(layer)` 按冒号前缀识别底板/包装名称；内容图判断改为 `!isPackagingSource(l.source)`，覆盖 `illustration:*`、`ppt:*`、`figure` 等。
  - 存在 `storyboard_rework` 或场景已锁定时禁用编辑控件和拖拽。
  - 递增 `web/production.html` 对应 JS/CSS 的 `?rev=` 版本参数。

## 验收与回归测试
- `tests/test_production_storyboard_job.py`：覆盖 `combined_feedback` 与退改重试同时携带用户意见和上轮审核意见（整课 + 单幕）、取消退改清理 `storyboard_rework` 并解锁审核。
- `tests/test_production_layered_design.py`：覆盖 `storyboard_p1` 手动 `edit_layer`/`undo`/`restore_history`/`upload_layer_image`、`replacements()` 收录 `illustration:*` 与手动上传图且不破坏 `library_digest`、手动调整后 `require_current` / `approve_scene` / `approve_design` 通过、外部篡改预览或配图文件仍被 `require_current` 拦截、存在 `storyboard_rework` 时禁止手动修改。
- 全量回归 `unittest discover -s tests` 全部通过，`node --check` 检查全部改动 JS 无语法错误。

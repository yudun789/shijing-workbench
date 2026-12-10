# 交付与二方审查报告：退改反馈合并、退改解锁与新版分镜手动微调（2026-12-10）

- **计划文档**：[2026-12-10-rework-feedback-and-manual-edit.md](../plans/2026-12-10-rework-feedback-and-manual-edit.md)
- **分支**：`feat/rework-feedback-and-manual-edit`（由 Codex 独立实现并修复二方审查问题，Neon 执行完整 diff 审查、独立回归与合并发布）
- **通用性审查结论**：零课节特判、零 8-4 硬编码，未触碰 `v1.json`、`native-*.xml.gz`、`skeletons.json` 及运行目录/数据目录。

## 二方审查发现与闭环

首轮 Codex 实现完成后的全量 diff 审查发现 3 处问题，已派第二轮 Codex 修补并通过复查：
1. `web/production_workbench.js`：`[data-cancel-storyboard-rework]` 事件绑定初版错放在 `filter()` 内部，导致总览页初次渲染及逐幕详情页点击无响应；已移至 `workbenchMount()` 顶层绑定，覆盖总览与逐幕双视图。
2. `production_service.py` & `production_layered_design.py`：`upload_layer_image()` 补充 `with using_project_font(project):` 保证重绘预览加载项目字体；`manage_job()` 取消任务改为先写任务状态再通过 `store.mutate` 原子清理 `storyboard_rework`；`patched_layers()` 统一拦截包装图层的 `image_path` 替换。
3. `web/production_layers.js` & `tests/test_production_layered_design.py`：上传完成 `finally` 重置 `fileInput.value = ''`；补全 `edit_layer` 拒绝替换包装图层的单元测试断言。

## 独立验证记录

- `git -c core.whitespace=cr-at-eol diff --check`：通过（0 告警）。
- `node --check web/production_workbench.js` 与 `node --check web/production_layers.js`：通过。
- 全量单元测试：`python -m unittest discover -s tests` → **Ran 676 tests in 125.256s, OK (skipped=1)**（基线 671，新增 5 项测试覆盖退改反馈合并、取消退改解锁、新版分镜手动微调、本地上传替换与文件证据防篡改）。

## 交付文件 SHA-256

- `89E7B9F484FE888D16886E79CE9EA6462AF4BE3D088F4DD13C820F819E001144`  `拾璟工作台/app.py`
- `878440806677ECF799B244481B352AA4CD733FA2BAC638203DEF141E27779CD1`  `拾璟工作台/production_layered_design.py`
- `55BFB87348BA6C1EFF65B323FE812DF66FA1012895239D2B734754A1A30C381B`  `拾璟工作台/production_service.py`
- `85D4F0F0F4A75A7058CD1CD381D41C0398EC41011E4EF89F4124AA16A9790117`  `拾璟工作台/production_storyboard_job.py`
- `E9C69A1236611BFF4ACF98FC38652DEEFE57F6F697DB5235831B63CD83D4FA24`  `拾璟工作台/tests/test_production_layered_design.py`
- `597DE93FC7D7FA4492E1CF71704D189B5EDA59FDAC25C910322CA591B0D31BC2`  `拾璟工作台/tests/test_production_storyboard_job.py`
- `5F6EB3E3607DB6B6C4ABAAE51188B6BDEE14DF7AB1C72646B7CF467B46A028D9`  `拾璟工作台/web/production.html`
- `3F0430DF887C49EB0151EA63EE49F4DFC26254E87D49C26E4F53C51D7B123D8A`  `拾璟工作台/web/production_layers.css`
- `DA51EB5A4C302BB2FDB87E7252E4787F53A45A06FD0948E288142D3CC601FD43`  `拾璟工作台/web/production_layers.js`
- `1D5FCB334D9476453124DAD620E399F78FB07878292DDC3FF41177716D997F3C`  `拾璟工作台/web/production_workbench.js`

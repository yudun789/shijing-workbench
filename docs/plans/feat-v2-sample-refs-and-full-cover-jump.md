# 极简小单：打通 V2 模板库样片参考帧并补齐全屏切出跳帧覆盖判定

## 背景与根因
8-4 真课复跑已全部通过 16 幕分镜构建、出字顺序、4 张新配图终态图文比、侧板正文与讲师头顶留白校验，仅在渲染门禁最后一步因两处纯程序 Bug 阻断：
1. `production_layered_design.py` 的 `prepare()` 组装 `context['sample_frames']` 时只读了旧版 V1 `current(project)`（在 V2 项目中为空），未读两层模板库 `_工作台库/library.json` 与 `evidence/<sample_id>/input-evidence.json` 中已标好 `mode`（`side`/`full`/`opening`/`ending`）的真实样片帧，导致回退 `extract_sample_frames()` 产出无 `mode` 的 32 张裸截图，进而在 `production_storyboard_visual.py` 中 100% 触发 `skin_reference`（`该版式缺可复核的同类皮肤参考帧`）。
2. `production_storyboard_p1.py` 的 `check_rendered()` 在判定已确认跳帧覆盖时只写了 `if full_cover(after):`，漏判了 `full_cover(before)`（如第 15 幕全屏图文在第 `12699` 帧切回第 16 幕结尾讲师画面时，切点前已被全屏完全覆盖，前后两段讲师画面并未直接相接）。

## 改动范围（严格限于以下 4 个文件 + 1 份报告）
1. `拾璟工作台/production_layered_design.py`
   - 新增辅助函数 `library_sample_frames(store, project)`：
     - 当 `store` 可用时读取 `project_library(store, project['id'])` 的 `samples`；
     - 对每个 `sample_id, sample` 读取 `evidence_folder(store, project['id'], sample_id) / 'input-evidence.json'`（若存在且可解析），建立 `sha256 -> path`（仅保留磁盘存在的真实文件），同时可用 `sample.get('style_evidence')` 的 `frame` 文件名在 `evidence_folder` 下作为兜底路径；
     - 按 `sample.get('observations', [])` 顺序输出 `[{'mode': obs['mode'], 'second': obs.get('second', 0), 'path': str(path)} ...]`（要求 `obs.get('mode')` 为非空字符串且对应文件存在）。
   - 在 `prepare()`（L405-L414）中：当 V1 `current(project)` 的 `frames` 为空时，优先调用 `library_sample_frames(store, project)`；若二者皆为空，再回退 `extract_sample_frames()`。
2. `拾璟工作台/production_storyboard_p1.py`
   - 在 `check_rendered()`（L607）将 `if full_cover(after):` 改为 `if full_cover(before) or full_cover(after):`，使「由全屏切出至讲师/侧板」在分镜切点处记为 `scene_switch`（非分镜切点记 `full_screen_cover`），前后均非全屏时仍严格按原逻辑校验 `rendered_mid_change` / `reasoned_exception` / `uncovered_jump`。
3. `拾璟工作台/tests/test_production_layered_design.py` & `拾璟工作台/tests/test_production_storyboard_p1.py`
   - 严禁修改任何既有测试断言；
   - 新增单元测试覆盖：
     - V2 项目无旧版 `sample_rules` 但 `_工作台库/library.json` + `evidence/<sample_id>/input-evidence.json` 含带 `mode` 的样片观测时，`library_sample_frames()` / `prepare()` 正确产出带 `mode`（`side`/`full` 等）的 `sample_frames` 并通过 `production_storyboard_visual.check_states` 找到同类皮肤参考帧；V2 无观测时仍正确回退 `extract_sample_frames()`；
     - 确认跳帧位于「前幕 `full` 全屏 → 后幕 `side`/`presenter`」分镜切点时，`check_rendered()` 判定为 `scene_switch` 放行；前后均非全屏且无例外时仍报 `uncovered_jump`。
4. `docs/reports/feat-v2-sample-refs-and-full-cover-jump-report.md`
   - 交付与二方审查报告（由主控独立复核后归档）。

## 验收标准
- `git -c core.whitespace=cr-at-eol diff --check` 退出码 `0`；
- 全量单元测试 `unittest discover -s tests` 在基线 `652` 上净增且 `0` 失败、零篡改既有断言；
- 严禁触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json`、`拾璟数据/` 及运行目录 `拾璟工作台/`。

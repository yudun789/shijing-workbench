# 极简小单：禁止生图自绘顶栏底条与错标中文，并在视觉审核打回时回传逐图逐幕明细

## 背景与根因
8-4 真课复跑已连续 0 阻断通过 `storyboard-checks.json`（`status: passed, issues: 0`），全部 16 幕版式与 5 幕贴底讲师站位获视觉审核认可，但在最终视觉审核（`storyboard_review`）中暴露出两处对所有多图课节均通用的根因：
1. **AI 生图自绘顶栏/底条与大段中文误标（通用根因）**：`PLAN` 与 `production_storyboard_images.py` 的 `generate()` 封装提示均未禁止独立 `--ephemeral` 生图会话自绘顶部标题栏、底部边条/总结条与复杂中文因果公式，导致同课多图各自发明不同顶栏/底条造成跨图不一致，并在图内编造错误因果箭头或错指结构。
2. **视觉审核打回丢弃逐图与逐幕明细（通用根因）**：`production_storyboard_job.py` 的 `execute()` 在视觉审核未通过时，只将摘要 `note` 写入 `storyboard-rejected.json['feedback']`，丢弃了 `design_issues`、`visual['items']`（各图通过/打回状态及具体画面问题）与未通过的 `sample_review` 记录，导致重试时规划 Agent 缺乏完整逐图逐幕依据。

## 改动范围（严格限于以下 3 个文件 + 1 份报告）
1. `拾璟工作台/production_storyboard_images.py`
   - 在 `generate()` 的封装提示（`prompt = (...) + item['prompt']`，不改动 `image_prompt()` 三行结构与 `item['prompt_sha256']`）中补充通用画质底线：
     `构图底线：只画干净的教学主体插画或示意图，严禁自绘顶部标题栏、底部总结条、装饰边框或大段中文说明；若提示词要求简短部位标注，须严格忠于提示词，严禁自行编造未提及的因果箭头、对比结论或数值。`
2. `拾璟工作台/production_storyboard_job.py`
   - 在 `PLAN`（L23）中完整保留所有既有测试断言子串，并补充：
     `generated 配图只画干净的教学主体与必要简短部位名，禁止在图内自绘顶部标题栏、底部边条、装饰外框或大段中文句子与因果公式（完整文字解释与数据放旁边的可编辑正文层，避免各图各自画出不同顶栏底条或编造错误箭头/多车型混指）。`
   - 新增辅助函数 `review_rejection_feedback(note, issues, visual, review)`，在 `execute()` 审核打回写入 `storyboard-rejected.json['feedback']` 时，保留摘要 `note` 并附带：
     - `待改清单`（去重后的 `design_issues`，最多 10 条）；
     - `逐图审核明细`（遍历 `visual['items']`，标明 `image_id`、关联 `scene_ids`、通过可复用或打回须重改、及具体 `note`）；
     - `未通过分镜`（遍历 `review['sample_review']` 中 `approved is False` 的条目，标明 `scene_id` 与 `note`）。
     对外抛出的 `ValueError('设计 Agent 打回本版，按审核意见退改重算：' + note)` 保持简洁不变。
3. `拾璟工作台/tests/test_production_storyboard_job.py`
   - 严禁修改任何既有测试断言；
   - 新增单元测试覆盖：
     - `PLAN` 提示词明确禁止生图自绘顶栏/底条/大段中文因果公式；
     - `generate()` 将画质底线写入 `完整提示词.txt` 且不改动 `item['prompt_sha256']`；
     - `review_rejection_feedback()` 与 `execute()` 审核打回时将 `note`、`design_issues`、`visual['items']` 与未通过 `sample_review` 写入 `storyboard-rejected.json['feedback']`，同时对外抛出的 `ValueError` 保持以 `设计 Agent 打回本版，按审核意见退改重算：` 开头且不膨胀。
4. `docs/reports/feat-clean-generated-images-and-review-detail-feedback-report.md`
   - 交付与二方审查报告（由主控独立复核后归档）。

## 验收标准
- `git -c core.whitespace=cr-at-eol diff --check` 退出码 `0`；
- 全量单元测试 `unittest discover -s tests` 在基线 `667` 上净增且 `0` 失败、零篡改既有断言；
- 严禁触碰 `v1.json`、4 份 Premiere XML 母版、`skeletons.json`、`拾璟数据/` 及运行目录 `拾璟工作台/`。

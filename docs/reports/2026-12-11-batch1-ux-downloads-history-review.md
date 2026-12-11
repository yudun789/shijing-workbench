# 交付与二方审查报告（第一批）：粗剪批量删减、Adobe 风格图层对齐、规范下载名与历史工程可访问（2026-12-11）

- **计划文档**：[2026-12-11-six-ux-and-premiere-upgrades.md](../plans/2026-12-11-six-ux-and-premiere-upgrades.md)
- **分支**：`feat/ux-cuts-align-download-history`（Codex 实现，Neon 完整 diff 审查与独立全量回归）
- **通用性结论**：零课节特判，未触碰红线文件或运行目录。

## 改动汇总
1. **需求 1（粗剪多段暂存与一次性删减）**：`production_service.py` 的 `add_manual_cut` 支持 `ranges` 批量列表单次原子入库并仅触发一次重合成；`web/production.js`、`web/production_agent_workflow.js`、`web/production_agent_workflow.css` 新增「加入待删清单」、时间轴红色高亮、单条移除/清空与「一次性删剪（N 段）」。
2. **需求 2（精修页文本对齐 + Adobe 风格多选图层对齐）**：`production_layered_design.py`、`production_service.py` 扩展 `edit_layer` 支持批量 `operations`（单步撤销并同步 `storyboard_review` 签名）；`web/production_layers.js`、`web/production_layers.css` 新增画布 `Shift/Ctrl/Cmd` 多选与多选联动拖拽、面板多选清单/全选文字，以及文字左/中/右对齐图标栏与 8 项图层对齐/等距分布图标栏。
3. **需求 3（规范下载文件名）**：`app.py` 支持 `?download=` 与 `.prproj` 默认 RFC 5987 `Content-Disposition` 附件头；`production_service.py` 放行 `.json` 工程回读报告；`web/production.js` 按 `{课节名}_v{版本号}.{ext}` 生成下载名。
4. **需求 6（修改设计稿后仍可查看和下载历史 PR 工程）**：`production_workflow.py` 在存在有效历史 Premiere 产物时保持 `steps['output']['open'] = True`；`web/production.js` 按版本倒序展示全部版本并标注当前/历史状态，同时预接 `a.movie` 成片预览与下载。

## 独立验证
- `git -c core.whitespace=cr-at-eol diff --check`：通过（0 告警）。
- `node --check`（`production.js`、`production_agent_workflow.js`、`production_layers.js`）：全部通过。
- 全量单元测试：`python -m unittest discover -s tests` → **Ran 684 tests in 128.450s, OK (skipped=1)**（新增 4 项测试）。

## 交付文件 SHA-256
- `4B5B17B5F68961E591C013EC4AEF1E4092D601D02A4CEDD3FAA9AACB67E91251`  `拾璟工作台/app.py`
- `B6E9EC36AE7A4FF2C21F7169E95E96CBC4E198F434E207B2700EDB20A48021BB`  `拾璟工作台/production_layered_design.py`
- `1384943AFC4219E31A5658FE8CDF2912DF32E6EBCB4D503E2D90222786AC7A43`  `拾璟工作台/production_service.py`
- `F4754BF221BFB35E08896D2A88D272129145C6ACD90E40361AEBB6A224CAC904`  `拾璟工作台/production_workflow.py`
- `83D5B48C232F5264A62A6FA14ED5214A754A7F075B186D3C779A054574955906`  `拾璟工作台/tests/test_production_layered_design.py`
- `4F2D242DB3642B365B58420C8567818F53F5936055D67E60F2CE696609E7CAFB`  `拾璟工作台/tests/test_production_workflow.py`
- `2974FFE65E30F494A62C3A4981EDE2E7588F0D4F942A33EAE0A1299E1CCE740F`  `拾璟工作台/web/production.html`
- `42443656FEEA91FF23D6BB5450F0DD95CE36657615893E6F5EEE325884F8B9E1`  `拾璟工作台/web/production.js`
- `E1DBC2DBB7D0869A655B7DAF1F5F79D1AA97BC13DF3E14318AF6791D4676DCD6`  `拾璟工作台/web/production_agent_workflow.css`
- `3ABC13C8BFF5D4F892A3E6FF636F8F5BB6E944F3E284ADF96D37EB4DD0283F33`  `拾璟工作台/web/production_agent_workflow.js`
- `FA835385EA653C6E16845BB399D3B454B7A8512762E66C6A7DEDD8E401264DB5`  `拾璟工作台/web/production_layers.css`
- `8138B68CDE667C0CBE0EC5493E254820F54E50CC4906C2B7725155D9FF910259`  `拾璟工作台/web/production_layers.js`

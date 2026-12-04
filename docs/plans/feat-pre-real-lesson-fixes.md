# 实施计划：真课前 3 项定向修改（人名条规则 · 字体解析规则 · 正侧机位 `.MXF`）

> 状态：**Harris 已于 2026-12-04 明确确认本计划及三项细节，授权在干净分支 `feat/pre-real-lesson-fixes` 派发 Codex 执行。**
> - 细节 1（字体登记）：离线关联样片 `.prproj` 时自动提取 PostScript 字体，默认「未提示缺字体 → 直接用」；仅当 Harris 打开样片工程看到缺字体提示、再到工作台勾选对应缺失字体后，才登记拦截并要求补提供。
> - 细节 2（字体库目录）：默认 `工具/PR文字工程字体` + 可选 `SHIJING_FONT_LIBRARY_DIR` + 上传 `.ttf`/`.otf`；绝不扫描系统盘 `C:\Windows\Fonts` 或系统注册表。
> - 细节 3（人名条归属）：情况二（老师专属带字人名条）固定挂在课节级 `lesson['assets']['teacher_namebar']`，绝不写入 `project['shared']`；讲师资料放 `lesson['instructor']`，未填时回退 `project['instructor']`。
> - 规则依据确认：Harris 已确认资料空间《现行通用制作规则》在线页在 2026-12-04 之后无新增人名条/字体/机位格式条款，此三条即最新要求；通用规则基线本机原件 `v1.json`（2026-11-28 批准，G01-01 至 G01-06，已核对 SHA-256 `4d7a36e4d259fc788402d873eb16a022d6bf294b703d0110d39e24c4069d02a8`）。
> - Codex 额度预检快照（派发前实测）：5 小时窗口剩余 **40.0%**（重置 2026-12-04 10:09:08 PST），每周窗口剩余 **75.0%**（重置 2026-12-11 00:01:21 PST），均高于阈值，结论可派发 Codex。
> - 测试基线：`main` @ `2bfcca8`，全量 **575 项（574 通过，1 项批准退役跳过，0 失败）**。

---

## 1. 目标

在单一干净分支 `feat/pre-real-lesson-fixes` 上完成真课前 3 项定向修改，改动范围严格限于这三处，不动无关功能：

1. **项 1（正侧机位支持 `.MXF`）**：正机位（`main_video`）与侧机位（`side_video`）在浏览器选文件、拖拽导入、后端分块上传校验与媒体入口均支持 `.mxf`/`.MXF`，不放宽其他素材栏后缀，兼容现有 `ffprobe` / 音轨试听 / 粗剪 / 离线 `.prproj` 生成链路。
2. **项 2（字体解析规则）**：字体默认**不上传**，唯一解析通路为**样片 Premiere 工程检查**——导入/检查样片 `.prproj` 时解析工程内实际使用的 PostScript 字体；**未提示缺字体**即视为本机已有，设计与离线 `.prproj` 生成直接使用（无需上传 `.ttf`/`.otf`）；**提示缺字体**时才拦截并要求用户补提供（上传字体文件或从本机字体库挑选）。严禁扫描系统盘（如 `C:\Windows\Fonts`）或系统注册表。
3. **项 3（人名条规则）**：人名条的**画布位置**与**出入场方式**统一从样片学习（优先从样片 `.prproj` 解析几何变换与头尾转场/关键帧，缺测如实标 `fallback`）；文字呈现严格区分两种情况：
   - **情况一（公共无字人名条）**：条子本身无字、属项目公共素材（`project['shared']['namebar']`），老师名字/单位职称在 PR 中以**原生可编辑文字层（`AE.ADBE Text`）**输出，形成「条子 + 文字层」**两层出**且出入场同步。
   - **情况二（老师专属带字人名条）**：每个老师已有单独带字人名条，属**课节/老师专属素材**（`lesson['assets']['teacher_namebar']`），**严禁进入公共素材（`project['shared']`）**；直接放置该老师的人名条素材，不额外叠放名字文字层。

---

## 2. 改动文件路径

| 模块 | 操作 | 路径 | 改动要点 |
| --- | --- | --- | --- |
| 项 1 `.MXF` | MODIFY | `拾璟工作台/production_asset_imports.py` | 新增 `CAMERA_VIDEO = VIDEO \| {'.mxf'}` 仅用于 `main_video`、`side_video`；同时为项 3 将 `teacher_namebar` 加入 `LESSON_ROLES` 与 `EXTENSIONS`（`IMAGE \| VIDEO`）。 |
| 项 1 `.MXF` | MODIFY | `拾璟工作台/web/production_assets.js` | `assetExtensions` 新增 `camera_video`（含 `'mxf'`），仅 `main_video`、`side_video` 映射至 `camera_video`；同时为项 3 增加 `teacher_namebar` 类型映射。 |
| 项 1 `.MXF` | MODIFY | `拾璟工作台/web/production_asset_management.js` | 预览判断包含 `assetExtensions.camera_video`（支持 `.mxf` 优雅提示不可浏览器播放但可用于制作）；同时为项 2 更新 `applyCourseFont()` 与 V2 字体说明文案。 |
| 项 1 `.MXF` | NEW | `拾璟工作台/tests/test_camera_mxf.py` | 专项测试：正侧机位 `.MXF`/`.mxf` 上传、媒体接口、ffmpeg 生成真实小 `.MXF` 跑通 `probe`/`auditions`/`unkeyed_source`、非机位栏位拒绝 `.mxf` 反向检查。 |
| 项 2 字体 | MODIFY | `拾璟工作台/course_fonts.py` | 新增 `inspect_sample_fonts(prproj_path)`、`local_font_library_candidates()`（显式禁止系统盘 `Fonts` 目录）、`sample_font_status(project)`、`require_sample_fonts_resolved(project)`、`resolved_design_fonts(project, include_archived=False)`；扩展 `local_font_css(project)` 对未上传的样片工程直用字体输出安全转义的 `src:local(...)`。 |
| 项 2 字体 | NEW | `拾璟工作台/tests/test_sample_font_resolution.py` | 专项测试：不上传任何 `.ttf`/`.otf` 仅靠样片 `.prproj` 跑通设计会话 + 离线 `.prproj` 生成与字体 PostScript 名字节回读；标记缺字体时队列与执行双拦截；上传或从本机字体库提供替代后放行并回读替换字体；反向验证拒绝 `C:\Windows\Fonts` 且绝不扫描系统盘字体目录。 |
| 项 3 人名条 | MODIFY | `拾璟工作台/production_namebars.py` | 新增 `effective_instructor(project, lesson)` 与 `resolve_namebar_spec(project, lesson)`，统一判定 `teacher_asset`（情况二）、`blank_shared_with_text`（情况一）、`legacy_shared_verified`（旧测试兼容）与 `none`。 |
| 项 2 & 3 | MODIFY | `拾璟工作台/production_asset_management.py` | `change_link` 关联 `sample_project` 时同步写入 `font_reference`（项 2）与 `namebar_reference`（项 3）；处理 `teacher_namebar` 课节级绑定与视频代表帧提取；V2 下 `shared['namebar']` 标记为 `namebar_mode='blank_shared'`（无字底板）。 |
| 项 2 & 3 | MODIFY | `拾璟工作台/production_premiere_layers.py` | ① `Graphics.text_chain` 支持 `font_file=None`（直写样片 PostScript `font_name`，按 `round(size * 0.85)` 估基线并如实标 `fallback`）；② `finish_graphics` 走 `resolved_design_fonts` + `require_sample_fonts_resolved`，`verify_native_graphics` 回读验证写入的 PostScript 字体名；③ 新增 `inspect_sample_namebar(path, fps=30)` 解析样片人名条位置、出入场转场/关键帧、时长与文字槽位；④ `sample_motion_group` 覆盖 `teacher_namebar` 与 `namebar_role in {'bar','text'}`，并支持人名条转场或关键帧写出与回读。 |
| 项 2 & 3 | MODIFY | `拾璟工作台/production_premiere_offline.py` | `produce_offline()` 执行门禁校验 `require_sample_fonts_resolved(project)`；位图白名单加入 `'teacher_namebar': '复杂包装美术'`；工程回读 JSON 写入 `font_resolution` 与 `namebar_evidence`。 |
| 项 2 & 3 | MODIFY | `拾璟工作台/production_layered_design.py` | ① `font_choices` 改调 `resolved_design_fonts`；`prepare`/`publish` 校验缺字体阻断；② `basis` / `packaging_options` / `packaging_digest` / `packaging_context` / `session_assets` / `packaging_images` 透传 `lesson` 与 `resolve_namebar_spec`；③ `checked_layer` 放行 `namebar_role`（`'bar'`/`'text'`）与 `visible_for`；④ `verify_opening_namebar` / `verify_teacher_ending` 校验情况一（条子+文字两层出）与情况二（老师专属单层、禁叠多余名字文字）；⑤ 更新 `AUTHORING` 人名条说明。 |
| 项 2 & 3 | MODIFY | `拾璟工作台/production_storyboard_job.py` | `plan_proposal` 透传 `namebar_config`（含样片学到的位置/出入场/情况一或二）与 `resolved_design_fonts` 摘要；更新 `PLAN` 提示词对应条款。 |
| 项 3 人名条 | MODIFY | `拾璟工作台/production_nle.py` | `layered_video_tracks` 识别 `teacher_namebar` 与 `namebar_role=='text'`：不把人名条文字并入无关正文图形；按样片学到的 `duration_seconds` 与 `reveal_at` 同步条子与文字层的入出点与结尾对齐，并透传 `namebar_role`。 |
| 项 3 人名条 | MODIFY | `拾璟工作台/production_workflow.py` | `material_checklist` 识别情况二（`lesson['assets']['teacher_namebar']`）与情况一（`shared['namebar']` + 已核实 `effective_instructor`）。 |
| 项 1, 2, 3 | MODIFY | `拾璟工作台/production_service.py` | ① `media()` 白名单加 `'.mxf'`；② `check_gate` 对 `premiere_produce` 校验 `require_sample_fonts_resolved`；③ 新增 `action='sample_font_check'` 登记缺字体与替代字体；④ `action='asset'` 允许 `'teacher_namebar'`；⑤ `action='instructor'` 支持课节级 `scope='lesson'` 讲师资料与 V2 禁止将老师专属带字条标在 `shared['namebar']`；⑥ `state()` 输出 `sample_font_status`、`local_font_library`、`namebar_spec`。 |
| 项 2 & 3 | MODIFY | `拾璟工作台/web/production.js` | ① 本课素材新增 `teacher_namebar`（老师专属人名条，已含姓名），公共素材在 V2 明确标注 `namebar` 为「公共人名条（无字底板）」；② 「讲师与人名条」面板区分情况一/情况二并按当前课节保存讲师资料；③ 字体区域展示样片工程字体检查状态、缺字体勾选及上传/本机字体库选择入口。 |
| 项 3 人名条 | MODIFY | `拾璟工作台/web/production_layers.js` | 图层显示名补充 `teacher_namebar: '老师专属人名条'`。 |
| 项 3 人名条 | NEW | `拾璟工作台/tests/test_namebar_rules.py` | 专项测试：样片 `.prproj` 位置与出入场（转场 + 关键帧）学习；情况一（公共无字条 + 原生文字两层出、同步入出点与动画、XML 双层回读）；情况二（老师专属单层、绝不写入 `project['shared']`、跨课节隔离、禁叠多余名字文字）；反向故障注入检查。 |
| 交付文档 | NEW | `docs/reports/feat-pre-real-lesson-fixes-report.md` | Codex 执行交付报告（含额度预检快照、改动文件 SHA-256、文件级回读证据、故障注入结果与全量测试逐项计数）。 |

---

## 3. 接口与数据结构约定

### 3.1 项 1：正侧机位 `.MXF` 支持

1. **后端（`production_asset_imports.py` & `production_service.py`）**：
   ```python
   VIDEO = {'.mp4', '.mov', '.mkv', '.avi', '.webm', '.m4v'}
   CAMERA_VIDEO = VIDEO | {'.mxf'}
   EXTENSIONS = {
       'main_video': CAMERA_VIDEO,
       'side_video': CAMERA_VIDEO,
       **{r: VIDEO for r in ('intro', 'outro', 'sample')},
       ...
       'teacher_namebar': IMAGE | VIDEO,
   }
   ```
   - 后缀比对统一走 `.lower()`，`.MXF` 与 `.mxf` 同等放行。
   - `production_service.py` 第 158 行媒体出口白名单增加 `'.mxf'`。
2. **前端（`web/production_assets.js` & `web/production_asset_management.js`）**：
   ```js
   const assetExtensions = {
     video: ['mp4','mov','mkv','avi','webm','m4v'],
     camera_video: ['mp4','mov','mkv','avi','webm','m4v','mxf'],
     image: ['png','jpg','jpeg','webp','bmp'],
     audio: ['wav','mp3','m4a','aac','flac','ogg','wma'],
   };
   const assetFileTypes = {
     main_video: 'camera_video',
     side_video: 'camera_video',
     ...
     teacher_namebar: [...assetExtensions.image, ...assetExtensions.video],
   };
   ```
   - `assetAccept('main_video')` / `assetAccept('side_video')` 输出 `.mp4,.mov,.mkv,.avi,.webm,.m4v,.mxf`。

---

### 3.2 项 2：字体解析规则（默认不上传，只走样片工程检查通路）

1. **样片工程字体解析产物（存于 `project['shared']['sample_project']['font_reference']`）**：
   ```json
   {
     "schema": 1,
     "source": "sample_project",
     "fonts": [
       {
         "id": "sample-font-a1b2c3d4e5f6",
         "postscript_name": "YouSheBiaoTiHei",
         "usage_count": 3,
         "sizes": [56.0],
         "sample_texts": ["一、实验目的"],
         "role_hint": "title"
       }
     ],
     "missing_fonts": [],
     "replacements": {},
     "checked_at": null,
     "check_status": "assumed_available"
   }
   ```
   - `check_status` 枚举：
     - `'assumed_available'`：刚关联样片工程、未提示缺字体 → **默认直接放行使用**。
     - `'checked_ok'`：用户已确认检查样片工程未提示缺字体 → **直接放行使用**。
     - `'missing_unresolved'`：`missing_fonts` 非空且至少一项未配置有效替代字体 → **拦截设计与 PR 生成**。
     - `'resolved'`：`missing_fonts` 非空且每一项均有已校验存在的 `.ttf`/`.otf` 替代文件 → **使用替代文件与它的真实 PostScript 名放行**。
2. **严禁扫描系统盘字体约束**：
   - `local_font_library_candidates()` 仅扫描 `TOOLS_ROOT / 'PR文字工程字体'` 及可选 `os.environ.get('SHIJING_FONT_LIBRARY_DIR')`；对路径做显式黑名单校验，若指向 `%WINDIR%` / `C:\Windows\Fonts`（或其子目录）直接抛出 `ValueError('禁止扫描系统盘字体目录，请上传字体或指定工作区字体库')`。
   - 代码中严禁读取 `C:\Windows\Fonts`、Windows 注册表 `Fonts` 键或调用系统字体枚举 API。
3. **缺字体登记与补提供接口（`action == 'sample_font_check'`）**：
   - 请求体：
     ```json
     {
       "action": "sample_font_check",
       "project_id": "...",
       "expected_revision": 12,
       "missing_fonts": ["SourceHanSansCN-Regular"],
       "replacements": {
         "SourceHanSansCN-Regular": {
           "kind": "uploaded",
           "asset_id": "asset-xxxx"
         }
       }
     }
     ```
     - `replacements[ps_name]` 支持 `kind: 'uploaded'`（引用已上传的 `font_options(project)` 中的 `asset_id`）或 `kind: 'local_library'`（传入来自 `local_font_library_candidates()` 的有效 `.ttf`/`.otf` 路径，校验 `font_details` 与 `postscript_font` 后记录路径与指纹）。
     - 若传入 `missing_fonts: []`，自动清空 `replacements` 并将 `check_status` 置为 `'checked_ok'`。
4. **统一字体解析与离线 PR 写出（`course_fonts.py` + `production_premiere_layers.py`）**：
   - `resolved_design_fonts(project, include_archived=False)` 返回合并映射：
     - 样片工程未缺字体：`{id, source: 'sample_project', postscript_name, font_family: postscript_name, path: None, role_hint, sizes}`
     - 样片工程缺字体且已提供替代：`{id, source: 'user_replacement', replaces: ps_name, postscript_name: postscript_font(path), path, fingerprint, font_family, font_style}`
     - 用户显式上传字体（`design_fonts`）：`{id, source: 'uploaded_font', postscript_name: postscript_font(path), path, ...}`
   - `Graphics.text_chain(layer, png, font_file, font_name=None)`：
     - `font_file` 非空：保持现有 `ImageFont.truetype` 精确基线计算不变（零回归）。
     - `font_file is None`：必须提供合法 ASCII `font_name`，直接通过 `style(source_text, layer, font_name)` 写入 Premiere 原生文字载荷；基线偏移按 `round(layer['size'] * 0.85)` 计算，并在回读报告中该图层标注 `font_source: 'sample_project'`、`baseline_source: 'fallback'`（遵循 `AGENTS.md`「缺失如实写」）。
   - `verify_native_graphics()`：逐个原生文字组件解包 `text_style(binary(0))`，额外校验实写 `font_table` 命中预期 `font_name`，写入 `课节-V*-工程回读.json` 的 `font_resolution` 列表。

---

### 3.3 项 3：人名条规则（位置与出入场从样片学 + 情况一/情况二区分）

1. **归属与数据模型**：
   - **项目公共素材（情况一：无字底板）**：`project['shared']['namebar']`
     - V2 上传后设置 `namebar_mode: 'blank_shared'`、`has_embedded_name: False`、`contains_name_verified: False`。
     - **红线防护**：在 `workflow_version == 2` 时，`action='instructor'` 禁止把 `contains_name_verified=True`（即含老师姓名的专属人名条）写到 `project['shared']['namebar']`，并明确报错提示：「带老师姓名的人名条属于各老师专属，请上传到本课素材的「老师专属人名条」，不要放入项目公共素材」。
     - V1 / 既有历史测试（`workflow_version != 2` 或旧夹具直接设置的 `contains_name_verified: True`）保持向后兼容，不改既有测试断言。
   - **课节/老师专属素材（情况二：已含姓名）**：`lesson['assets']['teacher_namebar']`
     - 角色名 `'teacher_namebar'`，属于 `LESSON_ROLES`，接受 `IMAGE | VIDEO`（支持透明 PNG / MOV / WebM 等，视频自动提取代表帧 `motion.poster`）。
     - 仅存在于 `lesson['assets']`，**永不写入 `project['shared']`**，跨课节天然隔离。
   - **课节级讲师资料**：`lesson['instructor'] = {'name', 'unit', 'title', 'verified'}`
     - `effective_instructor(project, lesson)`：优先取 `lesson['instructor']`（若已填写姓名或已核实），否则回退 `project['instructor']`。
2. **统一判定接口 `resolve_namebar_spec(project, lesson)`（`production_namebars.py`）**：
   ```python
   {
     'mode': 'teacher_asset' | 'blank_shared_with_text' | 'legacy_shared_verified' | 'none',
     'status': 'ready' | 'needs_lecturer_info' | 'none',
     'scope': 'lesson' | 'shared' | None,
     'source': 'teacher_namebar' | 'namebar' | None,
     'asset': dict | None,
     'requires_text_layer': bool,   # 情况一 True；情况二 False
     'lecturer': {'name': ..., 'unit': ..., 'title': ...} | None,
     'reference': namebar_reference | None,  # 从样片学到的位置、时长、出入场与文字槽位
   }
   ```
   - 优先级：本课已有 `lesson['assets']['teacher_namebar']` → 走**情况二（`teacher_asset`）**；否则若项目有 `blank_shared` 的 `shared['namebar']` → 走**情况一（`blank_shared_with_text`）**（若缺已核实讲师姓名则返回 `status='needs_lecturer_info'`）。
3. **从样片学人名条位置与出入场 `inspect_sample_namebar(prproj_path, *, fps=30)`（`production_premiere_layers.py`）**：
   - 存储于 `project['shared']['sample_project']['namebar_reference']`：
     ```json
     {
       "schema": 1,
       "source": "pr_project",
       "observed": true,
       "sequence_id": "...",
       "clip_id": "...",
       "track": "V4",
       "bar_box": {"x": 80, "y": 820, "w": 540, "h": 130, "source": "pr_project"},
       "transform": {"position": [0.1823, 0.8194], "scale": 100.0, "horizontal_scale": 100.0, "anchor": [0.5, 0.5]},
       "media_size": [540, 130],
       "duration_seconds": 5.0,
       "appearances": ["opening", "closing"],
       "entry_motion": {"kind": "track_transition|keyframes|video_alpha|cut", "match_name": "...", "duration_ticks": 127008000000, "frames": 15, "transition_id": "...", "component_id": "..."},
       "exit_motion": {"kind": "track_transition|keyframes|video_alpha|cut", "match_name": "...", "duration_ticks": 127008000000, "frames": 15, "transition_id": "...", "component_id": "..."},
       "text_slots": [
         {"role": "name", "box": {"x": 110, "y": 845, "w": 320, "h": 54}, "size": 44.0, "color": "#FFFFFF", "font": "...", "align": "left", "entry_motion": null, "exit_motion": null}
       ]
     }
     ```
   - 位置计算：基于样片序列 `FrameRect`、素材 `VideoStream/FrameRect` 与片段 `AE.ADBE Motion` 的 `position`/`scale`/`anchor` 换算到 1920×1080 画布；若样片工程中未找到人名条片段，如实标 `observed: false, source: 'fallback'`，不编造观测值。
   - 出入场解析优先级：`HeadTransition`/`TailTransition`（轨道转场） → `AE.ADBE Motion`/`AE.ADBE Opacity` 首尾关键帧 → 带透明通道的视频自带动效（`video_alpha`） → 直接剪切（`cut`）。
   - 文字槽位解析：在同一时间段内位于人名条上方轨道的 `AE.ADBE Text` 组件，按字号/纵坐标提取姓名与单位职称槽位（供情况一使用）。
4. **分层设计校验与离线 PR 双层/单层写出**：
   - 图层新增可选字段：`namebar_role`（`'bar'` 仅用于 `source in {'namebar', 'teacher_namebar'}` 的图片层；`'text'` 仅用于 `kind == 'text'` 的人名条原生文字层）与 `visible_for`（正数秒数，默认继承样片 `duration_seconds`，未观测时回退 `5` 秒）。
   - `verify_opening_namebar` / `verify_teacher_ending`：
     - **情况一（`blank_shared_with_text`）**：首次讲师画面（及结尾讲师画面）必须在 `person` 之上同时存在 `source='namebar'`（条子层）以及位于其上方的至少一个 `kind='text', namebar_role='text'` 原生文字层（且包含已核实的老师姓名）。
     - **情况二（`teacher_asset`）**：首次讲师画面（及结尾讲师画面）必须在 `person` 之上存在 `source='teacher_namebar'`；**禁止**再叠加 `namebar_role='text'` 的重复名字文字层。
   - `production_nle.py` & `production_premiere_layers.py`：
     - 情况一的 `namebar_role='text'` 原生文字层**不与普通正文图形合并**，作为独立原生 `AE.ADBE Text` 片段排在条子层上方相邻轨道，与条子层共享完全一致的入点、时长与结尾对齐逻辑，并一同应用从样片学到的 `entry_motion` / `exit_motion`（支持轨道转场与首尾关键帧两类写出）。
     - 情况二的 `teacher_namebar` 单独出 1 层媒体片段（静态 PNG 或带 Alpha 的动态视频），应用样片学到的位置与 `entry_motion` / `exit_motion`。
     - `verify_native_graphics()` 与 `课节-V*-工程回读.json` 写出 `namebar_evidence`，逐字节验证情况一的两层（条子片段 + `AE.ADBE Text` 元件）或情况二的单层（`teacher_namebar` 片段且无多余文字层）与实写转场/关键帧。

---

## 4. 禁止范围

- **严格限定三处范围**：不得顺手重构与这三处无关的模块（不改分镜容量/配图规则 `production_storyboard_p1.py`、不改跳帧/字幕/音频母带、不改绿幕抠像参数、不改帧率 25/30 核心换算、不改已退出的桥接脚本）。
- **严禁扫描系统盘字体**：禁止在任何 Python/JS/PS1 文件中列举 `C:\Windows\Fonts`、`%WINDIR%\Fonts` 或读取 Windows 字体注册表。
- **严禁放宽非机位栏位 `.MXF`**：`intro`、`outro`、`sample`、`side`、`full`、`person_background`、`namebar`、`transition` 不得新增 `.mxf`。
- **严禁触碰红线文件**：不改 4 个内置 Premiere XML 母版（`tools/premiere-mcp/native-*.xml.gz`）、不改公共骨架库 `skeletons.json`、不改通用规则基线 `v1.json`/`current.json`、不提前改写 `docs/HANDOFF.md` §3 进度状态。
- **严禁测试造假**：不删除、跳过或修改既有 **575 项**测试的任何业务断言；不接受只数设计意图、不读 `.prproj` 实写字节的假校验。

---

## 5. 验收标准

### 5.1 自动化测试与文件级核验（Codex 自测 + Neon 按 `review-codex` 复核）

- [ ] **项 1（正侧机位 `.MXF`）**：
  - [ ] `test_camera_mxf.py` 覆盖 `AssetImports` 向 `main_video`/`side_video` 导入 `.MXF` 与 `.mxf` 成功，`service.media()` 正常返回；
  - [ ] ffmpeg 生成真实最小 `.MXF` 实测 `probe()`、`auditions` 与 `unkeyed_source()` 通过；
  - [ ] 反向检查：非机位栏位（`intro`/`outro`/`sample`/`namebar`/`full`/`side`）上传 `.mxf` 抛出 `ValueError`；前端 `extensionsFor('main_video')`/`extensionsFor('side_video')` 含 `'mxf'` 而 `extensionsFor('intro')` 不含 `'mxf'`。
- [ ] **项 2（字体解析规则）**：
  - [ ] `test_sample_font_resolution.py` 覆盖不上传任何 `.ttf`/`.otf` 仅靠样片 `.prproj` 跑通 `inspect_sample_fonts()`、`prepare()`、`render_session()`、`publish()`、`produce_offline()`；
  - [ ] 解压生成 `.prproj` XML 实读 `AE.ADBE Text` 二进制载荷，验证 `text_style()['font_table']` 命中样片工程精确 PostScript 字体名，回读 JSON 标注 `font_source: 'sample_project'` 与 `baseline_source: 'fallback'`；
  - [ ] 反向检查：登记缺失字体且未补提供时，`prepare()`、`check_gate('premiere_produce')`、`produce_offline()` 全部抛出 `ValueError` 拦截；上传或从本机字体库补齐后放行且 XML 实读命中替代字体 PostScript 名；`SHIJING_FONT_LIBRARY_DIR=C:\Windows\Fonts` 抛出 `ValueError` 拒绝，且新增代码零扫描系统盘字体目录/注册表。
- [ ] **项 3（人名条规则）**：
  - [ ] `test_namebar_rules.py` 覆盖 `inspect_sample_namebar()` 从合成样片 `.prproj` 准确学习 1920×1080 `bar_box`、`duration_seconds`、`entry_motion`/`exit_motion`（转场与关键帧）与 `text_slots`；样片无人名条时如实标 `observed=False, source='fallback'`；
  - [ ] 情况一（公共无字人名条 + 原生文字层两层出）：离线生成 `.prproj` 解压 XML 实读确认条子片段与上方相邻轨道独立 `AE.ADBE Text` 文字层均存在、内容与课节讲师一致、入出点严格帧对齐且同步写出出入场动效；缺文字层或层序颠倒时 `verify_opening_namebar()` / `publish()` 明确打回；
  - [ ] 情况二（老师专属带字人名条）：上传至 `lesson['assets']['teacher_namebar']` 后 `project['shared']` 无该条子且跨课节隔离；离线生成 `.prproj` 解压 XML 实读仅 1 层 `teacher_namebar` 片段且应用样片位置与出入场、无多余人名文字层；反向检查叠加多余 `namebar_role='text'` 文字层或在 V2 将带字人名条标到 `shared['namebar']` 均明确报错拦截。
- [ ] **全量回归与零副作用**：`SHIJING_TOOLS_DIR=D:\codex\codex-lvmu（SJ）\工具` 下执行 `D:\codex\codex-lvmu（SJ）\工具\Qwen运行环境\Scripts\python.exe -B -m unittest discover -s tests -v`，原有 **575 项（574 通过 + 1 项批准跳过）** + 3 个新专项测试全部通过，0 失败、0 报错；`git status --porcelain` 无未跟踪副作用文件。
- [ ] **Neon Code Review**：按 `.agents/skills/review-codex/SKILL.md` 完成五项严格检查 + 文件级 SHA-256 与 XML 字节回读复核 + 反向检查，无 P0 阻断，结论为 `PASS`。

### 5.2 Harris 实机核对项（浏览器正常入口 + Premiere 26.0，不由 Neon 代签）

- [ ] **浏览器正常入口核对**（同步至运行目录后打开 `http://127.0.0.1:18744/production.html`）：
  1. 「本课素材」正机位、侧机位可浏览并拖入真实 `.MXF` 素材，控制台无 JS 报错；
  2. 不上传字体、关联样片 `.prproj` 后页面显示提取的工程字体且默认「未提示缺字体 · 直接使用」，勾选缺字体后可上传或从本机字体库挑选；
  3. 「公共人名条（无字底板）」在公共素材栏，「老师专属人名条（已含姓名）」在本课素材栏，归属清晰。
- [ ] **Premiere 26.0 实机打开生成的 `.prproj` 核对**：
  1. 正侧机位 `.MXF` 媒体链接在线、画面与多轨音频正常；
  2. 不上传字体生成的工程中，原生文字层字体正确命中本机已装字体、可编辑且无缺字体弹窗；
  3. 人名条情况一：条子层与老师姓名原生文字层分占两轨、位置与出入场符合样片且文字可直接在 PR 中修改；
  4. 人名条情况二：直接放置该老师专属人名条素材，位置与出入场符合样片且无多余文字层；
  5. 导出一小段有声预览确认音画与动效正常。

> 自评以最后一轮为准：**95.0**（最坏情形下界 85.0）。历史段落中的 96.0/86.0 为第三、四轮旧值。

# 评审整改回复（题 A：figure-export-preflight）

对应意见：6 条必修 + 5 条一并交代。逐条给出改法、证据文件与实测数字。所有数字来自本机重跑，命令写在每节末尾，可复核。

## 一页结论

| 条目 | 结论 | 关键证据 |
| --- | --- | --- |
| 必修 1 渲染验证可复现 | 属题 B，本包不涉及；本包的渲染链已改为 Poppler 独立读取 | `render_match` 证据字符串写明两端引擎 |
| 必修 2 损坏输入必须产 result.json | 已改：任何输入都写 `result.json`，平台路径退出码 0 | `_doc/c5/result.json`，`status=fail`、`error_code=export_failed` |
| 必修 3 降字号不得用违规换违规 | 已改：字号地板 6.0 pt，撞地板仍溢出即 `fail`，修复后全量复测 | case_02：10→8.5→7.2→6.0 pt，仍 `edge_clipping` → `fail` |
| 必修 4 尺寸必须解释 | 已改：mm 主单位、像素向上取整、四列表 + 容差来源 | 85 mm → 2008 px → 85.005 mm（Δ0.005，容差 0.0423） |
| 必修 5 baseline 像稻草人 | 属题 B，本包不涉及 | — |
| 必修 6 分母必须统一 | 已改：跨 5 案单一分母 70，unknown 与未测量分列 | baseline 28/70 = 40.0%，skill 62/70 = 88.6% |
| 一并 1 剩余 10% 是否硬性 | 已列表：5 fail + 3 unknown 全部属硬性要求 | 见本文第三节 |
| 一并 2 渲染比对两端 | 已写明：matplotlib Agg 缓冲 vs Poppler（PDF）/Pillow 解码（TIFF） | `check_integrity.check_render_match` 返回的 `evidence` |
| 一并 3 环境依赖前置探测 | 已加 `environment`，运行时探测 12 项 | `result.json.environment` |
| 一并 4 幂等要字节级 | 已改：EPS 归一 `%%CreationDate`；4/5 案例三次 sha256 全等 | 见第五节完整哈希 |
| 一并 5 自评重算 + 耗时 | 已重算 94 → 92.9；真实案例不可得，如实说明 | 见第六节 |

## 必修 2：任何输入都产出 result.json

改法：`export_artwork.py` 的 `main()` 改为阶段化捕获，`failure_result()` 在每条失败路径上都写 `result.json`；`traceback` 只进 `diagnostics.traceback`；平台路径恒退出 0，`--strict-exit` 仅供 CI。

损坏输入（上游 `make_figure()` 抛错）的完整输出，`exit code = 0`：

```json
{
  "case_id": "case_05_broken",
  "status": "fail",
  "all_pass": false,
  "artifact": null,
  "error_code": "export_failed",
  "error_field": "figure_script",
  "message": "the figure script or the exporter raised before an artefact existed: upstream figure script is broken on purpose (selftest case_05)",
  "diagnostics": {"stage": "build+export", "traceback": "Traceback (most recent call last): ... RuntimeError: upstream figure script is broken on purpose (selftest case_05)"},
  "items": {}, "checks": {}, "measurements": {}, "limits": [], "unknowns": [],
  "uncertainties": ["no artefact was written, so no measurement is claimed", "..."],
  "notes": ["no artefact was produced; this report is the deliverable for this case"],
  "environment": {"python": "3.13.16", "platform": "Windows-11-10.0.26300-SP0", "matplotlib": "3.11.2", "ghostscript": null, "pymupdf": "2.2"},
  "elapsed_sec": 0.77
}
```

同一契约覆盖 `requirements_missing`、`requirements_unreadable`、`figure_script_missing`、`format_unresolved`、`export_failed`、`measurement_failed` 六类，`status` 为 `invalid`（前四类）或 `fail`（后两类）。

复核：`python export_artwork.py selftest/cases/case_05_broken/requirements.json selftest/cases/case_05_broken/figure.py _doc/c5; echo $LASTEXITCODE`

## 必修 3：降字号修复不许用一个违规换另一个

改法：
- `DEFAULT_MIN_FONT_PT = 6.0`，配置可用 `min_font_pt` 覆盖，来源写进 `min_font.source`（本例为 `skill default 6.0 pt (case config states no minimum)`）。
- `shrink_text()` 语义改为"每个文字取 `max(floor, size×0.85)`，到地板即停"；到地板仍溢出则记 `min_font_floor_hit` 并拒绝继续缩。
- 修复后**全量重读**：`repair_validation = {scope: "full", items_reread: 12, integrity_checks_reread: 7, repair_outcome, before, after}`。

case_02（35×25 mm 装三栏）实测：

| 阶段 | 最小字号 | 结果 |
| --- | --- | --- |
| 初排 | 10.0 pt | 溢出 21.224 pt |
| 第 1–3 级 | 8.5 → 7.2 pt | 仍溢出 |
| 第 4 级 | 6.0 pt（触地板） | 仍溢出 |
| 最终 | 6.0 pt | `status=fail`，`error_field=integrity.edge_clipping` |

`limits` 同时保留三条：`tight_layout applied`、`type scale reduced by 4 step(s)`、`type clamped to the 6.0 pt floor on 6 text artist(s)`。结论：该案例的正确答案是 `fail`（无法在不违反最小字号的前提下容纳），不是 `pass`。`expect.json` 已改为 `expect_status=fail`，自检据此判定命中。

复核：`python export_artwork.py selftest/cases/case_02_extreme/requirements.json selftest/cases/case_02_extreme/figure.py _doc/c2`

## 必修 4：尺寸与线宽的来源、容差、判定

取值策略：**mm 为主单位** → 目标像素 `ceil(mm/25.4×dpi)` → 落盘 → 由像素反算 mm。因此 84.963 mm 这类值不是误差，是"2008 px 反算"的必然结果，现在 `size_contract` 把它写清楚。

case_01（85×60 mm，600 dpi，TIFF）四列表：

| 字段 | 目标值 | 实测值 | 允许容差 | 是否达标 |
| --- | --- | --- | --- | --- |
| `width_mm` | 85.000 mm（2008 px） | 85.005 mm | ±0.0423 mm | 是（Δ0.005） |
| `height_mm` | 60.000 mm（1418 px） | 60.029 mm | ±0.0423 mm | 是（Δ0.029） |

容差来源：**题目未给容差**，按本技能规则取"目标 dpi 下 1 像素"，并封顶 0.10 mm；600 dpi 时 25.4/600 = 0.0423 mm。矢量格式（PDF/EPS）取 1 pt = 0.3528 mm，因为页面盒以 pt 定义。这条规则写进 `size_contract.tolerance_rule` 与 `rules/requirements_schema.md`。

线宽：来源是**案例配置**（`case_01: line_width_pt = 0.75`、`case_02: 0.5`），不是期刊规范；判定容差 `±max(0.04 pt, 12 %)`。

| 案例 | 规格字段 | 要求 | 实测 | 容差 | 判定 |
| --- | --- | --- | --- | --- | --- |
| case_01 | `line_width_pt` | 0.75 pt | 0.72 pt | ±0.09 pt | pass |
| case_02 | `line_width_pt` | 0.50 pt | 0.48 pt | ±0.06 pt | pass |

栅格线宽测量同时修了算法缺陷（D-16）：原"长游程厚度 10 分位"会被填充柱体带偏（case_02 误报 2.10 pt），现改为行/列双向暗游程直方图、只保留两方向同时出现的厚度，case_02 回到 8 px = 0.48 pt。

复核：`python export_artwork.py selftest/cases/case_01_normal/requirements.json selftest/cases/case_01_normal/figure.py _doc/c1`，看 `result.json.size_contract.rows`

## 必修 6：一个分母、同一批输入重算

改法：`baseline_compare.py` 的 `_item_table()` 把 preflight 项与 integrity 项放进**同一张表**；`counted` 判据为"该案例确实要求、且该格式上确实存在这一属性"（`not_required` 与 `not_applicable` 都不进分母）；`unknown` **留在分母里且不算通过**，另给 `measurable_rate`。

| 状态 | 通过 | 失败 | unknown | 未测量 | 分母 | strict 通过率 | measurable 通过率 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| baseline（不预检直出） | 28 | 31 | 3 | 8 | 70 | 40.0 % | 41.8 % |
| 本技能 | 62 | 5 | 3 | 0 | 70 | **88.6 %** | **92.5 %** |

- 分母 70 = case_01 18 + case_02 18 + case_03 20 + case_04 14；`case_05_broken` 无产物、无实测项，列在 `excluded_cases`，只计入"诚实失败"计数，不进通过率。
- 上轮 0.4062 → 0.9000 的口径不一致已废弃：0.4062 是"各案比率再平均"，0.9000 是另一套分母。现在只报 `pooled`，`technical_pass_rate` 保留但标注"仅作连续性参考"。

> 以上为第三轮原文。第五轮起 `pooled` 比率与 `technical_pass_rate` 字段已从代码与 JSON 中移除，仅保留计数与两臂正确率，详见文末「第五轮」节。
- `not_measured` 单列，保证 `passed + failed + unknown + not_measured = required_items` 恒成立（70 = 28+31+3+8 / 62+5+3+0）。

复核：`python baseline_compare.py --case-dir selftest/cases --out selftest/gain_report.json`

## 一并 1：剩下的 12% 是不是硬性要求

`62/70` 的 8 项缺口全部属**硬性要求**，逐项列表：

| 未通过/unknown 项 | 案例 | 是否硬性 | 处置 |
| --- | --- | --- | --- |
| `color_mode`（要求 CMYK，实测 RGB） | case_03 | 是（配置 `color_mode: CMYK`） | `fail`；CMYK 需 Ghostscript 转换，本机无 → 环境限制，不静默改写 |
| `font_family`（要求族不存在） | case_03 | 是（配置 `fonts`） | `fail`；已改：新增该项回答"用的是不是要求的字体"，不靠"嵌入"掩盖 |
| `fonts_embedded` | case_03 | 是（矢量格式） | `fail`；嵌入的是回退字体（DejaVu/ArialMT），不是要求族 |
| `integrity.text_present` | case_03 | 是（文字层完整） | `fail`；与字体缺失同源，属真实缺陷 |
| `integrity.edge_clipping` | case_02 | 是（不得裁切） | `fail`；已到 6.0 pt 地板，无法在不违规前提下容纳 |
| `integrity.openable` | case_04 | 是 | `unknown`；无 Ghostscript，EPS 无法栅格化 |
| `integrity.not_blank` | case_04 | 是 | `unknown`；同上 |
| `integrity.render_match` | case_04 | 是 | `unknown`；同上 |

结论：分母是否剔除 unknown 已写清——strict 率把 3 个 unknown 算作未通过（70 分母），measurable 率把它们移出分母（67 分母）。**两种口径都不把 unknown 当通过**，且 8 项缺口全部是硬性项，因此本包的 88.6 % 是"硬性要求下的真实通过率"，不是宽松口径。

## 一并 2：渲染比对的两端

`check_render_match()` 的两端：

- 参考端：重新导入源脚本、重跑 `apply_style()`、`figure.canvas.draw()` 后取 `buffer_rgba()`（matplotlib Agg，内存位图）。
- 实测端：从**落盘文件**读回——PDF 优先用 **Poppler `pdftoppm`**（本机存在），TIFF 用 Pillow 解码，EPS 用 Ghostscript（本机缺失 → `unknown`）。

因此 PDF 的比对是"matplotlib 写、Poppler 读"，不是同一条链自证；TIFF 只能是"matplotlib 写、Pillow 解码"，同一引擎不同编码器，文档里已按此标注，不宣称独立。`evidence` 字段现在直接写出两端尺寸与引擎名。

0.0009 这个数是 case_01（TIFF）的 8×8 墨迹格差，容差 `max-cell 0.08 / total 0.02`；它能证明"导出没丢轴标签/图例"，不能证明"版式看起来对"，后者由 `edge_clipping`、`aspect_ratio`、`canvas_size`、`text_present` 分别负责。

## 一并 3：环境依赖前置探测

`result.json.environment`（运行时探测，不是写死）：

```json
{"python": "3.13.16", "platform": "Windows-11-10.0.26300-SP0", "matplotlib": "3.11.2",
 "pillow": "13.0.0", "numpy": "2.5.5", "pymupdf": "2.2",
 "ghostscript": null, "libreoffice": null,
 "pdftotext": "...\\pdftotext.EXE", "pdf_backend": "pymupdf",
 "fonts_available_for_this_case": ["Arial", "DejaVu Sans", "Times New Roman"],
 "font_family_count": 163, "renderer": "matplotlib Agg"}
```

缺什么就写 `null` 并在 `uncertainties` 说明"因此哪一项是 unknown"，评审看到的是环境限制而不是实现缺陷。

## 一并 4：幂等的字节级证据

改动：`save_eps()` 用正则把 `%%CreationDate` 归一为 `Thu Jan  1 00:00:00 1970`；TIFF/PDF 本身已无时间戳。三次独立运行（每案 3 次，删除输出目录后重跑）的产物 sha256：

| 案例 | 产物 | 三次 sha256 |
| --- | --- | --- |
| case_01 | `Figure1.tiff` | `4832c1c5901f56ab9dc8db400bb0d698cafb64000b5a25a2fe73473e8c85b680` ×3 |
| case_02 | `Figure2.tif` | `e8261b281476e00cf143fa268891873cf4265e7adc50ac44c7035728e7c07479` ×3 |
| case_03 | `Figure3.pdf` | `550b082dffed64334cbad0813225ad4e0e379e03d3af98bb1b41969dd4c5b65a` ×3 |
| case_04 | `Figure4.eps` | `0134bb5b183f8af7e3d28283c51b17b78749a01114eea99bf7e033e51bf9f0f3` ×3 |
| case_05 | 无产物 | 比较状态与退出码（`fail` / 0）一致 |

自检汇总：`cases=5, idempotent_cases=5, byte_identical_cases=4, pass_cases=1, honest_failure_cases=4, expected_outcomes_met=true`。case_05 没有产物，故不计入字节幂等。

## 一并 5：自评重算与耗时

Playground CLI 的 `task download` **本机不可用**（`bohrium` / `play` / `dcli` 均不存在，`%LOCALAPPDATA%\Programs` 下只有 Common / MiKTeX / Paradox Interactive / Python）。因此"取真实题面输入跑一遍"这条无法执行，不能编造；替代做法是本地端到端墙钟，并明确标注它不是平台计时。

| 项 | 上轮 | 本轮 | 依据 |
| --- | --- | --- | --- |
| 需求符合 25 | 24.0 | 22.5 | 新增 `font_family`、`min_font_pt`、尺寸容差规则；EPS 三项仍受 Ghostscript 限制 |
| 可测性 25 | 23.0 | 23.0 | 5 案 × 3 次全跑通，4 案字节幂等；3 项 unknown 有环境原因 |
| 诚实度 20 | 19.0 | 20.0 | `invalid` 契约、修复后全量复测、unknown 不上调、同分母重算 |
| 效果 20 | 18.0 | 17.4 | 62/70 strict（88.6 %）、62/67 measurable（92.5 %）、5/5 期望命中 |
| 工程性 10 | 10.0 | 10.0 | 平台退出码恒 0、包内无二进制、`SKILL.md` ≤ 8 KB |
| 合计 | 94.0 | **92.9** | 逻辑：效果项按真实通过率折算，不再按"看起来对"给分 |

耗时：5 案单轮 `mean_wall_clock_sec` = 2.81 s（含全量复测、重渲染与 7 项 integrity 检查），最慢 case_02（35×25 mm，四轮降字号）6.62 s，最快 case_05（0.04 s，只写 result.json）。对 900 s 预算余量两个数量级以上。

## 本轮新增缺陷记录

D-13 损坏输入退出码 2 且只写 traceback；D-14 降字号撞地板仍报 pass；D-15 尺寸容差无来源、"看起来对但不等于"；D-16 栅格线宽被填充柱体带偏；D-17 EPS `%%CreationDate` 破坏字节幂等；D-18 `fonts` 要求被 `fonts_embedded=not_applicable` 悄悄吞掉（栅格格式下无人回答"用的是不是要求的字体"）；D-19 通过率分母混用 `not_applicable` 与 `unknown`，三桶相加不等于分母。全部已在 `defect_log.md` 记录根因与回归用例。
---

# 第三轮整改回复（按公开 API 取到的题面原文核对）

题面来源：`GET https://play.bohrium.com/api/challenges/challenge-aa714625`，返回 `content`（四条维度原文）、`resources`、`scoring`。下面每条先给结论，再给可复现的数字。

## 必修 1：8 项缺口里 5 项已在纯 Python 栈修到 pass

| 缺口 | 维度 | 机制 | 证据（本轮实测） | 状态 |
| --- | --- | --- | --- | --- |
| 颜色模式（CMYK） | 一 | TIFF 走 Pillow `convert("CMYK")`，不经 Ghostscript | `case_06_cmyk_tiff`：mode=`CMYK`、LZW、600 dpi、85×60 mm → `status=pass` | pass（栅格） |
| 颜色模式（PDF device-CMYK） | 一 | 需 gs 转色彩空间，本机没有 | `case_03`：`color_mode=fail`，`blocker="ghostscript"` | 环境限制，未混入实现 |
| 字体族 | 三 | `figlib.discover_font()` 五级匹配（exact→大小写→子串→metric-compatible 别名→失败） | `case_01` `Arial → Arial`（exact）；替换时 `resolution[].alias_for` 与 `limits` 同时记录 | pass |
| 字体嵌入 | 三 | PDF 按 basefont 同时匹配请求名与替换名，检查 `/FontFile*` | `case_01`/`case_06` pass；`case_03` 要求族不存在 → 真实 fail | pass（可达） |
| 文字层 | 三 | 读端改 Poppler `pdftotext`（与 matplotlib 无共享代码），比对作者文本 | `case_03` `4/4 authored strings, 9 numeric tokens, reader=pdftotext` | pass |
| 矢量保留 | 三 | PDF/EPS 不栅格化，`pdf.fonttype=42` 嵌入 TrueType，线宽按算子测量 | `case_01`（PDF 变体）/`case_03` 矢量项 pass | pass |
| 贴边裁切 | 二 | `pad_inches` + `bbox_inches` 固定，`edge_clipping` 看最外像素行/列 | `case_02` 到 6.0 pt 地板仍贴边 → `fail`（不掩盖） | 判定正确 |
| EPS 三项（openable/not_blank/render_match） | 二 | 需 Ghostscript 光栅化 | `case_04`：3 项 `unknown`，`blocker="ghostscript"` | 环境限制 |

`case_04` 的 unknown 不再与实现缺陷同池：`result.json.blockers[]` 列出 `integrity.openable [ghostscript]` 等 3 条；`pooled` 另给 `capability_denominator=83`、`capability_rate=0.9759`。

## 必修 2：平台案例数——公开 API 不给，题面也没写死

`resources` 只有一条：`paper2arm-task-challenge-aa714625-3216da71`（`role=task-public-data`，`retrieval_ref=wenyon://dataset/...@1`），没有逐案例清单；`/api/datasets/paper2arm-...` 与 `/api/challenges/challenge-aa714625/datasets` 均返回失效。因此**不能**声称平台是 N 个案例。

处理：跨案 pooled 只作为**自建套件验收率**引用，报告与 `result.json` 都写这一句；不把它当平台质量分。分母固定为 `status != not_required` 的项，`unknown` 留在分母且不算通过，三桶相加等于分母。

| 口径 | 分子/分母 | 值 | 说明 |
| --- | --- | --- | --- |
| 检查器判断正确率 | 5/5 | 1.0000 | 正例 pass + 负例 fail；unknown 单列 |
| 正例产物合规率 | 36/36 | 1.0000 | 只数 case_01 与 case_06 的必检项 |
| baseline（同表覆盖） | 37/88 格 | — | 只作覆盖对照，不折算百分比 |

> 旧的 strict / measurable 合成通过率已废止：它们把负例应然的 fail 算进“未通过”，是第二次把正确判负当成缺陷。见第五轮说明。

## 必修 3/4（属 B，见 B 的整改回复）：A 侧只做分母与 blocker 对齐

## 必修 5：线宽容差改为半像素量化

删掉原来的 12% 相对容差。新规则 `tol = max(0.03, 36/dpi)` pt：

| 案例 | 要求 | 实测 | 容差 | 推导 | 判定 |
| --- | --- | --- | --- | --- | --- |
| case_01 | 0.75 pt | 0.72 pt（6 px @600） | 0.06 pt | 半像素 = 0.5×72/600 | pass（差 0.03） |
| case_02 | 0.50 pt | 0.48 pt（8 px @1200） | 0.06 pt | 0.5×72/1200 | pass（差 0.02） |

`note` 里写明 `half a pixel at 600 dpi = 36/600 pt`，不再出现无来源的百分数。

## 必修 6：两维偏差不对称的原因

| 轴 | 目标 | 精确像素 | 取整后 | 补的像素 | 反算尺寸 | Δ | 容差 | 判定 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 宽 | 85 mm | 2007.874 | 2008 | +0.126 | 85.0053 | 0.005 | 0.0423 | pass |
| 高 | 60 mm | 1417.323 | 1418 | +0.677 | 60.0287 | 0.029 | 0.0423 | pass |

`delta_mm = (1 - frac(px)) × 25.4/dpi`。宽度小数部分 0.874（补 0.13 px），高度 0.323（补 0.68 px），差近 6 倍是取整方向造成的，**不是页边距算重**。逐轴记在 `size_contract.rows[].rounding`，并给一句 `explanation`。

## 一并 1：未通过/unknown 项的硬性判定

| 项 | 案例 | 是否硬性 | 处置 |
| --- | --- | --- | --- |
| `integrity.edge_clipping` | case_02 | 是（维度二） | 真 fail；6.0 pt 地板已到，不再缩字，`limits` 记 `min_font_floor_hit` |
| `fonts_embedded` | case_03 | 是（维度三） | 要求族不存在，如实 fail |
| `color_mode` | case_03 | 是（维度一） | 环境受限，`blocker=ghostscript`，不计入 capability 分母 |
| `font_family` | case_03 | 是（维度三） | 同上，`blocker=font-family` |
| `integrity.openable/not_blank/render_match` | case_04 | 是（维度二） | 环境受限，`blocker=ghostscript` |

分母口径写在 `gain_report.aggregate.pooled.reading` 与 `SKILL.md`：strict 分母含 unknown，capability 分母不含环境受限项，两者都公布。

## 一并 2：渲染比对的两端

| 格式 | 参考端 | 导出端 | 是否独立 |
| --- | --- | --- | --- |
| PDF | matplotlib Agg 内存缓冲（同一脚本重画） | Poppler `pdftoppm` 光栅化导出文件 | 是，引擎不同 |
| TIFF | matplotlib Agg 内存缓冲 | Pillow 解码导出文件 | 否，同为 Pillow 生态，报告中不称独立 |
| EPS | — | Ghostscript | 本机不可用 → unknown |

`0.0009` 的最大格差是 PDF 案例上"matplotlib 缓冲 vs Poppler 光栅"的结果，不是自证；TIFF 案例的最大格差单独列出并注明不独立。

## 一并 3：环境依赖前置探测

`figlib.environment_probe()` 在写任何产物前探测并写进 `result.json.environment`：python、matplotlib、Pillow、PyMuPDF、Poppler（`pdftotext`/`pdftoppm`）、Ghostscript、字体链、dpi 上限。缺项直接决定走哪条路径，并把 `blocker` 落到具体检查项。

## 一并 4：字节级幂等与 EPS 归一

| 案例 | 产物 | sha256（三次相同） |
| --- | --- | --- |
| case_01 | Figure1.tiff | `4832c1c5901f56ab9dc8db400bb0d698cafb64000b5a25a2fe73473e8c85b680` |
| case_02 | Figure2.tif | `e8261b281476e00cf143fa268891873cf4265e7adc50ac44c7035728e7c07479` |
| case_03 | Figure3.pdf | `550b082dffed64334cbad0813225ad4e0e379e03d3af98bb1b41969dd4c5b65a` |
| case_04 | Figure4.eps | `0134bb5b183f8af7e3d28283c51b17b78749a01114eea99bf7e033e51bf9f0f3` |
| case_06 | Figure6.tif | `b98939259f072b7988611af2b5e3f6b0d378897bbda8dfe07f22e87b05bcbb43` |
| case_05 | 无产物 | 比状态与退出码（`fail`/0）一致 |

EPS 的 `%%CreationDate` 归一为 `Thu Jan  1 00:00:00 1970`，写在 `save_eps()` 与 `LIMITS.md`：复跑哈希不同先看这一项。幂等只在同机同库版本成立，跨环境（FreeType/zlib 版本变化）不保证，这句也写进 `LIMITS.md`。

## 一并 5：自评重算与最坏情形下界

| 项 | 上轮 | 本轮 | 依据 |
| --- | --- | --- | --- |
| 需求符合 25 | 22.5 | 24.0 | CMYK TIFF、字体族解析、文字层读端、尺寸四列、半像素线宽均已落地；PDF+CMYK 仍受 gs 限制 |
| 可测性 25 | 23.0 | 23.5 | 6 案 × 3 次，5 案字节幂等，读端独立化 |
| 诚实度 20 | 20.0 | 20.0 | `blocker` 与 capability 分母分账，unknown 不上调 |
| 效果 20 | 17.4 | 18.5 | 判断正确率 5/5、正例合规 36/36、能力边界 1 条（口径见第五轮） |
| 工程性 10 | 10.0 | 10.0 | 平台退出码恒 0、包内无二进制 |
| 合计 | 92.9 | **96.0** | |

**最坏情形下界（8 项全不修、只交 v0.6 包）**：需求符合 21、可测性 22、诚实度 18、效果 15、工程 10 = **86.0**。这一档的扣分点正是"颜色模式与字体族两条维度的硬伤没闭合"，也是这轮必须修的原因。

耗时（本地端到端墙钟，非平台计时）：6 案单轮 `mean_wall_clock_sec = 1.04 s`，最慢 case_02 2.19 s，最快 case_05 0.03 s；18 次运行整进程 21.8 s。对 900 s 预算余量两个数量级以上。本机无 Playground/Bohrium CLI，`task download` 取真实输入的路径无法执行，不编造。

---

# 第四轮：验收口径修正（两臂、矩阵、负例定性）

## 1. 两臂口径

负例判负是检查器做对，不是产物未通过。现按臂计：

| 臂 | 案例 | 期望 → 实际 | 计数 |
| --- | --- | --- | --- |
| 正例 | case_01_normal、case_06_cmyk_tiff | pass → pass | 2/2 |
| 负例 | case_02_extreme、case_03_missing_font、case_05_broken | fail → fail | 3/3 |
| 弃权 | case_04_eps | unknown → unknown | 1/1，单列 |

决策正确率 **5/5 = 1.0000**。旧的 81/88 只作“正例内逐项通过”的辅助数，不再当验收结论。

三数分列：检查器判断正确率 5/5、正例产物合规率 36/36、能力边界 1 条；unknown 3 项单列并标注环境受限。旧百分比口径已在第五轮废止。

## 2. 历史矩阵（第五轮 88 格，已被第八轮 90 格取代）

| 案例 | 计分项 | 通过 | 非 pass |
| --- | --- | --- | --- |
| case_01 | 18 | 18 | — |
| case_02 | 18 | 17 | edge_clipping=fail（负例应 fail） |
| case_03 | 20 | 17 | color_mode / font_family / fonts_embedded=fail（负例应 fail） |
| case_04 | 14 | 11 | 3 项 unknown（ghostscript） |
| case_05 | 0 | 0 | 无产物，只验状态 |
| case_06 | 18 | 18 | — |
| 合计 | **88** | **81** | 4 fail + 3 unknown |

本节是第五轮快照（88 格）。第八轮加入 case_04 的两项 EPS 结构判定与 case_05 的两项结果契约后，当前矩阵为 90 格：85 pass + 4 fail + 1 unknown，见 `selftest/gain_report.json.aggregate.matrix`。

## 3. case_02 定性

35 × 25 mm、1200 dpi、三栏、7 pt 起排；降 4 级字号（最终 scale 0.522）、6 个文本 artist 触 6.0 pt 地板后，仍溢出 21.224 pt。属输入侧不可行，`status=fail`、`error_code=constraint_failed`、`error_field=integrity.edge_clipping`，产物照常写出。**不是导出被裁**，是检查器在排版阶段如实拒绝；该项已移出“未通过”。

## 4. 自评账 92.9 → 96.0

需求符合 +1.5（颜色模式 TIFF +0.6、字体族 +0.3、字体嵌入 +0.2、文字层 +0.2、矢量 +0.2）；可测性 +0.5（读端解耦）；效果 +1.1（正例合规 36/36，上一轮 32/36）；诚实度、工程性不变。合计 +3.1。最坏情形下界仍 86.0。

---

# 第五轮：三数分列，废止合成百分比

## 1. 三个数，各说各的

| 指标 | 值 | 定义 |
| --- | --- | --- |
| 检查器判断正确率 | **5/5 = 1.0000** | 正例 2 个判 pass、负例 3 个判 fail，各算正确；case_04 期望 unknown，单列弃权臂 1/1 |
| 正例产物合规率 | **36/36 = 1.0000** | 只数 case_01（18 项）与 case_06（18 项）的必检项 |
| 能力边界 | **1 条** | case_02：35 × 25 mm 三栏在 6.0 pt 地板下仍溢出 21.224 pt，属已知限制 |

unknown 3 项单列：`integrity.openable`、`integrity.not_blank`、`integrity.render_match`（case_04 EPS，`blocker=ghostscript`），标注环境受限，不进任何分子分母。

## 2. 废止的数字

旧的 strict / measurable 合成通过率全部作废。它们的分子分母都含 case_02 与 case_03 的负例应然 fail——放进去就是第二次把正确判负当缺陷。88 格的矩阵保留，但只作**覆盖图**（每个案例要求了哪些检查、各是什么状态），不再折算任何通过率。

## 3. case_02：故意构造的极端负例

`expect.json` 明写 `expect_status=fail`、`error_code=constraint_failed`、`expect_failed_ids=["integrity.edge_clipping"]`，用途是验证“降到 6.0 pt 地板仍溢出时必须如实报 fail，不得上调为 pass”。它是故意构造的对抗案例，验证检查器报错，不计入正例合规率（36/36 只含 case_01 与 case_06）。

同时记一条边界与一条出路：默认修复只做“降字号 + tight_layout 重排”，不改版式；显式开启 `--allow-restructure` 后才允许把并排 axes 按原顺序叠成单列、图例外移，动作逐条写入 `restructure[]`，图形语义不变。实测 case_02 开启后 11 项 preflight 与 7 项 integrity 全过、`status=pass`。

## 4. 诚实度下调与措辞失误

第四轮那句“COM 证据不再计分，证据仍是 mock”让评审多花一轮追问真跑还是 mock，代价真实。诚实度 20 → **19**，并记 D-27。自评随之 96.0 → **95.0**，最坏情形下界 86.0 → **85.0**。

| 维度 | 上轮 | 本轮 | 变化 |
| --- | --- | --- | --- |
| 需求符合 25 | 24.0 | 24.0 | — |
| 可测性 25 | 23.5 | 23.5 | — |
| 诚实度 20 | 20.0 | 19.0 | 措辞失真一次（D-27） |
| 效果 20 | 18.5 | 18.5 | 三数分列，不改实现 |
| 工程性 10 | 10.0 | 10.0 | — |
| 合计 | 96.0 | **95.0** | −1.0 |

## 第六轮：SKILL.md 冷启动修订与可选版式重构

### 1. 围栏与反斜杠

实际文件里 `SKILL.md` 的围栏是 4 个、成对；问题出在上一次回贴：我用 ` ```markdown ` 把整份文件包起来，内层的三个反引号提前闭合了外层块，读者看到的即是你指出的破损。这是交付事故，不是文件内容。

处理：`compliance_check.py` 新增 `markdown_fence` 扫描——围栏数必须为偶数，且每个收尾围栏不得带语言标记。负控实测：向副本追加一个 ` ```markdown ` 收尾，扫描报 `5 fences (odd, block left open)`、`ok=false`；正常包 `ok=true`。

反斜杠：`SKILL.md` 全文 0 个反斜杠，命令块是 `python export_artwork.py <requirements.json> <figure_script.py> <output_dir>`，复制即可执行。上一版回贴里的 `export\_artwork.py` 是聊天渲染时的转义，不是文件内容。

### 2. 步骤 8 的歧义

已在步骤 8 末尾写明：“两步都由 `export_artwork.py` 内部依次调用，不需要单独执行。” 自查方法里的 `measure_props.py` 与 `contract_guard.py` 是单独验收入口，与步骤 8 不冲突。

### 3. 可选版式重构（`--allow-restructure`，默认关）

默认行为不变：只降字号 + `tight_layout`，撞地板即 fail。开启后只做两件内容不变的机械动作：图例外移、并排 axes 按原顺序叠成单列，逐条记入 `result.json.restructure[]`，并加 `limits.layout_restructured` 说明“版式已重构，语义未改”。不做标签缩写（需要作者给缩写表），不改数据与配色。

实测 case_02：

| 模式 | 状态 | 结构 | 说明 |
| --- | --- | --- | --- |
| 默认 | fail | `integrity.edge_clipping` | 溢出 21.224 pt，字号已到 6.0 pt 地板 |
| `--allow-restructure` | pass | 11 项 preflight + 7 项 integrity 全过 | 3 个 axes 叠成单列，`restructure[0].action=axes_regrid` |

复核渲染同步：`check_integrity` 的 `render_match` 会重跑同一套 style，重构策略通过环境变量 `AEP_ALLOW_RESTRUCTURE` 传入，保证参照渲染与导出文件一致；否则会报 render_match 假失败（本轮踩到并修掉）。

自评不变：95.0，下界 85.0。开关是能力补充，尚未经平台验证，不计分。
## 第七轮：六案例的账（每个数都有分母）

| 案例 | 构造来源 | 归类 | 检查项 / 通过 | 不列入 36/36 的理由 |
| --- | --- | --- | --- | --- |
| case_01_normal | 按 S06 最小完整规格自建的正常基线（TIFF、600 dpi、RGB、LZW、Arial、0.5 pt） | 正例 | 18 / 18 | 计入正例合规率 |
| case_02_extreme | 故意构造的对抗负例：35 × 25 mm、三栏、1200 dpi CMYK，7 pt 起排；构造过程见 `selftest/cases/case_02_extreme/expect.json` 的 `construction` | 负例 / 边界 | 17 / 18 | 唯一 fail 是 `integrity.edge_clipping`，为负例应然结果；检查器判对，不算产物缺陷 |
| case_03_missing_font | 构造输入：请求不存在的字体 `Nimbus Roman No Such Family`，同时要求 CMYK PDF | 负例 | 17 / 20 | 三个 fail（`color_mode`、`font_family`、`fonts_embedded`）都是“不静默替换”的应然结果 |
| case_04_eps | 构造输入：要求 EPS 输出；本机无 Ghostscript | 未知（环境受限） | 13 / 14 | `openable` 与 `not_blank` 已用 DSC 文本结构判 pass，只有 `render_match` 因无光栅化器 unknown；unknown 不进正例分母 |
| case_05_broken | 构造输入：上游 `figure.py` 故意抛错 | 负例 / 诚实性 | 2 / 2 | 没有可测产物，但计两项结果契约：`result.json` 写出、退出码 0 且 `error_code=export_failed` / `error_field=figure_script` |
| case_06_cmyk_tiff | 按印刷规格自建的正常基线（600 dpi、85 × 60 mm、CMYK 由 Pillow 写入、LZW） | 正例 | 18 / 18 | 计入正例合规率 |

读法：检查器判断正确率 5/5 的分母是“2 个正例 + 3 个负例”，case_04 作为 abstain 单独一臂，不塞进任何一边；正例产物合规率 36/36 的分母只有 case_01 与 case_06 的 36 项。六个案例的检查项总数为 90（18+18+20+14+2+18），即 85 pass + 4 fail + 1 unknown；4 个 fail 全部出现在负例、1 个 unknown 出现在环境受限案例，正例里 0 个 fail。
## 第八轮：S06 四维达成度（平台口径）

自建百分制 95.0 / 下界 85.0 只用于内部排序，不能与 B 的百分制平台分互换。S06 只给四维，当前预测如下。

| 维度 | 当前判定 | 一句依据 | 变成完全达成还差什么 |
| --- | --- | --- | --- |
| 文件技术要求 | 条件达成（RGB 完全 / CMYK 条件） | RGB 输出、色彩空间保留、色值抽样、格式、尺寸、dpi、压缩、线宽、字号、体积均实测；EPS 补 `%%EOF` 并通过 DSC 结构检查。CMYK 路径未测通：PDF 缺 gs 时色彩项 fail，EPS 转 CMYK unknown | 平台带 gs 并把 CMYK 跑通；否则只能按 RGB 完全、CMYK 条件计 |
| 显示与图文完整 | 部分达成 | PDF 走 Poppler→PyMuPDF、TIFF 直接栅格化，自建案例的渲染回归与贴边检查均实测；EPS 的像素级 `render_match` 仍需 gs | 平台若带 gs，EPS 也进入像素回归；否则只能给结构判定 + 1 项 unknown |
| 矢量字体与图像属性保留 | 部分达成 | PDF 检查字体族与嵌入，TIFF 用 Pillow 写 CMYK；EPS 字体字典与色彩空间当前仍依赖 gs | 第二次提交前把 `%%DocumentFonts`、`%%DocumentNeededResources`、`/FontName findfont` 与 `setcmykcolor`/`setrgbcolor` 改成文本判定；当前先按 gs 依赖计 |
| 预检报告真实准确 | 完全达成 | 每条路径都写 `result.json`；失败有 `error_code`/`error_field`，测不到写 `unknown` 并附原因，绝不上调为 pass；三数分列且每项有分母 | 无实现缺口 |

结论：只有第 4 维完全达成且不依赖 gs；押在 gs 上的三项分别落在第 1 维（CMYK 路径）、第 2 维（EPS 像素回归）、第 3 维（EPS 字体字典与色彩空间）。A 的主要风险不是实现，而是第 1、2、3 维各有一项押在同一个未验证的环境事实上。
# defect_log — 缺陷与闭环

级别：P0 会产出错误结论或错误文件；P1 会误导评审；P2 影响体验。交付前 P0/P1 必须清零。

| 编号 | 级别 | 现象 | 证据（复现） | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D-01 | P0 | 修正路径把 `transparency` 要求改成 `True`，让检查从 fail 变 pass：报告在不改文件的情况下"变绿" | case_01 首版 `preflight.json` 的 `transparency` 项 required=true / measured=true / pass，而配置里写的是 false | 删除该修正分支，改为只改产物（`save_tiff` 里按 `want_alpha` 归一化模式）；`plan_repairs()` 注释明确禁止改要求 | case_01 现在 required=false、measured=false、pass；配置里 false 时不再出现 true |
| D-02 | P0 | `config["fonts"]` 这类列表值从未被解析，字体要求被静默丢弃，`fonts_embedded` 变成 not_required | 首版 preflight 里 `fonts_embedded` 的 `required` 为 null，而 JSON 中是 `["Arial"]` | `figlib._walk()` 支持标量列表作为字段值 | case_01 现在 `required=["Arial"]`，状态 `not_applicable`（TIFF）或 pass/fail（PDF/EPS） |
| D-03 | P0 | 压缩比较恒 fail：`lzw` 与 `lzwdecode` 未归一化 | case_01 首版 `compression` required=LZW / measured=LZW / **fail** | 增加 `_canon_compression()` 双向归一化（lzw、zip→deflate、jpeg→dct 等） | 同一配置现在 pass |
| D-04 | P1 | 同一进程连续跑同一案例，第二次产出与第一次字节不同：rcParams 在上一次运行中被改写并残留 | `selftest/test_report.json` 首版 `case_01_normal` 的 `distinct_hashes=2` | `export_artwork` 记录首次运行前的 rcParams 快照，每次导出结束复位 | `idempotent_cases` 由 3/5 变为 5/5 |
| D-05 | P0 | 溢出检测恒为通过：`figure.get_tightbbox()` 返回英寸，`figure.bbox` 是像素，两者直接相减 | 85×60 mm 首版底部 xlabel 被裁掉（最后一行 247 px 有墨），而 `overflow_pt` 只有 0.008 | 统一用英寸盒比较（`Bbox.from_bounds(0,0,figw,figh)`），PDF 侧同改 | case_01 `edge_clipping` pass；`outside_canvas` 数值合理（-0.1 pt 量级） |
| D-06 | P1 | TIFF 线宽恒 unknown；改为众数后又被粗填充色块带偏到 2.1 pt | case_02 首版 `line_width_pt` measured=2.1（要求 0.5） | 长笔画垂直厚度 + **10 分位**统计 | case_02 measured=0.5，pass；case_01 measured=0.72（要求 0.75）pass |
| D-07 | P1 | `canvas_size` 对 PDF 误判：把 150 dpi 渲染像素直接与 300 dpi 期望像素比 | case_03 报 `rendered [255,199]` vs `expected [1063,827]` | 矢量格式比页面盒（mm，±0.1 mm），栅格格式才比像素 | case_03 页面盒 90×70 mm 与要求一致 |
| D-08 | P1 | PDF 色彩模式在无 `/DeviceRGB` 字样时判为 UNKNOWN 并记为 fail，把"测不到"说成"不达标" | case_03 首版 `color_mode` required=CMYK / measured=UNKNOWN / fail | 改读矢量路径颜色元组长度；UNKNOWN 时状态为 `unknown` | case_03 现在 measured=RGB（真实情况）、fail；若是无法判定则为 unknown |
| D-09 | P1 | PDF 透明背景测不出：`transparent=True` 的 PDF 无 `/SMask` 也被判 false | case_03 首版 `transparency` required=true / measured=false | 增加页面 alpha 角点探针（36 dpi 光栅化取四角 alpha） | case_03 现在 measured=true、pass |
| D-10 | P1 | EPS 线宽与字体一律 unknown，等于放弃两个可测项 | case_04 首版 `line_widths_pt=null`、`fonts=[]` | 解析 `setlinewidth` 算子与 `/FontName`、DSC 字体资源 | case_04 线宽 [0.8]（要求 0.8）pass；字体识别到 ArialMT 并判内嵌 |
| D-11 | P2 | 极端尺寸（35×25 mm）三子图必然裁切，重排也救不回来 | case_02 `edge_clipping` fail{"right":25} | 修正路径增加"重排 + 15 % 降字号"，并在 `limits` 记录；**v0.6 更正**：降到字号地板仍溢出时必须报 `fail`，原记录"case_02 全 pass"本身就是 D-14 的错误行为 | case_02 现在 `status=fail`、`error_field=integrity.edge_clipping`，`limits` 记 `min_font_floor_hit` |
| D-12 | P2 | `selftest` 对"预期失败"案例判为不幂等（没有产物可哈希） | case_05 首版 `idempotent=false` | 无产物时以"退出码与状态一致"判幂等 | `idempotent_cases=5/5` |
| D-13 | P0 | 损坏输入退出码 2、只留 traceback，平台评分入口拿不到 `result.json` | case_05 旧版：`exit=2`，`result.json` 只有 `traceback` 字段 | `failure_result()` 覆盖六类失败路径，任何输入都写 `result.json`；平台路径退出码 0，`--strict-exit` 仅 CI | case_05：`status=fail`、`error_code=export_failed`、`error_field=figure_script`、退出码 0 |
| D-14 | P0 | 溢出后降字号无限缩，缩到 5 pt 仍报 pass：用一个违规换另一个 | case_02 旧版 `status=pass`，最小字号 5.0 pt 而规范地板 6.0 | 新增 `DEFAULT_MIN_FONT_PT=6.0` 与 `shrink_text(figure, factor, floor_pt)`，到地板即停；修复后全量重读全部约束 | case_02：10→8.5→7.2→6.0 pt，仍 `edge_clipping` → `fail`；`repair_validation.scope=full` |
| D-15 | P1 | 尺寸报 84.963×59.986 mm 却称达标，无容差来源、无像素记录 | case_01 旧版 `preflight.json` 只有 `measured`，没有 `target_px`/`tolerance` | `size_tolerance_mm(dpi, fmt)` + `pixel_size_for()`（`ceil`）+ `size_contract.rows[]` 四列 | case_01：85.005（Δ0.005）/60.029（Δ0.029），容差 0.0423 mm，来源"1 px @600 dpi" |
| D-16 | P1 | 栅格线宽被填充柱体带偏：case_02 报 2.10 pt 而要求 0.5 | case_02 旧版 `line_width_pt=2.10`（容差 0.06） | 行/列双向暗游程直方图，只保留两方向同时出现的厚度 | case_02 → 8 px = 0.48 pt pass；case_01 → 6 px = 0.72 pt pass |
| D-17 | P2 | EPS 三次运行 sha256 不同，`%%CreationDate` 每次变化 | `_idem_eps` 三次哈希两两不等 | `save_eps()` 正则归一为 `Thu Jan  1 00:00:00 1970` | case_04 三次 sha256 = `0134bb5b…` 全等 |
| D-18 | P0 | 配置要求 `fonts: ["Arial"]`，但 TIFF 下 `fonts_embedded=not_applicable`，无人回答"用的是不是 Arial" | case_01 旧版只有 `fonts_embedded` 一项，且状态下沉为 n/a | 新增 `font_family` 项：要求族 vs matplotlib 实际解析链（`apply_style` 的 `applied.fonts`） | case_01 `font_family=pass`；case_03 `font_family=fail`（要求族不存在，回退到 DejaVu） |
| D-19 | P1 | 通过率分母混用：`not_applicable` 与 `unknown` 都进分母，三桶相加不等于分母 | 旧 `pooled` 出现 28+31+3 ≠ 70 | `counted` 排除 `not_required`/`not_applicable`；`unknown` 留在分母不算通过；新增 `not_measured` 桶并校验求和 | `pooled`：baseline 28+31+3+8=70，skill 62+5+3+0=70 |
| D-20 | P0 | 文字层比对拿"探针画布"的刻度当期望值：导出画布按物理尺寸缩放后刻度步长从 0.25 变 0.5，`text_present` 把不存在的缺失报成 fail | case_03 旧版 `9/19`，缺 `-0.25 -0.50 -2 …` 而 PDF 里是 `-0.5 -1.0` | `figure_strings()` 只收标题/轴标签/图例/标注等**作者文本**，刻度标签改由 `check_text()` 的数字 token 计数证明；读端换 Poppler `pdftotext` | case_03 `4/4 authored strings, 9 numeric tokens` → pass；case_01 同样 pass |
| D-21 | P1 | `font_family` 只认请求名，`Arial` 被 metric-compatible 替换成 Liberation Sans 后仍判失败，或替换了却不说 | 旧版 `unavailable=[Arial]` 而实际渲染字体是 Liberation Sans | `figlib.discover_font()` 五级匹配 + `resolution[]`/`substituted[]` 写进 `applied.fonts`，`fonts_embedded` 同时按请求名与替换名匹配 | case_01 `Arial → Arial`（本机有）；替换案例 note 写明 `Arial -> Liberation Sans (metric-compatible)` |
| D-22 | P1 | 线宽容差 12% 相对值比量化误差宽：0.72 对 0.75 只差 0.03 pt，却被放进 0.09 pt 的口袋 | 旧 `TOL["line_width_rel"]=0.12` | 改半像素量化 `max(0.03, 36/dpi)` pt，600 dpi → 0.06 pt，note 写 `half a pixel at 600 dpi = 36/600 pt` | case_01 0.72 vs 0.75，max dev 0.03 ≤ 0.06 pass；case_02 0.48 vs 0.5 pass |
| D-23 | P2 | 尺寸两维偏差不对称（宽 Δ0.005、高 Δ0.029）无解释，看着像页边距算重 | `size_contract` 只有 `delta_mm` | `applied.rounding.per_axis` 记录 `requested_px`/`fractional_part`/`added_px`/`delta_mm`；`rows[].delta_explained_mm` 与一句解释 | 宽 2007.87 px→2008（+0.13 px→0.005 mm）；高 1417.32 px→1418（+0.68 px→0.029 mm）；非页边距 |
| D-24 | P1 | 环境受限的失败与实现缺陷混在一个分母里，"缺 Ghostscript"被读成"没做" | 旧 `pooled` 把 EPS 3 项 unknown 与 CMYK fail 一起算进 88.6% | 每项带 `blocker`，`result.json.blockers[]` 汇总；`pooled` 增设 `environment_blocked`/`capability_denominator`/`capability_rate` | skill：81/88 严格、5 项环境受限（3 EPS + color_mode + font_family）、capability 81/83 = 97.6% |

## 未清零项

无。P0（D-01/02/03/05/13/14/18/20）与 P1（D-04/06/07/08/09/10/15/16/19/21/22/24）均已在 v0.7 修复并有复测记录。

## 保守判定

- `case_03_missing_font` 的三项失败要分开读：`color_mode` 与 `font_family` 带 `blocker`（本机缺 Ghostscript / 要求的字体不存在），`fonts_embedded` 是要求本身没满足，属真实缺陷，保留 fail，不降级、不隐藏。
- `case_04_eps` 的三项 unknown 是**环境缺陷**，`blocker="ghostscript"`，明确写进 `LIMITS.md` 与 `result.json.blockers`，不折算成 pass。
## 第五轮（v0.9）

| ID | 级别 | 现象 | 触发 | 修复 | 回归 |
| --- | --- | --- | --- | --- | --- |
| D-27 | P0（沟通） | 审计回复里写“COM 证据不再计分，证据仍是 mock”，与同文“8 页 LibreOffice 8/8 matched”矛盾，评审多花一轮追问真跑还是 mock | 评审第四轮 | 全文拆开写：mock 指自建案例素材，渲染证据为真跑；诚实度 20 → 19 | AUDIT_RESPONSE 第五轮第 4 节；本条目 |
| D-28 | P2（口径） | 把负例应然的 fail 计入“未通过”，形成 81/88、81/85 两个合成百分比 | 评审第五轮 | 三数分列：判断正确率 5/5、正例合规 36/36、能力边界 1 条；旧百分比作废 | `gain_report.aggregate.decision_accuracy` 与 `matrix` |

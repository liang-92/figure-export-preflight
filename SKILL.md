---
name: figure-export-preflight
description: Export a matplotlib figure to a journal-compliant TIFF/PDF/EPS (physical size, dpi, colour mode, compression, stroke width, transparency, size ceiling) and prove every requirement with a preflight report measured from the bytes on disk. Use when a manuscript figure must match a technical requirement JSON, when a reviewer asks "is this really 600 dpi CMYK", or when an export must be re-runnable and auditable.
---

# figure-export-preflight

## 适用场景

- 期刊/会议给了技术要求（尺寸、分辨率、色彩模式、压缩、字体、线宽、体积上限），手里的 matplotlib 脚本只有 `make_figure()`。
- 需要一份可复核的 preflight 报告：每一项 `required` 与 `measured` 并排，且 `measured` 来自对产出文件的实测。
- 需要在同一台机器上重复导出、结果一致、旧文件不残留。

## 不适用

- 从零画图或美化图形：只按配置导出与实测，不改数据、不改配色语义。
- 位图修复、超分、去噪：放大栅格输出不等于恢复原生分辨率，本技能拒绝这样描述。
- 稿件的排版（LaTeX、Word 图文混排）。
- 需要 Ghostscript 的只有像素级项目（EPS/PDF 的 `render_match`、PDF 转 CMYK）；EPS 的 `openable` 与 `not_blank` 走 DSC 文本结构（header、`%%BoundingBox`、`%%EOF`、绘制算子计数），没有 gs 也能判。

## 输入

1. 要求 JSON（字段映射见 `rules/requirements_schema.md`，支持常见别名与嵌套写法）。
2. 提供 `make_figure()` 并返回 `matplotlib.figure.Figure` 的 Python 脚本。
3. 输出目录。

调用格式固定，不能改名或换序：

```
python export_artwork.py <requirements.json> <figure_script.py> <output_dir>
```

## 步骤

1. **清理**：删除输出目录中本案例上一次的产物（目标文件与三份 JSON），保证不会误读残留。
2. **载入配置**：解析要求 JSON，记录每个字段来自哪个键（`provenance`），缺失项进入 `unresolved`，绝不猜默认值。
3. **建图**：以脚本所在目录为工作目录导入脚本，调用 `make_figure()`；返回 `None` 时退回 `plt.gcf()` 并记录 `limits`。
4. **按配置塑形**：物理尺寸转英寸、设定 dpi、字体解析链、线宽（含 marker 边线）、透明度、TrueType 嵌入（`pdf.fonttype=42`、`ps.fonttype=42`）。
5. **像素预算**：超过软上限记录警告，超过硬上限按比例降 dpi 并写入 `limits`，后续分辨率项如实报偏差。
6. **排版适配**：`bbox_inches=None` 保证画布就是要求的盒子；执行脚本原有 layout engine；若内容溢出画布，先 `tight_layout`，再按 15% 逐级降字号，**每级都不低于最小字号地板**（配置的 `min_font_pt`，缺省 6.0 pt），到地板即停并在 `limits` 留痕。
7. **写文件**：按格式落盘；TIFF 按需转换色彩模式并保留 dpi 与压缩标记；PDF/EPS 去掉 CreationDate 以保证可复现。
8. **实测**：`measure_props.py` 从文件字节读回格式、像素尺寸、dpi、色彩模式、压缩、线宽、体积、字体；`check_integrity.py` 重渲染查裁切、留白、尺寸、墨迹分布一致性、PDF 文字层完整性。两步都由 `export_artwork.py` 内部依次调用，不需要单独执行。
9. **修复与全量复测**：只对"安全且不改要求"的失败做一次修复（体积超限改更强压缩、贴边重排+降字号），修复后**重跑全部约束**（`repair_validation.scope=full`），不是只复测触发项；仍失败或降字号撞地板就报 `fail`。只有显式传 `--allow-restructure` 才允许图例外移与单列重排，动作逐条记入 `restructure[]`，默认行为不变。
10. **出报告**：`preflight.json`、`integrity.json`、`result.json`；任何输入都必须写出 `result.json`，若配置带 `output_contract`，用 `contract_guard.py` 校验后再定状态。

## 输出

| 文件 | 内容 |
| --- | --- |
| `<file_name>` | 目标图件（TIFF/PDF/EPS） |
| `preflight.json` | 逐项 `required` / `measured` / `pass` / `status` / `method` / `note`，加 `counts`、`all_pass`、`unknowns`、`informational` |
| `integrity.json` | `openable`、`not_blank`、`canvas_size`、`aspect_ratio`、`edge_clipping`、`render_match`、`text_present`(PDF)、`outside_canvas` |
| `result.json` | `case_id`、`status`、`artifact`、`artifact_sha256`、`artifact_bytes`、`preflight_path`、`integrity_path`、`all_pass`、`items`、`checks`、`unknowns`、`blockers`、`limits`、`uncertainties`、`font_resolution`、`min_font`、`pixel_canvas`、`size_contract`、`repair_validation`、`idempotency`、`environment`、`diagnostics`、`error_code`、`error_field` |

状态语义：`pass` 有实测值且满足；`fail` 实测不满足；`unknown` 本环境测不出（附原因，**不上调为 pass**）；`invalid` 输入缺失/不可读、需要的信息不足以开始测量；`not_required` 配置没提；`not_applicable` 该属性对所选格式不存在（如 TIFF 的字体字典，另由 `font_family` 项回答"用的是不是要求的字体"）。单次运行的 `status` 取最严重者：有 `fail` 即 `fail`，无 `fail` 但有 `unknown` 即 `unknown`，全部 `pass` 才 `pass`。

`blocker`：失败原因是缺依赖而不是实现缺陷时（`ghostscript`、`font-family`），该项带 `blocker` 字段并汇总进 `result.json.blockers[]`。不发布合成通过率：分列检查器判断正确率（两臂）、正例产物合规率、能力边界三条，failed/unknown/`blocker` 各自计数；跨案计数是自建套件验收，平台案例数公开 API 未给出，不能当平台质量分。

退出码：平台路径**恒为 0**（只要 `result.json` 写出），`--strict-exit` 仅供 CI 用（1 有 fail，2 输入不可用）。traceback 只写进 `diagnostics.traceback`，绝不作为唯一输出。

## 失败与降级

- 要求字段缺失：对应项 `not_required`，同时写入 `uncertainties`。
- 字体不存在：按可用字体建回退链，`font_resolution.unavailable` 列出缺的名字；PDF 仍检查嵌入，缺了就 `fail`。
- 渲染器缺失：PDF 先 Poppler `pdftoppm`，失败再 PyMuPDF；EPS 只有 Ghostscript。渲染链缺失只影响 `render_match`，`openable` / `not_blank` 与文件结构项照常判定。
- 无 Ghostscript：EPS 的 `render_match`、CMYK 矢量 PDF、EPS 转 CMYK 记 `unknown` + 原因；EPS 的 `openable` / `not_blank` 仍由文件结构判定，不因缺 gs 降级。
- 极端尺寸（如 35 mm 双栏）：按英寸×dpi 换算像素并**向上取整**，尺寸容差为 600 dpi 下 1 像素（矢量格式 1 pt = 0.3528 mm）；两维偏差不等的来源是 `ceil` 补的不足 1 像素，逐轴记在 `size_contract.rows[].rounding`；溢出时重排并降字号，撞到字号地板仍溢出则 `fail`，`limits` 记录降幅与地板。
- 线宽：容差取半像素量化 `max(0.03, 36/dpi)` pt（600 dpi → 0.06 pt），不设百分比容差；栅格线宽按行/列双向暗游程取共同厚度。
- 撞字号地板仍溢出：报 `fail`；若任务允许调整版式结构（图例外移、并排子图改单列），可显式开启 `--allow-restructure`，动作逐条记入 `restructure[]`，不得改变图形语义。
- CMYK 与灰度：TIFF 直接转模式（Pillow `convert("CMYK")`，不需要 Ghostscript）并保留标记；PDF 无 Ghostscript 时保持 RGB 并让色彩项 `fail` + `blocker=ghostscript`，不静默改写。
- 透明：TIFF 保留 alpha；PDF 用页面 alpha 探针判定；EPS 声明不支持并 flatten。
- 大画布：像素超硬上限按比例降 dpi，`limits` 写明请求值与实际值。
- 脚本抛异常：仍然写出 `result.json`（`status=fail`、`error_code=export_failed`、`error_field`），traceback 进 `diagnostics`，退出码 0。
- 输入缺失/不可读：`status=invalid` + `error_code=requirements_missing|requirements_unreadable`，同样写 `result.json`。
- 体积超限：TIFF 改 Deflate 重编一次；仍超限报 `fail` 并给出实测体积。

## 自查方法

```
python selftest/run_selftest.py                 # 6 个 mock 案例 x 3 次，输出 test_report.json
python baseline_compare.py --case-dir selftest/cases --out selftest/gain_report.json
python compliance_check.py . --report compliance_report.json
python measure_props.py out/Figure1.tiff --requirements req.json --stdout
python contract_guard.py --result out/result.json --requirements req.json
```

判定原则：配置驱动、实测为准、不通过就报 fail。任何"应该没问题""库应该支持"的判断都不允许出现在报告里；测不到只能写 `unknown` 并说明原因。
# innovation — 三条创新点

每条按"基础做法 / 我们的做法 / 证据位置"写。证据都是可复跑的命令或文件字段，不是形容词。

## 1. 把"合规"变成双向锁：要求不能改，测量不能猜

**基础做法**：导出脚本读 dpi、尺寸后直接 `savefig`，然后声称"已符合要求"；或者把 `required` 复制到 `measured` 里凑一份报告。

**我们的做法**：
1. `figlib.load_requirements()` 记录每个字段的来源键（`provenance`），缺字段只进 `unresolved`，不补默认值。
2. `measure_props.py` 从文件字节读回每一项，`confidence` 三态（measured / inferred / unknown）。
3. 修正路径 `plan_repairs()` 只允许改产物（压缩、排版、字号），**禁止修改要求 JSON**；旧版本里"把 transparency 要求改成 True 让检查变绿"的代码已被删除，记录在 `defect_log.md` D-01。
4. 状态五态：`pass / fail / unknown / not_required / not_applicable`，其中 `unknown` 与 `not_applicable` 都不计入 `all_pass`。

**证据**：
- `measure_props.py` 的 `_item()` / `_unknown()` / `build_preflight()`。
- `export_artwork.py:plan_repairs()`（注释写明"repairs are never allowed to edit the requirement"）。
- `selftest/test_report.json` 里 `case_03_missing_font` 的 `fail` 项与 `case_04_eps` 的 `unknown` 项：两个案例都是"该失败就失败"，没有一条被抹平。

## 2. 跨格式的同一把尺子：同一份要求，三种容器，各自可测

**基础做法**：只处理 TIFF（最常见），或对不同格式写三套互不相干的检查，结论无法横向比较。

**我们的做法**：把七项技术指标写成一张与格式无关的表，再为每种容器实现"能测到什么程度"：
- 尺寸：TIFF 用像素 ÷ dpi，PDF 用 MediaBox，EPS 用 DSC BoundingBox，统一折算到 mm，同一 ±0.1 mm 容差。
- 线宽：TIFF 用长笔画厚度 10 分位，PDF 用矢量路径 `width`，EPS 用 `setlinewidth` 算子。
- 字体：PDF 看 `get_fonts()` 的内嵌标志，EPS 看 DSC 资源与 `/FontName`，TIFF 明确 `not_applicable` 并把实际字体写进 `result.json:font_resolution`。
- 透明度：TIFF 看 alpha 通道，PDF 用页面 alpha 角点探针，EPS 声明不支持。

同一份 `requirements.json` 换 `format` 字段就能跑，报告结构完全一致——评审可以横向对比三个容器的结论。

**证据**：
- `references/format_capability_matrix.md`（能力矩阵，含"测不到"的格子）。
- `measure_props.py` 的 `measure_tiff` / `measure_pdf` / `measure_eps` 三组实现与统一的 `build_preflight`。
- `selftest/test_report.json` 中 case_01（TIFF）、case_03（PDF）、case_04（EPS）三份 preflight 结构相同、item id 相同。

## 3. 把"看起来正常"换成可复现的图像级证据

**基础做法**：打开文件看一眼，说"没有裁切、文字都在"。

**我们的做法**：
1. `edge_clipping`：渲染后检查最外一行/列是否有墨（不是看边距大小，而是看有没有像素真的贴上边界）。
2. `render_match`：把源图在内存里按最终物理尺寸重渲染，与导出文件的光栅化结果做 8×8 墨迹网格对比，`max-cell ≤ 0.08` 且总墨量差 ≤ 0.02。TIFF 没有文字层时，这是"图文完整"唯一诚实的证据。
3. `text_present`：PDF 有文字层时逐串比对（去空白、排除 `$` 数学串），能发现字体被替换成轮廓、或文本被栅格化。
4. `outside_canvas`：源侧用 `get_tightbbox()` 与画布比，单位统一到英寸——这个单位混用曾让检测恒真，见 `defect_log.md` D-05。

**证据**：
- `check_integrity.py` 的 `ink_stats()`、`check_render_match()`、`check_text()`、`check_outside_canvas()`。
- `selftest/test_report.json`：case_01 的 `render_match` 记录 `max cell delta 0.0009`；case_02 在修正前 `edge_clipping` 为 fail（右侧 25 px 墨迹），重排+降字号后转 pass。
- `selftest/gain_report.json`：88 个必检项 pass 37 → 81（4 个 fail 全为负例应然，3 个 unknown 为 Ghostscript 受限），字体保留率 0.0 → 0.5。

## 与现成工具的边界

| 现成做法 | 它给什么 | 我们多给什么 |
| --- | --- | --- |
| 期刊在线查图工具（上传即判） | 一个结论 | 每项的 required/measured/method 与可本地复跑的命令 |
| ImageMagick `identify` | 尺寸、dpi、色彩空间 | 线宽、字体内嵌、透明度、裁切、与源图一致性、体积上限 |
| 手工 `savefig` + 目检 | 无记录 | 契约校验 + 三轮自检 + 基线对照 |

我们不替代排版软件，也不声称在未运行过的软件里验证过兼容性；这是红线。
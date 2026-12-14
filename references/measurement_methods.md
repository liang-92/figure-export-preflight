# 测量方法说明（每个数字从哪来）

报告里每一项都带 `method` 字段。本文件解释这些方法为什么可信，以及它们的失效条件。

## 1. 格式识别

读前 8 个字节：TIFF 为 `II*\0` 或 `MM\0*`，PDF 为 `%PDF-`，EPS 为 `%!PS`。**不看扩展名**：`Figure.tif` 里装的是 PDF 时，报告会直接指出格式不符。

## 2. 物理尺寸

- TIFF：`像素 ÷ dpi × 25.4`。dpi 取标签 282/283（XResolution/YResolution），分辨率单位标签 296 为 3（每厘米）时换算成每英寸。
- PDF：`MediaBox` 宽高（pt）`÷ 72 × 25.4`。PyMuPDF 缺失时退化为对 `/MediaBox` 的正则解析，并把 `confidence` 标为 `inferred`。
- EPS：DSC `%%HiResBoundingBox` 优先，缺失时用 `%%BoundingBox`，`÷ 72 × 25.4`。

## 3. 分辨率

- TIFF：优先标签 282/283 与 296；没有标签则用 Pillow 的 `info['dpi']`；两者都没有就是 `unknown`。
- PDF：注释里逐张位图算 `像素宽 ÷ 显示英寸`；没有位图时判为"矢量满足"，因为不存在可采样的栅格。
- EPS：不测，固定 `unknown` 并写明"分辨率由解释器决定"。

## 4. 色彩模式

- TIFF：`Image.mode` 原样回报（`RGB` / `RGBA` / `CMYK` / `L`）。要求 RGB 时接受 RGBA，理由写在 `note`。
- PDF：统计 `page.get_drawings()` 里每个 `fill`/`color` 元组长度，1=灰度、3=RGB、4=CMYK；同时扫原始字节里的 `/DeviceCMYK`、`/DeviceRGB`、`/DeviceGray` 作为佐证。只有一种空间时给出该空间，多种并存记 `MIXED`，都没有记 `UNKNOWN`（此时检查项为 `unknown`，不是 `fail`）。
- EPS：读 `%%DocumentProcessColors`；缺失时看是否出现 `/DeviceCMYK`。

## 5. 压缩

- TIFF：标签 259 查表（1 无、5 LZW、7 JPEG、8 Deflate、32773 PackBits、32946 Deflate、34712 JPEG2000）。
- PDF：原始字节里出现的 `/Filter` 名称集合（FlateDecode / LZWDecode / DCTDecode / JPXDecode / CCITTFaxDecode）。
- EPS：声明为 `none`，并说明 PostScript 流未压缩。

## 6. 线宽

- TIFF：把图转灰度二值化，找长度 ≥ 画布 30 % 的长笔画，测其垂直厚度；取这些厚度的 10 分位（细线），再按 `px ÷ dpi × 72` 换成 pt。用分位而不是众数，是为了避免粗填充色块把统计带偏（见 defect_log D-06）。
- PDF：`page.get_drawings()['width']` 去重后全列，逐项与要求比较。
- EPS：正则取 `([\d.]+) setlinewidth`，去重后全列。

## 7. 字体

- PDF：`page.get_fonts(full=True)`，`ext != 'n/a'` 视为已内嵌；族名做大小写无关的包含匹配。
- EPS：DSC 字体资源行 + `/FontName /Xxx` + `/Xxx findfont`；出现 `/FontName` 或 `eexec` 判为内嵌。
- TIFF：不存在字体字典，检查项为 `not_applicable`；实际使用的字体文件记录在 `result.json:font_resolution.resolved_chain`。

## 8. 透明度

- TIFF：`mode in (RGBA, LA, PA)`、标签 338 ExtraSamples、`info['transparency']` 任一成立。
- PDF：把页面按 36 dpi 光栅化带 alpha 通道，取四角 alpha < 16 判为背景透明；同时看绘图透明度与 `/SMask`。
- EPS：固定 `False`，并说明 EPS 无 alpha。

## 9. 完整性与可读性（`check_integrity.py`）

| 检查 | 方法 | 判据 |
| --- | --- | --- |
| `openable` | 独立读取器解码（Pillow / PyMuPDF） | 能解码即通过 |
| `not_blank` | 与角落背景做差分，统计墨迹占比 | > 0.04 % |
| `canvas_size` | 矢量格式比页面盒（mm），栅格格式比像素 | ±0.1 mm / ±1 % |
| `aspect_ratio` | 渲染宽高比 vs 要求宽高比 | 相对偏差 ≤ 1 % |
| `edge_clipping` | 最外一行/一列是否有墨 | 任何一侧有墨即 fail |
| `render_match` | 重新在内存渲染源图，与文件渲染做 8×8 墨迹网格对比 | max-cell ≤ 0.08 且总墨量差 ≤ 0.02 |
| `text_present` | PDF 文本层 vs 源字符串（去空白、去 `$` 数学串） | 全部命中 |
| `outside_canvas` | 源图 `get_tightbbox()` vs 画布（单位统一为英寸） | 溢出 ≤ 0.5 pt |

## 10. 失效条件（必须一起读）

- 没有 Ghostscript：EPS 的 `openable`/`not_blank`/`render_match` 全为 `unknown`。
- 没有 PyMuPDF：PDF 的线宽、文字、位图 dpi 为 `unknown`，页面盒退化为正则推断。
- 字体被系统替换：`font_resolution.fallback_used=True`，PDF 的字体项会因族名不匹配而 `fail`。
- 图像本身以位图为主：`render_match` 仍有效（比的是墨迹分布），但分辨率项只能反映内嵌位图的有效 dpi。
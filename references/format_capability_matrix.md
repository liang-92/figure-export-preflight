# 格式能力矩阵

下表是"我们真的能写出来 / 真的能测回来"的能力清单，与实际运行过的自检结果一致（`selftest/test_report.json`）。空着一格不等于不阻塞，标 `unknown` 的项在报告里就是 `unknown`。

| 属性 | TIFF | PDF | EPS |
| --- | --- | --- | --- |
| 物理尺寸 | 可写（像素 = mm/25.4×dpi），实测自分辨率标签 | 可写（MediaBox），实测自页面盒 | 可写（DSC BoundingBox），实测自 DSC |
| 分辨率 | 可写可测（标签 282/283） | 无栅格时无意义，实测判为矢量满足；有内嵌位图时测有效 dpi | 无意义（解释器决定），报 `unknown` |
| RGB | 可写可测 | 可写可测 | 可写，实测靠 DSC 声明 |
| CMYK | 经 Pillow 转换，可测（mode=CMYK） | 需 Ghostscript；缺失时保持 RGB，色彩项 `fail` | 需 Ghostscript；缺失时仅报告 DSC 声明 |
| 灰度 | 可写可测（mode=L） | 可写，实测依赖颜色元组 | 可写，靠 DSC 声明 |
| 压缩 | LZW / Deflate / JPEG / none，实测标签 259 | Flate / none，实测 `/Filter` | 无（PostScript 明文流） |
| 字体嵌入 | 栅格化烧进像素，字体字典不存在 → `not_applicable`，实际使用字体记在 `result.json:font_resolution` | TrueType 嵌入（fonttype 42），实测 `/FontFile2` 与 `ext` | 生产者内嵌时以 `/FontName` 呈现，可读；未内嵌只报引用 |
| 透明度 | alpha 通道保留，实测 mode/ExtraSamples | 页面 alpha 探针 + 绘图透明度 | 不支持，flatten |
| 线宽 | 长笔画厚度实测（10 分位） | 矢量路径 `width` 实测 | `setlinewidth` 算子实测 |
| 体积上限 | 实测字节 | 实测字节 | 实测字节 |
| 重渲染查裁切 | Pillow 直接解码 | PyMuPDF 光栅化 | 需 Ghostscript，缺失即 `unknown` |
| 文字层完整性 | 无文字层 → 用墨迹分布对比源图 | 文本抽取 + 源字符串比对 | 无文字层 → 需 Ghostscript |

## 已知边界

1. TIFF 的文字不会被"提取"，只能验证渲染结果与源图墨迹分布一致（8×8 粗网格，容差 max-cell 0.08、总墨量 0.02）。
2. PDF 的 mathtext（`$...$`）以字形串写入，不参与字符串比对，避免误判。
3. EPS 的一切几何结论都依赖 DSC 头的可信度；头写错时我们不猜。
4. 没有 Ghostscript 的机器上，EPS 无法 rasterise，这是环境限制而不是产物缺陷，报告会写明。
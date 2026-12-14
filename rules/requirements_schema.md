# 配置字段 → 测量方法映射与允许误差

本文件是 `figlib.load_requirements()` 与 `measure_props.build_preflight()` 的规格说明。字段名不区分大小写、忽略标点，且允许下面的别名与任意层级嵌套（解析器会深度遍历整份 JSON）。

## 字段表

| 规范字段 | 接受的别名 | 单位 | 测量方法 | 允许误差 |
| --- | --- | --- | --- | --- |
| `file_name` | filename / output_name / artifact_name / target_file | — | 直接使用；缺失时由 `format` 推导 `figure.<ext>` | — |
| `format` | file_format / output_format / ext / extension | — | 文件头 magic bytes，不信扩展名 | 必须完全一致 |
| `width_mm` | width_mm / mm_width / physical_width_mm / width | mm | TIFF：像素 ÷ dpi；PDF：MediaBox(pt) ÷ 72；EPS：DSC BoundingBox(pt) ÷ 72 | 见下节「尺寸容差」 |
| `height_mm` | height_mm / mm_height / physical_height_mm / height | mm | 同上 | 见下节「尺寸容差」 |
| `dpi` | dpi / resolution / res / min_dpi / target_dpi | dpi | TIFF：标签 282/283/296；PDF：内嵌位图的像素 ÷ 显示英寸 | ±0.5 dpi；PDF 纯矢量时判为满足（无栅格可采样） |
| `color_mode` | color_mode / colour_mode / colorspace / cmode / mode | RGB / CMYK / GRAY | TIFF：Pillow `Image.mode`；PDF：矢量路径颜色元组长度（3=RGB,4=CMYK,1=Gray）+ 原始算子扫描；EPS：DSC `%%DocumentProcessColors` | 必须一致；RGB 接受 RGBA（仅当要求透明时） |
| `compression` | compression / compress / comp / tiff_compression | — | TIFF：标签 259；PDF：`/Filter` 名称；EPS：声明为未压缩 | 规范化后必须一致（lzw/zip→deflate/flate、jpeg→dct） |
| `fonts` | fonts / font / font_family / required_fonts | — | 两项：`font_family`（渲染时实际解析到的族名，来自 matplotlib font manager 的 applied 记录）与 `fonts_embedded`（PDF：`page.get_fonts()` 的 basefont 与 `ext!='n/a'`；EPS：DSC 资源与 `/FontName`） | 族名包含匹配；矢量格式还要求内嵌，栅格格式的 `fonts_embedded` 判 `not_applicable` |
| `line_width_pt` | line_width_pt / linewidth / stroke_width | pt | TIFF：行/列双向暗游程直方图取共同厚度（像素→pt）；PDF：`get_drawings()['width']`；EPS：`setlinewidth` 算子 | ±max(0.04 pt, 12 %) |
| `transparency` | transparency / transparent / alpha | bool | TIFF：mode/ExtraSamples(338)；PDF：页面 alpha 角点探针 + 绘图透明度；EPS：固定不支持 | 必须一致 |
| `max_size_kb` | max_size_kb / max_file_size_kb / max_size_mb / max_bytes | KB | `os.path.getsize` | ≤ 上限 |
| `min_font_pt` | min_font_pt / min_font_size / smallest_font_pt | pt | 画布上所有文字对象的最小 `get_fontsize()` | 下限：实测 ≥ 该值；配置未给时用技能缺省 **6.0 pt**，并在 `min_font_source` 写明来源 |
| `output_contract` | output_contract / contract | — | 直接传给 `contract_guard.py` | 字段齐全、类型匹配 |

## 尺寸容差

题目没给容差时按"一个像素"报，来源随结果返回（`size_contract.rows[].tolerance_source`）：

| 形态 | 容差 | 依据 |
| --- | --- | --- |
| 栅格（TIFF） | min(1 px @ 该 dpi, 0.10 mm)；600 dpi 下为 0.0423 mm | 再小的偏差也不可能被打印机分辨 |
| 矢量（PDF/EPS） | 1 pt = 0.3528 mm | 页面盒以 pt 定义，1 pt 是最小可声明单位 |
| 未给 dpi | 0.10 mm | 无法换算像素时的保守值 |

取值策略：**mm 为主单位**，目标像素数按 `ceil(mm / 25.4 × dpi)` 向上取整，落盘后再由像素反算 mm；`size_contract.rows[]` 同时记录 `target`、`target_px`、`applied_px`、`measured`、`delta_mm`、`tolerance_mm`、`tolerance_source`、`verdict`，因此 84.963 这类值可以一眼看出是 2008 px 反算的结果，而不是算错。

## 状态取值

| status | 含义 | 是否计入 all_pass |
| --- | --- | --- |
| `pass` | 有实测值且满足要求 | 是 |
| `fail` | 有实测值且不满足要求 | 否 |
| `unknown` | 本环境无法测得（缺库、缺 Ghostscript、格式无该属性可读），`note` 写原因 | 否（因此 all_pass 为 false） |
| `not_required` | 配置未提出该要求 | 否 |
| `not_applicable` | 属性对所选格式不存在（如 TIFF 的字体字典） | 否，进 `informational` |

## 解析原则

1. 同一个规范字段出现多次时，第一次出现的值生效，其余写入 `provenance.conflicts`。
2. 所有单位换算只在解析阶段做一次，后续一律用规范单位。
3. 缺字段不补默认值：写进 `unresolved` 与 `uncertainties`，对应检查项为 `not_required`。
4. 物理尺寸同时接受 `width_mm` 与 `width_in`，后者按 25.4 换算。
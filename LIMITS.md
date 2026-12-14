# LIMITS — 明确做不到的事

这份文件的目的不是免责，而是让评审能一眼看出"哪些格子是空的"。

## 环境依赖导致的未知

1. **无 Ghostscript**：EPS 的 `render_match` 为 `unknown`（像素比较必须有光栅化器）；`openable` 与 `not_blank` 改走 DSC 文本结构（`%!PS-Adobe` 头、`%%BoundingBox` 四元组、`%%EOF` 收尾、绘制算子计数），无 gs 也能判。PDF 无法转 device-CMYK，色彩项会以实测的 RGB 报 `fail`。这些项的 `blocker` 写 `ghostscript`，并汇总进 `result.json.blockers[]`；`environment.ghostscript = null`。**CMYK 本身是支持的**：TIFF 走 Pillow `convert("CMYK")`，`case_06_cmyk_tiff` 在纯 Python 栈下 pass，不需要 gs。
2. **无 Poppler `pdftoppm`**：PDF 的渲染比对退化为 PyMuPDF（同一生态），`evidence` 会写明读端引擎，不再声称独立。
3. **无 PyMuPDF**：PDF 的线宽、文字层、内嵌位图 dpi 报 `unknown`，页面盒退化为原始字节正则推断（`confidence=inferred`）。
4. **字体缺失**：只能建回退链并记录，不能变出字体。`font_family` 会如实 `fail`，PDF 的嵌入项也按实际 basefont 判定。
5. **无 Playground / Bohrium CLI**：无法下载平台题面的真实输入，只能用本地示例案例计时；这一点在 `AUDIT_RESPONSE.md` 写明，不冒充平台耗时。

## 格式本身的边界

1. **TIFF 没有字体字典**：`fonts_embedded` 为 `not_applicable`，但 `font_family` 仍回答"渲染时用的是不是要求的字体"（来自 `apply_style` 的解析链）。前者不算通过，后者才是要求本身。
2. **EPS 没有 alpha**：要求透明时 flatten 并记录，不会声称 EPS 支持透明。
3. **EPS 的分辨率不是文件属性**：解释器决定，报告固定 `unknown`。
4. **矢量 PDF 的 dpi**：没有栅格可采样，判为满足矢量要求，理由写在 `note`。

## 测量的近似

1. **TIFF 线宽**：行/列双向暗游程取共同厚度，受抗锯齿影响约 ±1 px；容差取半像素量化 `max(0.03, 36/dpi)` pt（600 dpi → 0.06 pt，1200 dpi → 0.03 pt），不设百分比。
2. **`render_match` 是粗网格**：8×8 墨迹分布能发现"整块丢失/整页错位"，发现不了单个字符错位。PDF 的读端是 Poppler（独立引擎），TIFF 的读端是 Pillow 解码（同一引擎不同编码器），后者不宣称独立。
3. **文字完整性**：PDF 走文本层比对，读端是 Poppler `pdftotext`，比对对象是**作者文本**（标题/轴标签/图例/标注）；刻度标签只统计数字 token 数量，不逐字比对，因为导出画布的物理尺寸会让刻度步长合法地变化（D-20）。TIFF/EPS 没有文本层，只能靠墨迹分布兜底，不做 OCR。
4. **压缩判定**：PDF 报的是文件里出现过的过滤器集合，不保证每个流都用它。
5. **尺寸**：容差取"目标 dpi 下 1 像素"，因此 600 dpi 的 85 mm 会落成 85.005 mm（2008 px 反算）。两维偏差不等是 `ceil` 的必然结果：`delta_mm = (1 - frac(px)) × 25.4/dpi`，85 mm 补 0.13 px、60 mm 补 0.68 px，逐轴记在 `size_contract.rows[].rounding`。
6. **幂等的边界**：`sha256` 相等只在**同机、同库版本**下成立。EPS 的 `%%CreationDate` 已归一为 1970-01-01，但字体子集前缀、zlib 输出仍可能随 FreeType/zlib 版本变化；跨环境复跑哈希不同不等于结果不稳定。

## 主动不做

1. 不改数据、不改配色语义、不重画图。
2. 不把"改 dpi 标签/插值放大"描述成恢复原生细节。
3. 不在没跑过的外部软件上声称兼容（例如"已在 Illustrator 中验证"）。
4. 不为通过检查而修改要求 JSON。

## 资源上限

- 像素硬上限 2.5 亿；超过按比例降 dpi 并在 `limits` 写明请求值与实际值。
- 单案例默认预算：模型请求 ≤ 20 次、导出+渲染 ≤ 5 分钟；超时先交已产出部分并标 `limits`。
- 包体（平台硬限）：文件数 ≤ 50、单文件 ≤ 500 KB、合计 ≤ 2 MB（由 `compliance_check.py` 扫描）。`SKILL.md` ≤ 12 KB 只是自设的可读性建议值，不是平台限制；超过只写 `warnings[]`，不影响 `ok`。
## 十一、修复动作的边界：只缩字号，不重排版式

`case_02_extreme` 是故意构造的极端负例：35 × 25 mm 画布上排三栏，7 pt 起排，降到 6.0 pt 地板后仍溢出 21.224 pt，默认 `status=fail` 是正确结果。若任务允许改版式，`--allow-restructure` 把三栏叠成单列后通过，动作记入 `restructure[]`，语义不变。

默认修复只有“降字号 + `tight_layout` 重排”，不重排版式。需要救分时显式传 `--allow-restructure`：只做两件内容不变的机械动作——图例外移、并排 axes 按原顺序叠成单列，逐条写进 `restructure[]` 并标“版式已重构，语义未改”。不做标签缩写（需要作者给缩写表），也不改数据与配色。该开关默认关，case_02 默认仍为 fail；实测开启后 case_02 由 fail 转为 pass（结构分项与完整性全过），这是版式重构的收益，不是把尺子放松。

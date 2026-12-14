# 版本记录

## v0.12 — 第八轮（当前）

- `SKILL.md`：步骤 8 写明 `measure_props.py` 与 `check_integrity.py` 由 `export_artwork.py` 内部调用；新增可选 `--allow-restructure` 说明（默认关）。
- `export_artwork.py`：新增 `--allow-restructure`，开启后图例外移、并排 axes 叠成单列，动作写入 `result.json.restructure[]`；默认路径不变。
- `check_integrity.py`：`render_match` 的参照渲染读取 `AEP_ALLOW_RESTRUCTURE`，与导出时的重构策略保持一致，避免假失败。
- `compliance_check.py`：新增 `markdown_fence` 扫描（围栏偶数、收尾不带语言标记）；`skill_md_kb` 默认 8 → 12，并注明是自设可读性建议值。
- `figlib.py`：`environment_probe()` 新增 `ghostscript_version`（`gs --version`）；本机无 gs 时为 `null`，EPS 的 `render_match` 记 `unknown`、`openable` / `not_blank` 走结构判定，`blockers[]` 写 `ghostscript`。
- `baseline_compare.py`：`aggregate` 新增 `positive_compliance`（只含正例 case_01 + case_06，36/36）与 `capability_boundaries`（case_02 一条），不再发布合成通过率。
- `check_integrity.py`：EPS 的 `openable` / `not_blank` 改走 DSC 文本结构，gs 仅 `render_match` 必需；`export_artwork.py` 补写 `%%EOF`。
- `case_02` 的构造过程写入 `expect.json.construction`（脚本、输入、降字步骤、地板、溢出量、复现命令）。
- `case_05` 计入两项结果契约（`result.json` 写出、退出码与错误码），矩阵由 88 格变为 90 格：85 pass + 4 fail + 1 unknown。
- `SKILL.md` 降级节补“渲染器缺失：PDF Poppler→PyMuPDF，EPS 只有 Ghostscript”；`AUDIT_RESPONSE.md` 补 S06 四维达成度表。
- 四维表第一行改为“条件达成（RGB 完全 / CMYK 条件）”：CMYK 路径未跑通，不再写成完全达成；EPS 字体/色彩的文本判定列入第二次提交前。
- 包体压缩：删冗余表述，文件数不变（44）；`SKILL.md` 的 8192 是自设可读线，不是平台线，现改为 12 KB 建议值，平台硬限是 50 文件 / 500 KB 单文件 / 2 MB 合计。

## v0.9 — 第五轮

- 口径三数分列：检查器判断正确率 5/5、正例产物合规率 36/36、能力边界 1 条；旧的合成通过率全部废止。
- case_02 定性为“故意构造的极端负例”，用于验证检查器报错，不计入正例合规率；默认只降字号，`--allow-restructure` 可改版式并留痕。
- 诚实度 20 → 19（措辞失真 D-27），总分 96.0 → 95.0，最坏情形下界 86.0 → 85.0。

## v0.8 — 第四轮

- 验收改为两臂：正例判 pass、负例判 fail 各自计正确，unknown 单列。决策正确率 5/5；全案计数只作覆盖参考。
- `gain_report` 新增 `aggregate.decision_accuracy` 与 `aggregate.matrix`（案例 × 检查项逐格状态），88 可逐格数出。
- `case_02` 是故意构造的极端负例（35×25 mm 三栏、6.0 pt 地板后仍溢出 21.224 pt），移出“未通过”，计入负例臂。
- 自评账补齐 92.9 → 96.0 的逐项增量。

## v0.7 — 第三轮评审整改

- 文字层改由 **Poppler `pdftotext`** 读取（与 matplotlib 无共享代码），PyMuPDF 仅作兜底；比对对象改为**作者文本**（标题/轴标签/图例/标注），刻度标签改由数字 token 计数证明存在——此前把探针画布的刻度当期望值，导致 `text_present` 误报（D-20）。
- 新增 `case_06_cmyk_tiff`：600 dpi、85×60 mm、**CMYK 由 Pillow 写入**、LZW，纯 Python 栈全过，证明色彩维度不依赖 Ghostscript；PDF+CMYK 仍因缺 gs 记 `blocker="ghostscript"`。
- 每个检查项带 `blocker` 字段，`result.json.blockers[]` 汇总；通过率新增 **capability 分母**（剔除环境受限项）与环境受限计数并列，环境限制不再混算成"实现未做"（D-24）。
- 线宽容差改为**半像素量化** `max(0.03, 36/dpi)` pt（600 dpi → 0.06 pt），删掉原来 12% 的相对容差；`0.72 vs 0.75` 差 0.03 pt 落在容差内，来源写进 note。
- `size_contract.rows[].rounding` 记录 `requested_px`/`fractional_part`/`added_px`/`delta_mm` 与一句解释，宽度 0.005 mm 与高度 0.029 mm 的不对称由 `ceil` 补的 0.13 px 与 0.68 px 解释（D-25）。
- `font_family` 用 `figlib.discover_font()` 的 exact→大小写→子串→metric-compatible 别名链，替换关系写进 `limits`；`fonts_embedded` 同时按请求名与替换名匹配 basefont。
- 分母口径写明：公开 API 只给 S06 一条 dataset 引用、无逐案例清单，跨案 pooled 是**自建套件验收率**，不是平台案例数。

## v0.6 — 评审整改

- `result.json` 成为硬契约：任何输入都写出，`status` 增加 `invalid`，带 `error_code`/`error_field`/`message`；traceback 只进 `diagnostics`；平台路径退出码恒 0，`--strict-exit` 仅 CI。
- 字号地板：`DEFAULT_MIN_FONT_PT = 6.0`，`shrink_text()` 到地板即停；修复后**全量重读**（`repair_validation.scope=full`），撞地板仍溢出即 `fail`。
- 尺寸契约：mm 主单位、像素 `ceil` 向上取整、`size_contract.rows[]` 四列（目标/实测/容差/判定），容差来源写到字符串里。
- 新增 `font_family` 检查项：回答"用的是不是要求的字体"，与"字体是否内嵌"分离。
- 栅格线宽改为双轴共现直方图，修复填充柱体污染（D-16）。
- EPS 归一 `%%CreationDate`，四案三次 sha256 全等（D-17）。
- 通过率重算：跨案单一分母 70，`unknown` 不算通过，`not_measured` 单列（D-19）。
- 渲染比对写明两端：matplotlib Agg 缓冲 vs Poppler（PDF，独立引擎）/ Pillow（TIFF）。
- 新增 `environment` 运行时探测（Ghostscript / Poppler / PyMuPDF / 字体链）。

## v0.5 — 自检口径修正与极端尺寸适配

- 修正 `not_applicable` 语义：TIFF 的字体字典不存在时不再计为失败，也不计为通过，单独进 `informational`。
- 像素线宽改为 10 分位统计，粗填充色块不再污染线宽测量。
- 加上 `render_match`：把导出文件与源图的内存渲染做 8×8 墨迹分布对比，替代"TIFF 无文本层即 unknown"。
- 修复 `canvas_size` 对矢量格式的误判：PDF/EPS 比页面盒（mm），不比像素。
- 修复 `get_tightbbox()` 与 `figure.bbox` 单位混用（英寸 vs 像素），该缺陷曾让溢出检测恒为通过。
- 极端尺寸（35×25 mm）增加"重排 + 15 % 降字号"的修正路径，并在 `limits` 记录降幅。
- PDF 色彩模式改为读矢量路径颜色元组长度，`UNKNOWN` 时状态为 `unknown` 而非 `fail`。
- PDF 透明度改为页面 alpha 角点探针，透明背景可被实际测出。
- EPS 增加 `setlinewidth` 与 `/FontName` 解析，线宽与内嵌字体从"测不到"变为"可测"。
- rcParams 在每次导出后复位：同一进程连续跑多个案例结果一致（D-04）。

## v0.4

- 自检加入内容指纹（`content_fingerprint`）：忽略 PDF/EPS 创建时间，判断"同一张图"。
- `repair` 从"改要求"改为"只改产物"：禁止通过修改需求 JSON 让检查变绿。
- 加入 `plan_repairs`，修正动作与实测失败项一一对应。

## v0.3

- 加入 `baseline_compare.py`（naive 基线 vs 本技能）与 `gain_report.json`。
- 加入 `compliance_check.py` 六项扫描。
- 固定 TIFF 落盘模式：按需转 RGB/CMYK/GRAY，alpha 仅在要求透明时保留。

## v0.2

- 引入 `preflight.json` 结构：`required` / `measured` / `pass` / `status` / `method` / `note`。
- 引入 `unknown` 语义与 `counts`／`all_pass`。

## v0.1

- 最小闭环：读配置、建图、按 dpi 与尺寸导出、写 `result.json`。
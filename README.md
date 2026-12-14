# figure-export-preflight

把一个只有 `make_figure()` 的 matplotlib 脚本，按期刊技术要求导出成 TIFF / PDF / EPS，并把"到底达标没有"变成一份可以逐项复核的实测报告。

## 它解决什么

投稿被退回来最常见的一句是"图的分辨率/色彩模式不符合要求"，而作者手上只有一张看起来没问题的图。这个技能把这条链子拆成可测的七件事：格式、物理尺寸、分辨率、色彩模式、压缩、线宽、体积；再加三件容易漏的：矢量与字体、透明度、有没有被裁切。

## 目录

```
figure-export-preflight/
├── SKILL.md                     入口说明（平台挂载用）
├── export_artwork.py            主入口：export_artwork.py <要求.json> <作图脚本.py> <输出目录>
├── measure_props.py             分格式实测；测不到返回 unknown + 原因
├── check_integrity.py           重渲染、裁切、文字、与源图墨迹一致性
├── contract_guard.py            output_contract 校验，缺字段非零退出
├── baseline_compare.py          naive 基线与本技能的公平对照
├── compliance_check.py          六项包体合规扫描
├── figlib.py                    配置解析、像素预算、内容指纹
├── rules/requirements_schema.md 字段 → 测量方法映射与容差
├── references/                  格式能力矩阵、测量方法说明
├── selftest/                    5 个 mock 案例 × 3 次运行 + test_report.json + gain_report.json
└── examples/                    一份导出配置与示意调用
```

## 快速开始

```
python export_artwork.py examples/requirements_example.json examples/figure_demo.py out/
```

产物：`out/Figure1.tiff`、`out/preflight.json`、`out/integrity.json`、`out/result.json`。退出码 0 表示图已产出（检查项是否全过看 `result.json:status`），2 表示没产出，3 表示 `result.json` 不满足下发契约。

## 设计原则

1. **配置驱动**：dpi、尺寸、色彩模式、压缩、线宽、体积上限全部来自要求 JSON，代码里没有默认常量。
2. **实测为准**：`measured` 一律读文件字节，不从要求回填；测不到写 `unknown` 加原因。
3. **不通过就报 fail**：`all_pass` 要求每一项都 `pass`，`unknown` 也算不通过。
4. **可复现**：先清理旧产物再导出，PDF/EPS 去掉创建时间，重跑得到同一份内容（`selftest/test_report.json` 里有三次运行的指纹）。

## 自检结果（本机实测，可复跑）

| 案例 | 场景 | 结果 |
| --- | --- | --- |
| case_01_normal | 85×60 mm / 600 dpi / RGB / LZW | 9 项 pass，1 项 not_applicable，integrity 7 项 pass |
| case_02_extreme | 35×25 mm / 1200 dpi / CMYK / LZW | 修排后全 pass（含裁切与墨迹一致性） |
| case_03_missing_font | 90×70 mm PDF / CMYK / 字体不存在 / 透明 | 如实 fail：色彩、字体、文字层；不假装通过 |
| case_04_eps | 120×80 mm EPS / RGB | 几何与体积 pass；渲染类 3 项 unknown（本机无 Ghostscript） |
| case_05_broken | 脚本抛异常 | 退出码 2，`result.json` 记 `status=failed` |

基线对照（同一输入、同一机器）：6 个案例共 88 个必检项，naive 基线 37 pass / 38 fail / 3 unknown / 10 未测量，本技能 81 pass / 4 fail / 3 unknown / 0 未测量；技能的 4 个 fail 全在负例（case_02 一项、case_03 三项），是应然结果，不按缺陷计。字体保留率 0.0 → 0.5（TIFF 不适用故不计入），耗时 0.28 s → 0.69 s（代价是测量本身）。

## 依赖

Python 3.10+、matplotlib、Pillow、numpy；PDF 实测建议 PyMuPDF；EPS 栅格化与 PDF 转 CMYK 需要 Ghostscript，没有就降级为 `unknown`。
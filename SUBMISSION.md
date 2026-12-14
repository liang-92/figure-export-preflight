# SUBMISSION

## 好任务

论文图件的"技术要求"是一份没人替你验的合同：600 dpi、85 mm 单栏、CMYK、LZW、字体内嵌、线宽 0.75 pt、不超过 4 MB。作者通常只有一张 `savefig` 出来的图，和一句"应该没问题"。问题在于这句话无法被复核：图被裁了、颜色被静默转成 RGB、字体变成 Type3 轮廓、文件超了 5 MB，全都要等期刊退稿才发现。

这个任务的价值不在"导出"，而在**让"达标"这件事有证据**：每一项要求有实测值、有测量方法、有不达标时的原因，且换一台机器能重跑出同样的结论。

## 好作品

一个配置驱动的导出器 + 一套只读文件的测量器，五态结论（pass / fail / unknown / not_required / not_applicable），修正只改产物不改要求。

- 入口固定：`python export_artwork.py <requirements.json> <figure_script.py> <output_dir>`。
- 三种容器同一把尺子：TIFF / PDF / EPS 的尺寸、dpi、色彩、压缩、线宽、字体、透明度、体积，逐项可测；测不到的写 `unknown` 加原因（例如没有 Ghostscript 时的 EPS 栅格化）。
- 图像级证据：`edge_clipping` 看最外一行/列有没有墨，`render_match` 把文件与源图按同一物理尺寸重渲染后做 8×8 墨迹网格对比，`text_present` 逐串核对 PDF 文本层。
- 可复现：导出前清理旧产物，PDF/EPS 去掉创建时间，自检里的 5 个案例各跑 3 次内容指纹一致。
- 内部审计：`defect_log.md` 记录 12 条缺陷（4 条 P0、6 条 P1）全部闭环，每条都有现象、证据、修复、复测。

## 好效果

同一输入、同一台机器，naive 基线（默认 `savefig`）与本技能对照（`selftest/gain_report.json`）：

| 指标 | 基线 | 本技能 | 差值 |
| --- | --- | --- | --- |
| 必检项 pass 计数（88 项） | 37 | 81 | +44 |
| 字体保留率（可测案例） | 0.0 | 0.5 | +0.5 |
| 裁切率 | 0.0 | 0.0 | 0 |
| 单案例耗时 | 0.28 s | 0.69 s | +0.41 s |

技能侧 4 个 fail 全在负例（case_02 一项、case_03 三项），是检查器应然判负，不计缺陷；3 个 unknown 为 EPS 渲染项，缺 Ghostscript。

耗时增加是测量本身的成本，换来的是每一项都有实测依据；基线之所以"快"，是因为它什么都没查。

真实案例（本机实测，命令与产物均可复跑）：

- 85×60 mm / 600 dpi / RGB / LZW：9 项 pass、1 项 not_applicable，`render_match` 最大单元格偏差 0.0009，全链路 status=pass。
- 35×25 mm / 1200 dpi / CMYK：修排前右侧 25 px 墨迹触边，重排 + 15 % 降字号后全 pass，降幅写进 `limits`。
- 90×70 mm PDF / CMYK / 字体不存在：如实 fail（色彩 RGB、字体缺失、文本层 9/19），没有一项被抹平。
- 120×80 mm EPS：几何与体积 pass，渲染类 3 项 unknown 并注明"本机无 Ghostscript"。
- 脚本抛异常：退出码 2，`result.json` 记 `status=failed` + traceback 尾部，不留半成品。

## 不声称的事

没有在任何未运行过的外部软件里验证过兼容性；没有把插值放大说成恢复原生分辨率；没有为了通过检查而修改要求 JSON。
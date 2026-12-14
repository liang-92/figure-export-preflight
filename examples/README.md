# examples（示例，非真实期刊要求）

## 文件

- `requirements_example.json`：单栏 85×60 mm、600 dpi、RGB、LZW、Arial、线宽 0.75 pt、上限 4 MB，并带一份 `output_contract`。
- `figure_demo.py`：只实现 `make_figure()` 的作图脚本，不含任何 dpi/尺寸/色彩设置。

## 调用

```
python export_artwork.py examples/requirements_example.json examples/figure_demo.py out/
```

## 示意输出

```
[export_artwork] pass: <out>/Figure1.tiff
[export_artwork] preflight counts {'pass': 9, 'not_applicable': 1, ...}, integrity counts {'pass': 7, ...}
```

`out/preflight.json` 节选：

```json
{
  "items": [
    {"id": "format", "required": "TIFF", "measured": "TIFF", "status": "pass", "method": "magic-bytes"},
    {"id": "size_width_mm", "required": 85.0, "measured": 84.963, "status": "pass",
     "note": "delta -0.037 mm (tol 0.1 mm)", "method": "pixel-size / dpi"},
    {"id": "line_width_pt", "required": 0.75, "measured": 0.72, "status": "pass",
     "note": "1 distinct widths, max deviation 0.03 pt (tol 0.09 pt)"},
    {"id": "fonts_embedded", "required": ["Arial"], "measured": null, "status": "not_applicable",
     "note": "raster format: glyphs are baked into pixels ... recorded in result.json:font_resolution"}
  ],
  "counts": {"pass": 9, "fail": 0, "unknown": 0, "not_required": 0, "not_applicable": 1},
  "all_pass": true
}
```

`out/result.json` 的 `contract` 字段会由 `contract_guard.py` 校验，缺字段时导出脚本退出码为 3。

## 换成自己的图

1. 复制 `figure_demo.py`，把 `make_figure()` 换成自己的绘图函数；不要在脚本里设 dpi 或 `figsize`（会被配置覆盖，覆盖行为记录在 `result.json:notes`）。
2. 复制 `requirements_example.json`，改尺寸、dpi、色彩模式、压缩、字体、线宽、体积上限。
3. 跑一次，先看 `preflight.json` 的 `counts`，再看 `integrity.json` 里有没有 `fail`；`unknown` 项看 `note` 是否属于本机缺依赖。
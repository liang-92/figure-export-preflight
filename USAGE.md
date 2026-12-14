# USAGE — 命令行手册

所有脚本都按"从包根目录运行"编写；平台侧包根为 `/app/submission`，本地为包目录本身。

## 1. 主入口

```
python export_artwork.py <requirements.json> <figure_script.py> <output_dir>
```

参数顺序固定，不接受改名。输出目录不存在会自动创建。

| 退出码 | 含义 |
| --- | --- |
| 0 | 图件已产出（可能带 fail/unknown，看 `result.json`） |
| 2 | 没产出（脚本异常、格式不支持） |
| 3 | 产出但 `result.json` 不满足 `output_contract` |

`result.json` 关键字段：

```json
{
  "case_id": "case_01_normal",
  "status": "pass | partial | fail | failed",
  "artifact": "<绝对路径>",
  "preflight_path": "<绝对路径>",
  "integrity_path": "<绝对路径>",
  "all_pass": true,
  "items": {"format": {"required": "TIFF", "measured": "TIFF", "status": "pass"}},
  "checks": {"edge_clipping": "pass"},
  "unknowns": [],
  "limits": [],
  "font_resolution": {"requested": ["Arial"], "resolved_chain": ["Arial"], "unavailable": []},
  "repair_actions": []
}
```

`status` 规则：`pass` = 预检与完整性全过；`fail` = 至少一项 fail；`partial` = 没有 fail 但有 unknown；`failed` = 没产出。

## 2. 只测量，不导出

```
python measure_props.py out/Figure1.tiff --stdout
python measure_props.py out/Figure1.tiff --requirements req.json --out preflight.json
```

不带 `--requirements` 时输出原始测量（每项 `value/method/confidence/note/evidence`）；带时输出对比后的 preflight。

## 3. 只查完整性

```
python check_integrity.py out/Figure1.pdf --requirements req.json --figure-script fig.py --out integrity.json
```

`--figure-script` 可选；不给时 `render_match` 与 `text_present` 只能报 unknown。

## 4. 契约校验

```
python contract_guard.py --result out/result.json --requirements req.json
python contract_guard.py --result out/result.json --contract contract.json --report guard.json
```

支持四种契约写法：字段名列表、字段→规格字典、JSON Schema 子集（`required` + `properties`）、`{"fields": [...]}`。缺字段或类型不符退出码 1；`null` 值会被列出但不判错（那是"测不到"的诚实表达）。

## 5. 基线与本技能对照

```
python baseline_compare.py --case req1.json fig1.py --case req2.json fig2.py --workdir work --out gain_report.json
python baseline_compare.py --case-dir selftest/cases --out selftest/gain_report.json
```

基线 = 默认 `savefig`（不设 dpi、尺寸、字体、色彩、压缩）；两条路径的产物都留在 `workdir/<case>/{baseline,skill}` 下，便于人工打开对照。

## 6. 自检与合规

```
python selftest/run_selftest.py --keep          # 5 案例 × 3 次，--keep 保留产物便于翻查
python compliance_check.py . --report compliance_report.json
```

`--keep` 时产物留在临时目录（报告里给出路径），交付前请删除或让下一次不带 `--keep`。

## 7. 作为库调用

```python
import figlib, export_artwork
req = figlib.load_requirements("req.json")          # 规范化后的配置
code = export_artwork.main(["req.json", "fig.py", "out"])   # 等价于命令行
```

`figlib.content_fingerprint(path)` 给出忽略元数据日期后的内容指纹，用于判断两次导出是否"同一张图"。
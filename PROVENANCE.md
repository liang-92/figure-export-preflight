# Provenance

本仓库是提交用冻结包的公开镜像，内容可直接对照验收。

| 项 | 值 |
| :-- | :-- |
| 冻结包文件名 | `A_figure-export-preflight_v0.12_submission.zip` |
| 冻结包字节 | 130077 |
| 冻结包 SHA256 | `24BEDB9FE380A2090D204E72A51261954F3BD8F5ABFED2B1332D9DE387AF3A80` |
| 包内文件数 | 44 |
| 包内合计字节 | 399821 |
| 对应 tag | `v0.12` |

除本文件外，仓库内容与冻结包一致。入库前已做远端与本地的逐字节比对：`SKILL.md` 8718 B、`export_artwork.py` 48140 B，SHA256 均相等，未发生换行符转换或编码改写。

## 版本规则

提交后到分数回来前，冻结包不改名、不覆盖、不重打包。后续版本另开 tag，不在 `v0.12` 上修改。

## 自检入口

    python selftest/run_selftest.py

    python compliance_check.py --root .

## 边界

平台对接部分（office-renderer / pdf-text-tool）的证据来自本地桩，真机未验。本仓库不改变这一结论。
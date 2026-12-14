"""示例作图脚本（示例）：只负责画图，不关心 dpi、尺寸、色彩模式。

调用方式见 examples/README.md：

    python export_artwork.py examples/requirements_example.json examples/figure_demo.py out/
"""

import numpy as np
import matplotlib.pyplot as plt


def make_figure():
    rng = np.random.default_rng(42)
    x = np.linspace(0, 12, 120)
    figure, axis = plt.subplots(figsize=(6, 4))
    axis.plot(x, np.sin(x), label="signal A", linewidth=0.8)
    axis.plot(x, np.cos(x) * 0.7, label="signal B", linewidth=0.8)
    axis.fill_between(x, np.sin(x) - 0.15, np.sin(x) + 0.15, alpha=0.25, linewidth=0)
    axis.set_xlabel("time (s)")
    axis.set_ylabel("amplitude (a.u.)")
    axis.set_title("demo figure")
    axis.legend(frameon=False, fontsize=8)
    axis.text(0.5, 0.92, f"n = {rng.integers(20, 40)}", transform=axis.transAxes, ha="center")
    figure.tight_layout()
    return figure
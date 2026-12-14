"""Mock figure for case_02: 35 mm double-column artwork with small type.

The size is intentionally hostile: three panels inside 35 mm means the type
must survive a heavy downscale, and 1200 dpi CMYK means the file is big.
"""

import numpy as np
import matplotlib.pyplot as plt


def make_figure():
    rng = np.random.default_rng(11)
    figure, axes = plt.subplots(1, 3, figsize=(8, 5))
    labels = ["control", "treated", "rescue"]
    for axis, label in zip(axes, labels):
        values = rng.normal(1.0, 0.15, 8)
        axis.bar(np.arange(8), values, width=0.7)
        axis.errorbar(np.arange(8), values, yerr=0.1, fmt="none", capsize=2)
        axis.set_title(label, fontsize=9)
        axis.set_xlabel("replicate", fontsize=8)
        axis.set_ylabel("fold change", fontsize=8)
        axis.tick_params(labelsize=7)
    figure.suptitle("dose response", fontsize=10)
    figure.tight_layout()
    return figure
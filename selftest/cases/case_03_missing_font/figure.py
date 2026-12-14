"""Mock figure for case_03: vector PDF, transparent background, absent typeface.

The case is built to fail honestly: the requested family does not exist in the
environment and a device-CMYK vector PDF needs Ghostscript, which is not
guaranteed. The report must say unknown/fail instead of claiming a pass.
"""

import numpy as np
import matplotlib.pyplot as plt


def make_figure():
    rng = np.random.default_rng(3)
    figure, axis = plt.subplots(figsize=(6, 4.5))
    x = np.linspace(0, 4 * np.pi, 200)
    axis.plot(x, np.sin(x), label=r"$\sin x$")
    axis.plot(x, np.cos(x) * 0.6, label=r"$\cos x$")
    axis.scatter(rng.uniform(0, 12, 25), rng.uniform(-1, 1, 25), s=12, label="samples")
    axis.set_xlabel("phase")
    axis.set_ylabel("amplitude")
    axis.set_title("transparent vector figure")
    axis.legend(frameon=False, fontsize=8)
    figure.tight_layout()
    return figure
"""Mock figure for case_06: print-oriented raster export.

Single panel, one annotation, a legend and a colourbar-free palette, so the
converted CMYK TIFF still has to keep text, strokes and the image extent.
"""

import numpy as np
import matplotlib.pyplot as plt


def make_figure():
    rng = np.random.default_rng(11)
    figure, axis = plt.subplots(figsize=(4, 3))
    x = np.linspace(0, 12, 90)
    for index, label in enumerate(("run 1", "run 2")):
        axis.plot(x, np.sin(x + index) + rng.normal(0, 0.05, x.size),
                  label=label, linewidth=0.72)
    axis.set_xlabel("elapsed time (min)")
    axis.set_ylabel("normalised response")
    axis.set_title("print proof")
    axis.annotate("peak", xy=(1.57, 1.0), xytext=(3.2, 1.35),
                  arrowprops={"arrowstyle": "-", "linewidth": 0.5})
    axis.legend(frameon=False, fontsize=7)
    figure.tight_layout()
    return figure
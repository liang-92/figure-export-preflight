"""Mock figure for case_04: EPS target, no resolution requirement.

EPS is a vector container: there is no raster resolution to satisfy and no
alpha channel. The case checks that the exporter does not invent either.
"""

import numpy as np
import matplotlib.pyplot as plt


def make_figure():
    rng = np.random.default_rng(5)
    figure, axes = plt.subplots(1, 2, figsize=(7, 4.5), sharey=True)
    for axis, marker in zip(axes, ("o", "^")):
        axis.plot(rng.normal(0, 1, 30), rng.normal(0, 1, 30), marker, markersize=3,
                  linestyle="none", label=f"batch {marker}")
        axis.set_xlabel("component 1")
        axis.grid(True, linewidth=0.4)
        axis.legend(frameon=False, fontsize=7)
    axes[0].set_ylabel("component 2")
    figure.tight_layout()
    return figure
"""Mock figure for case_01: two panels, thin lines, legend, axis labels.

This file mimics what the platform hands to export_artwork.py: a script that
exposes make_figure() and returns a matplotlib Figure. Nothing in here knows
about dpi, physical size or colour mode - that is the exporter's job.
"""

import numpy as np
import matplotlib.pyplot as plt


def make_figure():
    rng = np.random.default_rng(7)
    figure, axes = plt.subplots(1, 2, figsize=(6, 4))
    for axis in axes:
        for label in ("sample A", "sample B"):
            axis.plot(
                np.linspace(0, 10, 60),
                rng.normal(0, 1, 60).cumsum(),
                label=label,
                linewidth=0.8,
            )
        axis.set_xlabel("time (s)")
        axis.set_ylabel("signal (mV)")
        axis.set_title("panel")
        axis.legend(frameon=False, fontsize=7)
    figure.tight_layout()
    return figure
"""Mock figure for case_05: deliberately broken input.

A case file that raises is the cheapest way to prove the exporter fails loudly
instead of shipping a half-written artefact.
"""

import matplotlib.pyplot as plt


def make_figure():
    figure, axis = plt.subplots()
    axis.plot([0, 1, 2], [0, 1, 0])
    raise RuntimeError("upstream figure script is broken on purpose (selftest case_05)")
    return figure
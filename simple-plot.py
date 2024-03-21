import matplotlib

import os

os.environ["QT_API"] = "pyqt5"
matplotlib.use("module://backend_qtqt")

# Now you can use this backend with pyplot
import matplotlib.pyplot as plt

fig = plt.figure()

ax = fig.add_axes([0.1, 0.1, 0.8, 0.8])
ax.plot([1, 2, 3, 4], [1, 4, 2, 3])

from matplotlib.lines import Line2D

fig.add_artist(
    Line2D([0.1, 0.9], [0.1, 0.9], color="pink", transform=fig.transFigure, lw=4)
)


from matplotlib.patches import Rectangle, Ellipse

fig.add_artist(
    Rectangle(
        (0.2, 0.25),
        0.6,
        0.4,
        transform=fig.transFigure,
        facecolor="yellow",
        alpha=0.5,
        edgecolor="none",
        linewidth=0,
    )
)


ellipse = Ellipse(
    xy=(0.2, 0.4),
    width=0.36,
    height=0.12,
    edgecolor="r",
    fc="coral",
    alpha=0.2,
    lw=2,
    transform=ax.transAxes,
)
ax.add_patch(ellipse)

fig.suptitle("Look! A QPainter drawn figure... no Agg here ($\\alpha > \\beta$)")

plt.show()

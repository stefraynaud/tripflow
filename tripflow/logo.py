"""The logo, drawn with matplotlib: a "t" traced like a trip, on a globe,
crossed by a flight. It is the application's icon and signs the maps.

    python tripflow/logo.py icon.png

It is drawn when needed; no image is kept in the repository."""

import sys

import numpy as np

NIGHT, GLOBE, TRAIL, STOP, LIGHT = "#111827", "#1f3a5f", "#b45cff", "#9400d3", "#f9fafb"


def _bezier(start, control, end, n=300):
    t = np.linspace(0, 1, n)[:, None]
    return (1 - t) ** 2 * np.array(start) + 2 * (1 - t) * t * np.array(control) + t ** 2 * np.array(end)


def save(path, size=1024):
    """Write the icon as a transparent PNG of size x size pixels."""
    # here, not above: the server imports this module and must not load matplotlib
    from matplotlib.figure import Figure
    from matplotlib.patches import Circle, FancyBboxPatch

    fig = Figure(figsize=(size / 100, size / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    scale = size / 600  # line widths are in points: keep them in proportion

    # the margin around the tile is the one of macOS icons
    ax.add_patch(FancyBboxPatch((.1, .1), .8, .8, boxstyle="round,pad=0,rounding_size=.18",
                                fc=NIGHT, ec="none"))
    ax.add_patch(Circle((.5, .5), .34, fc=GLOBE, ec="none"))

    def trail(points, width, color, zorder):
        ax.plot(*points.T, color=color, lw=width * scale, solid_capstyle="round", zorder=zorder)

    stem = np.vstack([[(.44, .75), (.44, .40)], _bezier((.44, .40), (.44, .25), (.66, .29))])
    trail(stem, 34, TRAIL, 3)
    flight = _bezier((.20, .53), (.47, .73), (.80, .62))
    trail(flight, 15, LIGHT, 4)
    ax.add_patch(Circle(flight[-1], .065, fc=LIGHT, ec="none", zorder=5))
    ax.add_patch(Circle(flight[-1], .040, fc=STOP, ec="none", zorder=6))

    fig.savefig(path, transparent=True)


if __name__ == "__main__":
    save(sys.argv[1] if len(sys.argv) > 1 else "icon.png")

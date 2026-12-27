# Copyright 2026 Stephane Raynaud
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Animation of a long trip on a globe that turns to follow the traveller.

The earth is prepared once as a flat texture, then wrapped on an orthographic
globe for each frame: far faster than redrawing a cartopy map per frame."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .model import Route, Step
from .render import (add_progress_text, add_title, draw_trail_shadow, format_progress,
                     label_text_for, save_animation, spherical_center)

logger = logging.getLogger(__name__)

EARTH_RADIUS_KM = 6371.0
MAX_CAMERA_LAT = 60.0   # nearer to a pole, a north-up view would spin
MAX_TILE_ZOOM = 5
MIN_HALF_VIEW = 0.15    # earth radii: closer, the world texture gets blurry


def view_basis(lon: float, lat: float) -> np.ndarray:
    """Rows: the east, north and toward-the-viewer unit vectors of a globe seen
    from above (lon, lat)."""
    lon, lat = np.radians(lon), np.radians(lat)
    return np.array([[-np.sin(lon), np.cos(lon), 0.0],
                     [-np.sin(lat) * np.cos(lon), -np.sin(lat) * np.sin(lon), np.cos(lat)],
                     [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)]])


def orthographic(basis: np.ndarray, lon, lat) -> tuple[np.ndarray, np.ndarray]:
    """Screen position, in earth radii, of points; NaN on the hidden side."""
    lon, lat = np.radians(lon), np.radians(lat)
    xyz = np.array([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])
    x, y, z = np.tensordot(basis, xyz, axes=1)
    return np.where(z >= 0, x, np.nan), np.where(z >= 0, y, np.nan)


def fitting_half_height(looks, lon, lat, aspect: float, padding: float) -> float:
    """The smallest half height, in earth radii, of a view showing all the points
    from each of the (lon, lat) camera positions, with `padding` around them
    (a share of their size, on each side, as on flat maps)."""
    needed = 0.0
    for look_lon, look_lat in looks:
        x, y = orthographic(view_basis(look_lon, float(np.clip(look_lat, -MAX_CAMERA_LAT, MAX_CAMERA_LAT))),
                            lon, lat)
        if np.isnan(x).any():  # some are behind the globe: show all of it
            needed = np.inf
        else:
            needed = max(needed, np.abs(x).max() / aspect, np.abs(y).max())
    return float(np.clip((1 + 2 * padding) * needed, MIN_HALF_VIEW, 1.05 / min(aspect, 1.0)))


def tile_texture(source: str, zoom: int) -> np.ndarray:
    """The whole world as one Web Mercator image."""
    from cartopy.io.img_tiles import GoogleTiles, OSM

    tiler = OSM() if source == "osm" else GoogleTiles(style="satellite")
    n = 2 ** zoom
    world = np.zeros((256 * n, 256 * n, 3), dtype=np.uint8)
    logger.info("fetching %d basemap tiles (zoom %d)", n * n, zoom)

    def fetch(xy):
        x, y = xy
        image = np.asarray(tiler.get_image((x, y, zoom))[0].convert("RGB"))
        world[y * 256:(y + 1) * 256, x * 256:(x + 1) * 256] = image

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(fetch, [(x, y) for x in range(n) for y in range(n)]))
    return world


def vector_texture(theme: dict) -> np.ndarray:
    """The whole world as one equirectangular image, in the theme's colors."""
    import cartopy.crs as ccrs
    import cartopy.feature as cfeature
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=(40.96, 20.48), dpi=100)
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1], projection=ccrs.PlateCarree())
    ax.set_global()
    ax.add_feature(cfeature.OCEAN, facecolor=theme["ocean"])
    ax.add_feature(cfeature.LAND, facecolor=theme["land"])
    ax.add_feature(cfeature.BORDERS, edgecolor=theme["border"], linewidth=0.8)
    ax.add_feature(cfeature.COASTLINE, edgecolor=theme["border"], linewidth=1.0)
    ax.set_axis_off()
    canvas.draw()
    return np.asarray(canvas.buffer_rgba())[..., :3].copy()


class Globe:
    """Draws the earth for one screen of width x height pixels, showing `half_x`
    x `half_y` earth radii around the center of the view (see `frame`)."""

    def __init__(self, width: int, height: int, half_x: float, half_y: float, settings):
        from matplotlib.colors import to_rgb

        self.shape = (height, width, 3)
        self.frame(half_x, half_y)
        theme = settings.theme_colors
        self.space = np.array(to_rgb(theme["label_bg"])) * 255

        self.mercator = settings.tiles is not None
        if self.mercator:
            # enough texture pixels for the screen pixels around the equator
            needed = np.log2(np.pi * width / half_x / 256.0)
            zoom = settings.zoom if settings.zoom is not None else int(np.ceil(needed))
            self.texture = tile_texture(settings.tiles, int(np.clip(zoom, 2, MAX_TILE_ZOOM)))
            # tiles stop short of the poles: extend their first and last rows' color
            self.north_cap, self.south_cap = (self.texture[i].mean(axis=0) for i in (0, -1))
        else:
            self.texture = vector_texture(theme)

    def frame(self, half_x: float, half_y: float) -> None:
        height, width = self.shape[:2]
        x = np.linspace(-half_x, half_x, width, dtype=np.float32)
        y = np.linspace(half_y, -half_y, height, dtype=np.float32)
        x, y = np.meshgrid(x, y)
        rho2 = x * x + y * y
        self.inside = rho2 <= 1.0
        self.points = np.stack([x[self.inside], y[self.inside], np.sqrt(1.0 - rho2[self.inside])])

    def image(self, basis: np.ndarray) -> np.ndarray:
        wx, wy, wz = basis.T.astype(np.float32) @ self.points
        lat = np.arcsin(np.clip(wz, -1.0, 1.0))
        rows, cols = self.texture.shape[:2]
        col = ((np.arctan2(wy, wx) / (2 * np.pi) + 0.5) * cols).astype(np.int32) % cols
        if self.mercator:
            v = 0.5 - np.arctanh(np.clip(np.sin(lat), -0.999999, 0.999999)) / (2 * np.pi)
        else:
            v = 0.5 - lat / np.pi
        row = np.floor(v * rows).astype(np.int32)
        colors = self.texture[np.clip(row, 0, rows - 1), col]
        if self.mercator:
            colors[row < 0] = self.north_cap
            colors[row >= rows] = self.south_cap
        frame = np.empty(self.shape, dtype=np.uint8)
        frame[:] = self.space
        frame[self.inside] = colors
        return frame


def make_globe_animation(route: Route, steps: list[Step], schedule: np.ndarray, settings,
                         context: list[tuple[Route, str]] = (), progress=None, views: np.ndarray | None = None) -> None:
    """Like render.make_animation, on a turning globe. With `follow`, the view
    is follow_window_km wide instead of showing the whole globe. `views` zooms,
    per frame, between a view just wide enough for all routes (0) and that of
    `route` (1)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation

    theme = settings.theme_colors
    width, height = (int(round(v * settings.dpi)) for v in settings.figsize)
    aspect = width / height
    if settings.follow:
        half_x = settings.follow_window_km / 2 / EARTH_RADIUS_KM
        half_y = half_x / aspect
    else:
        if views is not None:
            # the camera follows the traveller: the trip must fit from anywhere along it
            along = np.linspace(0, len(route.lon) - 1, 40).astype(int)
            half_y = fitting_half_height(zip(route.lon[along], route.lat[along]), route.lon, route.lat, aspect,
                                         settings.padding)
        else:
            half_y = 1.05 / min(aspect, 1.0)  # the whole globe
        half_x = half_y * aspect
    if views is not None:
        every = [route, *(r for r, _ in context)]
        all_lon, all_lat = (np.concatenate([getattr(r, name) for r in every]) for name in ("lon", "lat"))
        overview_lon, overview_lat, _ = spherical_center(all_lon, all_lat)
        start_half = max(half_y, fitting_half_height([(overview_lon, overview_lat)], all_lon, all_lat, aspect,
                                                     settings.padding))
    globe = Globe(width, height, half_x, half_y, settings)

    fig = plt.figure(figsize=settings.figsize, dpi=settings.dpi)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_axis_off()
    extent = (-half_x, half_x, -half_y, half_y)
    background = ax.imshow(np.zeros(globe.shape, dtype=np.uint8), extent=extent, interpolation="nearest")
    ax.set_xlim(-half_x, half_x)
    ax.set_ylim(-half_y, half_y)
    ax.set_aspect("auto")
    add_title(fig, settings)

    def line(**style):
        return ax.plot([], [], solid_capstyle="round", **style)[0]

    def dot(size, color, zorder, edge=1.2, **style):
        return ax.plot([], [], marker="o", linestyle="none", markersize=size, color=color,
                       markeredgecolor="white", markeredgewidth=edge, zorder=zorder, **style)[0]

    # (artist, lon, lat) of everything that only moves because the globe turns
    fixed = []
    context_size = settings.point_size * settings.context_linewidth_scale
    for croute, color in context:
        fixed.append((line(color=color, linewidth=settings.line_width * settings.context_linewidth_scale,
                           alpha=settings.context_alpha, zorder=1), croute.lon, croute.lat))
        fixed.append((dot(context_size, color, 1.5, 1.0, alpha=settings.context_alpha),
                      croute.lon[[0, -1]], croute.lat[[0, -1]]))
    if settings.show_full_route:
        fixed.append((line(color=theme["route"], linewidth=settings.line_width * 0.6, alpha=0.5, zorder=2),
                      route.lon, route.lat))

    shadow = (draw_trail_shadow(ax, fig, None, [], [], settings.line_width, zorder=2.5)
              if settings.trail_shadow else None)
    trail = line(color=theme["trail"], linewidth=settings.line_width, zorder=3)
    point = dot(settings.point_size, theme["point"], 5, 1.5)
    progress_text = add_progress_text(fig, settings)
    labels: dict[int, tuple] = {}

    def reveal_label(i: int):
        step = steps[i]
        text = label_text_for(step, settings)
        if not text or i in labels:
            return
        note = ax.annotate(text, xy=(0, 0), xytext=(settings.label_offset, 0), textcoords="offset points",
                           fontsize=settings.label_fontsize, color=theme["label_fg"], fontweight="bold",
                           zorder=6, ha="left", va="center", annotation_clip=True,
                           bbox=dict(boxstyle="round,pad=0.25", fc=theme["label_bg"], ec="none", alpha=0.85))
        labels[i] = (dot(settings.point_size * 0.7, theme["trail"], 4), note)

    if settings.reveal_start_label:
        reveal_label(0)

    # unit vectors along the route, so the camera crosses the date line smoothly
    rlon, rlat = np.radians(route.lon), np.radians(route.lat)
    path = np.array([np.cos(rlat) * np.cos(rlon), np.cos(rlat) * np.sin(rlon), np.sin(rlat)])

    def update(frame_idx: int):
        km = schedule[frame_idx]
        vx, vy, vz = (np.interp(km, route.cumdist_km, c) for c in path)
        cur_lon = float(np.degrees(np.arctan2(vy, vx)))
        cur_lat = float(np.degrees(np.arctan2(vz, np.hypot(vx, vy))))
        look_lon, look_lat = cur_lon, cur_lat
        if views is not None:
            t = views[frame_idx]
            half = start_half * (half_y / start_half) ** t
            globe.frame(half * aspect, half)
            background.set_extent((-half * aspect, half * aspect, -half, half))
            ax.set_xlim(-half * aspect, half * aspect)
            ax.set_ylim(-half, half)
            look_lon = overview_lon + t * ((cur_lon - overview_lon + 180) % 360 - 180)
            look_lat = overview_lat + t * (cur_lat - overview_lat)
        basis = view_basis(look_lon, float(np.clip(look_lat, -MAX_CAMERA_LAT, MAX_CAMERA_LAT)))

        background.set_data(globe.image(basis))
        for artist, lon, lat in fixed:
            artist.set_data(*orthographic(basis, lon, lat))
        mask = route.cumdist_km <= km
        tx, ty = orthographic(basis, np.append(route.lon[mask], cur_lon), np.append(route.lat[mask], cur_lat))
        trail.set_data(tx, ty)
        if shadow is not None:
            shadow.set_data(tx, ty)
        x, y = orthographic(basis, cur_lon, cur_lat)
        point.set_data([x], [y])

        for i, wp in enumerate(route.waypoint_idx):
            if route.cumdist_km[wp] <= km + 1e-6:
                reveal_label(i)
        for i, (marker, note) in labels.items():
            x, y = orthographic(basis, steps[i].lon, steps[i].lat)
            marker.set_data([x], [y])
            note.set_visible(bool(np.isfinite(x)))
            if np.isfinite(x):
                note.xy = (float(x), float(y))

        if progress_text is not None:
            progress_text.set_text(format_progress(km, route.total_km))
        return []

    anim = FuncAnimation(fig, update, frames=len(schedule), interval=1000 / settings.fps, blit=False)
    save_animation(anim, fig, settings, len(schedule), progress)

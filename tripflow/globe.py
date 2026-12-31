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

"""Animation of trips on a globe.

The earth is prepared once as flat textures, one of the whole world and sharper
ones of where the camera goes close, then wrapped on an orthographic globe for
each frame: far faster than redrawing a cartopy map per frame."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .model import Route, Step
from .render import (AUTO_GLOBE_DEG, add_credit, add_logo, add_progress_text, add_title, draw_trail_shadow, format_progress,
                     label_text_for, make_tiler, save_animation, spherical_center, tile_zoom)

logger = logging.getLogger(__name__)

EARTH_RADIUS_KM = 6371.0
MAX_CAMERA_LAT = 60.0   # nearer to a pole, a north-up view would spin
MAX_TILE_ZOOM = 5
MIN_HALF_VIEW = 0.005   # earth radii (32 km): no view is closer
MAX_DETAIL_ZOOM = 15
MAX_DETAIL_TILES = 400  # of one sharper texture: its zoom is lowered to fit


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


def fitting_half_height(looks, lon, lat, aspect: float, padding: float,
                        max_lat: float = MAX_CAMERA_LAT) -> float:
    """The smallest half height, in earth radii, of a view showing all the points
    from each of the (lon, lat) camera positions, with `padding` around them
    (a share of their size, on each side, as on flat maps)."""
    needed = 0.0
    for look_lon, look_lat in looks:
        x, y = orthographic(view_basis(look_lon, float(np.clip(look_lat, -max_lat, max_lat))), lon, lat)
        if np.isnan(x).any():  # some are behind the globe: show all of it
            needed = np.inf
        else:
            needed = max(needed, np.abs(x).max() / aspect, np.abs(y).max())
    return float(np.clip((1 + 2 * padding) * needed, MIN_HALF_VIEW, 1.05 / min(aspect, 1.0)))


def tile_texture(source: str, zoom: int) -> np.ndarray:
    """The whole world as one Web Mercator image."""
    return _fetch_tiles(source, zoom, range(2 ** zoom), range(2 ** zoom))


def view_bounds(looks, half_x: float, half_y: float) -> tuple[float, float, float, float]:
    """(west, east, south, north) of what views from these (lon, lat) show."""
    x, y = np.meshgrid(np.linspace(-half_x, half_x, 17), np.linspace(-half_y, half_y, 17))
    scale = np.maximum(np.hypot(x, y), 1.0)  # bring the corners of space back to the edge
    x, y = x / scale, y / scale
    points = np.stack([x.ravel(), y.ravel(), np.sqrt(np.clip(1.0 - x * x - y * y, 0.0, 1.0)).ravel()])
    lons, lats = [], []
    for look_lon, look_lat in looks:
        wx, wy, wz = view_basis(look_lon, look_lat).T @ points
        lons.append(np.degrees(np.arctan2(wy, wx)))
        lats.append(np.degrees(np.arcsin(np.clip(wz, -1.0, 1.0))))
    # longitudes are counted from the first view, to cross the date line
    east = (np.concatenate(lons) - looks[0][0] + 180) % 360 - 180 + looks[0][0]
    lats = np.concatenate(lats)
    return float(east.min()), float(east.max()), float(lats.min()), float(lats.max())


def detail_zoom(source: str, half_y: float, height: int, latitude: float) -> int:
    """The tile zoom matching a view; street maps are drawn up to twice their
    size, so that their names remain readable."""
    pixels = height / 2 / half_y * 2 * np.pi * np.cos(np.radians(latitude))
    level = np.log2(pixels / 256.0)
    zoom = int(np.floor(level)) if source == "osm" else int(np.ceil(level))
    return tile_zoom(source, int(np.clip(zoom, 2, MAX_DETAIL_ZOOM)))


def _fetch_tiles(source: str, zoom: int, columns: range, rows: range) -> np.ndarray:
    tiler = make_tiler(source)
    image = np.zeros((256 * len(rows), 256 * len(columns), 3), dtype=np.uint8)
    logger.info("fetching %d basemap tiles (zoom %d)", len(columns) * len(rows), zoom)

    def fetch(place):
        (i, x), (j, y) = place
        tile = np.asarray(tiler.get_image((x % 2 ** zoom, y, zoom))[0].convert("RGB"))
        image[j * 256:(j + 1) * 256, i * 256:(i + 1) * 256] = tile

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(fetch, [(c, r) for c in enumerate(columns) for r in enumerate(rows)]))
    return image


def _sample(texture: np.ndarray, column, row, around: bool) -> np.ndarray:
    """The colors of `texture` at fractional pixel positions, blended from the
    four nearest pixels so that an enlarged map stays smooth. `around`: it goes
    all around the world, its last column next to the first."""
    height, width = texture.shape[:2]
    column, row = column - 0.5, row - 0.5
    left, top = np.floor(column), np.floor(row)
    # weights in 256ths, to blend in integers
    wx = ((column - left) * 256).astype(np.uint16)[:, None]
    wy = ((row - top) * 256).astype(np.uint16)[:, None]
    left, top = left.astype(np.int32), top.astype(np.int32)
    x0, x1 = ((left % width, (left + 1) % width) if around
              else (np.clip(left, 0, width - 1), np.clip(left + 1, 0, width - 1)))
    above = np.clip(top, 0, height - 1) * width
    below = np.clip(top + 1, 0, height - 1) * width
    pixels = texture.reshape(-1, 3)

    def blend(start):
        return (pixels.take(start + x0, axis=0) * (256 - wx) + pixels.take(start + x1, axis=0) * wx) >> 8

    return ((blend(above) * (256 - wy) + blend(below) * wy) >> 8).astype(np.uint8)


def _mercator_v(lat):
    return 0.5 - np.arctanh(np.clip(np.sin(np.radians(lat)), -0.999999, 0.999999)) / (2 * np.pi)


def tile_patch(source: str, zoom: int, bounds) -> tuple[np.ndarray, tuple]:
    """A sharper texture of `bounds`, and the (left, top, width, height) it
    covers, as shares of the world texture."""
    west, east, south, north = bounds
    while True:
        n = 2 ** zoom
        columns = range(int(np.floor((west / 360 + 0.5) * n)), int(np.floor((east / 360 + 0.5) * n)) + 1)
        rows = range(int(np.clip(_mercator_v(north) * n, 0, n - 1)),
                     int(np.clip(_mercator_v(south) * n, 0, n - 1)) + 1)
        if len(columns) * len(rows) <= MAX_DETAIL_TILES or zoom <= 2:
            break
        zoom -= 1
    place = (columns.start / n, rows.start / n, len(columns) / n, len(rows) / n)
    return _fetch_tiles(source, zoom, columns, rows), place


def vector_patch(theme: dict, bounds, width: int) -> tuple[np.ndarray, tuple]:
    """Like tile_patch, for the plain map in the theme's colors."""
    west, east, south, north = bounds
    span_x, span_y = max(east - west, 0.1), max(north - south, 0.1)
    size = 2 * width, max(int(2 * width * span_y / span_x), 1)
    image = vector_texture(theme, (west, west + span_x, south, south + span_y), size)
    return image, ((west / 360 + 0.5), 0.5 - (south + span_y) / 180, span_x / 360, span_y / 180)


def vector_texture(theme: dict, extent=None, size=(4096, 2048)) -> np.ndarray:
    """The world, or `extent` of it, as one equirectangular image, in the
    theme's colors."""
    import cartopy.crs as ccrs
    import cartopy.feature as cfeature
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=(size[0] / 100, size[1] / 100), dpi=100)
    canvas = FigureCanvasAgg(fig)
    center = (extent[0] + extent[1]) / 2 if extent else 0.0
    ax = fig.add_axes([0, 0, 1, 1], projection=ccrs.PlateCarree(central_longitude=center))
    if extent:
        ax.set_extent(extent, crs=ccrs.PlateCarree())
        ax.set_aspect("auto")
    else:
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

    def __init__(self, width: int, height: int, half_x: float, half_y: float, settings, zoom: int):
        from matplotlib.colors import to_rgb

        self.shape = (height, width, 3)
        self.frame(half_x, half_y)
        theme = settings.theme_colors
        self.space = np.array(to_rgb(theme["label_bg"])) * 255

        self.mercator = settings.tiles is not None
        if self.mercator:
            self.texture = tile_texture(settings.tiles, zoom)
            # tiles stop short of the poles: extend their first and last rows' color
            self.north_cap, self.south_cap = (self.texture[i].mean(axis=0) for i in (0, -1))
        else:
            self.texture = vector_texture(theme)
        # [texture, (left, top, width, height), opacity], drawn in this order
        self.patches: list[list] = []
        self._last: tuple = (None, None)  # the view and its image

    def frame(self, half_x: float, half_y: float) -> None:
        height, width = self.shape[:2]
        self.half = half_x, half_y
        x = np.linspace(-half_x, half_x, width, dtype=np.float32)
        y = np.linspace(half_y, -half_y, height, dtype=np.float32)
        x, y = np.meshgrid(x, y)
        rho2 = x * x + y * y
        self.inside = rho2 <= 1.0
        self.points = np.stack([x[self.inside], y[self.inside], np.sqrt(1.0 - rho2[self.inside])])

    def image(self, basis: np.ndarray) -> np.ndarray:
        # a camera that stays still, as during a pause, shows the same earth
        view = (basis.tobytes(), self.half, *(opacity for _, _, opacity in self.patches))
        if view == self._last[0]:
            return self._last[1]
        wx, wy, wz = basis.T.astype(np.float32) @ self.points
        lat = np.arcsin(np.clip(wz, -1.0, 1.0))
        rows, cols = self.texture.shape[:2]
        u = np.arctan2(wy, wx) / (2 * np.pi) + 0.5
        if self.mercator:
            v = 0.5 - np.arctanh(np.clip(np.sin(lat), -0.999999, 0.999999)) / (2 * np.pi)
        else:
            v = 0.5 - lat / np.pi
        colors = _sample(self.texture, u * cols, v * rows, around=True)
        if self.mercator:
            colors[v < 0] = self.north_cap
            colors[v >= 1] = self.south_cap
        for texture, (left, top, width, height), opacity in self.patches:
            if opacity <= 0:
                continue
            x, y = (u - left) % 1.0 / width, (v - top) / height
            here = (x < 1) & (y >= 0) & (y < 1)
            patch = _sample(texture, x[here] * texture.shape[1], y[here] * texture.shape[0], around=False)
            if opacity < 1:
                patch = (colors[here] + (patch.astype(np.float32) - colors[here]) * opacity).astype(np.uint8)
            colors[here] = patch
        frame = np.empty(self.shape, dtype=np.uint8)
        frame[:] = self.space
        frame[self.inside] = colors
        self._last = view, frame
        return frame


def make_globe_animation(route: Route, steps: list[Step], schedule: np.ndarray, settings,
                         context: list[tuple[Route, str]] = (), progress=None, views: np.ndarray | None = None) -> None:
    """Like render.make_animation, on a turning globe. With `follow`, the view
    is follow_window_km wide instead of showing the whole globe. `views` zooms,
    per frame, between a view just wide enough for all routes (0) and that of
    `route` (1), never a wider one."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation

    theme = settings.theme_colors
    width, height = (int(round(v * settings.dpi)) for v in settings.figsize)
    aspect = width / height
    every = [route, *(r for r, _ in context)]
    all_lon, all_lat = (np.concatenate([getattr(r, name) for r in every]) for name in ("lon", "lat"))
    overview_lon, overview_lat, radius = spherical_center(all_lon, all_lat)
    trip_lon, trip_lat, trip_radius = spherical_center(route.lon, route.lat)

    # where the camera stays; None: it moves with the traveller. A short trip fits
    # in one view, a long one is travelled along
    spot = None
    if settings.follow:
        half_y = settings.follow_window_km / 2 / EARTH_RADIUS_KM / aspect
    elif views is None and radius <= AUTO_GLOBE_DEG:
        spot = overview_lon, overview_lat
        half_y = fitting_half_height([spot], all_lon, all_lat, aspect, settings.padding, max_lat=89)
    elif views is None:
        half_y = 1.05 / min(aspect, 1.0)  # the whole globe
    elif trip_radius <= AUTO_GLOBE_DEG:
        spot = trip_lon, trip_lat
        half_y = fitting_half_height([spot], route.lon, route.lat, aspect, settings.padding, max_lat=89)
    else:
        # the camera follows the traveller: the trip must fit from anywhere along it
        along = np.linspace(0, len(route.lon) - 1, 40).astype(int)
        half_y = fitting_half_height(zip(route.lon[along], route.lat[along]), route.lon, route.lat, aspect,
                                     settings.padding)
    start_half = half_y
    if views is not None:
        max_lat = 89 if radius <= AUTO_GLOBE_DEG else MAX_CAMERA_LAT
        overview_lat = float(np.clip(overview_lat, -max_lat, max_lat))
        start_half = fitting_half_height([(overview_lon, overview_lat)], all_lon, all_lat, aspect,
                                         settings.padding, max_lat=max_lat)
        if settings.follow:
            start_half = max(half_y, start_half)
        else:
            # the same overview whichever trip is animated: a long one is then
            # not seen whole from everywhere, the camera moves along it instead
            half_y = min(half_y, start_half)
    half_x = half_y * aspect

    # sharper textures where the world one would be blurry: of the overview, and
    # of where the camera goes close
    if spot:
        looks = [spot]
    else:
        along = np.linspace(0, len(route.lon) - 1, 60).astype(int)
        looks = [(float(lon), float(np.clip(lat, -MAX_CAMERA_LAT, MAX_CAMERA_LAT)))
                 for lon, lat in zip(route.lon[along], route.lat[along])]
    areas = [(half_y, looks)]
    if views is not None:
        areas.insert(0, (start_half, [(overview_lon, overview_lat)]))
    world_zoom = int(np.clip(np.ceil(np.log2(np.pi * width / (start_half * aspect) / 256.0)), 2, MAX_TILE_ZOOM))
    wanted = []
    for half, seen in areas:
        if settings.tiles:
            zoom = (settings.zoom if settings.zoom is not None
                    else detail_zoom(settings.tiles, half, height, float(np.mean([lat for _, lat in seen]))))
            sharper = tile_zoom(settings.tiles, zoom) > world_zoom
        else:
            zoom, sharper = None, half < 0.25
        wanted.append((sharper, zoom, view_bounds(seen, half * aspect, half)))
    # an overview with its own texture leaves next to nothing of the world one in sight
    covered = (views is not None or spot is not None) and wanted[0][0]
    globe = Globe(width, height, half_x, half_y, settings, 3 if covered else world_zoom)
    for sharper, zoom, bounds in wanted:
        if sharper:
            texture, place = (tile_patch(settings.tiles, zoom, bounds) if settings.tiles
                              else vector_patch(theme, bounds, width))
            globe.patches.append([texture, place, 1.0])
    closing = globe.patches[-1] if views is not None and wanted[-1][0] else None  # fades in with the zoom

    fig = plt.figure(figsize=settings.figsize, dpi=settings.dpi)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_axis_off()
    extent = (-half_x, half_x, -half_y, half_y)
    background = ax.imshow(np.zeros(globe.shape, dtype=np.uint8), extent=extent, interpolation="nearest")
    ax.set_xlim(-half_x, half_x)
    ax.set_ylim(-half_y, half_y)
    ax.set_aspect("auto")
    add_title(fig, settings)
    add_logo(fig, settings)
    add_credit(fig, settings)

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
        look_lon, look_lat = spot or (cur_lon, cur_lat)
        if views is not None:
            t = views[frame_idx]
            half = start_half * (half_y / start_half) ** t
            globe.frame(half * aspect, half)
            background.set_extent((-half * aspect, half * aspect, -half, half))
            ax.set_xlim(-half * aspect, half * aspect)
            ax.set_ylim(-half, half)
            look_lon = overview_lon + t * ((look_lon - overview_lon + 180) % 360 - 180)
            look_lat = overview_lat + t * (look_lat - overview_lat)
            if closing:
                closing[2] = float(t)
        max_lat = 89 if spot else MAX_CAMERA_LAT
        basis = view_basis(look_lon, float(np.clip(look_lat, -max_lat, max_lat)))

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

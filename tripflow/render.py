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

from __future__ import annotations

import io
import logging
import os
import re
import threading
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import requests
from platformdirs import user_cache_dir

from .logo import LIGHT, NIGHT, TRAIL
from .logo import save as save_logo
from .model import Route, Step

logger = logging.getLogger(__name__)

# northern/southern edge of Web Mercator, where map tiles stop
MERCATOR_MAX_LAT = 85.0511
# "auto" projection: how far (degrees) the stops must reach from their middle to
# be shown on a globe, and beyond which one hemisphere can't hold them
AUTO_GLOBE_DEG = 20.0
AUTO_AZIMUTHAL_DEG = 80.0
# how long a tile is kept when its server doesn't say
TILE_DAYS = 7
TILE_RETRY_DELAYS = (0.5, 2.0)  # seconds before the second and third attempts
# colors of the tiles' northern (sea) and southern (ice) edges, to fill the caps
# they don't cover
# trail of a map on Blue Marble when no theme is chosen: the default violet
# hardly shows on it
BLUEMARBLE_TRAIL = "#ffd166"
# trail of a map on Blue Marble when no theme is chosen: the default violet
# hardly shows on it
BLUEMARBLE_TRAIL = "#ffd166"
# NASA's Blue Marble imagery, about 500 m a pixel: nothing finer than this zoom
BLUEMARBLE_MAX_ZOOM = 8
BLUEMARBLE_URL = ("https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/BlueMarble_ShadedRelief_Bathymetry/"
                  "default/GoogleMapsCompatible_Level8/{z}/{y}/{x}.jpg")
# "auto" tiles: stops (degrees from their middle) and camera window (km) below
# which Blue Marble would be blurry
AUTO_BLUEMARBLE_DEG = 3.0
AUTO_BLUEMARBLE_WINDOW_KM = 1000.0
# who to credit on the map; the plain basemap (Natural Earth) asks for none
TILE_CREDITS = {"osm": "© OpenStreetMap contributors", "bluemarble": "Imagery: NASA Blue Marble",
                "satellite": "Imagery © Google"}
TILE_CAPS = {"bluemarble": ("#0e254e", "#e8e9ea"), "osm": ("#aad3df", "#f2efe9"), "satellite": ("#2d4075", "#bdbece")}
# limits of the basemap loaded for a moving camera
MAX_VIEW_TILES = 400
MAX_REGRID_PIXELS = 4096


def resolve_ffmpeg() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    candidate = Path(sys.prefix) / "bin" / "ffmpeg"
    if candidate.exists():
        return str(candidate)
    try:  # the copy the desktop application carries
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return None


def compute_extent(routes: list[Route], padding_frac: float) -> tuple[float, float, float, float]:
    lon = np.concatenate([r.lon for r in routes])
    lat = np.concatenate([r.lat for r in routes])
    lon_min, lon_max = lon.min(), lon.max()
    lat_min, lat_max = lat.min(), lat.max()
    dlon = max(lon_max - lon_min, 0.05)
    dlat = max(lat_max - lat_min, 0.05)
    pad_lon = dlon * padding_frac
    pad_lat = dlat * padding_frac
    # padding must not push the frame past the edge of the map (beyond the pole
    # it can't even be projected); a route going further north/south still fits.
    south = max(lat_min - pad_lat, min(-MERCATOR_MAX_LAT, lat_min))
    north = min(lat_max + pad_lat, max(MERCATOR_MAX_LAT, lat_max))
    return (lon_min - pad_lon, lon_max + pad_lon, south, north)


def auto_zoom(extent: tuple[float, float, float, float], target_px: float) -> int:
    """Pick the lowest zoom whose tiles are at least as dense as the output
    canvas (target_px, e.g. figsize_width * dpi) along the extent's wider
    span -- undershooting here means tiles get upscaled to fill the frame,
    which blurs basemap text/labels into illegibility."""
    lon_min, lon_max, lat_min, lat_max = extent
    span = max(lon_max - lon_min, (lat_max - lat_min), 1e-3)
    target_tiles = max(target_px / 256.0, 1.0)
    zoom = np.ceil(np.log2(360.0 / span * target_tiles))
    return int(np.clip(zoom, 2, 15))


def spherical_center(lon, lat) -> tuple[float, float, float]:
    """(lon, lat) of the middle of some points on the sphere, and the angle in
    degrees from there to the furthest one. Unaffected by the date line."""
    lon, lat = np.radians(lon), np.radians(lat)
    xyz = np.array([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])
    # middle of the bounding box, so that densely sampled legs don't pull it
    center = (xyz.min(axis=1) + xyz.max(axis=1)) / 2
    center /= np.linalg.norm(center) or 1.0
    radius = np.degrees(np.arccos(np.clip(center @ xyz, -1.0, 1.0))).max()
    return (float(np.degrees(np.arctan2(center[1], center[0]))),
            float(np.degrees(np.arcsin(np.clip(center[2], -1.0, 1.0)))), float(radius))


def choose_projection(requested: str, lon, lat, animated: bool = False) -> str:
    """The projection to use for these stops: `requested`, unless it is "auto":
    a globe, but for a still image of more than a hemisphere."""
    if requested != "auto":
        return requested
    # an animated globe turns with the traveller, so length doesn't matter; a
    # still image of more than a hemisphere needs the flat azimuthal view
    return "orthographic" if animated or spherical_center(lon, lat)[2] <= AUTO_AZIMUTHAL_DEG else "azimuthal"


def projected_extent(ax, routes: list[Route], padding_frac: float,
                     aspect: float) -> tuple[float, float, float, float]:
    """fill_extent for any projection: frame the points where they land."""
    import cartopy.crs as ccrs

    pts = ax.projection.transform_points(ccrs.PlateCarree(globe=ax.projection.globe),
                                          np.concatenate([r.lon for r in routes]),
                                          np.concatenate([r.lat for r in routes]))[:, :2]
    seen = pts[np.isfinite(pts).all(axis=1)]
    if len(seen) < len(pts):
        logger.warning("part of the route is on the hidden side of the globe; "
                        "use the azimuthal projection to see all of it")
    low, high = seen.min(axis=0), seen.max(axis=0)
    size = np.maximum(high - low, 50_000.0) * (1 + 2 * padding_frac)
    cx, cy = (low + high) / 2
    dx, dy = max(size[0], size[1] * aspect), max(size[1], size[0] / aspect)
    return (cx - dx / 2, cx + dx / 2, cy - dy / 2, cy + dy / 2)


def fill_extent(ax, lon_min: float, lon_max: float, lat_min: float, lat_max: float,
                 aspect: float) -> tuple[float, float, float, float]:
    """Grow a lon/lat bbox (in the axes' own projected units) so its aspect
    ratio matches the figure's, so the map fills the frame edge-to-edge
    instead of being letterboxed by cartopy's equal-aspect axes.
    """
    import cartopy.crs as ccrs

    # match the axes' own globe (tile CRSs use a sphere, not the WGS84 ellipsoid
    # ccrs.PlateCarree() defaults to) -- otherwise this bbox comes out shifted by
    # tens of km north/south of where the tiles actually are.
    pts = ax.projection.transform_points(ccrs.PlateCarree(globe=ax.projection.globe),
                                          np.array([lon_min, lon_max]), np.array([lat_min, lat_max]))
    x0, x1 = sorted(pts[:, 0])
    y0, y1 = sorted(pts[:, 1])
    dx, dy = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if dy <= 0 or dx / dy < aspect:
        dx = dy * aspect
    else:
        dy = dx / aspect
    return (cx - dx / 2, cx + dx / 2, cy - dy / 2, cy + dy / 2)


def follow_extent(ax, cur_lon: float, cur_lat: float, window_km: float,
                   aspect: float) -> tuple[float, float, float, float]:
    """Projected-units extent centered on the current point, window_km wide,
    matching the figure aspect ratio (used by --follow)."""
    import cartopy.crs as ccrs

    cx, cy = ax.projection.transform_point(cur_lon, cur_lat, ccrs.PlateCarree(globe=ax.projection.globe))
    half_x = window_km * 1000.0 / 2
    half_y = half_x / aspect
    return (cx - half_x, cx + half_x, cy - half_y, cy + half_y)


def zoom_path(start, end, t: float) -> tuple[float, float, float, float]:
    """The view (x0, x1, y0, y1) a fraction t of the way from `start` to `end`,
    zooming at a steady pace and keeping the destination in sight."""
    start, end = np.asarray(start, float), np.asarray(end, float)
    w0, w1 = start[1] - start[0], end[1] - end[0]
    width = w0 * (w1 / w0) ** t
    # the center closes in as fast as the frame shrinks
    left = (width - w1) / (w0 - w1) if abs(w0 - w1) > 1e-9 * w0 else 1 - t
    c0 = np.array([start[0] + start[1], start[2] + start[3]]) / 2
    c1 = np.array([end[0] + end[1], end[2] + end[3]]) / 2
    cx, cy = c1 + (c0 - c1) * left
    height = width * (start[3] - start[2]) / w0
    return (cx - width / 2, cx + width / 2, cy - height / 2, cy + height / 2)


def add_title(fig, settings) -> None:
    theme = settings.theme_colors
    if settings.title:
        fig.text(0.5, 0.96, settings.title, ha="center", va="top", fontsize=settings.title_fontsize,
                  color=theme["label_fg"], fontweight="bold",
                  bbox=dict(boxstyle="round,pad=0.4", fc=theme["label_bg"], ec="none", alpha=0.85))


def _logo_image(size: int) -> np.ndarray:
    """The logo's tile, `size` pixels wide, in a soft glow: an RGBA image with
    a margin of size // 4 all around."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgb
    from scipy.ndimage import gaussian_filter

    drawn = io.BytesIO()
    save_logo(drawn, round(size / 0.8))  # the icon keeps a tenth of margin on each side
    drawn.seek(0)
    icon = plt.imread(drawn)
    crop = (icon.shape[0] - size) // 2
    margin = size // 4
    tile = np.zeros((size + 2 * margin, size + 2 * margin, 4), dtype=np.float32)
    tile[margin:-margin, margin:-margin] = icon[crop:crop + size, crop:crop + size]

    alpha = tile[..., 3:]
    glow = np.clip(2 * gaussian_filter(alpha, (margin / 3, margin / 3, 0)), 0, 0.8)
    under = glow * (1 - alpha)
    total = alpha + under
    color = (tile[..., :3] * alpha + np.array(to_rgb(TRAIL), dtype=np.float32) * under) / np.maximum(total, 1e-6)
    return np.dstack([color, total]).astype(np.float32)


def add_logo(fig, settings) -> None:
    """The logo and name of tripflow, small in the upper left corner."""
    if not settings.show_logo:
        return
    from matplotlib.patheffects import Stroke

    width, height = fig.get_size_inches() * settings.dpi
    size = max(int(height * 0.042), 12)
    image = _logo_image(size)
    glow, left = size // 4, int(height * 0.012)
    bottom = int(height) - left - size
    fig.figimage(image, left - glow, bottom - glow, zorder=10)

    # "trip" in the light of the logo, "flow" in its violet, over a dark glow
    font = size * 0.62 * 72 / settings.dpi
    x = (left + size * 1.32) / width
    y = (bottom + size / 2) / height
    for word, color in (("trip", LIGHT), ("flow", TRAIL)):
        style = dict(ha="left", va="center_baseline", fontsize=font, fontweight="bold")
        halo = [Stroke(linewidth=font * share, foreground=NIGHT, alpha=alpha)
                for share, alpha in ((0.55, 0.12), (0.35, 0.2), (0.18, 0.45))]
        fig.text(x, y, word, color="none", path_effects=halo, zorder=10, **style)
        text = fig.text(x, y, word, color=color, zorder=11, **style)
        x += text.get_window_extent(fig.canvas.get_renderer()).width / width


def add_credit(fig, settings) -> None:
    """Who the basemap comes from, small in the lower left corner."""
    if settings.tiles:
        theme = settings.theme_colors
        fig.text(0.006, 0.008, TILE_CREDITS[settings.tiles], ha="left", va="bottom", fontsize=6,
                 color=theme["label_fg"], zorder=10,
                 bbox=dict(boxstyle="square,pad=0.2", fc=theme["label_bg"], ec="none", alpha=0.6))


def add_progress_text(fig, settings):
    """The empty distance readout, or None if it is turned off."""
    theme = settings.theme_colors
    if not settings.show_progress:
        return None
    return fig.text(0.98, 0.02, "", ha="right", va="bottom", fontsize=10, color=theme["label_fg"],
                     bbox=dict(boxstyle="round,pad=0.3", fc=theme["label_bg"], ec="none", alpha=0.8))


def format_progress(km: float, total_km: float) -> str:
    return f"{km:6.1f} / {total_km:.1f} km  ({100*km/total_km:5.1f}%)"


def save_animation(anim, fig, settings, n_frames: int, progress=None) -> None:
    """Encode to settings.output (gif through Pillow, else ffmpeg) and close."""
    import matplotlib
    import matplotlib.pyplot as plt
    from matplotlib.animation import FFMpegWriter, PillowWriter

    out_path = Path(settings.output)
    if out_path.suffix.lower() == ".gif":
        writer = PillowWriter(fps=settings.fps)
    else:
        ffmpeg_path = resolve_ffmpeg()
        if ffmpeg_path:
            matplotlib.rcParams["animation.ffmpeg_path"] = ffmpeg_path
        writer = FFMpegWriter(fps=settings.fps, bitrate=settings.bitrate)

    logger.info("rendering %d frames -> %s", n_frames, out_path)
    t0 = time.time()
    anim.save(str(out_path), writer=writer, dpi=settings.dpi, progress_callback=progress)
    logger.info("done in %.1fs", time.time() - t0)
    plt.close(fig)


def choose_tiles(requested: str | None, modes, lon, lat, window_km: float | None = None) -> str | None:
    """The basemap of these trips: `requested`, unless it is "auto": Blue Marble
    for flights seen from far enough, else street tiles. `window_km` is the width
    of the view of a camera that follows."""
    if requested != "auto":
        return requested
    far = spherical_center(lon, lat)[2] >= AUTO_BLUEMARBLE_DEG
    wide = window_km is None or window_km >= AUTO_BLUEMARBLE_WINDOW_KM
    return "bluemarble" if far and wide and all(mode == "flight" for mode in modes) else "osm"


def tile_zoom(source: str, zoom: int) -> int:
    """`zoom`, or the deepest one the source has."""
    return min(zoom, BLUEMARBLE_MAX_ZOOM) if source == "bluemarble" else zoom


def tile_cache_dir() -> Path:
    return Path(user_cache_dir("tripflow", appauthor=False)) / "tiles"


def _cached_fetch(tiler, source: str):
    """Like tiler.get_image, keeping the tiles on disk for as long as their
    server says (else TILE_DAYS). The date of a file is when it expires."""
    from PIL import Image

    def get_image(tile):
        x, y, z = tile
        path = tile_cache_dir() / source / str(z) / str(x) / f"{y}.tile"
        data = path.read_bytes() if path.exists() else None
        if data is None or path.stat().st_mtime < time.time():
            try:
                response = requests.get(tiler._image_url(tile), headers={"User-Agent": "tripflow"},
                                        timeout=30)
                response.raise_for_status()
            except requests.RequestException as exc:  # an expired copy will do
                logger.debug("tile %s: %s", tile, exc)
            else:
                data = response.content
                age = re.search(r"max-age=(\d+)", response.headers.get("Cache-Control", ""))
                _keep(path, data, time.time() + (int(age[1]) if age else TILE_DAYS * 86400))
        # the stand-in of cartopy for a tile it couldn't download
        image = Image.open(io.BytesIO(data)) if data else Image.new("RGB", (256, 256), (250, 250, 250))
        return image.convert(tiler.desired_tile_form), tiler.tileextent(tile), "lower"

    return get_image


def _keep(path: Path, data: bytes, expires: float) -> None:
    """Write a tile; several threads and processes may be writing it."""
    part = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(data)
        os.utime(part, (time.time(), expires))
        part.replace(path)
    except OSError as exc:  # the map can be drawn without
        logger.debug("tile not kept in %s: %s", path, exc)


def make_tiler(source: str):
    """The cartopy tile source of "osm", "satellite" or "bluemarble", trying again
    when the network drops a tile."""
    from cartopy.io.img_tiles import GoogleTiles, OSM

    class BlueMarble(GoogleTiles):
        def _image_url(self, tile):
            x, y, z = tile
            return BLUEMARBLE_URL.format(x=x, y=y, z=z)

    sources = {"osm": OSM, "satellite": lambda: GoogleTiles(style="satellite"), "bluemarble": BlueMarble}
    tiler = sources[source]()
    # the terms of Google don't allow keeping its imagery
    fetch = tiler.get_image if source == "satellite" else _cached_fetch(tiler, source)

    def get_image(tile):
        for delay in TILE_RETRY_DELAYS:
            try:
                image, extent, origin = fetch(tile)
            except OSError as exc:  # e.g. connection reset while reading
                logger.warning("tile %s: %s, trying again", tile, exc)
            else:
                # cartopy's stand-in for a tile it couldn't download
                if image.convert("RGB").getextrema() != ((250, 250),) * 3:
                    return image, extent, origin
            time.sleep(delay)
        return fetch(tile)

    tiler.get_image = get_image
    return tiler


def _detail_layer(ax, route: Route, view, settings, aspect: float):
    """Sharper tiles over the zoom target, to be faded in: the basemap's zoom
    level was picked for the overview."""
    from shapely.geometry import box

    tiler = make_tiler(settings.tiles)
    zoom = settings.zoom
    if zoom is None:
        zoom = auto_zoom(compute_extent([route], settings.padding), settings.figsize[0] * settings.dpi / 3)
    zoom = tile_zoom(settings.tiles, zoom)
    x0, x1, y0, y1 = view
    logger.info("zoomed basemap zoom level: %d", zoom)
    image, extent, origin = tiler.image_for_domain(box(x0, y0, x1, y1), zoom)
    return ax.imshow(image, extent=extent, origin=origin, transform=ax.projection, alpha=0.0, zorder=0.5)


def _fill_caps(ax, source: str, width: int) -> None:
    """Paint the poles, which the tiles don't reach, under a basemap that is not
    in their projection. Covers the whole world, so that the view can move."""
    import cartopy.crs as ccrs
    from matplotlib.colors import to_rgba

    x0, x1 = ax.projection.x_limits
    y0, y1 = ax.projection.y_limits
    # pixels as fine as those of the frame, within reason for a zoomed one
    view_width = np.ptp(ax.get_xlim())
    size = int(np.clip(width * (x1 - x0) / view_width, width, 4096))
    step = (x1 - x0) / size
    x, y = np.meshgrid(np.arange(x0 + step / 2, x1, step), np.arange(y0 + step / 2, y1, step))
    lat = ccrs.PlateCarree(globe=ax.projection.globe).transform_points(ax.projection, x, y)[..., 1]

    image = np.zeros((*lat.shape, 4), dtype=np.uint8)  # transparent elsewhere
    edge = MERCATOR_MAX_LAT - 0.2  # reach under the tiles, to leave no seam
    north, south = TILE_CAPS[source]
    image[(lat > edge) & (lat <= 90)] = np.multiply(to_rgba(north), 255).round()
    image[(lat < -edge) & (lat >= -90)] = np.multiply(to_rgba(south), 255).round()
    xlim, ylim = ax.get_xlim(), ax.get_ylim()
    ax.imshow(image, extent=(x0, x1, y0, y1), origin="lower", transform=ax.projection,
              interpolation="nearest", zorder=-1)
    ax.set_xlim(xlim)
    ax.set_ylim(ylim)


def _load_basemap(ax, fig, views: list, width: int) -> None:
    """Fetch the tiles for everything the camera will show. Cartopy only does it
    once, for what is on screen at the first draw, so that is made to hold all
    of `views`, the (x0, x1, y0, y1) extents to come."""
    if not ax.img_factories:
        return
    shown = (*ax.get_xlim(), *ax.get_ylim())
    boxes = np.array([shown, *views])
    boxes = boxes[np.isfinite(boxes).all(axis=1)]
    x0, y0 = boxes[:, 0].min(), boxes[:, 2].min()
    x1, y1 = boxes[:, 1].max(), boxes[:, 3].max()

    factory = ax.img_factories[0]
    tiler, (zoom,), options = factory
    # a camera window much wider than the trip would need thousands of tiles
    tile = np.ptp(tiler.crs.x_limits) / 2 ** zoom
    while zoom > 2 and (x1 - x0) * (y1 - y0) / tile ** 2 > MAX_VIEW_TILES:
        zoom, tile = zoom - 1, tile * 2
    factory[1] = (zoom,)
    if "regrid_shape" in options:  # as fine as the narrowest view needs
        pixel = (boxes[:, 1] - boxes[:, 0]).min() / width
        shape = np.array([x1 - x0, y1 - y0]) / pixel
        shape *= min(1.0, MAX_REGRID_PIXELS / shape.max())
        options["regrid_shape"] = tuple(int(n) for n in np.ceil(shape))

    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    fig.canvas.draw()
    ax.set_xlim(shown[:2])
    ax.set_ylim(shown[2:])


def _cropper(images: list):
    """A function cutting large basemap images down to the view about to be
    drawn: otherwise every frame resamples all of them."""
    full = [(image, image.get_array(), image.get_extent()) for image in images]

    def span(low, high, start, end, size):
        """Indices of the pixels from `low` to `high`, among `size` covering
        `start` to `end`, with a margin for the interpolation."""
        a, b = sorted((v - start) / (end - start) * size for v in (low, high))
        a = int(np.clip(np.floor(a) - 2, 0, size - 1))
        return a, int(np.clip(np.ceil(b) + 2, a + 1, size))

    def crop(x0, x1, y0, y1):
        for image, data, (left, right, bottom, top) in full:
            rows, cols = data.shape[:2]
            first_y, last_y = (bottom, top) if image.origin == "lower" else (top, bottom)
            c0, c1 = span(x0, x1, left, right, cols)
            r0, r1 = span(y0, y1, first_y, last_y, rows)
            dx, dy = (right - left) / cols, (last_y - first_y) / rows
            ys = (first_y + r0 * dy, first_y + r1 * dy)
            image.set_data(data[r0:r1, c0:c1])
            image.set_extent((left + c0 * dx, left + c1 * dx, min(ys), max(ys)))

    return crop


def _setup_map(route: Route, context: list[tuple[Route, str]], settings):
    """Build the figure/axes, basemap, other-trip context lines and full-route
    preview shared by both the animated render and the static snapshot."""
    import matplotlib.pyplot as plt
    import cartopy.crs as ccrs
    import cartopy.feature as cfeature

    theme = settings.theme_colors
    routes = [route, *(r for r, _ in context)]
    extent = compute_extent(routes, settings.padding)
    fig_aspect = settings.figsize[0] / settings.figsize[1]

    tiler = make_tiler(settings.tiles) if settings.tiles else None

    # use the tiles' own (web-Mercator-like) projection for the axes so tiles are
    # drawn native, with no resampling blur; fall back to a plain Mercator otherwise.
    axes_proj = tiler.crs if tiler is not None else ccrs.Mercator()
    lon = np.concatenate([r.lon for r in routes])
    lat = np.concatenate([r.lat for r in routes])
    projection = choose_projection(settings.projection, lon, lat)
    if projection != "mercator":
        center_lon, center_lat, _ = spherical_center(lon, lat)
        other = ccrs.Orthographic if projection == "orthographic" else ccrs.AzimuthalEquidistant
        # a sphere, as the tiles': cartopy draws these off by kilometres on an ellipsoid
        axes_proj = other(center_lon, center_lat, globe=ccrs.Mercator.GOOGLE.globe)
    # crs that route/label lon/lat coordinates are given in -- must share axes_proj's
    # globe (a sphere for tile CRSs, the WGS84 ellipsoid otherwise), or every plotted
    # point comes out shifted by tens of km north/south of the tiles.
    # Geodetic draws each segment the short way round, across the date line too.
    proj = (ccrs.PlateCarree if projection == "mercator" else ccrs.Geodetic)(globe=axes_proj.globe)

    fig = plt.figure(figsize=settings.figsize, dpi=settings.dpi)
    ax = fig.add_axes([0, 0, 1, 1], projection=axes_proj)
    if projection == "mercator":
        ax.set_extent(fill_extent(ax, *extent, fig_aspect), crs=axes_proj)
    else:
        # set_xlim/ylim, as the frame may reach beyond the edge of the globe
        x0, x1, y0, y1 = projected_extent(ax, routes, settings.padding, fig_aspect)
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        fig.set_facecolor(theme["label_bg"])

    if tiler is not None:
        # basemap text is sized for the zoom level it's drawn at: matching zoom to
        # the full output resolution gets crisp geometry but loses legible place
        # labels on wide/multi-trip extents (higher zoom tiles carry finer street-
        # level labels, not bigger regional ones). Aiming for a fraction of the
        # output resolution instead trades a bit of geometry sharpness for
        # readable labels.
        target_px = settings.figsize[0] * settings.dpi / 3
        zoom = settings.zoom if settings.zoom is not None else auto_zoom(extent, target_px)
        zoom = tile_zoom(settings.tiles, zoom)
        logger.info("basemap zoom level: %d", zoom)
        if projection == "mercator":
            ax.add_image(tiler, zoom)
        else:
            _fill_caps(ax, settings.tiles, int(settings.figsize[0] * settings.dpi))
            # resample on a grid as fine as the output, not cartopy's coarse default
            # beyond zoom 6 only for a view that stays within a few hundred tiles
            tile = np.ptp(tiler.crs.x_limits) / 2 ** zoom
            if np.ptp(ax.get_xlim()) * np.ptp(ax.get_ylim()) / tile ** 2 > MAX_VIEW_TILES:
                zoom = min(zoom, 6)
            ax.add_image(tiler, zoom, regrid_shape=int(settings.figsize[0] * settings.dpi))
    else:
        ax.add_feature(cfeature.OCEAN, facecolor=theme["ocean"])
        ax.add_feature(cfeature.LAND, facecolor=theme["land"])
        ax.add_feature(cfeature.BORDERS, edgecolor=theme["border"], linewidth=0.5)
        ax.add_feature(cfeature.COASTLINE, edgecolor=theme["border"], linewidth=0.6)
    ax.set_axis_off()

    # other trips: static, faded, drawn once beneath everything else
    context_lw = settings.line_width * settings.context_linewidth_scale
    context_point_size = settings.point_size * settings.context_linewidth_scale
    for croute, color in context:
        ax.plot(croute.lon, croute.lat, color=color, linewidth=context_lw,
                alpha=settings.context_alpha, transform=proj, zorder=1, solid_capstyle="round")
        for lon, lat in ((croute.lon[0], croute.lat[0]), (croute.lon[-1], croute.lat[-1])):
            ax.plot([lon], [lat], marker="o", markersize=context_point_size, color=color,
                    markeredgecolor="white", markeredgewidth=1.0, alpha=settings.context_alpha,
                    transform=proj, zorder=1.5)

    # full route, faint, drawn once as a preview of the whole journey
    if settings.show_full_route:
        ax.plot(route.lon, route.lat, color=theme["route"], linewidth=settings.line_width * 0.6,
                alpha=0.5, transform=proj, zorder=2)

    add_title(fig, settings)
    add_logo(fig, settings)
    add_credit(fig, settings)

    return fig, ax, proj, axes_proj, theme, fig_aspect


def label_text_for(step: Step, settings) -> str:
    if step.label:
        return step.label
    return step.address if settings.label_all else ""


def _gaussian_blur_filter(sigma: float):
    """agg_filter callable that Gaussian-blurs an artist's rendered RGBA
    raster (the standard matplotlib agg_filter blur recipe), so a shadow
    reads as soft/out-of-focus instead of a hard offset copy of the line."""
    def filter_func(im, dpi):
        from scipy.ndimage import gaussian_filter
        pad = int(sigma * 3) + 2
        padded = np.pad(im, [(pad, pad), (pad, pad), (0, 0)], mode="constant")
        blurred = gaussian_filter(padded, sigma=(sigma, sigma, 0))
        return blurred, -pad, -pad
    return filter_func


def draw_trail_shadow(ax, fig, proj, lon, lat, linewidth: float, zorder: float):
    """A soft, blurred drop shadow drawn just beneath the trail. Returns the
    Line2D so callers can update its data (e.g. per animation frame)."""
    from matplotlib.transforms import offset_copy

    offset = linewidth * 0.5
    base = ax.transData if proj is None else proj._as_mpl_transform(ax)
    shadow_transform = offset_copy(base, fig=fig, x=offset, y=-offset, units="points")
    shadow_line, = ax.plot(lon, lat, color="black", linewidth=linewidth * 1.3, alpha=0.45,
                            solid_capstyle="round", transform=shadow_transform, zorder=zorder)
    shadow_line.set_agg_filter(_gaussian_blur_filter(sigma=2.5))
    shadow_line.set_rasterized(True)
    return shadow_line


def _place_label(ax, proj, lon: float, lat: float, text: str, settings, theme):
    """Text pill offset sideways from (lon, lat) by settings.label_offset points,
    so the label doesn't sit on top of (and hide) the stop's marker."""
    return ax.annotate(text, xy=(lon, lat), xycoords=proj._as_mpl_transform(ax),
                        xytext=(settings.label_offset, 0), textcoords="offset points",
                        fontsize=settings.label_fontsize, color=theme["label_fg"], fontweight="bold",
                        zorder=6, ha="left", va="center",
                        bbox=dict(boxstyle="round,pad=0.25", fc=theme["label_bg"], ec="none", alpha=0.85))


def make_snapshot(route: Route, steps: list[Step], settings, context: list[tuple[Route, str]] = ()) -> None:
    """Render a single static figure of the whole (already-complete) route,
    for a quick look without waiting on ffmpeg/gif encoding."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax, proj, axes_proj, theme, fig_aspect = _setup_map(route, context, settings)

    if settings.trail_shadow:
        draw_trail_shadow(ax, fig, proj, route.lon, route.lat, settings.line_width, zorder=2.5)
    ax.plot(route.lon, route.lat, color=theme["trail"], linewidth=settings.line_width,
            transform=proj, zorder=3, solid_capstyle="round")
    for lon, lat in ((route.lon[0], route.lat[0]), (route.lon[-1], route.lat[-1])):
        ax.plot([lon], [lat], marker="o", markersize=settings.point_size, color=theme["point"],
                markeredgecolor="white", markeredgewidth=1.5, transform=proj, zorder=5)

    for i, wp in enumerate(route.waypoint_idx):
        step = steps[i]
        text = label_text_for(step, settings)
        if not text:
            continue
        ax.plot(step.lon, step.lat, marker="o", markersize=settings.point_size * 0.7,
                color=theme["trail"], markeredgecolor="white", markeredgewidth=1.2,
                transform=proj, zorder=4)
        _place_label(ax, proj, step.lon, step.lat, text, settings, theme)

    out_path = Path(settings.output)
    logger.info("writing snapshot -> %s", out_path)
    fig.savefig(str(out_path), dpi=settings.dpi)
    plt.close(fig)


def make_animation(route: Route, steps: list[Step], schedule: np.ndarray, settings,
                    context: list[tuple[Route, str]] = (), progress=None, views: np.ndarray | None = None) -> None:
    """Render the animation.

    `context` is a list of (route, color) pairs for other trips that should
    appear as static, faded lines behind the animated one. `progress`, if
    given, is called as progress(frame_index, n_frames) while encoding. `views`
    zooms, per frame, between the view of all routes (0) and that of `route` or
    of the camera following it (1).
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation

    fig, ax, proj, axes_proj, theme, fig_aspect = _setup_map(route, context, settings)

    shadow_line = None
    if settings.trail_shadow:
        shadow_line = draw_trail_shadow(ax, fig, proj, [], [], settings.line_width, zorder=2.5)
    trail_line, = ax.plot([], [], color=theme["trail"], linewidth=settings.line_width, transform=proj, zorder=3,
                           solid_capstyle="round")
    point, = ax.plot([], [], marker="o", markersize=settings.point_size, color=theme["point"],
                      markeredgecolor="white", markeredgewidth=1.5, transform=proj, zorder=5)

    progress_text = add_progress_text(fig, settings)

    label_artists = []
    revealed = [False] * len(steps)

    def reveal_label(i: int):
        step = steps[i]
        text = label_text_for(step, settings)
        if not text or revealed[i]:
            return
        revealed[i] = True
        ax.plot(step.lon, step.lat, marker="o", markersize=settings.point_size * 0.7,
                color=theme["trail"], markeredgecolor="white", markeredgewidth=1.2,
                transform=proj, zorder=4)
        txt = _place_label(ax, proj, step.lon, step.lat, text, settings, theme)
        label_artists.append(txt)

    if settings.reveal_start_label:
        reveal_label(0)

    n_frames = len(schedule)

    detail = crop = None
    if views is not None:
        overview = (*ax.get_xlim(), *ax.get_ylim())
        if settings.follow:
            target = None  # moves with the traveller
        elif settings.projection == "mercator":
            target = fill_extent(ax, *compute_extent([route], settings.padding), fig_aspect)
        else:
            target = projected_extent(ax, [route], settings.padding, fig_aspect)
        if target is not None and settings.tiles and settings.projection == "mercator":
            detail = _detail_layer(ax, route, target, settings, fig_aspect)
        ax.set_xlim(overview[:2])
        ax.set_ylim(overview[2:])

    if settings.follow or views is not None:
        if settings.follow:
            ahead = [follow_extent(ax, lon, lat, settings.follow_window_km, fig_aspect)
                     for lon, lat in zip(np.interp(schedule, route.cumdist_km, route.lon),
                                         np.interp(schedule, route.cumdist_km, route.lat))]
        else:
            ahead = [target]
        _load_basemap(ax, fig, ahead, int(settings.figsize[0] * settings.dpi))
        crop = _cropper([image for image in ax.images if image is not detail])

    def update(frame_idx: int):
        km = schedule[frame_idx]
        cur_lon = float(np.interp(km, route.cumdist_km, route.lon))
        cur_lat = float(np.interp(km, route.cumdist_km, route.lat))

        mask = route.cumdist_km <= km
        trail_line.set_data(route.lon[mask], route.lat[mask])
        if shadow_line is not None:
            shadow_line.set_data(route.lon[mask], route.lat[mask])
        point.set_data([cur_lon], [cur_lat])

        for i, wp in enumerate(route.waypoint_idx):
            if route.cumdist_km[wp] <= km + 1e-6:
                reveal_label(i)

        if settings.follow or views is not None:
            if settings.follow:
                view = follow_extent(ax, cur_lon, cur_lat, settings.follow_window_km, fig_aspect)
            else:
                view = target
            if views is not None:
                view = zoom_path(overview, view, views[frame_idx])
                if detail is not None:
                    detail.set_alpha(views[frame_idx])
            x0, x1, y0, y1 = view
            if np.isfinite([x0, x1, y0, y1]).all():  # not behind an orthographic globe
                crop(x0, x1, y0, y1)
                ax.set_xlim(x0, x1)
                ax.set_ylim(y0, y1)

        if progress_text is not None:
            progress_text.set_text(format_progress(km, route.total_km))

        artists = [trail_line, point]
        if shadow_line is not None:
            artists.append(shadow_line)
        if progress_text is not None:
            artists.append(progress_text)
        return artists + label_artists

    anim = FuncAnimation(fig, update, frames=n_frames, interval=1000 / settings.fps, blit=False)

    save_animation(anim, fig, settings, n_frames, progress)

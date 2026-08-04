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

import logging
import shutil
import sys
import time
from pathlib import Path

import numpy as np

from .model import Route, Step

logger = logging.getLogger(__name__)


def resolve_ffmpeg() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    candidate = Path(sys.prefix) / "bin" / "ffmpeg"
    return str(candidate) if candidate.exists() else None


def compute_extent(routes: list[Route], padding_frac: float) -> tuple[float, float, float, float]:
    lon = np.concatenate([r.lon for r in routes])
    lat = np.concatenate([r.lat for r in routes])
    lon_min, lon_max = lon.min(), lon.max()
    lat_min, lat_max = lat.min(), lat.max()
    dlon = max(lon_max - lon_min, 0.05)
    dlat = max(lat_max - lat_min, 0.05)
    pad_lon = dlon * padding_frac
    pad_lat = dlat * padding_frac
    return (lon_min - pad_lon, lon_max + pad_lon, lat_min - pad_lat, lat_max + pad_lat)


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


def _setup_map(route: Route, context: list[tuple[Route, str]], settings):
    """Build the figure/axes, basemap, other-trip context lines and full-route
    preview shared by both the animated render and the static snapshot."""
    import matplotlib.pyplot as plt
    import cartopy.crs as ccrs
    import cartopy.feature as cfeature

    theme = settings.theme_colors
    extent = compute_extent([route, *(r for r, _ in context)], settings.padding)
    fig_aspect = settings.figsize[0] / settings.figsize[1]

    tiler = None
    if settings.tiles:
        from cartopy.io.img_tiles import GoogleTiles, OSM
        tiler = OSM() if settings.tiles == "osm" else GoogleTiles(style="satellite")

    # use the tiles' own (web-Mercator-like) projection for the axes so tiles are
    # drawn native, with no resampling blur; fall back to a plain Mercator otherwise.
    axes_proj = tiler.crs if tiler is not None else ccrs.Mercator()
    # crs that route/label lon/lat coordinates are given in -- must share axes_proj's
    # globe (a sphere for tile CRSs, the WGS84 ellipsoid otherwise), or every plotted
    # point comes out shifted by tens of km north/south of the tiles.
    proj = ccrs.PlateCarree(globe=axes_proj.globe)

    fig = plt.figure(figsize=settings.figsize, dpi=settings.dpi)
    ax = fig.add_axes([0, 0, 1, 1], projection=axes_proj)
    ax.set_extent(fill_extent(ax, *extent, fig_aspect), crs=axes_proj)

    if tiler is not None:
        # basemap text is sized for the zoom level it's drawn at: matching zoom to
        # the full output resolution gets crisp geometry but loses legible place
        # labels on wide/multi-trip extents (higher zoom tiles carry finer street-
        # level labels, not bigger regional ones). Aiming for a fraction of the
        # output resolution instead trades a bit of geometry sharpness for
        # readable labels.
        target_px = settings.figsize[0] * settings.dpi / 3
        zoom = settings.zoom if settings.zoom is not None else auto_zoom(extent, target_px)
        logger.info("basemap zoom level: %d", zoom)
        ax.add_image(tiler, zoom)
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

    if settings.title:
        fig.text(0.5, 0.96, settings.title, ha="center", va="top", fontsize=settings.title_fontsize,
                  color=theme["label_fg"], fontweight="bold",
                  bbox=dict(boxstyle="round,pad=0.4", fc=theme["label_bg"], ec="none", alpha=0.85))

    return fig, ax, proj, axes_proj, theme, fig_aspect


def _label_text_for(step: Step, settings) -> str:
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


def _draw_trail_shadow(ax, fig, proj, lon, lat, linewidth: float, zorder: float):
    """A soft, blurred drop shadow drawn just beneath the trail. Returns the
    Line2D so callers can update its data (e.g. per animation frame)."""
    from matplotlib.transforms import offset_copy

    offset = linewidth * 0.5
    shadow_transform = offset_copy(proj._as_mpl_transform(ax), fig=fig, x=offset, y=-offset, units="points")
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
        _draw_trail_shadow(ax, fig, proj, route.lon, route.lat, settings.line_width, zorder=2.5)
    ax.plot(route.lon, route.lat, color=theme["trail"], linewidth=settings.line_width,
            transform=proj, zorder=3, solid_capstyle="round")
    for lon, lat in ((route.lon[0], route.lat[0]), (route.lon[-1], route.lat[-1])):
        ax.plot([lon], [lat], marker="o", markersize=settings.point_size, color=theme["point"],
                markeredgecolor="white", markeredgewidth=1.5, transform=proj, zorder=5)

    for i, wp in enumerate(route.waypoint_idx):
        step = steps[i]
        text = _label_text_for(step, settings)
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
                    context: list[tuple[Route, str]] = ()) -> None:
    """Render the animation.

    `context` is a list of (route, color) pairs for other trips that should
    appear as static, faded lines behind the animated one.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation, FFMpegWriter, PillowWriter

    fig, ax, proj, axes_proj, theme, fig_aspect = _setup_map(route, context, settings)

    shadow_line = None
    if settings.trail_shadow:
        shadow_line = _draw_trail_shadow(ax, fig, proj, [], [], settings.line_width, zorder=2.5)
    trail_line, = ax.plot([], [], color=theme["trail"], linewidth=settings.line_width, transform=proj, zorder=3,
                           solid_capstyle="round")
    point, = ax.plot([], [], marker="o", markersize=settings.point_size, color=theme["point"],
                      markeredgecolor="white", markeredgewidth=1.5, transform=proj, zorder=5)

    progress_text = None
    if settings.show_progress:
        progress_text = fig.text(0.98, 0.02, "", ha="right", va="bottom", fontsize=10,
                                  color=theme["label_fg"],
                                  bbox=dict(boxstyle="round,pad=0.3", fc=theme["label_bg"], ec="none", alpha=0.8))

    label_artists = []
    revealed = [False] * len(steps)

    def reveal_label(i: int):
        step = steps[i]
        text = _label_text_for(step, settings)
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

        if settings.follow:
            ax.set_extent(follow_extent(ax, cur_lon, cur_lat, settings.follow_window_km, fig_aspect),
                           crs=axes_proj)

        if progress_text is not None:
            progress_text.set_text(f"{km:6.1f} / {route.total_km:.1f} km  ({100*km/route.total_km:5.1f}%)")

        artists = [trail_line, point]
        if shadow_line is not None:
            artists.append(shadow_line)
        if progress_text is not None:
            artists.append(progress_text)
        return artists + label_artists

    anim = FuncAnimation(fig, update, frames=n_frames, interval=1000 / settings.fps, blit=False)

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
    anim.save(str(out_path), writer=writer, dpi=settings.dpi)
    logger.info("done in %.1fs", time.time() - t0)
    plt.close(fig)

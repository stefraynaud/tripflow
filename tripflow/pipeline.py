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

"""Run the trips described by a loaded config -- the entry point shared by
every front end (command line, web UI)."""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable, Iterator
from pathlib import Path

from configobj import ConfigObj

from .config import build_settings, collect_trips
from .geocode import geocode_steps, trip_cache_path
from .globe import make_globe_animation
from .model import Step, Trip
from .render import (AUTO_AZIMUTHAL_DEG, BLUEMARBLE_TRAIL, choose_projection, choose_tiles, make_animation,
                     make_snapshot, spherical_center)
from .routing import add_overviews, build_route, build_timeline

logger = logging.getLogger(__name__)

# ceilings of a draft render
DRAFT_DPI = 60
DRAFT_FPS = 10


def osrm_server(settings, mode: str) -> str:
    """The server that routes this way of travelling."""
    return {"walking": settings.osrm_url_walking, "cycling": settings.osrm_url_cycling}.get(mode, settings.osrm_url)


def render_trip(settings, output_template: str, trips: dict[str, Trip], active_name: str, *,
                config_path: Path | None = None, geocode_cache: Path | None = None,
                snapshot: bool = False, dry_run: bool = False, keep_output_suffix: bool = False,
                progress: Callable[[int, int], None] | None = None, draft: bool = False) -> Path | None:
    """Geocode, route and render one trip, the other trips being drawn as
    context. Returns the written file, or None on a dry run.

    A relative output path starts at the folder of `config_path`, if given.
    A snapshot turns a video/gif output path into a .png one, unless
    keep_output_suffix says the caller chose that path on purpose. A draft is
    rendered faster, small and jerky, next to the real output (name_draft)."""
    for name, t in trips.items():
        t.active = (name == active_name)
    active_trip = trips[active_name]
    context_trips = [t for t in trips.values() if not t.active]

    trip_index = list(trips).index(active_name) + 1
    try:
        output = output_template.format(trip=active_trip.name, trip_index=trip_index)
    except (KeyError, IndexError, ValueError) as exc:
        raise SystemExit(f"invalid --output/output template {output_template!r}: {exc}") from None
    if config_path is not None:  # a relative output goes next to the config
        output = str(config_path.parent / output)
    settings = copy.copy(settings)
    settings.output = output
    if draft:
        settings.dpi = min(settings.dpi, DRAFT_DPI)
        settings.fps = min(settings.fps, DRAFT_FPS)
        path = Path(output)
        settings.output = str(path.with_name(f"{path.stem}_draft{path.suffix}"))

    def locate(trip: Trip, cache_override: Path | None = None) -> list[Step]:
        cache = cache_override or trip_cache_path(config_path, trip.name)
        geocode_steps(trip.stops, settings.user_agent, settings.lang, cache)
        return trip.stops

    active_steps = locate(active_trip, cache_override=geocode_cache)
    context_steps = [locate(t) for t in context_trips] if settings.show_context else []

    stops = [s for steps in (active_steps, *context_steps) for s in steps]
    lon, lat = [s.lon for s in stops], [s.lat for s in stops]
    zooming = settings.zoom_to_trip and not snapshot and bool(context_steps)
    requested = settings.projection
    settings.projection = choose_projection(requested, lon, lat, animated=not snapshot)
    # zooming in on a short trip ends close up: stay flat if the overview allows it
    if zooming and requested == "auto" and spherical_center(lon, lat)[2] <= AUTO_AZIMUTHAL_DEG:
        settings.projection = choose_projection(requested, [s.lon for s in active_steps],
                                                [s.lat for s in active_steps], animated=True)
    logger.info("map projection: %s", settings.projection)
    shown = [active_trip, *(context_trips if settings.show_context else [])]
    settings.tiles = choose_tiles(settings.tiles, [t.mode or settings.mode for t in shown], lon, lat,
                                  settings.follow_window_km if settings.follow and not snapshot else None)
    logger.info("basemap: %s", settings.tiles or "none")
    # a trail set in the theme, even in the default one, is left alone
    if settings.tiles == "bluemarble" and not settings.theme_chosen and settings.theme_colors["trail"] == "darkviolet":
        settings.theme_colors = {**settings.theme_colors, "trail": BLUEMARBLE_TRAIL, "point": BLUEMARBLE_TRAIL}
    if active_trip.color:
        settings.theme_colors = {**settings.theme_colors, "trail": active_trip.color, "point": active_trip.color}

    def route_of(trip: Trip, steps: list[Step]):
        return build_route(steps, trip.mode or settings.mode,
                           osrm_server(settings, trip.mode or settings.mode),
                           settings.points_per_100km,
                           settings.arc_height, settings.osrm_timeout)

    active_route = route_of(active_trip, active_steps)
    schedule = None
    if not snapshot:
        schedule = build_timeline(active_route, active_steps, settings.fps, settings.duration,
                                   settings.hold, settings.hold_labeled_only)

    views = None  # how close to the trip each frame looks, when the view zooms
    if not snapshot:
        still = round(settings.overview * settings.fps)
        moving = zooming or (settings.follow and still > 0)
        zoom = round(settings.zoom_duration * settings.fps) if moving else 0
        schedule, closeness = add_overviews(schedule, active_route.total_km, still, zoom,
                                            zoom if still else 0)
        views = closeness if moving else None

    context = []
    if settings.show_context:
        context_color = settings.theme_colors["context_color"]
        for trip, steps in zip(context_trips, context_steps):
            croute = route_of(trip, steps)
            color = (trip.color or settings.theme_colors["trail"]) if context_color == "inherit" else context_color
            context.append((croute, color))
            logger.info("context trip %r: %.1f km", trip.name, croute.total_km)

    frame_info = (f"{len(schedule)} frames ({len(schedule)/settings.fps:.1f}s @ {settings.fps}fps)"
                  if schedule is not None else "snapshot, no animation")
    logger.info("active trip %r: %d stops, %.1f km total, %d path points, %s",
                active_trip.name, len(active_steps), active_route.total_km,
                len(active_route.lon), frame_info)
    for s in active_steps:
        tag = f" [{s.label}]" if s.label else ""
        logger.info("  - %s%s  (%.4f, %.4f)", s.address, tag, s.lat, s.lon)

    if dry_run:
        return None

    Path(settings.output).parent.mkdir(parents=True, exist_ok=True)
    if snapshot:
        if not keep_output_suffix and Path(settings.output).suffix.lower() in (".mp4", ".mov", ".gif"):
            settings.output = str(Path(settings.output).with_suffix(".png"))
        make_snapshot(active_route, active_steps, settings, context=context)
    else:
        animate = make_globe_animation if settings.projection == "orthographic" else make_animation
        animate(active_route, active_steps, schedule, settings, context=context, progress=progress,
                views=views)
    return Path(settings.output)


def run(cfg: ConfigObj, *, started: Callable[[str, int, int], None] | None = None,
        **options) -> Iterator[Path | None]:
    """Render what a validated config asks for: trips.active, else every
    configured trip.

    Lazily yields render_trip's result for each rendered trip, after calling
    started(name, position, number_of_trips); `options` are render_trip's
    keyword arguments."""
    settings = build_settings(cfg)
    output_template = settings.output

    trips: dict[str, Trip] = collect_trips(cfg)
    active_name = cfg["trips"]["active"]

    if not trips:
        raise SystemExit("no trip to render: the config has no [trips] sections")
    if active_name is not None and active_name not in trips:
        raise SystemExit(f"--trip {active_name!r} not found in config; available: {', '.join(trips)}")
    if active_name is not None:
        run_names = [active_name]
    else:
        run_names = list(trips)
        if len(trips) > 1:
            if "{trip}" not in output_template and "{trip_index}" not in output_template:
                raise SystemExit(
                    f"no --trip given and {len(trips)} trips are configured ({', '.join(trips)}); "
                    f"rendering all of them needs -o/output to contain {{trip}} or {{trip_index}} so each "
                    f"gets its own file (e.g. -o 'out_{{trip}}.mp4'), or pick one with --trip NAME"
                )
            logger.warning("no --trip given, rendering all %d configured trips: %s",
                           len(trips), ", ".join(trips))

    for position, name in enumerate(run_names, 1):
        if started:
            started(name, position, len(run_names))
        yield render_trip(settings, output_template, trips, name, **options)

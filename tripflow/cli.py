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

import argparse
import copy
import importlib.resources
import logging
import shutil
import sys
from pathlib import Path

from .config import apply_cli_overrides, build_settings, collect_trips, load_config
from .geocode import default_cache_path, geocode_steps, inline_cache_path, load_steps
from .model import Trip
from .render import make_animation, make_snapshot
from .routing import build_route, build_timeline

logger = logging.getLogger(__name__)

DEFAULT_CONFIG_NAME = "tripflow.cfg"


class _ConsoleFormatter(logging.Formatter):
    """DEBUG gets a [logger.name] tag (to see which stage a message came
    from), WARNING+ gets a level prefix, INFO stays bare like a plain
    progress print."""

    def format(self, record: logging.LogRecord) -> str:
        if record.levelno >= logging.WARNING:
            self._style._fmt = "%(levelname)s: %(message)s"
        elif record.levelno <= logging.DEBUG:
            self._style._fmt = "[%(name)s] %(message)s"
        else:
            self._style._fmt = "%(message)s"
        return super().format(record)


def configure_logging(verbosity: int, quietness: int, dry_run: bool) -> None:
    """-v/-q move the console level around WARNING (the default): each -v
    steps down towards INFO then DEBUG, each -q steps up towards ERROR then
    CRITICAL. --dry-run always shows at least INFO, since its whole point is
    to print a summary."""
    level = logging.WARNING - 10 * verbosity + 10 * quietness
    if dry_run and quietness == 0:
        level = min(level, logging.INFO)
    level = max(logging.DEBUG, min(level, logging.CRITICAL))

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_ConsoleFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)


def add_bool_override(group: argparse._ArgumentGroup, name: str, dest: str, help_on: str) -> None:
    """A --name/--no-name pair that both default to None, so "not passed"
    is distinguishable from "explicitly set", letting the config win when
    neither is given."""
    group.add_argument(f"--{name}", dest=dest, action="store_true", default=None, help=help_on)
    group.add_argument(f"--no-{name}", dest=dest, action="store_false", default=None, help=argparse.SUPPRESS)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="tripflow",
        description="Render an animated map of a trip through a series of addresses. "
                     f"Settings come from a config file (see --config / --init-config; "
                     f"./{DEFAULT_CONFIG_NAME} is used automatically if present and --config "
                     "is omitted), with any command-line flag below overriding it for this run.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("input", nargs="?", default=None, metavar="INPUT",
                    help="either a CSV/TSV file with the ordered list of stops for a quick one-off run "
                         "(animated; any trips from --config are drawn as background context), or -- if "
                         "it doesn't exist as a file -- the name of a [trips] subsection to animate from "
                         "--config (same as passing --trip NAME). Omit to use trips.active from --config.")
    p.add_argument("-o", "--output", dest="output", default=None,
                    help="output video/gif path (.mp4, .mov, .gif) [config: general.output]. "
                         "May contain {trip} (the active trip's name) and/or {trip_index} (its 1-based "
                         "position among the configured trips, e.g. {trip_index:02d}), "
                         "e.g. -o 'out_{trip}.mp4'. Required when rendering every trip (no --trip and "
                         "more than one configured), so each gets its own file.")
    p.add_argument("-c", "--config", type=Path, default=None, metavar="CFG",
                    help="configobj config file to load settings from (.cfg, configobj/INI syntax); "
                         "the types and defaults for every key live in the package's configspec.ini. "
                         f"Defaults to ./{DEFAULT_CONFIG_NAME} if that file exists and neither this nor "
                         "a positional CSV is given")
    p.add_argument("--init-config", type=Path, default=None, metavar="PATH",
                    help="write a starter .cfg file to PATH (all sections, commented) and exit")
    p.add_argument("--trip", dest="trip", default=None, metavar="NAME",
                    help="name of the [trips] subsection to animate [config: trips.active] "
                         "(can also be given positionally as INPUT)")
    p.add_argument("--dry-run", action="store_true", help="geocode + build routes, print a summary, skip rendering")
    p.add_argument("--snapshot", action="store_true",
                    help="save a single static image of the whole route instead of an animation "
                         "(output defaults to .png instead of .mp4 unless -o says otherwise)")
    p.add_argument("-v", "--verbose", action="count", default=0,
                    help="increase log detail (-v: info, -vv: debug); repeatable")
    p.add_argument("-q", "--quiet", action="count", default=0,
                    help="decrease log detail (-q: errors only, -qq: nothing); repeatable")

    g = p.add_argument_group("quick one-off trip (used with a positional input file)")
    g.add_argument("--address-col", default=None, help="column holding the address/place to geocode")
    g.add_argument("--label-col", default=None, help="column holding the (optional) label to display")
    g.add_argument("--geocode-cache", type=Path, default=None,
                    help="JSON cache of address->coordinates (default: <input>.geocache.json)")

    g = p.add_argument_group("geocoding [config: geocoding]")
    g.add_argument("--user-agent", dest="user_agent", default=None, help="Nominatim user-agent string")
    g.add_argument("--lang", dest="lang", default=None, help="preferred language for geocoding results")

    g = p.add_argument_group("routing [config: routing] (applies to any trip that doesn't set its own)")
    g.add_argument("--mode", dest="mode", choices=["road", "flight"], default=None,
                    help="'road' follows real roads via OSRM (falls back to a curved line if unreachable), "
                         "'flight' draws a great-circle arc")
    g.add_argument("--osrm-url", dest="osrm_url", default=None, help="OSRM server base URL")
    g.add_argument("--profile", dest="profile", choices=["driving", "walking", "cycling"], default=None,
                    help="OSRM routing profile (road mode)")
    g.add_argument("--arc-height", dest="arc_height", type=float, default=None,
                    help="flight mode: how much the great-circle path bows outward (0 = straight line)")
    g.add_argument("--points-per-100km", dest="points_per_100km", type=int, default=None,
                    help="path smoothness for great-circle segments")
    g.add_argument("--osrm-timeout", dest="osrm_timeout", type=float, default=None,
                    help="OSRM request timeout in seconds")

    g = p.add_argument_group("timing [config: timing]")
    g.add_argument("--duration", dest="duration", type=float, default=None,
                    help="travel time in seconds (excludes holds)")
    g.add_argument("--fps", dest="fps", type=int, default=None, help="frames per second")
    g.add_argument("--hold", dest="hold", type=float, default=None,
                    help="seconds to pause at each intermediate stop (0 to disable)")
    add_bool_override(g, "hold-labeled-only", "hold_labeled_only",
                       "only pause at stops that have a label (--no-hold-labeled-only pauses at every stop)")

    g = p.add_argument_group("labels [config: appearance]")
    add_bool_override(g, "label-all", "label_all",
                       "show a label for every stop (using the address when no label is given)")
    g.add_argument("--label-fontsize", dest="label_fontsize", type=float, default=None)
    g.add_argument("--label-offset", dest="label_offset", type=float, default=None,
                    help="gap between a stop's marker and its label, in points")
    add_bool_override(g, "reveal-start-label", "reveal_start_label",
                       "show the label of the starting point at frame 0")

    g = p.add_argument_group("look & feel [config: appearance]")
    g.add_argument("--theme", dest="theme", default=None,
                    help="name of a [themes] subsection [config: appearance.theme] "
                         "(built-in: light, dark, satellite; define your own in the config)")
    g.add_argument("--tiles", dest="tiles", choices=["osm", "satellite", "none"], default=None,
                    help="basemap tile source, or 'none' for a plain vector basemap (no network needed)")
    g.add_argument("--zoom", dest="zoom", type=int, default=None,
                    help="basemap tile zoom level (default: auto-picked from the route's extent)")
    g.add_argument("--padding", dest="padding", type=float, default=None,
                    help="extent padding around the route, as a fraction")
    add_bool_override(g, "follow", "follow", "camera follows the moving point instead of a fixed view")
    g.add_argument("--follow-window-km", dest="follow_window_km", type=float, default=None,
                    help="visible window width when --follow is set")
    g.add_argument("--figsize", dest="figsize", type=float, nargs=2, default=None, metavar=("W", "H"))
    g.add_argument("--dpi", dest="dpi", type=int, default=None)
    g.add_argument("--line-width", dest="line_width", type=float, default=None)
    g.add_argument("--point-size", dest="point_size", type=float, default=None)
    add_bool_override(g, "full-route", "show_full_route", "preview the full route as a faint line")
    add_bool_override(g, "trail-shadow", "trail_shadow", "drop shadow under the active trip's trail")
    g.add_argument("--title", dest="title", default=None)
    g.add_argument("--title-fontsize", dest="title_fontsize", type=float, default=None)
    add_bool_override(g, "progress", "show_progress", "show the distance/progress readout")
    g.add_argument("--bitrate", dest="bitrate", type=int, default=None, help="mp4 bitrate (kbps)")
    add_bool_override(g, "context", "show_context",
                       "draw the other configured (non-active) trips faded in the background "
                       "(--no-context: render only the selected trip)")
    g.add_argument("--context-alpha", dest="context_alpha", type=float, default=None,
                    help="opacity of non-active trips drawn in the background")
    g.add_argument("--context-linewidth-scale", dest="context_linewidth_scale", type=float, default=None,
                    help="line width of non-active trips, as a fraction of --line-width")

    return p.parse_args(argv)


def init_config(path: Path) -> None:
    template = importlib.resources.files("tripflow") / "example.cfg"
    if path.exists():
        raise SystemExit(f"{path} already exists, refusing to overwrite")
    shutil.copy(str(template), str(path))
    print(f"wrote {path}")


def render_trip(settings, output_template: str, args: argparse.Namespace,
                 trips: dict[str, Trip], active_name: str) -> None:
    for name, t in trips.items():
        t.active = (name == active_name)
    active_trip = trips[active_name]
    context_trips = [t for t in trips.values() if not t.active]

    trip_index = list(trips).index(active_name) + 1
    try:
        output = output_template.format(trip=active_trip.name, trip_index=trip_index)
    except (KeyError, IndexError, ValueError) as exc:
        raise SystemExit(f"invalid --output/output template {output_template!r}: {exc}") from None
    settings = copy.copy(settings)
    settings.output = output
    if active_trip.color:
        settings.theme_colors = {**settings.theme_colors, "trail": active_trip.color, "point": active_trip.color}

    def resolve_trip(trip: Trip, cache_override: Path | None = None):
        if trip.stops is not None:
            steps = trip.stops
            cache = cache_override or inline_cache_path(args.config, trip.name)
        else:
            steps = load_steps(Path(trip.file), trip.address_col, trip.label_col)
            cache = cache_override or default_cache_path(Path(trip.file))
        geocode_steps(steps, settings.user_agent, settings.lang, cache)
        route = build_route(steps, trip.mode or settings.mode, settings.osrm_url,
                             trip.profile or settings.profile, settings.points_per_100km,
                             settings.arc_height, settings.osrm_timeout)
        return steps, route

    active_steps, active_route = resolve_trip(active_trip, cache_override=args.geocode_cache)
    schedule = None
    if not args.snapshot:
        schedule = build_timeline(active_route, active_steps, settings.fps, settings.duration,
                                   settings.hold, settings.hold_labeled_only)

    context = []
    if settings.show_context:
        context_color = settings.theme_colors["context_color"]
        for trip in context_trips:
            _, croute = resolve_trip(trip)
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

    if args.dry_run:
        return

    if args.snapshot:
        if args.output is None and Path(settings.output).suffix.lower() in (".mp4", ".mov", ".gif"):
            settings.output = str(Path(settings.output).with_suffix(".png"))
        make_snapshot(active_route, active_steps, settings, context=context)
    else:
        make_animation(active_route, active_steps, schedule, settings, context=context)
    print(f"wrote {settings.output}")


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    configure_logging(args.verbose, args.quiet, args.dry_run)

    if args.init_config is not None:
        init_config(args.init_config)
        return

    if args.input is not None and not Path(args.input).exists():
        if args.trip is not None and args.trip != args.input:
            raise SystemExit(f"can't give both a trip name positionally ({args.input!r}) and --trip {args.trip!r}")
        args.trip = args.input
        args.input = None

    if args.config is None and Path(DEFAULT_CONFIG_NAME).exists():
        args.config = Path(DEFAULT_CONFIG_NAME)
        logger.warning("no --config given, using ./%s", DEFAULT_CONFIG_NAME)

    cfg = load_config(args.config)
    apply_cli_overrides(cfg, args)
    settings = build_settings(cfg)
    output_template = settings.output

    trips: dict[str, Trip] = collect_trips(cfg)
    active_name = cfg["trips"]["active"]

    if args.input is not None:
        for t in trips.values():
            t.active = False
        trips["cli"] = Trip(
            name="cli",
            file=args.input,
            address_col=args.address_col or "address",
            label_col=args.label_col or "label",
            active=True,
        )
        run_names = ["cli"]
    else:
        if not trips:
            raise SystemExit("no trip to render: pass a CSV file, or use --config with [trips] sections")
        if active_name is not None and active_name not in trips:
            raise SystemExit(f"--trip {active_name!r} not found in config; available: {', '.join(trips)}")
        if active_name is not None:
            run_names = [active_name]
        elif len(trips) == 1:
            run_names = list(trips)
        else:
            run_names = list(trips)
            if "{trip}" not in output_template and "{trip_index}" not in output_template:
                raise SystemExit(
                    f"no --trip given and {len(trips)} trips are configured ({', '.join(trips)}); "
                    f"rendering all of them needs -o/output to contain {{trip}} or {{trip_index}} so each "
                    f"gets its own file (e.g. -o 'out_{{trip}}.mp4'), or pick one with --trip NAME"
                )
            logger.warning("no --trip given, rendering all %d configured trips: %s",
                            len(trips), ", ".join(trips))

    for name in run_names:
        render_trip(settings, output_template, args, trips, name)


if __name__ == "__main__":
    main()

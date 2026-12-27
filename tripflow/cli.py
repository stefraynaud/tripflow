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
import importlib.resources
import logging
import multiprocessing
import shutil
import sys
from pathlib import Path

from .config import apply_cli_overrides, load_config, user_settings_path
from .pipeline import run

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
        epilog=f"Settings of this computer (OSRM server, geocoding language...) are read from "
               f"{user_settings_path()}; a config file or a flag overrides them.",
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
                         "the types and defaults for every key live in the package's trips.ini. "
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
    p.add_argument("--draft", action="store_true",
                    help="quick, low quality render to check the result, written to <output>_draft")
    p.add_argument("-v", "--verbose", action="count", default=0,
                    help="increase log detail (-v: info, -vv: debug); repeatable")
    p.add_argument("-q", "--quiet", action="count", default=0,
                    help="decrease log detail (-q: errors only, -qq: nothing); repeatable")

    g = p.add_argument_group("web interface")
    g.add_argument("--web", action="store_true",
                    help="edit and run configs in the browser, instead of rendering. INPUT is then the folder "
                         "of the .cfg files (default: the folder of --config, else the current one)")
    g.add_argument("--port", type=int, default=None,
                    help="with --web: local port, 0 for any free one (8765 if omitted)")
    g.add_argument("--no-browser", action="store_true", help="with --web: don't open the browser")

    g = p.add_argument_group("quick one-off trip (used with a positional input file)")
    g.add_argument("--address-col", default=None, help="column holding the address/place to geocode")
    g.add_argument("--label-col", default=None, help="column holding the (optional) label to display")
    g.add_argument("--geocode-cache", type=Path, default=None,
                    help="JSON cache of address->coordinates (default: <input>.geocache.json)")

    g = p.add_argument_group("geocoding [config: geocoding]")
    g.add_argument("--user-agent", dest="user_agent", default=None, help="Nominatim user-agent string")
    g.add_argument("--lang", dest="lang", default=None, help="preferred language for geocoding results")

    g = p.add_argument_group("routing [config: routing] (applies to any trip that doesn't set its own)")
    g.add_argument("--mode", dest="mode", choices=["driving", "walking", "cycling", "flight", "road"], default=None,
                    help="driving, walking and cycling follow real roads via OSRM (falling back to a straight "
                         "line if unreachable), 'flight' draws a great-circle arc ('road' means driving; default: flight,"
                         " or what your settings file says)")
    g.add_argument("--osrm-url", dest="osrm_url", default=None, help="OSRM server base URL")
    g.add_argument("--profile", dest="profile", choices=["driving", "walking", "cycling"], default=None,
                    help=argparse.SUPPRESS)  # old spelling of --mode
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
    g.add_argument("--overview", dest="overview", type=float, default=None,
                    help="seconds spent on the overview at both ends of an animation (0: none)")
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
    g.add_argument("--projection", dest="projection",
                    choices=["mercator", "orthographic", "azimuthal", "auto"], default=None,
                    help="map projection; 'auto' shows long trips on a globe [config: appearance.projection]")
    g.add_argument("--zoom", dest="zoom", type=int, default=None,
                    help="basemap tile zoom level (default: auto-picked from the route's extent)")
    g.add_argument("--padding", dest="padding", type=float, default=None,
                    help="extent padding around the route, as a fraction")
    add_bool_override(g, "follow", "follow", "camera follows the moving point instead of a fixed view")
    g.add_argument("--follow-window-km", dest="follow_window_km", type=float, default=None,
                    help="visible window width when --follow is set")
    add_bool_override(g, "zoom-to-trip", "zoom_to_trip",
                       "start on all the trips, then zoom in on the animated one")
    g.add_argument("--zoom-duration", dest="zoom_duration", type=float, default=None,
                    help="seconds the --zoom-to-trip zoom takes")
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


def start_web(args: argparse.Namespace) -> None:
    # everything else is set in the page: refuse it rather than silently ignore it
    defaults = vars(parse_args([]))
    ignored = [name for name, value in vars(args).items()
               if value != defaults[name] and name not in ("web", "input", "config", "port", "no_browser")]
    if ignored:
        flags = ", ".join("--" + name.replace("_", "-") for name in ignored)
        raise SystemExit(f"--web can't be combined with {flags}: these are set in the web page")
    from .web import DEFAULT_PORT, serve

    serve(folder=Path(args.input) if args.input else None, config=args.config,
          port=DEFAULT_PORT if args.port is None else args.port, open_browser=not args.no_browser)


def main(argv: list[str] | None = None) -> None:
    multiprocessing.freeze_support()  # needed by frozen (PyInstaller) Windows builds
    args = parse_args(argv)
    configure_logging(args.verbose, args.quiet, args.dry_run)

    if args.init_config is not None:
        init_config(args.init_config)
        return

    if args.web:
        start_web(args)
        return
    if args.port is not None or args.no_browser:
        raise SystemExit("--port and --no-browser only apply with --web")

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

    outputs = run(cfg, input_file=args.input, address_col=args.address_col or "address",
                  label_col=args.label_col or "label", config_path=args.config,
                  geocode_cache=args.geocode_cache, snapshot=args.snapshot, dry_run=args.dry_run,
                  keep_output_suffix=args.output is not None, draft=args.draft)
    for output in outputs:
        if output is not None:
            print(f"wrote {output}")


if __name__ == "__main__":
    main()

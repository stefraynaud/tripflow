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

import importlib.resources
from pathlib import Path
from types import SimpleNamespace

from configobj import ConfigObj, flatten_errors
from configobj.validate import Validator

from .model import Step, Trip

CONFIGSPEC_PATH = importlib.resources.files("tripflow") / "configspec.ini"

# Maps an argparse dest to the (possibly nested) path to its config key. A
# dest whose value is None (i.e. not passed on the command line) never
# touches the config; anything else overrides it before rendering.
CLI_TO_CONFIG = {
    "theme": ("appearance", "theme"),
    "tiles": ("appearance", "tiles"),
    "zoom": ("appearance", "zoom"),
    "padding": ("appearance", "padding"),
    "figsize": ("appearance", "figsize"),
    "dpi": ("appearance", "dpi"),
    "bitrate": ("appearance", "bitrate"),
    "follow": ("appearance", "camera", "follow"),
    "follow_window_km": ("appearance", "camera", "follow_window_km"),
    "line_width": ("appearance", "trail", "line_width"),
    "point_size": ("appearance", "trail", "point_size"),
    "show_full_route": ("appearance", "trail", "show_full_route"),
    "trail_shadow": ("appearance", "trail", "trail_shadow"),
    "label_fontsize": ("appearance", "labels", "label_fontsize"),
    "label_offset": ("appearance", "labels", "label_offset"),
    "label_all": ("appearance", "labels", "label_all"),
    "reveal_start_label": ("appearance", "labels", "reveal_start_label"),
    "show_context": ("appearance", "context", "show_context"),
    "context_alpha": ("appearance", "context", "context_alpha"),
    "context_linewidth_scale": ("appearance", "context", "context_linewidth_scale"),
    "title": ("appearance", "title", "title"),
    "title_fontsize": ("appearance", "title", "title_fontsize"),
    "show_progress": ("appearance", "show_progress"),
    "user_agent": ("geocoding", "user_agent"),
    "lang": ("geocoding", "lang"),
    "mode": ("routing", "mode"),
    "osrm_url": ("routing", "osrm_url"),
    "profile": ("routing", "profile"),
    "arc_height": ("routing", "arc_height"),
    "points_per_100km": ("routing", "points_per_100km"),
    "osrm_timeout": ("routing", "osrm_timeout"),
    "duration": ("timing", "duration"),
    "fps": ("timing", "fps"),
    "hold": ("timing", "hold"),
    "hold_labeled_only": ("timing", "hold_labeled_only"),
    "trip": ("trips", "active"),
    "output": ("general", "output"),
}

FLAT_SECTIONS = ("geocoding", "routing", "timing")


def load_config(path: Path | None) -> ConfigObj:
    try:
        cfg = ConfigObj(str(path) if path else None, configspec=str(CONFIGSPEC_PATH),
                         encoding="utf-8", file_error=True)
    except OSError as exc:
        raise SystemExit(f"could not read config file {path}: {exc}") from None
    validator = Validator()
    result = cfg.validate(validator, copy=True, preserve_errors=True)
    if result is not True:
        problems = "; ".join(f"[{'/'.join(section or ['<root>'])}] {key}: {error}"
                              for section, key, error in flatten_errors(cfg, result))
        raise SystemExit(f"invalid configuration{f' ({path})' if path else ''}: {problems}")
    return cfg


def apply_cli_overrides(cfg: ConfigObj, args) -> None:
    for dest, path in CLI_TO_CONFIG.items():
        value = getattr(args, dest, None)
        if value is None:
            continue
        target = cfg
        for part in path[:-1]:
            target = target[part]
        target[path[-1]] = value


def _flatten(section) -> dict:
    """Merge a section's own scalars with those of every nested subsection,
    recursively -- [appearance] groups related settings into subsections
    ([[trail]], [[labels]], ...) for readability, but everywhere else in the
    code just wants a single flat namespace (settings.line_width, etc)."""
    values = {}
    for key in section.scalars:
        values[key] = section[key]
    for name in section.sections:
        values.update(_flatten(section[name]))
    return values


def build_settings(cfg: ConfigObj) -> SimpleNamespace:
    values = _flatten(cfg["appearance"])
    for section in FLAT_SECTIONS:
        values.update(cfg[section])
    values["output"] = cfg["general"]["output"]
    values["figsize"] = tuple(values["figsize"])
    if values["tiles"] == "none":
        values["tiles"] = None
    if values["theme"] not in cfg["themes"].sections:
        raise SystemExit(f"unknown theme {values['theme']!r}; available: {', '.join(cfg['themes'].sections)} "
                          f"(add a [themes][[{values['theme']}]] section to define it)")
    theme_colors = dict(cfg["themes"][values["theme"]])
    if theme_colors["point"] == "inherit":
        theme_colors["point"] = theme_colors["trail"]
    values["theme_colors"] = theme_colors
    return SimpleNamespace(**values)


def parse_stops(text: str) -> list[Step]:
    """One stop per line, `address = label` (label optional) -- same
    convention as before, just parsed from a plain multi-line string
    instead of a configobj section, so the same address can appear on more
    than one line (a mapping's keys can't repeat, but text lines can)."""
    steps = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        address, _, label = line.partition("=")
        address = address.strip()
        if not address:
            continue
        steps.append(Step(address=address, label=label.strip()))
    return steps


def _is_stops_file(value: str) -> bool:
    """Inline multi-line stops are never valid single-line paths, and an
    implausibly long candidate can make Path.exists() raise instead of
    just returning False -- guard against both before hitting the
    filesystem."""
    if not value or "\n" in value:
        return False
    try:
        return Path(value).exists()
    except OSError:
        return False


def collect_trips(cfg: ConfigObj) -> dict[str, Trip]:
    trips: dict[str, Trip] = {}
    trips_section = cfg["trips"]
    for name in trips_section.sections:
        sub = trips_section[name]
        stops_value = sub["stops"] or ""
        if _is_stops_file(stops_value):
            trips[name] = Trip(
                name=name,
                file=stops_value,
                address_col=sub["address_col"],
                label_col=sub["label_col"],
                mode=sub["mode"],
                profile=sub["profile"],
                color=sub["color"],
            )
            continue
        stops = parse_stops(stops_value)
        if len(stops) < 2:
            raise SystemExit(f"[trips][[{name}]] stops: needs at least 2 stops (one per line), "
                              f"found {len(stops)}, or a path to an existing CSV/TSV file")
        trips[name] = Trip(
            name=name,
            stops=stops,
            mode=sub["mode"],
            profile=sub["profile"],
            color=sub["color"],
        )
    return trips

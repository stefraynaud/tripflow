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
import os
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

from configobj import ConfigObj, ConfigObjError, flatten_errors
from configobj.validate import Validator
from platformdirs import user_config_dir

from .model import Step, Trip

TRIPS_SPEC_PATH = importlib.resources.files("tripflow") / "trips.ini"
SETTINGS_SPEC_PATH = importlib.resources.files("tripflow") / "settings.ini"

# Maps an argparse dest to the (possibly nested) path to its config key. A
# dest whose value is None (i.e. not passed on the command line) never
# touches the config; anything else overrides it before rendering.
CLI_TO_CONFIG = {
    "theme": ("appearance", "theme"),
    "tiles": ("appearance", "tiles"),
    "projection": ("appearance", "projection"),
    "zoom": ("appearance", "zoom"),
    "padding": ("appearance", "padding"),
    "figsize": ("appearance", "figsize"),
    "dpi": ("appearance", "dpi"),
    "bitrate": ("appearance", "bitrate"),
    "follow": ("appearance", "camera", "follow"),
    "follow_window_km": ("appearance", "camera", "follow_window_km"),
    "zoom_to_trip": ("appearance", "camera", "zoom_to_trip"),
    "zoom_duration": ("appearance", "camera", "zoom_duration"),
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
    "show_logo": ("appearance", "show_logo"),
    "user_agent": ("geocoding", "user_agent"),
    "lang": ("geocoding", "lang"),
    "mode": ("routing", "mode"),
    "osrm_url": ("routing", "osrm_url"),
    "arc_height": ("routing", "arc_height"),
    "points_per_100km": ("routing", "points_per_100km"),
    "osrm_timeout": ("routing", "osrm_timeout"),
    "duration": ("timing", "duration"),
    "fps": ("timing", "fps"),
    "hold": ("timing", "hold"),
    "hold_labeled_only": ("timing", "hold_labeled_only"),
    "overview": ("timing", "overview"),
    "jobs": ("rendering", "jobs"),
    "trip": ("trips", "active"),
    "output": ("general", "output"),
}

FLAT_SECTIONS = ("geocoding", "routing", "timing", "rendering")

ROAD_MODES = ("driving", "walking", "cycling")


def travel_mode(mode: str | None, profile: str | None, inherited: str | None = None) -> str | None:
    """One of ROAD_MODES, "flight" or None (inherit), also from the old
    `mode = road` + `profile` spelling. `inherited` is the global mode."""
    if mode in (*ROAD_MODES, "flight"):
        return mode
    if profile:
        return profile
    if mode == "road":
        return inherited if inherited in ROAD_MODES else "driving"
    return None


def _global_mode(routing) -> str:
    return travel_mode(routing.get("mode"), routing.get("profile")) or "driving"


def _modernize(values: dict) -> dict:
    """Rewrite old routing spellings in a dict of explicit config values."""
    routing = values.get("routing", {})
    trips = values.get("trips", {})
    old_profile = routing.get("profile")
    inherited = _global_mode(routing)
    if inherited == "flight":
        inherited = old_profile
    sections = [(routing, None)] + [(t, inherited) for t in trips.values() if isinstance(t, dict)]
    for section, parent in sections:
        if "profile" not in section and section.get("mode") != "road":
            continue
        mode = travel_mode(section.get("mode"), section.pop("profile", None), parent)
        if mode:
            section["mode"] = mode
        else:
            section.pop("mode", None)
    return values


def _read_spec(path) -> ConfigObj:
    return ConfigObj(str(path), encoding="utf-8", list_values=False, _inspec=True)


def _full_spec() -> ConfigObj:
    """A trip config may also override any user setting."""
    spec = _read_spec(TRIPS_SPEC_PATH)
    spec.merge(_read_spec(SETTINGS_SPEC_PATH))
    return spec


def _user_keys() -> dict[str, list[str]]:
    spec = _read_spec(SETTINGS_SPEC_PATH)
    return {section: spec[section].scalars for section in spec.sections}


def user_settings_path() -> Path:
    """The user settings file; TRIPFLOW_SETTINGS overrides its location."""
    override = os.environ.get("TRIPFLOW_SETTINGS")
    return Path(override) if override else Path(user_config_dir("tripflow", appauthor=False)) / "settings.cfg"


def read_user_settings() -> dict:
    """The keys of settings.ini that the user settings file sets, as written there."""
    path = user_settings_path()
    if not path.exists():
        return {}
    try:
        raw = ConfigObj(str(path), encoding="utf-8")
    except (OSError, ConfigObjError) as exc:
        raise SystemExit(f"could not read settings file {path}: {exc}") from None
    found = {section: {k: raw[section][k] for k in keys if k in raw.get(section, {})}
             for section, keys in _user_keys().items()}
    return {section: values for section, values in found.items() if values}


def write_user_settings(values: Mapping) -> None:
    allowed = _user_keys()
    for section, keys in values.items():
        unknown = set(keys) - set(allowed.get(section, ()))
        if unknown or section not in allowed:
            raise SystemExit(f"not a user setting: [{section}] {', '.join(sorted(unknown))}")
    path = user_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_config(values, path)


def load_config(source: Path | Mapping | None) -> ConfigObj:
    """Load and validate a config file, or an in-memory mapping shaped like
    one. An omitted key takes its value from the user settings file (for
    keys of settings.ini), else its default in the specs."""
    path = None if isinstance(source, Mapping) else source
    try:
        infile = source if isinstance(source, Mapping) else (str(path) if path else None)
        cfg = ConfigObj(infile, configspec=_full_spec(), encoding="utf-8", file_error=True)
    except (OSError, ConfigObjError) as exc:
        raise SystemExit(f"could not read config file {path}: {exc}") from None
    if "profile" in cfg.get("routing", {}):
        cfg["routing"].setdefault("mode", "road")  # old files: a profile alone meant by road
    for section, values in read_user_settings().items():
        cfg.setdefault(section, {})
        for key, value in values.items():
            cfg[section].setdefault(key, value)
    # validation fills in the defaults: note first whether a theme was asked for
    cfg.theme_chosen = "theme" in cfg.get("appearance", {})
    validator = Validator()
    result = cfg.validate(validator, copy=True, preserve_errors=True)
    if result is not True:
        problems = "; ".join(f"[{'/'.join(section or ['<root>'])}] {key}: {error}"
                              for section, key, error in flatten_errors(cfg, result))
        where = f" ({path})" if path else ""
        if user_settings_path().exists():
            where += f" (settings file: {user_settings_path()})"
        raise SystemExit(f"invalid configuration{where}: {problems}")
    return cfg


def read_config_values(path: Path) -> dict:
    """The keys a config file sets itself (no defaults), converted to the
    types the configspec gives them."""
    cfg = load_config(path)

    def pick(typed, raw):
        return {k: pick(typed[k], v) if isinstance(v, dict) else typed[k] for k, v in raw.items()}

    return _modernize(pick(cfg, ConfigObj(str(path), encoding="utf-8")))


def write_config(values: Mapping, path: Path) -> None:
    """Make `path` hold exactly `values` (validated first), keeping the
    comments of the entries an existing file already has."""
    load_config(values)
    # rewriting restyles quotes and blank lines: leave an unchanged file alone
    if path.exists() and read_config_values(path) == values:
        return
    cfg = ConfigObj(str(path) if path.exists() else None, encoding="utf-8")
    cfg.filename = str(path)

    def replace(section, new):
        for key in list(section):
            if key not in new or isinstance(new[key], Mapping) != isinstance(section[key], dict):
                del section[key]
        for key, value in new.items():
            if not isinstance(value, Mapping):
                section[key] = value
                continue
            if key not in section:
                section[key] = {}
            replace(section[key], value)
        section.sections.sort(key=list(new).index)

    replace(cfg, values)
    cfg.write()


def describe_configspec() -> dict:
    """The configspec as plain data, for front ends that build their forms
    from it: {"fields": {key: {type, args, default, help}}, "sections":
    {name: <same shape>}, "help": ...}. A section named __many__ is the
    template for user-named subsections."""
    validator = Validator()

    def comment(lines):
        return " ".join(line.strip().lstrip("#").strip() for line in lines).strip()

    def describe(section):
        fields = {}
        for key in section.scalars:
            check = section[key]
            kind, args, kwargs, _ = validator._parse_with_caching(check)
            fields[key] = {
                "type": kind,
                "args": list(args),
                "limits": kwargs,
                "default": validator.get_default_value(check),
                "help": comment(section.comments.get(key, [])),
            }
        sections = {name: {**describe(section[name]), "help": comment(section.comments.get(name, []))}
                    for name in section.sections}
        return {"fields": fields, "sections": sections}

    described = describe(_read_spec(TRIPS_SPEC_PATH))
    routing = described["sections"]["routing"]["fields"]
    trip = described["sections"]["trips"]["sections"]["__many__"]["fields"]
    for fields in (routing, trip):
        del fields["profile"]
    trip["mode"]["args"].remove("road")
    # the settings of the computer, marked as such and added to their sections
    for name, section in describe(_read_spec(SETTINGS_SPEC_PATH))["sections"].items():
        target = described["sections"].setdefault(name, {"fields": {}, "sections": {}, "help": section["help"]})
        for key, field in section["fields"].items():
            target["fields"][key] = {**field, "user": True}
    described["sections"]["routing"]["fields"]["mode"]["args"].remove("road")
    return described


def apply_cli_overrides(cfg: ConfigObj, args) -> None:
    """Write the flags given on the command line into a loaded config."""
    profile = getattr(args, "profile", None)
    if getattr(args, "theme", None):
        cfg.theme_chosen = True
    if profile and not getattr(args, "mode", None):
        cfg["routing"]["mode"] = profile
    if getattr(args, "osrm_url", None):  # asked for: used whatever the mode
        for mode in ("walking", "cycling"):
            cfg["routing"][f"osrm_url_{mode}"] = args.osrm_url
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
    """The flat namespace of settings, theme colors included, that rendering uses."""
    values = _flatten(cfg["appearance"])
    for section in FLAT_SECTIONS:
        values.update(cfg[section])
    values["output"] = cfg["general"]["output"]
    values["mode"] = _global_mode(cfg["routing"])
    del values["profile"]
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
    values["theme_chosen"] = cfg.theme_chosen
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


def collect_trips(cfg: ConfigObj) -> dict[str, Trip]:
    """The trips of a loaded config, by name; each needs at least two stops."""
    trips: dict[str, Trip] = {}
    trips_section = cfg["trips"]
    inherited = _global_mode(cfg["routing"])
    if inherited == "flight":
        inherited = cfg["routing"]["profile"]
    for name in trips_section.sections:
        sub = trips_section[name]
        value = (sub["stops"] or "").strip()
        stops = parse_stops(value)
        if len(stops) < 2:
            if "\n" not in value and value.lower().endswith((".csv", ".tsv")):
                raise SystemExit(f"[trips][[{name}]] stops: CSV/TSV files are no longer supported; "
                                 f"list the stops of {value} here, one `address = label` per line")
            raise SystemExit(f"[trips][[{name}]] stops: needs at least 2 stops (one per line), "
                             f"found {len(stops)}")
        trips[name] = Trip(
            name=name,
            stops=stops,
            mode=travel_mode(sub["mode"], sub["profile"], inherited),
            color=sub["color"],
        )
    return trips

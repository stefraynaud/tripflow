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

import csv
import json
import logging
from pathlib import Path

from .model import Step

logger = logging.getLogger(__name__)


def sniff_delimiter(path: Path) -> str:
    sample = path.read_text(encoding="utf-8-sig")[:4096]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
    except csv.Error:
        return ","


def load_steps(path: Path, address_col: str, label_col: str) -> list[Step]:
    delimiter = sniff_delimiter(path)
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        if reader.fieldnames is None:
            raise SystemExit(f"{path}: could not read a header row")
        if address_col not in reader.fieldnames:
            raise SystemExit(
                f"{path}: column {address_col!r} not found, "
                f"available columns: {reader.fieldnames}"
            )
        steps = []
        for row in reader:
            addr = (row.get(address_col) or "").strip()
            if not addr:
                continue
            label = (row.get(label_col) or "").strip() if label_col in reader.fieldnames else ""
            steps.append(Step(address=addr, label=label))
    if len(steps) < 2:
        raise SystemExit(f"{path}: need at least 2 stops with an address, found {len(steps)}")
    return steps


def default_cache_path(steps_path: Path) -> Path:
    return steps_path.with_suffix(steps_path.suffix + ".geocache.json")


def inline_cache_path(config_path: Path | None, trip_name: str) -> Path:
    """Cache path for a trip whose stops are inline in the config (no CSV
    file of its own to hang a .geocache.json off of)."""
    base = config_path if config_path is not None else Path("tripflow")
    return base.with_name(f"{base.stem}.{trip_name}.geocache.json")


def geocode_steps(steps: list[Step], user_agent: str, lang: str, cache_path: Path) -> None:
    from geopy.geocoders import Nominatim
    from geopy.extra.rate_limiter import RateLimiter

    cache: dict[str, list[float]] = {}
    if cache_path.exists():
        cache = json.loads(cache_path.read_text())
        logger.debug("loaded geocode cache %s (%d entries)", cache_path, len(cache))

    to_resolve = [s for s in steps if s.address not in cache]
    if to_resolve:
        logger.info("geocoding %d address(es) via Nominatim", len(to_resolve))
        geolocator = Nominatim(user_agent=user_agent)
        geocode = RateLimiter(geolocator.geocode, min_delay_seconds=1.0)
        for step in to_resolve:
            logger.info("geocoding: %s", step.address)
            location = geocode(step.address, language=lang)
            if location is None:
                logger.error("could not geocode address: %r", step.address)
                raise SystemExit(f"could not geocode address: {step.address!r}")
            cache[step.address] = [location.longitude, location.latitude]
            logger.debug("resolved %r -> (%.4f, %.4f)", step.address, location.latitude, location.longitude)
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2))
        logger.debug("wrote geocode cache -> %s", cache_path)
    else:
        logger.debug("all %d address(es) already cached in %s", len(steps), cache_path)

    for step in steps:
        step.lon, step.lat = cache[step.address]

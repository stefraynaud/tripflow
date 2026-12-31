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

import json
import logging
import re
from pathlib import Path

from .model import Step

logger = logging.getLogger(__name__)


# "latitude, longitude" in decimal degrees
_COORDINATES = re.compile(r"\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*")


def parse_coordinates(address: str) -> tuple[float, float] | None:
    """(longitude, latitude) of a stop written as coordinates, else None."""
    match = _COORDINATES.fullmatch(address)
    if not match:
        return None
    lat, lon = float(match[1]), float(match[2])
    return (lon, lat) if abs(lat) <= 90 and abs(lon) <= 180 else None


def trip_cache_path(config_path: Path | None, trip_name: str) -> Path:
    """Where a trip's geocoded addresses are kept: next to its config."""
    base = config_path if config_path is not None else Path("tripflow")
    return base.with_name(f"{base.stem}.{trip_name}.geocache.json")


def geocode_steps(steps: list[Step], user_agent: str, lang: str, cache_path: Path) -> None:
    """Set the coordinates of each step: as written, if it is coordinates, else
    from the cache file, else from
    Nominatim (one request per second), adding new addresses to the cache."""
    from geopy.geocoders import Nominatim
    from geopy.extra.rate_limiter import RateLimiter

    cache: dict[str, list[float]] = {}
    if cache_path.exists():
        cache = json.loads(cache_path.read_text())
        logger.debug("loaded geocode cache %s (%d entries)", cache_path, len(cache))

    written = {s.address: parse_coordinates(s.address) for s in steps}
    to_resolve = [s for s in steps if written[s.address] is None and s.address not in cache]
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
        step.lon, step.lat = written[step.address] or cache[step.address]

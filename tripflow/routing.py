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
import time

import numpy as np

from .model import Route, Step

logger = logging.getLogger(__name__)

# the decorative bow of a flight arc stops here, short of the edge of the map
MAX_ARC_LAT = 80.0
# seconds to wait before each new attempt at a road request
RETRY_DELAYS = (2, 5, 10)


def _geod():
    from pyproj import Geod
    return Geod(ellps="WGS84")


def _cumulative_km(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    geod = _geod()
    if len(lon) < 2:
        return np.zeros(len(lon))
    _, _, dist_m = geod.inv(lon[:-1], lat[:-1], lon[1:], lat[1:])
    return np.concatenate([[0.0], np.cumsum(dist_m) / 1000.0])


def _great_circle_points(lon1, lat1, lon2, lat2, n: int) -> list[tuple[float, float]]:
    geod = _geod()
    if n <= 0:
        return []
    return geod.npts(lon1, lat1, lon2, lat2, n)


def build_flight_segment(a: Step, b: Step, points_per_100km: int, arc_height: float) -> list[tuple[float, float]]:
    geod = _geod()
    _, _, dist_m = geod.inv(a.lon, a.lat, b.lon, b.lat)
    n = max(4, int(dist_m / 1000.0 / 100.0 * points_per_100km))
    pts = [(a.lon, a.lat)] + _great_circle_points(a.lon, a.lat, b.lon, b.lat, n) + [(b.lon, b.lat)]
    if arc_height <= 0 or len(pts) < 3:
        return pts
    # bow the path outward (perpendicular to the chord) to look like a flight arc
    lons = np.array([p[0] for p in pts])
    lats = np.array([p[1] for p in pts])
    t = np.linspace(0, 1, len(pts))
    bulge = np.sin(t * np.pi) * arc_height * max(dist_m / 1000.0, 1.0) / 111.0
    dx, dy = lons[-1] - lons[0], lats[-1] - lats[0]
    norm = np.hypot(dx, dy) or 1.0
    perp_x, perp_y = -dy / norm, dx / norm
    # flatten the bow as much as needed to keep it on the map (the great circle
    # itself is left alone, however far north or south it goes)
    rise = perp_y * bulge
    room = np.maximum(MAX_ARC_LAT - np.sign(rise) * lats, 0.0)
    over = np.abs(rise) > room
    scale = np.min(room[over] / np.abs(rise[over]), initial=1.0)
    lons = lons + perp_x * bulge * scale
    lats = lats + rise * scale
    return list(zip(lons.tolist(), lats.tolist()))


def build_road_segment(a: Step, b: Step, osrm_url: str, profile: str, timeout: float) -> list[tuple[float, float]] | None:
    """The road from `a` to `b`, or None if the server says there is none. A
    server that can't be reached or fails is tried again, then ends the run: a
    straight line drawn instead would go unnoticed until the video is watched."""
    import requests

    url = f"{osrm_url.rstrip('/')}/route/v1/{profile}/{a.lon},{a.lat};{b.lon},{b.lat}"
    for delay in (*RETRY_DELAYS, None):
        try:
            resp = requests.get(url, params={"overview": "full", "geometries": "geojson"}, timeout=timeout)
            # OSRM says there is no road with an error status, so read the body first
            data = resp.json() if resp.status_code in (200, 400) else {}
            if data.get("code") in ("NoRoute", "NoSegment"):
                logger.warning("no road from %s to %s: drawing a straight line", a.address, b.address)
                return None
            resp.raise_for_status()
            if data.get("code") != "Ok" or not data.get("routes"):
                raise ValueError(data.get("message", "unexpected answer"))
            coords = data["routes"][0]["geometry"]["coordinates"]
            logger.debug("OSRM route %s -> %s: %d points", a.address, b.address, len(coords))
            return [(lon, lat) for lon, lat in coords]
        except (requests.RequestException, ValueError) as exc:
            if delay is None:
                raise SystemExit(f"could not get the road from {a.address} to {b.address} "
                                 f"(check the network, or try again later): {exc}") from None
            logger.warning("OSRM request failed (%s), trying again in %d s", exc, delay)
            time.sleep(delay)


def build_route(steps: list[Step], mode: str, osrm_url: str, points_per_100km: int,
                 arc_height: float, timeout: float) -> Route:
    """`mode` is "flight", or the OSRM profile of a road trip."""
    logger.info("building route: %d stops, mode=%s", len(steps), mode)
    if mode in ("walking", "cycling") and "router.project-osrm.org" in osrm_url:
        logger.warning("the public OSRM server only routes cars: this %s route is a driving one "
                       "(set routing.osrm_url_%s to a server that supports it)", mode, mode)
    all_lon: list[float] = [steps[0].lon]
    all_lat: list[float] = [steps[0].lat]
    waypoint_idx = [0]

    for a, b in zip(steps, steps[1:]):
        seg: list[tuple[float, float]] | None = None
        if mode != "flight":
            seg = build_road_segment(a, b, osrm_url, mode, timeout)
        if seg is None:
            seg = build_flight_segment(a, b, points_per_100km, arc_height if mode == "flight" else 0.0)
        # seg includes both endpoints; drop the leading point (already last point added)
        for lon, lat in seg[1:]:
            all_lon.append(lon)
            all_lat.append(lat)
        waypoint_idx.append(len(all_lon) - 1)

    lon = np.array(all_lon)
    lat = np.array(all_lat)
    cumdist = _cumulative_km(lon, lat)
    logger.debug("route built: %d path points, %.1f km total", len(all_lon), cumdist[-1] if len(cumdist) else 0.0)
    return Route(lon=lon, lat=lat, cumdist_km=cumdist, waypoint_idx=waypoint_idx)


def build_timeline(route: Route, steps: list[Step], fps: int, duration_s: float,
                    hold_s: float, hold_labeled_only: bool) -> np.ndarray:
    """Turns "distance travelled" + "dwell at labeled stops" into a
    per-frame cumulative-distance schedule. Holds at every qualifying stop
    except the very first (nothing to pause for before departure) -- the
    last stop (arrival) does hold, so even a straight 2-stop trip pauses."""
    events: list[tuple[str, float, float]] = []  # (kind, target_km, duration_s)
    prev_km = 0.0
    for i, wp in enumerate(route.waypoint_idx):
        km = route.cumdist_km[wp]
        if km > prev_km:
            frac = (km - prev_km) / route.total_km if route.total_km else 0
            events.append(("move", km, frac * duration_s))
        prev_km = km
        do_hold = hold_s > 0 and (not hold_labeled_only or steps[i].label)
        if do_hold and i > 0:
            events.append(("hold", km, hold_s))

    total_s = sum(e[2] for e in events)
    n_frames = max(2, int(round(total_s * fps)))
    schedule = np.empty(n_frames)
    frame_times = np.linspace(0, total_s, n_frames)

    t_cursor = 0.0
    km_cursor = 0.0
    ei = 0
    for fi, t in enumerate(frame_times):
        while ei < len(events) and t > t_cursor + events[ei][2] + 1e-9:
            t_cursor += events[ei][2]
            km_cursor = events[ei][1]
            ei += 1
        if ei >= len(events):
            schedule[fi] = route.total_km
            continue
        kind, target_km, dur = events[ei]
        local_t = t - t_cursor
        if kind == "hold" or dur <= 0:
            schedule[fi] = target_km
        else:
            frac = min(1.0, local_t / dur)
            schedule[fi] = km_cursor + (target_km - km_cursor) * frac
    return schedule


def add_overviews(schedule: np.ndarray, total_km: float, still: int, zoom_in: int,
                  zoom_out: int) -> tuple[np.ndarray, np.ndarray]:
    """Extend a schedule with `still` frames on the overview at both ends, and
    the frames of the zooms from and back to it.

    Returns the schedule and, per frame, how close the view is to the trip:
    0 on the overview, 1 on the trip, eased in between."""
    def ramp(n):
        t = np.arange(n) / max(n, 1)
        return t * t * (3 - 2 * t)

    closeness = np.concatenate([np.zeros(still), ramp(zoom_in), np.ones(len(schedule)),
                                ramp(zoom_out)[::-1], np.zeros(still)])
    schedule = np.concatenate([np.zeros(still + zoom_in), schedule, np.full(zoom_out + still, total_km)])
    return schedule, closeness


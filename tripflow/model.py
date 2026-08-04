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

from dataclasses import dataclass, field

import numpy as np


@dataclass
class Step:
    address: str
    label: str = ""
    lon: float = float("nan")
    lat: float = float("nan")


@dataclass
class Route:
    lon: np.ndarray
    lat: np.ndarray
    cumdist_km: np.ndarray           # cumulative great-circle distance along the path
    waypoint_idx: list[int]          # index into lon/lat for each input Step
    total_km: float = field(init=False)

    def __post_init__(self):
        self.total_km = float(self.cumdist_km[-1])


@dataclass
class Trip:
    """A named, fully-resolved trip: its stops, how its route should be
    built, and how it should look on the map.

    Stops normally come inline from the config's [trips] section
    (`stops`); `file`/`address_col`/`label_col` only apply to the one
    "quick one-off" trip built from a positional CLI argument.
    """
    name: str
    stops: list[Step] | None = None
    file: str | None = None
    address_col: str = "address"
    label_col: str = "label"
    mode: str | None = None       # None => inherit the global routing mode
    profile: str | None = None    # None => inherit the global routing profile
    color: str | None = None      # None => use the active trip's accent color
    active: bool = False

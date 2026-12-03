"""Travel modes and the simple speed model used when no live routing is available.

Numbers are typical door to door city averages for Pune. They are estimates
(no live traffic) and can be tuned here in one place.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .geo import haversine_km

MODE_ORDER = ("car", "two_wheeler", "walk", "bus", "metro")

MODE_LABELS = {
    "car": "Car",
    "two_wheeler": "Two-wheeler",
    "walk": "Walk",
    "bus": "Bus",
    "metro": "Metro",
}

# Average moving speed on the road distance, km/h.
SPEED_KMH = {"car": 24.0, "two_wheeler": 30.0, "walk": 4.8, "bus": 15.0, "auto": 18.0}
# Road distance is longer than the straight line.
CIRCUITY = {"car": 1.35, "two_wheeler": 1.30, "walk": 1.25, "bus": 1.35, "auto": 1.35}
# Fixed minutes: parking, finding a stop, waiting for a bus, hailing an auto.
OVERHEAD_MIN = {"car": 4.0, "two_wheeler": 3.0, "walk": 0.0, "bus": 10.0, "auto": 6.0}
# Multiplier on moving time at rush hour (metro and walking are not affected).
RUSH_FACTOR = {"car": 1.45, "two_wheeler": 1.25, "walk": 1.0, "bus": 1.35, "auto": 1.40}

WALK_MAX_ACCESS_MIN = 15.0  # people walk to a station if it takes this long or less


@dataclass
class Leg:
    """One piece of a journey, used to write step by step directions."""

    kind: str  # walk, auto, drive, ride, bus, wait, transfer, stop
    text: str
    minutes: float
    km: float | None = None
    line: str | None = None
    points: list[tuple[float, float]] = field(default_factory=list)


def road_km(lat1, lon1, lat2, lon2, mode: str):
    return haversine_km(lat1, lon1, lat2, lon2) * CIRCUITY[mode]


def road_minutes(km, mode: str, rush: bool = False):
    """Minutes for a road trip of `km` road kilometres. Works on numpy arrays."""
    factor = RUSH_FACTOR[mode] if rush else 1.0
    return np.asarray(km, dtype=float) / SPEED_KMH[mode] * 60.0 * factor + OVERHEAD_MIN[mode]

"""Small geometry helpers (no external services)."""
from __future__ import annotations

import math
from typing import Iterable, Sequence

import numpy as np

EARTH_KM = 6371.0088
PUNE_CENTRE = (18.5204, 73.8567)


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in km. Works with scalars or numpy arrays."""
    lat1, lon1, lat2, lon2 = (np.radians(np.asarray(v, dtype=float)) for v in (lat1, lon1, lat2, lon2))
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return 2 * EARTH_KM * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial compass bearing from point 1 to point 2, 0 to 360."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


_POINTS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]


def compass_word(bearing: float) -> str:
    return _POINTS[int(((bearing % 360) + 22.5) // 45) % 8]


def to_local_km(lat0: float, lon0: float, lat, lon):
    """Flat x/y in km around a reference point (fine for city distances)."""
    kx = 111.32 * math.cos(math.radians(lat0))
    ky = 110.57
    return (np.asarray(lon, dtype=float) - lon0) * kx, (np.asarray(lat, dtype=float) - lat0) * ky


def along_and_cross_km(o: tuple[float, float], d: tuple[float, float], p: tuple[float, float]):
    """Where point p lies relative to the straight line o->d.

    Returns (along_fraction, cross_km). along_fraction is 0 at o and 1 at d.
    """
    ox, oy = 0.0, 0.0
    dx, dy = (float(v) for v in to_local_km(o[0], o[1], d[0], d[1]))
    px, py = (float(v) for v in to_local_km(o[0], o[1], p[0], p[1]))
    length2 = dx * dx + dy * dy
    if length2 < 1e-9:
        return 0.0, math.hypot(px - ox, py - oy)
    t = (px * dx + py * dy) / length2
    cx, cy = t * dx, t * dy
    return t, math.hypot(px - cx, py - cy)


def centroid(points: Sequence[tuple[float, float]]) -> tuple[float, float]:
    lat = sum(p[0] for p in points) / len(points)
    lon = sum(p[1] for p in points) / len(points)
    return lat, lon


def bbox_of(points: Iterable[tuple[float, float]], margin_km: float = 0.0):
    """(south, west, north, east) around the points with a margin in km."""
    pts = list(points)
    lats = [p[0] for p in pts]
    lons = [p[1] for p in pts]
    s, n = min(lats), max(lats)
    w, e = min(lons), max(lons)
    mid_lat = (s + n) / 2
    dlat = margin_km / 110.57
    dlon = margin_km / (111.32 * math.cos(math.radians(mid_lat)))
    return s - dlat, w - dlon, n + dlat, e + dlon


def minutes_label(minutes: float) -> str:
    m = int(round(minutes))
    if m < 60:
        return f"{m} min"
    h, r = divmod(m, 60)
    return f"{h} h {r} min" if r else f"{h} h"


def km_label(km: float) -> str:
    return f"{km:.1f} km" if km >= 1 else f"{int(round(km * 1000, -1))} m"

"""Travel time between two points for each mode."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .metro import MetroNetwork, load_metro
from .modes import MODE_LABELS, MODE_ORDER, Leg, road_km, road_minutes

METRO_FALLBACK_NOTE = "No metro near this trip, so we estimate a bus journey instead."


@dataclass
class TripPlan:
    minutes: float
    mode_used: str
    legs: list[Leg]
    note: str = ""
    polyline: list[tuple[float, float]] = field(default_factory=list)


def _metro(metro: MetroNetwork | None) -> MetroNetwork:
    return metro if metro is not None else load_metro()


def trip_minutes(o: tuple[float, float], d: tuple[float, float], mode: str, rush: bool = False,
                 metro: MetroNetwork | None = None) -> float:
    """Minutes to go from o to d. Always returns a number."""
    if mode == "metro":
        t = _metro(metro).trip(o[0], o[1], d[0], d[1])
        if t is not None:
            return float(t.minutes)
        mode = "bus"
        extra = 5.0
    else:
        extra = 0.0
    km = float(road_km(o[0], o[1], d[0], d[1], mode))
    return float(road_minutes(km, mode, rush)) + extra


def trip_minutes_many(o: tuple[float, float], lats, lons, mode: str, rush: bool = False,
                      metro: MetroNetwork | None = None) -> np.ndarray:
    """Minutes from one point o to many destinations (numpy array out)."""
    lats = np.asarray(lats, dtype=float)
    lons = np.asarray(lons, dtype=float)
    if mode == "metro":
        net = _metro(metro)
        return np.array([trip_minutes(o, (la, lo), "metro", rush, net) for la, lo in zip(lats, lons)])
    km = road_km(o[0], o[1], lats, lons, mode)
    return road_minutes(km, mode, rush)


def plan_trip(o: tuple[float, float], d: tuple[float, float], mode: str, rush: bool = False,
              metro: MetroNetwork | None = None) -> TripPlan:
    """A trip with legs and a note, for the directions screen."""
    if mode == "metro":
        t = _metro(metro).trip(o[0], o[1], d[0], d[1])
        if t is not None:
            poly = [o] + [(s.lat, s.lon) for s in t.path] + [d]
            return TripPlan(t.minutes, "metro", t.legs, polyline=poly)
        plan = plan_trip(o, d, "bus", rush, metro)
        plan.minutes += 5.0
        plan.note = METRO_FALLBACK_NOTE
        return plan

    km = float(road_km(o[0], o[1], d[0], d[1], mode))
    minutes = float(road_minutes(km, mode, rush))
    kind = {"walk": "walk", "bus": "bus"}.get(mode, "drive")
    verb = {"car": "Drive", "two_wheeler": "Ride", "walk": "Walk", "bus": "Travel by bus"}[mode]
    return TripPlan(minutes, mode, [Leg(kind, f"{verb} about {km:.1f} km", minutes, km)], polyline=[o, d])


def all_mode_minutes(o: tuple[float, float], d: tuple[float, float], rush: bool = False,
                     metro: MetroNetwork | None = None) -> dict[str, tuple[float, str]]:
    """Estimated minutes for every mode with a short note, for the 'other ways' card."""
    out: dict[str, tuple[float, str]] = {}
    net = _metro(metro)
    for mode in MODE_ORDER:
        if mode == "metro":
            t = net.trip(o[0], o[1], d[0], d[1])
            if t is None:
                out[mode] = (float("nan"), "No metro station close to both ends")
            else:
                out[mode] = (t.minutes, f"{t.board.name} to {t.alight.name}")
            continue
        m = trip_minutes(o, d, mode, rush, net)
        note = {
            "car": "Includes time to park",
            "two_wheeler": "Usually quickest in traffic",
            "walk": "Only sensible for short trips" if m > 40 else "A pleasant walk",
            "bus": "Check PMPML route numbers in the PMPML app",
        }[mode]
        out[mode] = (m, note)
    return out


def label(mode: str) -> str:
    return MODE_LABELS.get(mode, mode.title())


__all__ = ["TripPlan", "trip_minutes", "trip_minutes_many", "plan_trip", "all_mode_minutes", "label"]

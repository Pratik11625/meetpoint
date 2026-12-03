"""Optional live road routing through public OSRM servers.

The app works without it (it falls back to the estimate model). When the
computer running the app has internet, this gives real road names for the
step by step directions. Set MEETPOINT_ROUTING=off to switch it off, or
MEETPOINT_OSRM_CAR / MEETPOINT_OSRM_FOOT to use your own OSRM servers.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

import requests

CAR_URL = os.environ.get("MEETPOINT_OSRM_CAR", "https://router.project-osrm.org")
FOOT_URL = os.environ.get("MEETPOINT_OSRM_FOOT", "https://routing.openstreetmap.de/routed-foot")


@dataclass
class RoadStep:
    text: str
    km: float
    minutes: float


@dataclass
class RoadRoute:
    km: float
    minutes: float
    points: list[tuple[float, float]]
    steps: list[RoadStep]


_TURN_WORDS = {
    "left": "left", "right": "right", "slight left": "slightly left", "slight right": "slightly right",
    "sharp left": "sharp left", "sharp right": "sharp right", "straight": "straight on", "uturn": "back (U-turn)",
}


def step_text(step: dict) -> str:
    """Turn one OSRM step into a sentence."""
    m = step.get("maneuver", {})
    kind = m.get("type", "")
    mod = m.get("modifier", "")
    name = (step.get("name") or "").strip()
    onto = f" onto {name}" if name else ""
    on = f" on {name}" if name else ""
    if kind == "depart":
        return f"Start{on}"
    if kind == "arrive":
        return "Arrive at your destination"
    if kind in ("roundabout", "rotary", "roundabout turn"):
        exit_no = m.get("exit")
        return f"At the roundabout take exit {exit_no}{onto}" if exit_no else f"Enter the roundabout{onto}"
    if kind == "merge":
        return f"Merge{onto}"
    if kind in ("on ramp", "off ramp"):
        return f"Take the ramp{onto}"
    if kind == "fork":
        return f"Keep {_TURN_WORDS.get(mod, 'straight on')} at the fork{onto}"
    if kind == "end of road":
        return f"At the end of the road turn {_TURN_WORDS.get(mod, 'ahead')}{onto}"
    if kind in ("new name", "continue") or mod in ("", "straight"):
        return f"Continue{onto or ' straight'}"
    return f"Turn {_TURN_WORDS.get(mod, mod)}{onto}"


def parse_route(payload: dict) -> RoadRoute | None:
    """Read an OSRM /route response."""
    routes = payload.get("routes") or []
    if payload.get("code") != "Ok" or not routes:
        return None
    r = routes[0]
    coords = (r.get("geometry") or {}).get("coordinates") or []
    points = [(float(lat), float(lon)) for lon, lat in coords]
    steps: list[RoadStep] = []
    for leg in r.get("legs", []):
        for s in leg.get("steps", []):
            km = float(s.get("distance", 0)) / 1000
            mins = float(s.get("duration", 0)) / 60
            text = step_text(s)
            if steps and text.startswith("Continue") and km < 0.05:
                steps[-1].km += km
                steps[-1].minutes += mins
                continue
            steps.append(RoadStep(text, km, mins))
    return RoadRoute(km=float(r.get("distance", 0)) / 1000, minutes=float(r.get("duration", 0)) / 60,
                     points=points, steps=steps)


class OsrmRouter:
    def __init__(self, car_url: str = CAR_URL, foot_url: str = FOOT_URL, timeout: float = 4.0):
        self.car_url = car_url.rstrip("/")
        self.foot_url = foot_url.rstrip("/")
        self.timeout = timeout
        self._ok: bool | None = None
        self._checked_at = 0.0

    def available(self) -> bool:
        """True if the routing server answers. Checked at most once every 2 minutes."""
        if os.environ.get("MEETPOINT_ROUTING", "").lower() == "off":
            return False
        if self._ok is not None and time.time() - self._checked_at < 120:
            return self._ok
        route = self.route((18.5204, 73.8567), (18.5308, 73.8475), "car")
        self._ok = route is not None
        self._checked_at = time.time()
        return self._ok

    def route(self, o: tuple[float, float], d: tuple[float, float], profile: str = "car") -> RoadRoute | None:
        base = self.foot_url if profile == "foot" else self.car_url
        url = (f"{base}/route/v1/driving/{o[1]:.4f},{o[0]:.4f};{d[1]:.4f},{d[0]:.4f}"
               "?overview=full&geometries=geojson&steps=true")
        try:
            resp = requests.get(url, timeout=self.timeout, headers={"User-Agent": "meetpoint-app/0.1"})
            resp.raise_for_status()
            return parse_route(resp.json())
        except (requests.RequestException, ValueError):
            return None

"""Step by step directions for each friend.

Metro journeys are real step lists (stations, stops, change of line).
Road journeys use live OSRM road names when the internet and routing server
are available, otherwise an estimated route: direction of travel plus the
areas you pass. Every itinerary also carries a Google Maps link so the
friend can start live turn by turn navigation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlencode

from .engine import Traveller
from .geo import along_and_cross_km, bearing_deg, compass_word, haversine_km
from .metro import MetroNetwork
from .modes import MODE_LABELS, MODE_ORDER
from .places import Place, describe_point, load_places
from .routing import OsrmRouter
from .travel import all_mode_minutes, plan_trip

BUS_HUBS = ("Swargate", "Pune Station", "Shivajinagar", "Deccan Gymkhana", "Pimpri", "Hadapsar",
            "Katraj", "Nigdi", "Kothrud", "Hinjewadi Phase 1", "Camp")

STEP_ICONS = {
    "start": "●", "walk": "🚶", "auto": "🛺", "drive": "🚗", "ride": "🚇", "bus": "🚌",
    "wait": "⏱", "transfer": "🔁", "stop": "📍", "arrive": "🏁", "turn": "↪",
}


@dataclass
class Step:
    kind: str
    text: str
    minutes: float = 0.0
    km: float | None = None


@dataclass
class Itinerary:
    traveller: Traveller
    total_min: float
    steps: list[Step]
    polyline: list[tuple[float, float]]
    estimated: bool
    notes: list[str] = field(default_factory=list)
    maps_url: str = ""
    stop_point: tuple[float, float] | None = None


def maps_url(o: tuple[float, float], d: tuple[float, float], mode: str,
             via: tuple[float, float] | None = None) -> str:
    """Google Maps directions link (opens live navigation on a phone)."""
    travelmode = {"car": "driving", "two_wheeler": "two-wheeler", "walk": "walking",
                  "bus": "transit", "metro": "transit"}[mode]
    params = {"api": 1, "origin": f"{o[0]:.6f},{o[1]:.6f}", "destination": f"{d[0]:.6f},{d[1]:.6f}",
              "travelmode": travelmode}
    if via is not None and mode in ("car", "two_wheeler", "walk"):
        params["waypoints"] = f"{via[0]:.6f},{via[1]:.6f}"
    return "https://www.google.com/maps/dir/?" + urlencode(params, safe=",")


def _passed_areas(o, d, places, max_n: int = 4) -> list[tuple[Place, float]]:
    """Named areas close to the straight line from o to d, in travel order."""
    total_km = float(haversine_km(o[0], o[1], d[0], d[1]))
    if total_km < 2.0:
        return []
    hits = []
    for p in places:
        if p.category != "area":
            continue
        t, cross = along_and_cross_km(o, d, (p.lat, p.lon))
        if 0.12 < t < 0.88 and cross <= 1.3:
            hits.append((t, cross, p))
    hits.sort(key=lambda h: h[0])
    picked: list[tuple[Place, float]] = []
    last_t = -1.0
    for t, _, p in hits:
        if t - last_t >= 0.15:
            picked.append((p, t))
            last_t = t
    if len(picked) > max_n:
        step = len(picked) / max_n
        picked = [picked[int(i * step)] for i in range(max_n)]
    return picked


def _nearest_hub(point: tuple[float, float], places) -> Place | None:
    best, best_d = None, 1e9
    for p in places:
        if p.category == "area" and p.name in BUS_HUBS:
            dd = float(haversine_km(point[0], point[1], p.lat, p.lon))
            if dd < best_d:
                best, best_d = p, dd
    return best


def _scale(steps: list[Step], total: float) -> list[Step]:
    """Make step minutes add up to `total` so numbers match the ranking."""
    s = sum(x.minutes for x in steps)
    if s <= 0:
        return steps
    f = total / s
    for x in steps:
        x.minutes *= f
    return steps


def segment(o, d, mode: str, o_name: str, d_name: str, rush: bool, metro: MetroNetwork | None,
            router: OsrmRouter | None, places) -> tuple[list[Step], list, float, bool, list[str]]:
    """One continuous leg. Returns steps, polyline, minutes, estimated?, notes."""
    plan = plan_trip(o, d, mode, rush, metro)
    notes: list[str] = [plan.note] if plan.note else []
    effective = plan.mode_used

    if effective == "metro":
        steps = [Step(l.kind, l.text, l.minutes, l.km) for l in plan.legs]
        return steps, plan.polyline, plan.minutes, False, notes

    km = float(haversine_km(o[0], o[1], d[0], d[1])) * 1.3
    if effective == "bus":
        hub_o = _nearest_hub(o, places)
        hub_d = _nearest_hub(d, places)
        steps = [Step("walk", f"Walk to the nearest bus stop near {hub_o.name if hub_o else o_name}", 6.0)]
        if hub_o and hub_d and hub_o.id != hub_d.id:
            steps.append(Step("bus", f"Take a PMPML bus from {hub_o.name} toward {hub_d.name}",
                              max(plan.minutes - 16, 5), km))
        else:
            steps.append(Step("bus", f"Take a PMPML bus toward {d_name}", max(plan.minutes - 16, 5), km))
        steps.append(Step("walk", f"Get off near {d_name} and walk the last part", 6.0))
        notes.append("Bus routes are not mapped yet. Check route numbers in the PMPML app.")
        return _scale(steps, plan.minutes), plan.polyline, plan.minutes, True, notes

    profile = "foot" if effective == "walk" else "car"
    road = router.route(o, d, profile) if router is not None and router.available() else None
    if road is not None and road.steps:
        steps = []
        kind = "walk" if effective == "walk" else "drive"
        for rs in road.steps:
            if rs.text.startswith("Arrive"):
                continue
            steps.append(Step(kind, rs.text, rs.minutes, rs.km))
        return _scale(steps, plan.minutes), road.points or plan.polyline, plan.minutes, False, notes

    # Estimated route: bearing plus areas passed.
    bearing = bearing_deg(o[0], o[1], d[0], d[1])
    way = compass_word(bearing)
    verb = {"car": "Drive", "two_wheeler": "Ride", "walk": "Walk"}[effective]
    kind = "walk" if effective == "walk" else "drive"
    passed = _passed_areas(o, d, places)
    steps = [Step(kind, f"{verb} {way} from {o_name} toward {d_name}", 0.0)]
    for p, _t in passed:
        steps.append(Step(kind, f"Continue past {p.name}", 0.0))
    steps.append(Step(kind, f"Keep going to {d_name}", 0.0))
    n = len(steps)
    for i, s in enumerate(steps):
        s.minutes = plan.minutes / n
        s.km = km / n
    notes.append("Estimated route. Tap 'Open live navigation' for exact turns.")
    return steps, plan.polyline, plan.minutes, True, notes


def build_itinerary(t: Traveller, venue: Place, rush: bool = False, metro: MetroNetwork | None = None,
                    router: OsrmRouter | None = None, places=None) -> Itinerary:
    places = places if places is not None else load_places()
    dest = (venue.lat, venue.lon)
    origin_label = t.label or describe_point(t.lat, t.lon)
    steps: list[Step] = []
    poly: list[tuple[float, float]] = []
    notes: list[str] = []
    total = 0.0
    estimated = False

    def add(o, d, o_name, d_name):
        nonlocal total, estimated
        s, p, m, est, n = segment(o, d, t.mode, o_name, d_name, rush, metro, router, places)
        steps.extend(s)
        poly.extend(p)
        total += m
        estimated = estimated or est
        for note in n:
            if note not in notes:
                notes.append(note)

    stop_point = t.stop_point
    if t.stop_kind == "from" and t.stop_lat is not None:
        start = (t.stop_lat, t.stop_lon)
        start_name = t.stop_label or describe_point(*start)
        steps.append(Step("start", f"Start from {start_name}", 0.0))
        add(start, dest, start_name, venue.name)
    elif stop_point is not None:
        steps.append(Step("start", f"Start from {origin_label}", 0.0))
        stop_name = t.stop_label or describe_point(*stop_point)
        add((t.lat, t.lon), stop_point, origin_label, stop_name)
        mins = max(0, t.stop_mins)
        steps.append(Step("stop", f"Stop at {stop_name} for {mins} min", float(mins)))
        total += mins
        add(stop_point, dest, stop_name, venue.name)
    else:
        steps.append(Step("start", f"Start from {origin_label}", 0.0))
        add((t.lat, t.lon), dest, origin_label, venue.name)

    steps.append(Step("arrive", f"Arrive at {venue.name}", 0.0))
    return Itinerary(
        traveller=t, total_min=total, steps=steps, polyline=poly, estimated=estimated, notes=notes,
        maps_url=maps_url(t.start, dest, t.mode, stop_point), stop_point=stop_point,
    )


def other_ways(t: Traveller, venue: Place, rush: bool = False, metro: MetroNetwork | None = None) -> list[dict]:
    """Other travel modes from the same start, as information (without the stop)."""
    res = all_mode_minutes(t.start, (venue.lat, venue.lon), rush, metro)
    rows = []
    for mode in MODE_ORDER:
        if mode == t.mode:
            continue
        minutes, note = res[mode]
        rows.append({
            "mode": mode,
            "label": MODE_LABELS[mode],
            "minutes": None if minutes != minutes else float(minutes),
            "note": note,
        })
    return rows

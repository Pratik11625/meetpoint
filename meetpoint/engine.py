"""The fair meeting point finder.

How it works (this is also what the app walks the user through):
  1. Put every friend's start point on the map.
  2. Take the simple middle (average of the points) as a baseline.
  3. Lay a grid of possible meeting spots over the area.
  4. For each spot work out every friend's travel time with their own mode.
  5. Score each spot. "Fair" = shortest longest trip, "Fastest" = least total time.
  6. Rank real places (cafes, malls, parks...) the same way and pick the best.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .geo import bbox_of, centroid
from .metro import MetroNetwork
from .places import INDOOR, OUTDOOR, VENUE_CATEGORIES, Place, load_places
from .travel import trip_minutes, trip_minutes_many

OBJECTIVES = {
    "fair": "Fair: nobody has a very long trip",
    "equal": "Equal: everyone travels about the same time",
    "total": "Fastest overall: least total travel",
}
PLANS = {"any": "Anywhere", "indoor": "Indoors", "outdoor": "Outdoors"}


@dataclass
class Traveller:
    id: str
    name: str
    lat: float
    lon: float
    mode: str = "car"
    stop_kind: str = "none"  # none | way | from
    stop_lat: float | None = None
    stop_lon: float | None = None
    stop_label: str = ""
    stop_mins: int = 0
    color: str = "#1D4ED8"
    label: str = ""

    @property
    def start(self) -> tuple[float, float]:
        """Where they really begin: the other place if they start from a stop."""
        if self.stop_kind == "from" and self.stop_lat is not None:
            return (self.stop_lat, self.stop_lon)
        return (self.lat, self.lon)

    @property
    def stop_point(self) -> tuple[float, float] | None:
        if self.stop_kind == "way" and self.stop_lat is not None:
            return (self.stop_lat, self.stop_lon)
        return None


def minutes_to(t: Traveller, dest: tuple[float, float], rush: bool = False,
               metro: MetroNetwork | None = None) -> float:
    start = t.start
    stop = t.stop_point
    if stop is None:
        return trip_minutes(start, dest, t.mode, rush, metro)
    return (trip_minutes(start, stop, t.mode, rush, metro) + max(0, t.stop_mins)
            + trip_minutes(stop, dest, t.mode, rush, metro))


def minutes_to_many(t: Traveller, lats, lons, rush: bool = False,
                    metro: MetroNetwork | None = None) -> np.ndarray:
    start = t.start
    stop = t.stop_point
    if stop is None:
        return trip_minutes_many(start, lats, lons, t.mode, rush, metro)
    first = trip_minutes(start, stop, t.mode, rush, metro) + max(0, t.stop_mins)
    return first + trip_minutes_many(stop, lats, lons, t.mode, rush, metro)


def score(times: np.ndarray, objective: str = "fair") -> np.ndarray:
    """Lower is better. `times` has one row per traveller, one column per candidate."""
    if objective == "total":
        return times.sum(axis=0)
    if objective == "equal":
        return (times.max(axis=0) - times.min(axis=0)) + 0.2 * times.max(axis=0)
    return times.max(axis=0) + 0.25 * times.mean(axis=0)


@dataclass
class RankedVenue:
    place: Place
    times: list[float]
    longest: float
    shortest: float
    total: float
    score: float
    rank: int = 0

    @property
    def gap(self) -> float:
        return self.longest - self.shortest


@dataclass
class Cell:
    south: float
    west: float
    north: float
    east: float
    times: list[float]
    longest: float
    score: float

    @property
    def centre(self) -> tuple[float, float]:
        return ((self.south + self.north) / 2, (self.west + self.east) / 2)


@dataclass
class Suggestion:
    travellers: list[Traveller]
    objective: str
    rush: bool
    plan: str
    bbox: tuple[float, float, float, float]
    simple_middle: tuple[float, float]
    simple_middle_times: list[float]
    cells: list[Cell]
    best_cell: int
    ranked: list[RankedVenue] = field(default_factory=list)

    @property
    def best(self) -> RankedVenue | None:
        return self.ranked[0] if self.ranked else None

    @property
    def simple_middle_longest(self) -> float:
        return max(self.simple_middle_times)


def _allowed_categories(plan: str, only: tuple[str, ...] | None) -> set[str]:
    cats = set(VENUE_CATEGORIES)
    if plan == "indoor":
        cats &= INDOOR
    elif plan == "outdoor":
        cats &= OUTDOOR
    if only:
        cats &= set(only)
    return cats


def suggest(
    travellers: list[Traveller],
    objective: str = "fair",
    rush: bool = False,
    plan: str = "any",
    categories: tuple[str, ...] | None = None,
    grid_n: int = 15,
    top_n: int = 12,
    places: tuple[Place, ...] | None = None,
    metro: MetroNetwork | None = None,
) -> Suggestion:
    if len(travellers) < 2:
        raise ValueError("Need at least two friends to find a meeting point.")
    if objective not in OBJECTIVES:
        raise ValueError(f"Unknown objective: {objective}")

    pool = places if places is not None else load_places()

    anchors: list[tuple[float, float]] = []
    for t in travellers:
        anchors.append(t.start)
        if t.stop_point:
            anchors.append(t.stop_point)

    s, w, n, e = bbox_of(anchors, margin_km=1.0)
    # make sure the box is not tiny when friends live close together
    min_span = 0.02
    if n - s < min_span:
        mid = (n + s) / 2
        s, n = mid - min_span / 2, mid + min_span / 2
    if e - w < min_span:
        mid = (e + w) / 2
        w, e = mid - min_span / 2, mid + min_span / 2
    bbox = (s, w, n, e)

    mid_pt = centroid([t.start for t in travellers])
    mid_times = [minutes_to(t, mid_pt, rush, metro) for t in travellers]

    # step 3 and 4: grid of candidate spots
    lat_edges = np.linspace(s, n, grid_n + 1)
    lon_edges = np.linspace(w, e, grid_n + 1)
    c_lat = (lat_edges[:-1] + lat_edges[1:]) / 2
    c_lon = (lon_edges[:-1] + lon_edges[1:]) / 2
    grid_lat, grid_lon = np.meshgrid(c_lat, c_lon, indexing="ij")
    flat_lat = grid_lat.ravel()
    flat_lon = grid_lon.ravel()
    grid_times = np.vstack([minutes_to_many(t, flat_lat, flat_lon, rush, metro) for t in travellers])
    grid_scores = score(grid_times, objective)
    cells: list[Cell] = []
    for idx in range(flat_lat.size):
        i, j = divmod(idx, grid_n)
        cells.append(
            Cell(
                south=float(lat_edges[i]), west=float(lon_edges[j]),
                north=float(lat_edges[i + 1]), east=float(lon_edges[j + 1]),
                times=[float(v) for v in grid_times[:, idx]],
                longest=float(grid_times[:, idx].max()),
                score=float(grid_scores[idx]),
            )
        )
    best_cell = int(np.argmin(grid_scores))

    # step 6: rank real places
    allowed = _allowed_categories(plan, categories)
    venues = _venues_near(pool, allowed, bbox)
    ranked: list[RankedVenue] = []
    if venues:
        v_lat = np.array([v.lat for v in venues])
        v_lon = np.array([v.lon for v in venues])
        v_times = np.vstack([minutes_to_many(t, v_lat, v_lon, rush, metro) for t in travellers])
        v_scores = score(v_times, objective)
        order = sorted(range(len(venues)), key=lambda k: (v_scores[k], venues[k].name))
        for rank, k in enumerate(order[:top_n], start=1):
            col = v_times[:, k]
            ranked.append(
                RankedVenue(
                    place=venues[k],
                    times=[float(x) for x in col],
                    longest=float(col.max()),
                    shortest=float(col.min()),
                    total=float(col.sum()),
                    score=float(v_scores[k]),
                    rank=rank,
                )
            )

    return Suggestion(
        travellers=travellers,
        objective=objective,
        rush=rush,
        plan=plan,
        bbox=bbox,
        simple_middle=mid_pt,
        simple_middle_times=mid_times,
        cells=cells,
        best_cell=best_cell,
        ranked=ranked,
    )


def _venues_near(pool, allowed: set[str], bbox) -> list[Place]:
    """Venues inside the box, widening it if there are too few to choose from."""
    s, w, n, e = bbox
    mid_lat, mid_lon = (s + n) / 2, (w + e) / 2
    for extra_km in (3.0, 8.0, 20.0):
        s2, w2, n2, e2 = bbox_of([(s, w), (n, e)], margin_km=extra_km)
        found = [p for p in pool if p.category in allowed and s2 <= p.lat <= n2 and w2 <= p.lon <= e2]
        if len(found) >= 4:
            return found
    found = [p for p in pool if p.category in allowed]
    found.sort(key=lambda p: (p.lat - mid_lat) ** 2 + (p.lon - mid_lon) ** 2)
    return found[:40]


def evaluate_place(travellers: list[Traveller], place: Place, rush: bool = False,
                   metro: MetroNetwork | None = None, objective: str = "fair") -> RankedVenue:
    """Travel times for a chosen place (used for suggestions and the final result)."""
    times = [minutes_to(t, (place.lat, place.lon), rush, metro) for t in travellers]
    arr = np.array(times)
    return RankedVenue(
        place=place, times=times, longest=float(arr.max()), shortest=float(arr.min()),
        total=float(arr.sum()), score=float(score(arr.reshape(-1, 1), objective)[0]),
    )

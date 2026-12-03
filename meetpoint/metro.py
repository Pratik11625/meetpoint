"""Pune Metro as a small network: stations, lines, one interchange.

The model finds the best station near the start and near the destination,
adds a walk (or auto-rickshaw if it is far), the wait, the ride and any
change of line. Station positions in data/metro_pune.csv are approximate.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import networkx as nx

from .geo import haversine_km
from .modes import CIRCUITY, SPEED_KMH, WALK_MAX_ACCESS_MIN, Leg, road_minutes

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "metro_pune.csv"

METRO_SPEED_KMH = 42.0  # running speed; with station stops the average is about 31 km/h
DWELL_MIN = 0.7
WAIT_MIN = 5.0
TRANSFER_MIN = 4.0
MAX_ACCESS_KM = 6.0
NEAREST_K = 4


@dataclass(frozen=True)
class Station:
    line: str
    seq: int
    name: str
    lat: float
    lon: float

    @property
    def node(self) -> tuple[str, int]:
        return (self.line, self.seq)


@dataclass
class MetroTrip:
    minutes: float
    board: Station
    alight: Station
    legs: list[Leg]
    path: list[Station]


class MetroNetwork:
    def __init__(self, stations: list[Station]):
        self.stations = stations
        self.by_node = {s.node: s for s in stations}
        self.graph = nx.Graph()
        for s in stations:
            self.graph.add_node(s.node)
        lines: dict[str, list[Station]] = {}
        for s in stations:
            lines.setdefault(s.line, []).append(s)
        for seq in lines.values():
            seq.sort(key=lambda s: s.seq)
            for a, b in zip(seq, seq[1:]):
                km = float(haversine_km(a.lat, a.lon, b.lat, b.lon)) * 1.1
                self.graph.add_edge(a.node, b.node, weight=km / METRO_SPEED_KMH * 60 + DWELL_MIN, kind="ride")
        by_name: dict[str, list[Station]] = {}
        for s in stations:
            by_name.setdefault(s.name, []).append(s)
        for same in by_name.values():
            for i in range(len(same)):
                for j in range(i + 1, len(same)):
                    self.graph.add_edge(same[i].node, same[j].node, weight=TRANSFER_MIN, kind="transfer")
        self._dist = dict(nx.all_pairs_dijkstra_path_length(self.graph, weight="weight"))
        self._paths = dict(nx.all_pairs_dijkstra_path(self.graph, weight="weight"))

    # ---- access to and from stations ---------------------------------
    def _access(self, lat: float, lon: float):
        """Nearest stations with how to get there. Returns [(station, minutes, leg)]."""
        ranked = sorted(
            self.stations,
            key=lambda s: float(haversine_km(lat, lon, s.lat, s.lon)),
        )[:NEAREST_K]
        out = []
        for s in ranked:
            straight = float(haversine_km(lat, lon, s.lat, s.lon))
            if straight > MAX_ACCESS_KM:
                continue
            walk_km = straight * CIRCUITY["walk"]
            walk_min = walk_km / SPEED_KMH["walk"] * 60
            if walk_min <= WALK_MAX_ACCESS_MIN:
                out.append((s, walk_min, "walk", walk_km))
            else:
                km = straight * CIRCUITY["auto"]
                out.append((s, float(road_minutes(km, "auto")), "auto", km))
        return out

    def trip(self, o_lat: float, o_lon: float, d_lat: float, d_lon: float) -> MetroTrip | None:
        starts = self._access(o_lat, o_lon)
        ends = self._access(d_lat, d_lon)
        best = None
        for s_station, s_min, s_kind, s_km in starts:
            for e_station, e_min, e_kind, e_km in ends:
                if s_station.node == e_station.node:
                    continue
                ride = self._dist[s_station.node].get(e_station.node)
                if ride is None:
                    continue
                total = s_min + WAIT_MIN + ride + e_min
                if best is None or total < best[0]:
                    best = (total, s_station, s_min, s_kind, s_km, e_station, e_min, e_kind, e_km, ride)
        if best is None:
            return None
        total, bs, bs_min, bs_kind, bs_km, es, es_min, es_kind, es_km, _ = best
        path_nodes = self._paths[bs.node][es.node]
        path = [self.by_node[n] for n in path_nodes]
        legs = self._legs(bs, bs_min, bs_kind, bs_km, es, es_min, es_kind, es_km, path)
        return MetroTrip(minutes=total, board=bs, alight=es, legs=legs, path=path)

    def minutes(self, o_lat: float, o_lon: float, d_lat: float, d_lon: float) -> float | None:
        t = self.trip(o_lat, o_lon, d_lat, d_lon)
        return None if t is None else t.minutes

    # ---- turn the path into readable legs -----------------------------
    def _legs(self, bs, bs_min, bs_kind, bs_km, es, es_min, es_kind, es_km, path) -> list[Leg]:
        legs: list[Leg] = []
        verb = "Walk" if bs_kind == "walk" else "Take an auto-rickshaw or cab"
        legs.append(Leg(bs_kind, f"{verb} to {bs.name} metro station", bs_min, bs_km))
        legs.append(Leg("wait", f"Wait for the next train on the {bs.line} Line", WAIT_MIN))
        # group path into runs on the same line
        i = 0
        while i < len(path) - 1:
            a = path[i]
            b = path[i + 1]
            if a.line != b.line:
                legs.append(Leg("transfer", f"Change at {a.name} to the {b.line} Line", TRANSFER_MIN))
                i += 1
                continue
            j = i + 1
            while j + 1 < len(path) and path[j + 1].line == a.line:
                j += 1
            run = path[i : j + 1]
            minutes = sum(self.graph[run[k].node][run[k + 1].node]["weight"] for k in range(len(run) - 1))
            stops = len(run) - 1
            direction = run[-1].name
            legs.append(
                Leg(
                    "ride",
                    f"Ride the {a.line} Line toward {direction}, {stops} stop{'s' if stops != 1 else ''}, "
                    f"get off at {run[-1].name}",
                    minutes,
                    line=a.line,
                    points=[(s.lat, s.lon) for s in run],
                )
            )
            i = j
        verb2 = "Walk" if es_kind == "walk" else "Take an auto-rickshaw or cab"
        legs.append(Leg(es_kind, f"{verb2} from {es.name} station to your destination", es_min, es_km))
        return legs


@lru_cache(maxsize=2)
def load_metro(path: str | None = None) -> MetroNetwork:
    file = Path(path) if path else DATA_FILE
    stations: list[Station] = []
    with file.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            stations.append(
                Station(
                    line=row["line"].strip(),
                    seq=int(row["seq"]),
                    name=row["station"].strip(),
                    lat=float(row["lat"]),
                    lon=float(row["lon"]),
                )
            )
    return MetroNetwork(stations)

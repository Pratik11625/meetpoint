"""Place gazetteer: search by name, find the nearest area, load QGIS exports."""
from __future__ import annotations

import csv
import difflib
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .geo import PUNE_CENTRE, haversine_km

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

CATEGORY_LABELS = {
    "area": "Area",
    "cafe": "Cafe",
    "restaurant": "Restaurant",
    "mall": "Mall",
    "park": "Park",
    "hill": "Hill",
    "shop": "Shop",
    "street": "Street",
    "landmark": "Landmark",
}

# Categories that can be proposed as a meeting spot ("area" is only a start point).
VENUE_CATEGORIES = ("cafe", "restaurant", "mall", "park", "hill", "street", "shop", "landmark")
INDOOR = frozenset({"cafe", "restaurant", "mall", "shop"})
OUTDOOR = frozenset({"park", "hill", "street", "landmark"})


@dataclass(frozen=True)
class Place:
    id: str
    name: str
    category: str
    lat: float
    lon: float
    area: str = ""
    source: str = ""

    @property
    def kind(self) -> str:
        return CATEGORY_LABELS.get(self.category, self.category.title())

    @property
    def is_venue(self) -> bool:
        return self.category in VENUE_CATEGORIES


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _norm_category(raw: str) -> str:
    c = (raw or "").strip().lower()
    aliases = {
        "restaurants": "restaurant", "food": "restaurant", "hotel": "restaurant",
        "coffee": "cafe", "coffee_shop": "cafe", "garden": "park", "lake": "park",
        "market": "shop", "store": "shop", "road": "street", "neighbourhood": "area",
        "neighborhood": "area", "suburb": "area", "locality": "area", "shopping_mall": "mall",
        "viewpoint": "hill", "fort": "landmark", "temple": "landmark", "museum": "landmark",
    }
    c = aliases.get(c, c)
    return c if c in CATEGORY_LABELS else "landmark"


def _read_csv(path: Path) -> list[Place]:
    out: list[Place] = []
    with path.open(newline="", encoding="utf-8") as fh:
        for i, row in enumerate(csv.DictReader(fh)):
            try:
                lat, lon = float(row["lat"]), float(row["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            name = (row.get("name") or "").strip()
            if not name:
                continue
            out.append(
                Place(
                    id=(row.get("id") or f"{path.stem}-{i}").strip(),
                    name=name,
                    category=_norm_category(row.get("category", "")),
                    lat=lat,
                    lon=lon,
                    area=(row.get("area") or "").strip(),
                    source=(row.get("source") or path.name).strip(),
                )
            )
    return out


def _read_geojson(path: Path) -> list[Place]:
    out: list[Place] = []
    data = json.loads(path.read_text(encoding="utf-8"))
    for i, feat in enumerate(data.get("features", [])):
        geom = feat.get("geometry") or {}
        if geom.get("type") != "Point":
            continue
        props = feat.get("properties") or {}
        name = str(props.get("name") or props.get("Name") or "").strip()
        if not name:
            continue
        lon, lat = geom["coordinates"][:2]
        out.append(
            Place(
                id=f"g-{_slug(path.stem)}-{i}",
                name=name,
                category=_norm_category(str(props.get("category") or props.get("type") or "")),
                lat=float(lat),
                lon=float(lon),
                area=str(props.get("area") or ""),
                source=path.name,
            )
        )
    return out


@lru_cache(maxsize=4)
def load_places(data_dir: str | None = None) -> tuple[Place, ...]:
    """Load every CSV and point GeoJSON file in data/places/."""
    folder = Path(data_dir) if data_dir else DATA_DIR / "places"
    places: dict[str, Place] = {}
    for path in sorted(folder.glob("*")):
        if path.suffix.lower() == ".csv":
            batch = _read_csv(path)
        elif path.suffix.lower() in (".geojson", ".json"):
            batch = _read_geojson(path)
        else:
            continue
        for p in batch:
            places[p.id] = p
    return tuple(places.values())


def get_place(place_id: str, places: tuple[Place, ...] | None = None) -> Place | None:
    for p in places or load_places():
        if p.id == place_id:
            return p
    return None


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", text.lower()).strip()


def search(
    query: str,
    category: str | None = None,
    limit: int = 8,
    near: tuple[float, float] | None = None,
    places: tuple[Place, ...] | None = None,
) -> list[Place]:
    """Find places by name. Forgiving about spelling; optional category filter."""
    pool = [p for p in (places or load_places()) if not category or category == "any" or p.category == category]
    q = _norm(query)
    if not q:
        ref = near or PUNE_CENTRE
        pool = sorted(pool, key=lambda p: float(haversine_km(ref[0], ref[1], p.lat, p.lon)))
        return pool[:limit]

    scored: list[tuple[float, Place]] = []
    for p in pool:
        name = _norm(p.name)
        hay = f"{name} {_norm(p.area)} {p.kind.lower()}"
        if name == q:
            s = 100.0
        elif name.startswith(q):
            s = 90.0
        elif any(w.startswith(q) for w in name.split()):
            s = 80.0
        elif q in name:
            s = 70.0
        elif q in hay:
            s = 55.0
        else:
            ratio = max(
                difflib.SequenceMatcher(None, q, name).ratio(),
                max((difflib.SequenceMatcher(None, q, w).ratio() for w in name.split()), default=0),
            )
            s = ratio * 50 if ratio >= 0.72 else 0.0
        if s > 0:
            if near:
                s -= min(float(haversine_km(near[0], near[1], p.lat, p.lon)), 40) * 0.05
            scored.append((s, p))
    scored.sort(key=lambda sp: (-sp[0], sp[1].name))
    return [p for _, p in scored[:limit]]


def nearest_area(lat: float, lon: float, max_km: float = 6.0, places: tuple[Place, ...] | None = None) -> Place | None:
    best, best_d = None, max_km
    for p in places or load_places():
        if p.category != "area":
            continue
        d = float(haversine_km(lat, lon, p.lat, p.lon))
        if d < best_d:
            best, best_d = p, d
    return best


def describe_point(lat: float, lon: float) -> str:
    """Friendly label for a pin that has no name."""
    area = nearest_area(lat, lon)
    if area is None:
        return f"Pinned location ({lat:.4f}, {lon:.4f})"
    d = float(haversine_km(lat, lon, area.lat, area.lon))
    if d < 0.6:
        return f"Near {area.name}"
    return f"About {d:.1f} km from {area.name}"

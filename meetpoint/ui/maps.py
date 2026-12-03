"""Maps (folium) built on Maharashtra boundary data plus the street map.

The boundary files are plain GeoJSON, the same format QGIS reads and writes.
Any GeoJSON placed in data/layers/ is added as an extra, switchable layer.
"""
from __future__ import annotations

import json
from functools import lru_cache
from html import escape
from pathlib import Path

import folium
from shapely.geometry import Point, shape
from shapely.ops import unary_union

from ..geo import PUNE_CENTRE, bbox_of
from ..modes import MODE_LABELS

DATA = Path(__file__).resolve().parent.parent.parent / "data"
LAYERS = DATA / "layers"

INK = "#13201B"
ACCENT = "#C2410C"


# ---------------- data ----------------
@lru_cache(maxsize=8)
def _geojson(name: str) -> dict | None:
    path = DATA / name
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _pune_area():
    gj = _geojson("maharashtra_districts.geojson")
    if not gj:
        return None
    geoms = [shape(f["geometry"]) for f in gj["features"] if f["properties"].get("name") == "Pune"]
    return unary_union(geoms).buffer(0.03) if geoms else None  # about 3 km of slack


def in_pune(lat: float, lon: float) -> bool:
    area = _pune_area()
    return True if area is None else bool(area.contains(Point(lon, lat)))


def extra_layer_files() -> list[Path]:
    return sorted(LAYERS.glob("*.geojson")) if LAYERS.exists() else []


# ---------------- building blocks ----------------
def base_map(center=PUNE_CENTRE, zoom: int = 11, bounds=None, layers: bool = True) -> folium.Map:
    m = folium.Map(location=list(center), zoom_start=zoom, tiles=None, control_scale=True,
                   prefer_canvas=True, zoom_control=True)
    m.get_root().header.add_child(folium.Element("<style>.leaflet-container{background:#E7EDE4;font-family:Inter,system-ui,sans-serif}</style>"))
    folium.TileLayer("OpenStreetMap", name="Street map", show=True, max_zoom=19).add_to(m)
    folium.TileLayer("https://tile.opentopomap.org/{z}/{x}/{y}.png", name="Terrain (hills)", show=False, max_zoom=17,
                     attr="Map data: OpenStreetMap contributors, SRTM. Style: OpenTopoMap (CC-BY-SA)").add_to(m)
    if layers:
        add_boundary_layers(m)
    if bounds:
        m.fit_bounds([[bounds[0], bounds[1]], [bounds[2], bounds[3]]], padding=(24, 24))
    return m


def add_boundary_layers(m: folium.Map) -> None:
    state = _geojson("maharashtra_state.geojson")
    districts = _geojson("maharashtra_districts.geojson")
    if districts:
        def style(feat):
            pune = feat["properties"].get("name") == "Pune"
            return {"color": INK if pune else "#7C8A82", "weight": 2.2 if pune else 1,
                    "fillColor": INK, "fillOpacity": 0.05 if pune else 0.0, "dashArray": None if pune else "4 4"}
        folium.GeoJson(districts, name="Maharashtra districts", style_function=style,
                       tooltip=folium.GeoJsonTooltip(fields=["name"], aliases=["District"], sticky=False),
                       show=True).add_to(m)
    if state:
        folium.GeoJson(state, name="Maharashtra border",
                       style_function=lambda f: {"color": INK, "weight": 2.5, "fillOpacity": 0},
                       show=True).add_to(m)
    for path in extra_layer_files():
        try:
            gj = json.loads(path.read_text(encoding="utf-8"))
            folium.GeoJson(gj, name=path.stem.replace("_", " ").title(),
                           style_function=lambda f: {"color": "#BE185D", "weight": 2, "fillOpacity": 0.05},
                           show=False).add_to(m)
        except (OSError, ValueError):
            continue
    folium.LayerControl(collapsed=True, position="topright").add_to(m)


def _disc(text: str, color: str, size: int = 30, ring: str = "#fff") -> str:
    return (f'<div style="width:{size}px;height:{size}px;border-radius:50%;background:{color};color:#fff;'
            f'border:3px solid {ring};box-shadow:0 2px 6px rgba(19,32,27,.45);display:flex;align-items:center;'
            f'justify-content:center;font:700 {max(11, size // 2 - 1)}px Inter,sans-serif">{escape(text)}</div>')


def add_person(m, lat, lon, initial: str, color: str, tip: str = "") -> None:
    folium.Marker([lat, lon], tooltip=(escape(tip) if tip else None),
                  icon=folium.DivIcon(html=_disc(initial[:1].upper(), color), icon_size=(30, 30), icon_anchor=(15, 15))
                  ).add_to(m)


def add_venue(m, lat, lon, label: str = "", color: str = ACCENT, size: int = 38, tip: str = "") -> None:
    glyph = label or "★"
    folium.Marker([lat, lon], tooltip=(escape(tip) if tip else None),
                  icon=folium.DivIcon(html=_disc(glyph, color, size), icon_size=(size, size),
                                      icon_anchor=(size // 2, size // 2)), z_index_offset=1000).add_to(m)


def add_diamond(m, lat, lon, tip: str = "") -> None:
    html = ('<div style="width:18px;height:18px;background:#4E5D56;border:2px solid #fff;transform:rotate(45deg);'
            'box-shadow:0 1px 5px rgba(19,32,27,.45)"></div>')
    folium.Marker([lat, lon], tooltip=(escape(tip) if tip else None),
                  icon=folium.DivIcon(html=html, icon_size=(18, 18), icon_anchor=(9, 9))).add_to(m)


def add_stop(m, lat, lon, tip: str = "") -> None:
    html = ('<div style="width:16px;height:16px;border-radius:50%;background:#fff;border:3px solid #BE185D;'
            'box-shadow:0 1px 4px rgba(19,32,27,.4)"></div>')
    folium.Marker([lat, lon], tooltip=(escape(tip) if tip else None),
                  icon=folium.DivIcon(html=html, icon_size=(16, 16), icon_anchor=(8, 8))).add_to(m)


def heat_color(norm: float) -> str:
    """0 = best (teal), 1 = worst (orange)."""
    if norm < 0.10:
        return "#0F766E"
    if norm < 0.25:
        return "#63B5A8"
    if norm < 0.45:
        return "#CFE6DF"
    if norm < 0.70:
        return "#F6CBA7"
    return "#E58A57"


def show(m: folium.Map, key: str, height: int = 360, click: bool = False):
    """Display a folium map. Returns the last click when click=True."""
    from streamlit_folium import st_folium

    return st_folium(m, key=key, height=height, use_container_width=True,
                     returned_objects=["last_clicked"] if click else [])


# ---------------- ready made maps ----------------
def picker_map(selected: tuple[float, float] | None, color: str = INK, initial: str = "") -> folium.Map:
    centre = selected or PUNE_CENTRE
    m = base_map(centre, zoom=14 if selected else 11)
    if selected:
        add_person(m, selected[0], selected[1], initial or "•", color, "Your start")
    return m


def result_map(travellers, venue, polylines: dict[str, list], times: dict[str, float] | None = None) -> folium.Map:
    pts = [(t.lat, t.lon) for t in travellers] + [(venue.lat, venue.lon)]
    for t in travellers:
        if t.stop_point:
            pts.append(t.stop_point)
        if t.stop_kind == "from" and t.stop_lat is not None:
            pts.append((t.stop_lat, t.stop_lon))
    m = base_map(PUNE_CENTRE, bounds=bbox_of(pts, 0.8))
    for t in travellers:
        line = polylines.get(t.id) or [(t.lat, t.lon), (venue.lat, venue.lon)]
        folium.PolyLine(line, color=t.color, weight=4, opacity=0.9,
                        dash_array=None if len(line) > 3 or t.mode == "metro" else "6 8").add_to(m)
    for t in travellers:
        mins = f" · {times[t.id]:.0f} min" if times and t.id in times else ""
        add_person(m, t.lat, t.lon, t.name, t.color, f"{t.name} · {MODE_LABELS.get(t.mode, t.mode)}{mins}")
        if t.stop_point:
            add_stop(m, t.stop_point[0], t.stop_point[1], f"{t.name}'s stop: {t.stop_label}")
        if t.stop_kind == "from" and t.stop_lat is not None:
            add_stop(m, t.stop_lat, t.stop_lon, f"{t.name} starts from: {t.stop_label}")
    add_venue(m, venue.lat, venue.lon, tip=venue.name)
    return m


def method_map(sug, step: int) -> folium.Map:
    """Map for the 'how we found it' walk-through. Steps 1 to 5."""
    pts = [t.start for t in sug.travellers] + [(t.lat, t.lon) for t in sug.travellers]
    m = base_map(PUNE_CENTRE, bounds=bbox_of(pts + [(sug.bbox[0], sug.bbox[1]), (sug.bbox[2], sug.bbox[3])], 0.5),
                 layers=True)
    cells = sug.cells
    if step >= 3:
        scores = [c.score for c in cells]
        lo, hi = min(scores), max(scores)
        span = (hi - lo) or 1.0
        for i, c in enumerate(cells):
            if step == 3:
                folium.Rectangle([[c.south, c.west], [c.north, c.east]], color="#4E5D56", weight=1,
                                 fill=True, fill_color="#FFFFFF", fill_opacity=0.25, dash_array="3 3").add_to(m)
            else:
                norm = (c.score - lo) / span
                tip = "<b>Longest trip %d min</b><br>" % round(c.longest) + "<br>".join(
                    f"{escape(t.name)}: {round(x)} min" for t, x in zip(sug.travellers, c.times))
                folium.Rectangle([[c.south, c.west], [c.north, c.east]], color="#FFFFFF", weight=1, fill=True,
                                 fill_color=heat_color(norm), fill_opacity=0.62 if step == 4 else 0.38,
                                 tooltip=tip).add_to(m)
    if step >= 2:
        add_diamond(m, sug.simple_middle[0], sug.simple_middle[1], "Simple middle of all start points")
    if step >= 5 and sug.ranked:
        b = sug.cells[sug.best_cell]
        folium.Rectangle([[b.south, b.west], [b.north, b.east]], color=ACCENT, weight=3, fill=False).add_to(m)
        for rv in sug.ranked[1:5]:
            add_venue(m, rv.place.lat, rv.place.lon, str(rv.rank), "#6F7E76", 26,
                      f"{rv.place.name}: longest trip {rv.longest:.0f} min")
        top = sug.ranked[0]
        add_venue(m, top.place.lat, top.place.lon, "1", ACCENT, 38, f"{top.place.name}: best spot")
    for t in sug.travellers:
        add_person(m, t.start[0], t.start[1], t.name, t.color, t.name)
    return m


def venues_map(sug, ranked, selected_id: str | None = None) -> folium.Map:
    pts = [t.start for t in sug.travellers] + [(r.place.lat, r.place.lon) for r in ranked]
    m = base_map(PUNE_CENTRE, bounds=bbox_of(pts, 0.6))
    for t in sug.travellers:
        add_person(m, t.start[0], t.start[1], t.name, t.color, t.name)
    add_diamond(m, sug.simple_middle[0], sug.simple_middle[1], "Simple middle")
    for i, rv in enumerate(ranked, start=1):
        is_sel = rv.place.id == selected_id
        add_venue(m, rv.place.lat, rv.place.lon, str(i), ACCENT if is_sel else "#4E5D56", 36 if is_sel else 28,
                  f"{rv.place.name} · longest trip {rv.longest:.0f} min")
    return m


def overview_map() -> folium.Map:
    state = _geojson("maharashtra_state.geojson")
    bounds = None
    if state:
        xs, ys = [], []
        for f in state["features"]:
            minx, miny, maxx, maxy = shape(f["geometry"]).bounds
            xs += [minx, maxx]
            ys += [miny, maxy]
        bounds = (min(ys), min(xs), max(ys), max(xs))
    m = base_map((19.2, 76.3), zoom=6, bounds=bounds)
    folium.Marker(list(PUNE_CENTRE), tooltip="Pune: covered now",
                  icon=folium.DivIcon(html=_disc("P", ACCENT, 26), icon_size=(26, 26), icon_anchor=(13, 13))).add_to(m)
    return m

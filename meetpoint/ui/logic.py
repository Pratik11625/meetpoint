"""Glue between the engine and the screens: cached calculations and small helpers."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

import streamlit as st

from ..directions import Itinerary, build_itinerary
from ..engine import Suggestion, Traveller, evaluate_place, suggest
from ..places import Place, get_place
from ..travel import plan_trip
from .state import Ctx

DEFAULT_TZ = "Asia/Kolkata"


# ---------------- cached engine calls ----------------
def trav_key(travellers: list[Traveller]) -> tuple:
    return tuple(
        (t.id, t.name, round(t.lat, 5), round(t.lon, 5), t.mode, t.stop_kind,
         None if t.stop_lat is None else round(t.stop_lat, 5), None if t.stop_lon is None else round(t.stop_lon, 5),
         t.stop_label, t.stop_mins, t.color, t.label)
        for t in travellers
    )


def _from_key(key: tuple) -> list[Traveller]:
    return [Traveller(id=k[0], name=k[1], lat=k[2], lon=k[3], mode=k[4], stop_kind=k[5], stop_lat=k[6],
                      stop_lon=k[7], stop_label=k[8], stop_mins=k[9], color=k[10], label=k[11]) for k in key]


@st.cache_data(show_spinner=False, max_entries=64)
def _suggest_cached(key: tuple, objective: str, rush: bool, plan: str, categories: tuple | None, top_n: int):
    return suggest(_from_key(key), objective=objective, rush=rush, plan=plan, categories=categories, top_n=top_n)


def get_suggestion(travellers: list[Traveller], meetup: dict, categories: tuple | None = None,
                   top_n: int = 12) -> Suggestion:
    return _suggest_cached(trav_key(travellers), meetup["objective"] or "fair", bool(meetup["rush"]),
                           meetup["plan"] or "any", categories, top_n)


@st.cache_data(show_spinner=False, max_entries=64, ttl=600)
def _itineraries_cached(key: tuple, venue_id: str, rush: bool, live: bool) -> list[Itinerary]:
    from .state import _shared

    _, places, metro, router = _shared()
    venue = get_place(venue_id, places)
    return [build_itinerary(t, venue, rush, metro, router if live else None, places) for t in _from_key(key)]


def get_itineraries(c: Ctx, travellers: list[Traveller], venue: Place, rush: bool) -> list[Itinerary]:
    live = c.router.available()
    return _itineraries_cached(trav_key(travellers), venue.id, rush, live)


def route_lines(c: Ctx, travellers: list[Traveller], venue: Place, rush: bool) -> dict[str, list]:
    """Lines for the result map: station by station for metro, straight otherwise."""
    dest = (venue.lat, venue.lon)
    out: dict[str, list] = {}
    for t in travellers:
        pts: list = []
        if t.stop_kind == "from" and t.stop_lat is not None:
            legs = [((t.stop_lat, t.stop_lon), dest)]
        elif t.stop_point:
            legs = [((t.lat, t.lon), t.stop_point), (t.stop_point, dest)]
        else:
            legs = [((t.lat, t.lon), dest)]
        for a, b in legs:
            pts.extend(plan_trip(a, b, t.mode, rush, c.metro).polyline)
        out[t.id] = pts
    return out


def mask_routes(lines: dict[str, list], exact: list[Traveller], shown: list[Traveller]) -> dict[str, list]:
    """Hide the exact start of friends who share only their area: cut the first ~700 m of their line and
    begin it at the blurred point instead."""
    from ..geo import haversine_km

    out = dict(lines)
    for e, v in zip(exact, shown):
        if (e.lat, e.lon) == (v.lat, v.lon) and e.stop_lat == v.stop_lat:
            continue
        hide = [e.start] + ([e.stop_point] if e.stop_point else [])
        pts = [p for p in (lines.get(e.id) or [])
               if all(float(haversine_km(p[0], p[1], h[0], h[1])) > 0.7 for h in hide)]
        out[e.id] = [v.start] + pts
    return out


def outliers(travellers: list[Traveller]) -> list[tuple[str, float]]:
    """Friends whose start is far from everyone else. A wrong or made-up start point drags the meeting
    point toward it, so the group is shown a gentle warning. Returns [(name, km from the others)]."""
    from statistics import median

    from ..geo import haversine_km

    if len(travellers) < 3:
        return []
    far = []
    for t in travellers:
        others = [o for o in travellers if o.id != t.id]
        mlat = median(o.lat for o in others)
        mlon = median(o.lon for o in others)
        far.append((t, float(haversine_km(t.lat, t.lon, mlat, mlon))))
    typical = median(d for _, d in far)
    return [(t.name, d) for t, d in far if d > 20 and d > 2.5 * max(typical, 1.0)]


def venue_of(c: Ctx, meetup: dict, venue_id: str | None = None) -> Place | None:
    vid = venue_id or meetup.get("chosen_id") or meetup.get("proposal_id")
    return get_place(vid, c.places) if vid else None


def times_by_member(travellers: list[Traveller], venue: Place, rush: bool, metro) -> dict[str, float]:
    rv = evaluate_place(travellers, venue, rush, metro)
    return {t.id: m for t, m in zip(travellers, rv.times)}


def finalize_if_confirmed(c: Ctx, meetup: dict, members: list[dict]) -> None:
    """When a place wins, remember each friend's travel time once (for the fairness ledger)."""
    if meetup["status"] != "confirmed" or not meetup.get("chosen_id") or c.store.has_trip_log(meetup["code"]):
        return
    venue = venue_of(c, meetup)
    trav = [t for t in _travellers(members)]
    if venue and trav:
        c.store.log_trip_minutes(meetup["code"], times_by_member(trav, venue, bool(meetup["rush"]), c.metro))


def _travellers(members):
    from .state import to_travellers

    return to_travellers(members)


# ---------------- time and sharing ----------------
def user_tz() -> ZoneInfo:
    try:
        return ZoneInfo(st.context.timezone or DEFAULT_TZ)
    except Exception:
        return ZoneInfo(DEFAULT_TZ)


def now_local() -> datetime:
    return datetime.now(user_tz()).replace(tzinfo=None)


def parse_when(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def when_label(text: str | None) -> str:
    dt = parse_when(text)
    if dt is None:
        return "Time not set"
    today = now_local().date()
    if dt.date() == today:
        day = "Today"
    elif dt.date() == today + timedelta(days=1):
        day = "Tomorrow"
    else:
        day = dt.strftime("%a %d %b")
    return f"{day}, {dt.strftime('%I:%M %p').lstrip('0')}"


def clock(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def whatsapp_url(text: str) -> str:
    return "https://wa.me/?text=" + quote(text)


def make_ics(meetup: dict, venue: Place) -> str:
    dt = parse_when(meetup.get("when_text"))
    start = dt or (now_local() + timedelta(days=1)).replace(hour=18, minute=30, second=0, microsecond=0)
    end = start + timedelta(hours=2)
    fmt = "%Y%m%dT%H%M%S"
    esc = lambda s: str(s).replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")
    return "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Meetpoint Pune//EN", "BEGIN:VEVENT",
        f"UID:{meetup['code']}@meetpoint", f"DTSTAMP:{datetime.now(timezone.utc).strftime(fmt)}Z",
        f"DTSTART:{start.strftime(fmt)}", f"DTEND:{end.strftime(fmt)}",
        f"SUMMARY:{esc(meetup['title'])}", f"LOCATION:{esc(venue.name + ', ' + (venue.area or 'Pune'))}",
        f"GEO:{venue.lat};{venue.lon}", f"DESCRIPTION:{esc('Planned with Meetpoint Pune')}",
        "END:VEVENT", "END:VCALENDAR", ""])

"""Reusable pieces: avatars, chips, the step bar, the location picker."""
from __future__ import annotations

from html import escape

import re

import streamlit as st

from ..geo import haversine_km
from ..modes import MODE_LABELS, MODE_ORDER
from ..places import CATEGORY_LABELS, describe_point, search
from . import maps
from .state import Ctx, go

MODE_ICON = {
    "car": '<path d="M4 15v-4l2-5h12l2 5v4"/><path d="M3 15h18v3a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/><path d="M7 17v.01M17 17v.01"/>',
    "two_wheeler": '<circle cx="6" cy="16" r="3.5"/><circle cx="18" cy="16" r="3.5"/><path d="M6 16l3-7h4l3 7M9 9H7M13 9l1.5-3H17"/>',
    "walk": '<circle cx="13" cy="4.5" r="1.8"/><path d="M12 8l-3 4 3 2v6M12 8l3 3 3 .5M9 12l-2 4"/>',
    "bus": '<rect x="4" y="3" width="16" height="14" rx="2"/><path d="M4 11h16M8 21v-4M16 21v-4"/><path d="M8 14v.01M16 14v.01"/>',
    "metro": '<rect x="5" y="3" width="14" height="14" rx="3"/><path d="M5 11h14M9 21l2-4M15 21l-2-4"/><path d="M9 14v.01M15 14v.01"/>',
}


_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+!|~<>:$&\"'.-])")


def md(text) -> str:
    """Make typed text safe inside Markdown (captions, titles, button and checkbox labels): no links, images,
    bold tricks, emoji codes or maths from a friend's name or message."""
    text = str(text if text is not None else "")
    # Escaping is not enough to stop a typed address becoming a clickable link, so break the patterns that
    # Markdown turns into links with an invisible character (it is added only when showing, never stored).
    text = re.sub(r"(?i)\b((?:https?|ftp|mailto)):", "\\1:\u200b", text)
    text = re.sub(r"(?i)\bwww\.", "www\u200b.", text)
    text = text.replace("@", "@\u200b")
    return _MD_SPECIAL.sub(r"\\\1", text)


def e(text) -> str:
    return escape(str(text if text is not None else ""))


def icon(mode: str, size: int = 14) -> str:
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{MODE_ICON[mode]}</svg>')


def avatar(name: str, color: str, size: int = 36) -> str:
    ini = (name.strip()[:1] or "?").upper()
    return (f'<span class="mp-avatar" style="width:{size}px;height:{size}px;background:{color};'
            f'font-size:{int(size * 0.42)}px">{e(ini)}</span>')


def chip(text: str, tone: str = "", mode: str | None = None) -> str:
    ic = icon(mode) if mode else ""
    return f'<span class="mp-chip {tone}">{ic}{e(text)}</span>'


def mode_chip(mode: str) -> str:
    return chip(MODE_LABELS.get(mode, mode), mode=mode)


def minutes(m: float) -> str:
    m = int(round(m))
    if m < 60:
        return f"{m} min"
    h, r = divmod(m, 60)
    return f"{h} h {r} min" if r else f"{h} h"


def stat(label: str, value: str, dark: bool = False) -> str:
    return f'<div class="mp-stat{" dark" if dark else ""}"><div class="k">{e(label)}</div><div class="v">{e(value)}</div></div>'


def stats_row(*items: tuple[str, str, bool]) -> None:
    st.html('<div class="mp-stats">' + "".join(stat(*i) for i in items) + "</div>")


def note(text: str, warn: bool = False) -> None:
    st.html(f'<div class="mp-note{" mp-warn" if warn else ""}">{text}</div>')


# ---------------- navigation ----------------
STEPS = [("lobby", "Invite"), ("trip", "My trip"), ("result", "Spot"), ("vote", "Vote"), ("directions", "Go")]
_STEP_OF = {"lobby": 0, "trip": 1, "result": 2, "method": 2, "nearby": 3, "vote": 3, "directions": 4}


def stepper(page: str, meetup: dict | None, me: dict | None) -> None:
    """Five buttons on one line. Steps that are not ready yet are greyed out."""
    status = (meetup or {}).get("status", "open")
    reachable = [True, me is not None, status in ("voting", "confirmed"), status in ("voting", "confirmed"),
                 status == "confirmed"]
    current = _STEP_OF.get(page, 0)
    with st.container(key="stepper"):
        cols = st.columns(5)
        for i, (target, label) in enumerate(STEPS):
            with cols[i]:
                done = i < current
                text = f"✓ {label}" if done else f"{i + 1} {label}"
                if st.button(text, key=f"step_{target}", disabled=not reachable[i] and i != current,
                             type="primary" if i == current else "secondary", use_container_width=True):
                    if i != current:
                        go(target)


def topbar(title: str, back: str | None = "home", back_label: str = "Back") -> None:
    with st.container(key="topbar"):
        c1, c2 = st.columns([1, 1.4], vertical_alignment="center")
        with c1:
            if back and st.button("← " + back_label, key="topbar_back", use_container_width=True):
                go(back)
        with c2:
            st.html(f'<div class="mp-title" style="text-align:right;color:#4E5D56;overflow:hidden;'
                    f'text-overflow:ellipsis;white-space:nowrap">{e(title)}</div>')


# ---------------- location picker ----------------
_FILTERS = ["Any", "Area", "Cafe", "Restaurant", "Mall", "Park", "Hill", "Shop", "Street"]


def _set(key: str, lat: float, lon: float, label: str) -> None:
    st.session_state[f"{key}__sel"] = {"lat": float(lat), "lon": float(lon), "label": label}


def location_picker(c: Ctx, key: str, default: dict | None = None, color: str = "#13201B",
                    initial: str = "") -> dict | None:
    """Pick a point three ways: search by name, drop a pin, or use GPS.

    Returns {"lat", "lon", "label"} or None while nothing is chosen.
    """
    sel_key = f"{key}__sel"
    if sel_key not in st.session_state:
        st.session_state[sel_key] = default
    sel = st.session_state[sel_key]

    method = st.segmented_control("How do you want to choose?", ["Search", "Pin on map", "My location"],
                                  default="Search", key=f"{key}_method", label_visibility="collapsed")
    method = method or "Search"

    if method == "Search":
        q = st.text_input("Search", key=f"{key}_q", placeholder="Try: Kothrud, cafe, hill, FC Road...",
                          label_visibility="collapsed")
        kind = st.pills("Type", _FILTERS, default="Any", key=f"{key}_kind", label_visibility="collapsed")
        cat = None if kind in (None, "Any") else next((k for k, v in CATEGORY_LABELS.items() if v == kind), None)
        near = (sel["lat"], sel["lon"]) if sel else None
        results = search(q or "", category=cat, limit=6, near=near, places=c.places)
        if q and not results:
            st.caption("No match. Try another spelling, or use Pin on map.")
        for p in results:
            hint = f" · {p.area}" if p.area and p.area != p.name else ""
            if st.button(f"{p.name}  ·  {p.kind}{hint}", key=f"{key}_r_{p.id}", use_container_width=True):
                _set(key, p.lat, p.lon, p.name if p.category == "area" else f"{p.name}, {p.area}" if p.area else p.name)
                st.rerun()
    elif method == "Pin on map":
        st.caption("Tap the map to drop your pin. Zoom in for a precise spot.")
        m = maps.picker_map((sel["lat"], sel["lon"]) if sel else None, color, initial)
        out = maps.show(m, key=f"{key}_map", height=340, click=True)
        click = (out or {}).get("last_clicked")
        if click:
            sig = (round(click["lat"], 6), round(click["lng"], 6))
            if st.session_state.get(f"{key}_lastclick") != sig:
                st.session_state[f"{key}_lastclick"] = sig
                _set(key, click["lat"], click["lng"], describe_point(click["lat"], click["lng"]))
                st.rerun()
    else:
        try:
            from streamlit_geolocation import streamlit_geolocation

            st.caption("Tap the button and allow location access in your browser.")
            loc = streamlit_geolocation()
            lat, lon = (loc or {}).get("latitude"), (loc or {}).get("longitude")
            if lat is not None and lon is not None:
                sig = (round(lat, 5), round(lon, 5))
                if st.session_state.get(f"{key}_lastgps") != sig:
                    st.session_state[f"{key}_lastgps"] = sig
                    _set(key, lat, lon, "My current location, " + describe_point(lat, lon).lower())
                    st.rerun()
        except Exception:
            st.caption("Location access is not available in this browser. Use Search or Pin on map.")

    sel = st.session_state[sel_key]
    if sel:
        warn = "" if maps.in_pune(sel["lat"], sel["lon"]) else " (outside Pune: times will be rough)"
        st.html(f'<div class="mp-card sel mp-row"><div class="mp-grow"><div class="mp-sub">Selected</div>'
                f'<div class="mp-title">{e(sel["label"])}</div>'
                f'<div class="mp-sub">{sel["lat"]:.4f}, {sel["lon"]:.4f}{e(warn)}</div></div></div>')
    return sel


def mode_picker(c: Ctx, key: str, default: str, loc: dict | None) -> str:
    """Choose a travel mode and show what each choice means for this start point."""
    labels = {MODE_LABELS[m]: m for m in MODE_ORDER}
    chosen = st.pills("Travel mode", list(labels), default=MODE_LABELS.get(default, "Car"), key=key,
                      label_visibility="collapsed")
    mode = labels.get(chosen or MODE_LABELS.get(default, "Car"), "car")
    if mode == "metro" and loc:
        opts = c.metro._access(loc["lat"], loc["lon"])
        if opts:
            s, mins, how, km = min(opts, key=lambda o: o[1])
            way = "walk" if how == "walk" else "auto-rickshaw ride"
            note(f"Nearest metro station: <b>{e(s.name)}</b>, about {mins:.0f} min by {way}.")
        else:
            note("No metro station within about 6 km of your start. We will estimate a bus journey instead.",
                 warn=True)
    elif mode == "bus":
        note("Bus times are estimates. We do not know PMPML routes yet, so check the route numbers in the PMPML app.")
    elif mode == "walk":
        note("Walking works best when everyone lives close together.")
    return mode


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    return float(haversine_km(a[0], a[1], b[0], b[1]))

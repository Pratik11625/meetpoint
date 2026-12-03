"""Directions for every friend, plus a live 'on my way' board."""
from __future__ import annotations

from datetime import timedelta

import streamlit as st

from ...directions import other_ways
from ...modes import MODE_LABELS
from .. import maps
from ..alerts import alerts_strip, attendance_panel
from ..components import avatar, chip, e, md, minutes, mode_chip, note, stepper, topbar
from ..logic import (clock, finalize_if_confirmed, get_itineraries, make_ics, parse_when, venue_of, when_label)
from ..state import area_name, go, hk, load_meetup, shows_exact, to_travellers

LEAVE_BUFFER_MIN = 5


def render(c) -> None:
    meetup, me, members = load_meetup(c)
    if meetup is None or me is None:
        go("home", None)
        return
    if meetup["status"] != "confirmed":
        go("vote" if meetup["status"] == "voting" else "lobby")
        return
    by_id = {m["id"]: m for m in members}

    venue = venue_of(c, meetup)
    trav = to_travellers(members)
    if venue is None or not trav:
        go("vote")
        return
    finalize_if_confirmed(c, meetup, members)
    rush = bool(meetup["rush"])
    its = get_itineraries(c, trav, venue, rush)

    stepper("directions", meetup, me)
    topbar("Directions", "vote", "Vote")
    alerts_strip(c, meetup["code"])
    st.title(venue.name)
    where = f"{venue.kind} · {venue.area}" if venue.area else venue.kind
    st.caption(f"{where} · {when_label(meetup['when_text'])}")

    st.download_button("Add to my calendar", make_ics(meetup, venue), file_name="meetpoint-" + "".join(ch for ch in meetup["code"] if ch.isalnum()) + ".ics",
                       mime="text/calendar", use_container_width=True)

    if st.button("Split costs (fuel, fare, bill)", use_container_width=True, key="dir_split"):
        go("split")

    st.subheader("Who is on the way")
    _board(c, meetup["code"])

    st.subheader("Step by step")
    # Full turn-by-turn (with exact start points) only for you and friends who chose to share their exact start.
    order = [i for i in sorted(range(len(its)), key=lambda i: (its[i].traveller.id != me["id"], i))
             if shows_exact(by_id[its[i].traveller.id], me["id"])]
    hidden = [its[i] for i in range(len(its)) if i not in order]
    when = parse_when(meetup["when_text"])
    if order:
        tabs = st.tabs([md(its[i].traveller.name) + (" (you)" if its[i].traveller.id == me["id"] else "") for i in order])
        for tab, i in zip(tabs, order):
            with tab:
                _itinerary(c, its[i], venue, me, when, rush)
    elif me.get("attend") == "not_coming":
        note("You told the group you can't come, so there are no directions for you.")
    for it in hidden:
        t = it.traveller
        st.html(f'<div class="mp-card"><div class="mp-row">{avatar(t.name, t.color, 36)}<div class="mp-grow">'
                f'<div class="mp-title">{e(t.name)}</div><div class="mp-sub">Starts near {e(area_name(c, by_id[t.id]))}'
                f' \u00b7 {e(MODE_LABELS.get(t.mode, t.mode))}</div></div>'
                f'<div class="mp-big">{minutes(it.total_min)}</div></div></div>')
    if hidden:
        st.caption("Other friends' exact start points stay private. They see their own directions.")
    if c.router.available():
        st.caption("Road names come from a public routing server. Only your start and the meeting place, rounded to "
                   "about 10 metres, are sent to it. Set MEETPOINT_ROUTING=off to stop that.")
    attendance_panel(c, meetup, me, members, key="dir")


@st.fragment(run_every="4s")
def _board(c, code: str) -> None:
    members = c.store.list_members(code)
    if (c.store.get_meetup(code) or {}).get("status") == "cancelled":
        st.rerun(scope="app")
    rows = []
    for m in members:
        if not m["ready"] or (m.get("attend") or "going") != "going":
            continue
        state = {"waiting": chip("Getting ready"), "left": chip("On the way", "accent"),
                 "arrived": chip("Arrived", "ok")}[m["trip_status"] or "waiting"]
        rows.append(f'<div class="mp-row" style="padding:6px 0">{avatar(m["name"], m["color"], 30)}'
                    f'<div class="mp-grow mp-title">{e(m["name"])}</div>{state}</div>')
    going = [m for m in members if m["ready"] and (m.get("attend") or "going") == "going"]
    arrived = sum(1 for m in going if m["trip_status"] == "arrived")
    st.html('<div class="mp-card">' + "".join(rows) + f'<div class="mp-sub" style="margin-top:6px">{arrived} of '
            f'{len(going)} have arrived</div></div>')


def _itinerary(c, it, venue, me, when, rush: bool) -> None:
    t = it.traveller
    leave = ""
    if when:
        leave_at = when - timedelta(minutes=it.total_min + LEAVE_BUFFER_MIN)
        leave = f"Leave by {clock(leave_at)} to arrive on time"
    chips = mode_chip(t.mode)
    if t.stop_kind == "way":
        chips += chip(f"Stop · {t.stop_mins} min", "warn")
    if t.stop_kind == "from":
        chips += chip("Starts elsewhere", "warn")
    st.html(f'<div class="mp-card sel"><div class="mp-row">{avatar(t.name, t.color, 42)}<div class="mp-grow">'
            f'<div class="mp-title">{e(t.name)}</div><div class="mp-chips">{chips}</div>'
            f'<div class="mp-sub" style="margin-top:6px">{e(leave)}</div></div>'
            f'<div style="text-align:right"><div class="mp-big">{minutes(it.total_min)}</div></div></div></div>')

    items = []
    n = 0
    for s in it.steps:
        if s.kind == "start":
            bubble, cls = "A", "start"
        elif s.kind == "arrive":
            bubble, cls = "B", "end"
        elif s.kind == "stop":
            n += 1
            bubble, cls = str(n), "stop"
        else:
            n += 1
            bubble, cls = str(n), ""
        meta = ""
        if s.kind not in ("start", "arrive") and s.minutes:
            meta = f'<div class="mp-sub">{minutes(max(1, s.minutes))}' + (f" · {s.km:.1f} km" if s.km else "") + "</div>"
        items.append(f'<div class="mp-step"><span class="mp-bubble {cls}">{bubble}</span>'
                     f'<div class="mp-grow"><div style="font-weight:500">{e(s.text)}</div>{meta}</div></div>')
    st.html('<div class="mp-steps">' + "".join(items) + "</div>")

    for text in it.notes:
        note(e(text))
    if it.estimated and not it.notes:
        note("Estimated route. Open live navigation for exact turns.")

    st.link_button("Open live navigation (Google Maps)", it.maps_url, use_container_width=True, type="primary")

    if t.id == me["id"]:
        cols = st.columns(2)
        with cols[0]:
            if st.button("I have left", use_container_width=True, key=f"left_{hk(t.id)}",
                         disabled=(c.store.get_member(t.id) or {}).get("trip_status") != "waiting"):
                c.store.set_trip_status(t.id, "left")
                st.rerun()
        with cols[1]:
            if st.button("I am here", use_container_width=True, key=f"here_{hk(t.id)}",
                         disabled=(c.store.get_member(t.id) or {}).get("trip_status") == "arrived"):
                c.store.set_trip_status(t.id, "arrived")
                st.rerun()

    maps.show(maps.result_map([t], venue, {t.id: it.polyline}), key=f"dirmap_{hk(t.id)}_{venue.id}", height=280)

    with st.expander("Other ways to get there"):
        rows = []
        for r in other_ways(t, venue, rush, c.metro):
            rows.append({"Mode": r["label"], "Time": "Not available" if r["minutes"] is None else minutes(r["minutes"]),
                         "Note": r["note"]})
        st.dataframe(rows, hide_index=True, use_container_width=True)
        st.caption("Estimates from your start point, without your stop. Live bus routes are not mapped yet.")
    _ = MODE_LABELS

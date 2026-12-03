"""My trip: where I start, how I travel, and an optional stop."""
from __future__ import annotations

import streamlit as st

from ...places import nearest_area
from ..components import location_picker, md, mode_picker, note, stepper, topbar
from ..state import feature, go, load_meetup

STOP_OPTIONS = {
    "none": "No stop",
    "way": "A stop on the way",
    "from": "I start from another place",
}


def _load_defaults(me: dict) -> None:
    """Fill the form from what was saved before, once per friend."""
    if st.session_state.get("trip_loaded_for") == me["id"]:
        return
    for k in [k for k in st.session_state if str(k).startswith(("trip_", "tripstop_"))]:
        del st.session_state[k]
    st.session_state["trip_loaded_for"] = me["id"]
    if me["ready"] and me["lat"] is not None:
        st.session_state["trip_loc__sel"] = {"lat": me["lat"], "lon": me["lon"], "label": me["place_label"] or "Saved start"}
        st.session_state["trip_mode_default"] = me["mode"] or "car"
        st.session_state["trip_stop_kind"] = me["stop_kind"] or "none"
        if me["stop_lat"] is not None:
            st.session_state["tripstop_loc__sel"] = {"lat": me["stop_lat"], "lon": me["stop_lon"],
                                                      "label": me["stop_label"] or "Saved stop"}
        st.session_state["trip_stop_mins"] = int(me["stop_mins"] or 10)


def render(c) -> None:
    meetup, me, members = load_meetup(c)
    if meetup is None or me is None:
        go("join" if meetup else "home")
        return

    if meetup["status"] == "cancelled":
        go("lobby")
        return
    _load_defaults(me)
    stepper("trip", meetup, me)
    topbar("My trip", "lobby", "Lobby")
    st.title(f"{md(me['name'])}, plan your trip")

    voting = meetup["status"] != "open" and bool(me["ready"])   # a new friend adding a first trip does not reset the vote
    if voting:
        note("The group already started voting. If you save changes, planning reopens for everyone and votes reset.",
             warn=True)

    # 1. where
    st.subheader("1. Where do you start?")
    loc = location_picker(c, "trip_loc", color=me["color"], initial=me["name"][:1])

    # 2. how
    st.subheader("2. How will you travel?")
    mode = mode_picker(c, "trip_mode", st.session_state.get("trip_mode_default", me["mode"] or "car"), loc)

    # 3. stop
    st.subheader("3. Add a stop (optional)")
    st.caption("A stop on the way adds time to your trip. Starting from another place changes where your trip begins.")
    kinds = list(STOP_OPTIONS)
    stop_kind = st.radio("Stop", kinds, format_func=STOP_OPTIONS.get, key="trip_stop_kind",
                         label_visibility="collapsed")
    stop = None
    stop_mins = 0
    if stop_kind in ("way", "from"):
        who = "Where is your stop?" if stop_kind == "way" else "Where will you be before you leave?"
        st.markdown(f"**{who}**")
        stop = location_picker(c, "tripstop_loc", color="#BE185D", initial="S")
        if stop_kind == "way":
            stop_mins = st.slider("How long will you stay at the stop (minutes)?", 2, 60,
                                  value=st.session_state.get("trip_stop_mins", 10), step=1, key="trip_stop_mins")

    exact = True
    if feature("privacy"):
        st.subheader("4. Privacy")
        exact = st.checkbox("Let friends see my exact start point", value=bool(me.get("show_exact")), key="trip_exact",
                            help="Off by default. Friends then see only the area you start from. The meeting point "
                                 "is still worked out from your real start.")
        st.caption("Friends see your area" + (" and exact spot." if exact else " only, not your exact spot."))

    st.write("")
    if st.button("Save my trip", type="primary", use_container_width=True):
        if not loc:
            st.error("Please choose where you start.")
            return
        if stop_kind != "none" and not stop:
            st.error("Please choose the stop, or switch to No stop.")
            return
        area = nearest_area(loc["lat"], loc["lon"], places=c.places)
        try:
            c.store.save_trip(
                me["id"], loc["lat"], loc["lon"], loc["label"], mode, stop_kind,
                stop["lat"] if stop else None, stop["lon"] if stop else None,
                stop["label"] if stop else "", stop_mins, show_exact=exact, area_label=area.name if area else "Pune")
        except ValueError as exc:
            st.error(str(exc))
            return
        if voting:
            c.store.reopen(meetup["code"], me["id"])
        st.session_state.pop("trip_loaded_for", None)
        go("lobby")

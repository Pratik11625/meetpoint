"""Other spots nearby: for friends who do not like the proposed place."""
from __future__ import annotations

import streamlit as st

from ...engine import RankedVenue, evaluate_place
from ...places import CATEGORY_LABELS, VENUE_CATEGORIES, search
from .. import maps
from ..alerts import alerts_strip
from ..components import avatar, chip, e, minutes, stepper, topbar
from ..logic import get_suggestion
from ..state import go, load_meetup, to_travellers


def _suggest(c, meetup: dict, me: dict, place_id: str) -> None:
    code = meetup["code"]
    if c.store.add_candidate(code, place_id, me["id"]):
        c.store.cast_vote(code, me["id"], place_id)
    c.store.settle(code)
    go("vote")


def _card(c, rv: RankedVenue, trav, key: str, meetup, me, rank: int | None, already: bool) -> None:
    p = rv.place
    times = "".join(
        f'<span style="display:inline-flex;align-items:center;gap:4px;margin-right:10px">{avatar(t.name, t.color, 20)}'
        f'<span class="mp-sub">{minutes(m)}</span></span>' for t, m in zip(trav, rv.times))
    head = f'<span class="mp-chip dark">#{rank}</span> ' if rank else ""
    st.html(f'<div class="mp-card"><div class="mp-row"><div class="mp-grow"><div class="mp-title">{head}{e(p.name)}</div>'
            f'<div class="mp-sub">{e(p.kind)}{" · " + e(p.area) if p.area else ""}</div></div>'
            f'<div style="text-align:right"><div class="mp-sub">Longest trip</div><div class="mp-big">{minutes(rv.longest)}</div></div></div>'
            f'<div style="margin-top:8px">{times}</div></div>')
    label = "Already suggested" if already else "Suggest this spot to the group"
    if st.button(label, key=key, disabled=already, use_container_width=True):
        _suggest(c, meetup, me, p.id)


def render(c) -> None:
    meetup, me, members = load_meetup(c)
    trav = to_travellers(members)
    if meetup is not None and meetup["status"] == "cancelled":
        go("lobby")
        return
    if meetup is None or me is None or len(trav) < 2 or meetup["status"] == "open":
        go("lobby" if meetup else "home")
        return

    stepper("nearby", meetup, me)
    topbar("Other spots nearby", "result", "Result")
    alerts_strip(c, meetup["code"])
    st.title("Not feeling it? Pick another spot")
    st.caption("These places are close to the fair centre, so everyone's trip stays about equal.")

    cands = {x["venue_id"] for x in c.store.list_candidates(meetup["code"])}
    rush = bool(meetup["rush"])

    kinds = [CATEGORY_LABELS[k] for k in VENUE_CATEGORIES]
    picked = st.pills("Type of place", kinds, selection_mode="multi", default=kinds, key="nearby_kinds")
    cats = tuple(k for k in VENUE_CATEGORIES if CATEGORY_LABELS[k] in (picked or kinds))
    sug = get_suggestion(trav, meetup, categories=cats, top_n=10)
    ranked = sug.ranked

    if not ranked:
        st.info("No places match those filters. Add more types above.")
    else:
        maps.show(maps.venues_map(sug, ranked), key=f"nearby_map_{'-'.join(cats)}", height=320)
        st.caption("Numbers match the list below. The grey diamond is the simple middle of everyone's start points.")
        for i, rv in enumerate(ranked, start=1):
            _card(c, rv, trav, f"sug_{rv.place.id}", meetup, me, i, rv.place.id in cands)

    st.subheader("Know a place already?")
    q = st.text_input("Search a place", placeholder="For example Phoenix Marketcity", key="nearby_q",
                      label_visibility="collapsed")
    if q:
        found = [p for p in search(q, limit=6, near=sug.simple_middle, places=c.places) if p.is_venue]
        if not found:
            st.caption("No matching place. Try another spelling.")
        for p in found:
            rv = evaluate_place(trav, p, rush, c.metro, meetup["objective"] or "fair")
            _card(c, rv, trav, f"find_{p.id}", meetup, me, None, p.id in cands)

    if st.button("Back to the proposed spot", use_container_width=True, key="nearby_back"):
        go("result")
    _ = chip

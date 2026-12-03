"""The proposed meeting point, with Yes / No / Other spot."""
from __future__ import annotations

import streamlit as st

from ...engine import evaluate_place
from ...modes import MODE_LABELS
from .. import maps
from ..alerts import alerts_strip, attendance_panel
from .lobby import friends_panel, plan_changed_banner
from ..components import avatar, chip, e, minutes, mode_chip, note, stats_row, stepper, topbar
from ..logic import finalize_if_confirmed, get_suggestion, mask_routes, outliers, route_lines, venue_of
from ..state import feature, go, hk, is_host, load_meetup, to_travellers, view_travellers


def render(c) -> None:
    meetup, me, members = load_meetup(c)
    if meetup is None or me is None:
        go("home", None)
        return
    if meetup["status"] in ("open", "cancelled"):
        go("lobby")
        return

    venue = venue_of(c, meetup)
    trav = to_travellers(members)
    if venue is None or len(trav) < 2:
        stepper("result", meetup, me)
        topbar("Meeting point", "lobby", "Lobby")
        alerts_strip(c, meetup["code"])
        st.warning("Too few friends are left to plan a meeting point. Wait for a friend to add where they start, "
                   "or ask the host to reopen planning.")
        attendance_panel(c, meetup, me, members, key="res_few")
        if is_host(meetup, me) and st.button("Reopen planning", type="primary", use_container_width=True,
                                             key="res_reopen"):
            c.store.reopen(meetup["code"], me["id"])
            go("lobby")
        return

    stepper("result", meetup, me)
    topbar("Meeting point", "lobby", "Lobby")
    alerts_strip(c, meetup["code"])
    rush = bool(meetup["rush"])
    not_going = me.get("attend") == "not_coming"
    shown = view_travellers(c, trav, members, me["id"])  # what this viewer may see (area only for private friends)
    rv = evaluate_place(trav, venue, rush, c.metro, meetup["objective"] or "fair")
    sug = get_suggestion(trav, meetup)
    confirmed = meetup["status"] == "confirmed"
    finalize_if_confirmed(c, meetup, members)

    plan_changed_banner(c, meetup, me)
    where = f"{venue.kind} · {venue.area}" if venue.area else venue.kind
    st.html(f'<div class="mp-card sel"><div class="mp-row"><div class="mp-grow">'
            f'<div class="mp-sub">{"Confirmed meeting point" if confirmed else "Proposed meeting point"}</div>'
            f'<div class="mp-big">{e(venue.name)}</div><div class="mp-sub">{e(where)}</div></div>'
            f'{chip("Confirmed", "ok") if confirmed else chip("Waiting for votes", "accent")}</div></div>')

    stats_row(("Longest trip", minutes(rv.longest), False), ("Shortest trip", minutes(rv.shortest), False),
              ("Gap", minutes(rv.gap), True))

    lines = mask_routes(route_lines(c, trav, venue, rush), trav, shown)
    maps.show(maps.result_map(shown, venue, lines, {t.id: m for t, m in zip(trav, rv.times)}),
              key=f"resmap_{venue.id}_{hk(me['id'])}", height=340)

    for t, mins in zip(shown, rv.times):
        chips = mode_chip(t.mode)
        if t.stop_kind == "way":
            chips += chip(f"Stop · {t.stop_mins} min", "warn")
        elif t.stop_kind == "from":
            chips += chip("Starts elsewhere", "warn")
        st.html(f'<div class="mp-card"><div class="mp-row">{avatar(t.name, t.color, 38)}'
                f'<div class="mp-grow"><div class="mp-title">{e(t.name)}</div><div class="mp-sub">{e(t.label)}</div>'
                f'<div class="mp-chips">{chips}</div></div><div class="mp-big">{minutes(mins)}</div></div></div>')

    for name, km in (outliers(trav) if feature("security") else []):
        note(f"<b>{e(name)}</b> starts about {km:.0f} km from everyone else. If that start point is a mistake, ask them "
             "to fix it, because it pulls the meeting point toward them.", warn=True)

    mid = sug.simple_middle_longest
    if mid > rv.longest + 0.5:
        note(f"A plain midpoint of your start points would have meant a <b>{minutes(mid)}</b> trip for the friend "
             f"who travels most. This place keeps it to <b>{minutes(rv.longest)}</b>.")

    if confirmed:
        st.success("Everyone agreed. Time to get going.")
        if st.button("See my directions", type="primary", use_container_width=True, key="res_dir"):
            go("directions")
        if st.button("Split costs", use_container_width=True, key="res_split"):
            go("split")
    else:
        status = c.store.status(meetup["code"])
        votes = c.store.votes(meetup["code"])
        mine = votes.get(me["id"])
        st.subheader("Does this spot work for you?")
        st.caption(f"{status.voted} of {status.total} friends have voted.")
        with st.container(key="yesno"):
            b1, b2, b3 = st.columns([1, 1, 1.4])
            with b1:
                if st.button("Yes", type="primary", use_container_width=True, key="res_yes", disabled=not_going):
                    c.store.cast_vote(meetup["code"], me["id"], venue.id)
                    c.store.settle(meetup["code"])
                    go("vote")
            with b2:
                if st.button("No", use_container_width=True, key="res_no", disabled=not_going):
                    go("nearby")
            with b3:
                if st.button("Other spot", use_container_width=True, key="res_other", disabled=not_going):
                    go("nearby")
        if mine and mine != venue.id:
            st.caption("You voted for a different place.")
        if st.button("See votes", use_container_width=True, key="res_votes"):
            go("vote")

    if st.button("How did we find this place?", use_container_width=True, key="res_how"):
        st.session_state["method_step"] = 1
        go("method")
    attendance_panel(c, meetup, me, members, key="res")
    friends_panel(c, meetup, me, members)
    _ = MODE_LABELS

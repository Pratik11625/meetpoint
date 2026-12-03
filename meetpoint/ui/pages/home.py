"""Home: start a meetup, join with a code, continue, groups, recent journeys, ideas."""
from __future__ import annotations

import streamlit as st

from ...places import get_place
from .. import maps
from ...store import LimitReached
from ..components import chip, e, note
from ..state import feature
from ..logic import when_label
from ..state import go

IDEAS = [
    ("Take turns on the long trip", "Each group page keeps a fairness ledger, so you can see who has travelled the most.",
     "Built in: open a group below"),
    ("Pick spots near the metro", "Friends on the Purple or Aqua line get real station by station directions.",
     "Built in: choose Metro as your travel mode"),
    ("Rain? Go indoors", "Choose Indoors or Outdoors when you create a meetup and we only suggest matching places.",
     "Built in: Create a meetup"),
    ("Leave together", "Everyone sees a live 'on my way' and 'I'm here' board once the spot is confirmed.",
     "Built in: Directions screen"),
]


def _meetup_card(c, m: dict, key: str, button: str, primary: bool = False, split: bool = False) -> None:
    venue = get_place(m["chosen_id"], c.places) if m.get("chosen_id") else None
    status = {"open": ("Waiting for friends", "warn"), "voting": ("Voting", "accent"),
              "confirmed": ("Confirmed", "ok"), "cancelled": ("Cancelled", "warn")}.get(m["status"], ("", ""))
    unseen = c.store.unseen_alert_count(m["code"], m["my_member_id"]) if m["status"] != "cancelled" else 0
    alert_chip = chip(f"{unseen} alert{'s' if unseen != 1 else ''}", "warn") if unseen else ""
    sub = venue.name if venue else when_label(m.get("when_text"))
    group = f" · {m['group_name']}" if m.get("group_name") else ""
    st.html(f'<div class="mp-card"><div class="mp-row"><div class="mp-grow"><div class="mp-title">{e(m["title"])}</div>'
            f'<div class="mp-sub">{e(sub)}{e(group)} · {m["member_count"]} friends</div></div>'
            f'{alert_chip}{chip(status[0], status[1])}</div></div>')
    if st.button(button, key=key, use_container_width=True, type="primary" if primary else "secondary"):
        go("lobby" if m["status"] in ("open", "cancelled") else "result" if m["status"] == "voting" else "directions",
           m["code"])
    if m["status"] == "confirmed" and split:
        if st.button("Split costs", key=key + "_split", use_container_width=True):
            go("split", m["code"])


def render(c) -> None:
    mine = c.store.meetups_for_uid(c.uid)
    name = mine[0]["my_name"] if mine else ""

    st.html('<div class="mp-row" style="margin-bottom:4px"><span class="mp-avatar" style="width:34px;height:34px;'
            'background:#13201B;font-size:16px;border:0">M</span><span class="mp-big">Meetpoint Pune</span></div>')
    st.html(f'<div class="mp-sub">{("Hello, " + e(name)) if name else "Meet in the middle, fairly."}</div>')

    st.html('<div class="mp-dark" style="margin-top:10px"><div class="mp-title" style="font-size:1.3rem">Plan a meetup everyone can reach</div>'
            '<div class="mp-sub" style="margin-top:6px">Start one, share a single link, and every friend adds where '
            'they start and how they travel. We find a place that is fair to all of you.</div></div>')
    if st.button("Start a new meetup", type="primary", use_container_width=True, key="home_new"):
        st.session_state.pop("prefill", None)
        go("create", None)

    with st.expander("Have an invite code?"):
        code = st.text_input("Invite code", max_chars=8, placeholder="For example K7P2XQ", key="home_code",
                             label_visibility="collapsed")
        if st.button("Join", key="home_join", use_container_width=True) and code.strip():
            try:
                found = c.store.lookup_code(code, c.uid)
            except LimitReached as exc:
                st.error(str(exc))
            else:
                if found:
                    go("join", found["code"])
                else:
                    st.error("We could not find that code. Check it and try again.")

    active = [m for m in mine if m["status"] in ("open", "voting")]
    if active:
        st.subheader("Continue")
        for m in active[:3]:
            _meetup_card(c, m, f"cont_{m['code']}", "Open", primary=True)

    groups = []
    for m in mine:
        g = (m.get("group_name") or "").strip()
        if g and g not in groups:
            groups.append(g)
    st.subheader("Your groups")
    if groups:
        for g in groups[:4]:
            gm = [m for m in mine if (m.get("group_name") or "").strip() == g]
            people = {m["my_name"] for m in gm}
            st.html(f'<div class="mp-card"><div class="mp-row"><div class="mp-grow"><div class="mp-title">{e(g)}</div>'
                    f'<div class="mp-sub">{len(gm)} meetup{"s" if len(gm) != 1 else ""}</div></div></div></div>')
            cols = st.columns(2)
            with cols[0]:
                if st.button("Plan again", key=f"grp_plan_{g}", use_container_width=True):
                    last = gm[0]
                    st.session_state["prefill"] = {"group": g, "plan": last["plan"], "objective": last["objective"],
                                                   "rush": bool(last["rush"]), "title": last["title"], "name": last["my_name"]}
                    go("create", None)
            with cols[1]:
                if st.button("Open group", key=f"grp_open_{g}", use_container_width=True):
                    st.session_state["group"] = g
                    go("group", None)
            _ = people
    else:
        note("Give a meetup a group name, like <b>College gang</b>, and it shows up here for next time.")

    done = [m for m in mine if m["status"] in ("confirmed", "cancelled")]
    st.subheader("Recent journeys")
    if done:
        for m in done[:4]:
            _meetup_card(c, m, f"done_{m['code']}", "See directions", split=True)
    else:
        note("Finished meetups appear here with the place you chose.")

    st.subheader("Ideas for your next meetup")
    cols = st.columns(2)
    for i, (title, body, where) in enumerate(IDEAS):
        with cols[i % 2]:
            st.html(f'<div class="mp-card" style="min-height:150px"><div class="mp-title">{e(title)}</div>'
                    f'<div class="mp-sub" style="margin-top:4px">{e(body)}</div>'
                    f'<div class="mp-chips">{chip(where)}</div></div>')

    if feature("security"):
        with st.expander("Privacy and my data", expanded=bool(st.session_state.get("forget_word"))):
            st.caption("Friends in a meetup see the area you start from, not your exact spot, unless you choose to share "
                       "it on the My trip screen. Your private sign-in id never leaves your browser in readable form.")
            if st.session_state.pop("forgot_done", False):
                st.success("Your name and locations were erased from every meetup.")
            word = st.text_input("To erase your name and locations from every meetup, type DELETE", key="forget_word",
                                 max_chars=10)
            if st.button("Erase my data", key="forget_btn", use_container_width=True, disabled=word.strip() != "DELETE"):
                n = c.store.forget_me(c.uid)
                st.session_state["forgot_done"] = n > 0
                st.session_state.pop("forget_word", None)
                go("home", None)
            st.caption("This cannot be undone. Votes and costs you were part of stay as \u201cFormer member\u201d so the "
                       "rest of your group keeps a correct record.")

    with st.expander("Map data (for testing)"):
        st.caption("Maharashtra state and district boundaries, with Pune highlighted. Places and metro stations are "
                   "sample data with approximate positions. Add your own QGIS exports in the data folder.")
        maps.show(maps.overview_map(), key="home_overview", height=280)
        status = "on (real road names)" if c.router.available() else "off (using estimates, no internet route service)"
        st.caption(f"Live road routing: {status}.")

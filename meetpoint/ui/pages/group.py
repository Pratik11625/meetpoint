"""A group: its meetups and a fairness ledger."""
from __future__ import annotations

import streamlit as st

from ...places import get_place
from ..components import chip, e, minutes, note, topbar
from ..logic import when_label
from ..state import go


def render(c) -> None:
    group = st.session_state.get("group")
    if not group:
        go("home", None)
        return
    topbar("Group", "home", "Home")
    st.title(group)

    mine = [m for m in c.store.meetups_for_uid(c.uid) if (m.get("group_name") or "").strip() == group]
    st.subheader("Meetups")
    for m in mine:
        venue = get_place(m["chosen_id"], c.places) if m.get("chosen_id") else None
        tone = {"confirmed": "ok", "voting": "accent"}.get(m["status"], "warn")
        label = {"confirmed": "Confirmed", "voting": "Voting", "open": "Planning", "cancelled": "Cancelled"}.get(m["status"], "Planning")
        st.html(f'<div class="mp-card"><div class="mp-row"><div class="mp-grow"><div class="mp-title">{e(m["title"])}</div>'
                f'<div class="mp-sub">{e(venue.name if venue else "No place yet")} · {e(when_label(m["when_text"]))}</div></div>'
                f'{chip(label, tone)}</div></div>')
        if st.button("Open", key=f"g_open_{m['code']}", use_container_width=True):
            go("lobby" if m["status"] in ("open", "cancelled") else "result" if m["status"] == "voting" else "directions", m["code"])

    st.subheader("Fairness ledger")
    ledger = c.store.ledger(group, c.uid)
    if not ledger:
        note("Once a meetup is confirmed, we add up each friend's travel time here so you can see who has travelled "
             "the most.")
    else:
        import pandas as pd

        df = pd.DataFrame({"Total minutes": [r["minutes"] for r in ledger]}, index=[r["name"] for r in ledger])
        st.bar_chart(df, horizontal=True, height=60 + 44 * len(ledger))
        top, bottom = ledger[0], ledger[-1]
        if len(ledger) > 1 and top["minutes"] - bottom["minutes"] >= 10:
            note(f"<b>{e(top['name'])}</b> has travelled {minutes(top['minutes'] - bottom['minutes'])} more than "
                 f"<b>{e(bottom['name'])}</b> over these meetups. Next time, try the <b>Equal</b> setting or pick a "
                 f"place closer to {e(top['name'])}.")
        else:
            note("Travel is well balanced across your group so far.")

    if st.button("Plan again with this group", type="primary", use_container_width=True, key="g_plan"):
        last = mine[0] if mine else {}
        st.session_state["prefill"] = {"group": group, "plan": last.get("plan", "any"),
                                       "objective": last.get("objective", "fair"), "rush": bool(last.get("rush", 0)),
                                       "title": last.get("title", ""), "name": last.get("my_name", "")}
        go("create", None)

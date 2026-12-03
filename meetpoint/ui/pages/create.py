"""Create a meetup: a short form, then straight to the invite link."""
from __future__ import annotations

from datetime import time, timedelta

import streamlit as st

from ...engine import OBJECTIVES, PLANS
from ..components import note, topbar
from ..logic import now_local
from ..state import go


def render(c) -> None:
    topbar("New meetup", "home")
    st.title("Plan a meetup")
    st.caption("Just the basics. You can invite friends on the next screen.")

    pre = st.session_state.get("prefill", {})
    mine = c.store.meetups_for_uid(c.uid)
    default_name = pre.get("name") or (mine[0]["my_name"] if mine else "")
    now = now_local()
    default_day = now.date() if now.hour < 17 else (now + timedelta(days=1)).date()

    with st.form("create_form", border=False):
        name = st.text_input("Your name", value=default_name, max_chars=30, placeholder="For example Aarav")
        title = st.text_input("Meetup name", value=pre.get("title", ""), max_chars=40,
                              placeholder="Sunday evening hangout")
        group = st.text_input("Group (optional)", value=pre.get("group", ""), max_chars=30,
                              placeholder="College gang",
                              help="Meetups with the same group name are kept together on your home screen.")
        c1, c2 = st.columns(2)
        with c1:
            day = st.date_input("Day", value=default_day, min_value=now.date())
        with c2:
            at = st.time_input("Meet at", value=time(18, 30), step=900)

        st.markdown("**What kind of place?**")
        plan_labels = list(PLANS.values())
        plan_keys = list(PLANS.keys())
        plan_label = st.segmented_control("Place type", plan_labels,
                                          default=PLANS.get(pre.get("plan", "any"), "Anywhere"),
                                          label_visibility="collapsed")

        st.markdown("**What does fair mean for you?**")
        obj_keys = list(OBJECTIVES.keys())
        objective = st.radio("Fairness", obj_keys, format_func=lambda k: OBJECTIVES[k],
                             index=obj_keys.index(pre.get("objective", "fair")), label_visibility="collapsed")

        rush = st.toggle("It is rush hour", value=bool(pre.get("rush", False)),
                         help="Slows down car, two-wheeler and bus times to match busy roads.")
        submitted = st.form_submit_button("Create meetup and get invite link", type="primary",
                                          use_container_width=True)

    if submitted:
        if not name.strip():
            st.error("Please add your name so friends know who invited them.")
            return
        when_text = f"{day.isoformat()} {at.strftime('%H:%M')}"
        plan = plan_keys[plan_labels.index(plan_label)] if plan_label in plan_labels else "any"
        code, _member = c.store.create_meetup(
            title=title or "Meetup", host_name=name.strip(), uid=c.uid, group_name=group, when_text=when_text,
            objective=objective, rush=rush, plan=plan)
        st.session_state.pop("prefill", None)
        go("lobby", code)

    note("Tip: choose <b>Indoors</b> if it might rain, or <b>Equal</b> if you want everyone to travel about the same time.")

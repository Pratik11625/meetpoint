"""Group vote. Everyone picks one place. Updates live for every friend."""
from __future__ import annotations

import streamlit as st

from ...engine import evaluate_place
from ...places import get_place
from ..alerts import alerts_strip, attendance_panel
from .lobby import friends_panel, plan_changed_banner
from ..components import avatar, chip, e, md, minutes, stepper, topbar
from ..logic import finalize_if_confirmed, whatsapp_url
from ..state import go, host_of, invite_link, is_host, load_meetup, to_travellers


def render(c) -> None:
    meetup, me, _ = load_meetup(c)
    if meetup is None or me is None:
        go("home", None)
        return
    if meetup["status"] in ("open", "cancelled"):
        go("lobby")
        return
    stepper("vote", meetup, me)
    topbar("Group vote", "result", "Result")
    alerts_strip(c, meetup["code"])
    st.title("Which spot works for everyone?")
    _body(c, meetup["code"])


@st.fragment(run_every="4s")
def _body(c, code: str) -> None:
    meetup = c.store.get_meetup(code)
    me = c.store.find_member(code, c.uid)
    members = c.store.list_members(code)
    if meetup is None or me is None:
        return
    if meetup["status"] == "cancelled":
        st.rerun(scope="app")
    status = c.store.settle(code)
    meetup = c.store.get_meetup(code)
    cands = c.store.list_candidates(code)
    votes = c.store.votes(code)
    trav = to_travellers(members)
    by_id = {m["id"]: m for m in members}
    host = host_of(c, meetup, members)
    host_id = host["id"] if host else members[0]["id"]
    not_going = me.get("attend") == "not_coming"
    confirmed = meetup["status"] == "confirmed"
    plan_changed_banner(c, meetup, me)

    if confirmed:
        finalize_if_confirmed(c, meetup, members)
        venue = get_place(meetup["chosen_id"], c.places)
        st.success(f"Confirmed: {venue.name if venue else 'your spot'}. Everyone can now get directions.")
        if st.button("Get directions", type="primary", use_container_width=True, key="vote_dir"):
            go("directions")
        if st.button("Split costs", use_container_width=True, key="vote_split"):
            go("split")
    else:
        st.caption(f"{status.voted} of {status.total} friends have voted. A place wins with a majority, or when "
                   "everyone has voted and one place is ahead.")
        if not_going:
            st.caption("You told the group you can't come, so you are not voting.")

    for cand in cands:
        place = get_place(cand["venue_id"], c.places)
        if place is None:
            continue
        rv = evaluate_place(trav, place, bool(meetup["rush"]), c.metro, meetup["objective"] or "fair")
        n = status.tallies.get(place.id, 0)
        pct = int(100 * n / status.total) if status.total else 0
        who = [by_id[m] for m, v in votes.items() if v == place.id and m in by_id]
        faces = "".join(f'<span style="margin-right:-6px">{avatar(m["name"], m["color"], 26)}</span>' for m in who)
        by = by_id.get(cand["suggested_by"]) if cand["suggested_by"] else None
        origin = f"Suggested by {by['name']}" if by else "First proposal"
        mine = votes.get(me["id"]) == place.id
        win = confirmed and meetup["chosen_id"] == place.id
        st.html(f'<div class="mp-card{" sel" if mine or win else ""}"><div class="mp-row"><div class="mp-grow">'
                f'<div class="mp-title">{e(place.name)}</div>'
                f'<div class="mp-sub">{e(origin)} · longest trip {minutes(rv.longest)}</div></div>'
                f'<div class="mp-big">{n} of {status.total}</div></div>'
                f'<div class="mp-bar"><div style="width:{pct}%"></div></div>'
                f'<div style="margin-top:10px;min-height:26px">{faces}</div>'
                f'{chip("Winner", "ok") if win else ""}{chip("Your vote", "dark") if mine else ""}</div>')
        if not confirmed:
            if st.button("Your vote" if mine else "Vote for this place", key=f"vote_{place.id}",
                         type="secondary" if mine else "primary", disabled=mine or not_going, use_container_width=True):
                c.store.cast_vote(code, me["id"], place.id)
                c.store.settle(code)
                st.rerun()

    if not confirmed and status.tie:
        names = {cid: (get_place(cid, c.places).name if get_place(cid, c.places) else cid) for cid in status.tie}
        if me["id"] == host_id:
            st.warning("It is a tie. As the host you decide.")
            for cid, nm in names.items():
                if st.button(f"Choose {nm}", key=f"tie_{cid}", use_container_width=True):
                    c.store.confirm(code, cid, me["id"])
                    st.rerun()
        else:
            st.warning(f"It is a tie between {', '.join(names.values())}. The host will decide.")

    if not confirmed and not not_going:
        waiting = [m for m in members if m.get("ready") and m.get("attend") == "going"
                   and m["id"] not in votes and m["id"] != me["id"]]
        if waiting:
            who = ", ".join(m["name"] for m in waiting)
            text = (f"Hi {who}, please vote on the meeting spot for \"{meetup['title']}\" on Meetpoint: "
                    f"{invite_link(code)}")
            st.link_button(f"Remind {md(who)} to vote on WhatsApp", whatsapp_url(text), use_container_width=True)
    if not confirmed:
        if st.button("Suggest another place", use_container_width=True, key="vote_more", disabled=not_going):
            go("nearby")
    if is_host(meetup, me):
        with st.expander("Host options"):
            st.caption("Reopen planning if someone's plans change. It clears the votes.")
            if st.button("Reopen planning", key="vote_reopen", use_container_width=True):
                c.store.reopen(code, me["id"])
                go("lobby")
    attendance_panel(c, meetup, me, members, key="vote")
    friends_panel(c, meetup, me, members)

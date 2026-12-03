"""Lobby: the invite link, who has joined, and the button that finds the spot."""
from __future__ import annotations

import io

import streamlit as st

from ...engine import OBJECTIVES, PLANS
from ...store import PermissionDenied
from ..alerts import absentees, alerts_strip, cancelled_screen
from ..components import avatar, chip, e, md, mode_chip, note, stepper, topbar
from ..logic import get_suggestion, when_label, whatsapp_url
from ..state import area_name, feature, go, hk, host_of, invite_link, is_host, load_meetup, shows_exact, to_travellers


@st.cache_data(show_spinner=False, max_entries=32)
def _qr_png(link: str) -> bytes:
    import qrcode

    img = qrcode.make(link, box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def render(c) -> None:
    meetup, me, _ = load_meetup(c)
    if meetup is None:
        st.warning("That meetup was not found.")
        if st.button("Go to home"):
            go("home", None)
        return
    if me is None:
        go("join")
        return

    if meetup["status"] == "cancelled":
        topbar(meetup["title"], "home", "Home")
        cancelled_screen(c, meetup, me, c.store.list_members(meetup["code"]))
        return
    stepper("lobby", meetup, me)
    topbar(meetup["title"], "home", "Home")
    alerts_strip(c, meetup["code"])
    _body(c, meetup["code"])


@st.fragment(run_every="4s")
def _body(c, code: str) -> None:
    """Refreshes by itself so the host sees friends arrive."""
    meetup = c.store.get_meetup(code)
    me = c.store.find_member(code, c.uid)
    members = c.store.list_members(code)
    if meetup is None or me is None:
        return
    if meetup["status"] == "cancelled":
        st.rerun(scope="app")
    if meetup["status"] != "open" and me["ready"]:
        go("result")

    link = invite_link(code)
    host = host_of(c, meetup, members)
    coming = [m for m in members if (m.get("attend") or "going") == "going"]
    ready = [m for m in coming if m["ready"]]
    am_host = is_host(meetup, me)

    st.html(f'<div class="mp-dark"><span class="mp-chip accent">Invite friends</span>'
            f'<div class="mp-big" style="margin:10px 0 4px">{e(meetup["title"])}</div>'
            f'<div class="mp-sub">{e(when_label(meetup["when_text"]))} · Code <b style="color:#fff;letter-spacing:.08em">{code}</b></div></div>')
    st.code(link, language=None)
    msg = f"Join my meetup \"{meetup['title']}\" on Meetpoint Pune. Add where you start and we will find a fair spot: {link}"
    cols = st.columns(2)
    with cols[0]:
        st.link_button("Share on WhatsApp", whatsapp_url(msg), use_container_width=True, type="primary")
    with cols[1]:
        with st.popover("Show QR code", use_container_width=True):
            st.image(_qr_png(link), caption="Scan to join", width=220)
    st.caption("Tip: the copy icon on the link above copies it. Friends open it, add their start point, and appear below.")

    if meetup["locked"]:
        note("Invites are locked. Nobody new can join with the link until you unlock it.", warn=True)
    st.subheader(f"Friends ({len(ready)} of {len(coming)} ready)")
    for m in members:
        who = m["name"] + (" (you)" if m["id"] == me["id"] else "") + (" · Host" if m["id"] == host["id"] else "")
        if m.get("attend") == "not_coming":
            continue
        if m["ready"]:
            chips = mode_chip(m["mode"] or "car")
            if m["stop_kind"] == "way":
                chips += chip(f"Stop on the way · {m['stop_mins']} min", "warn")
            elif m["stop_kind"] == "from":
                chips += chip("Starts elsewhere", "warn")
            status = chip("Ready", "ok")
            detail = e((m["place_label"] if shows_exact(m, me["id"]) else "Starts near " + area_name(c, m)) or "")
            extra = f'<div class="mp-chips">{chips}</div>'
        else:
            status = chip("Adding details")
            detail = "Joined. Has not added a start point yet."
            extra = ""
        st.html(f'<div class="mp-card"><div class="mp-row">{avatar(m["name"], m["color"], 40)}'
                f'<div class="mp-grow"><div class="mp-title">{e(who)}</div><div class="mp-sub">{detail}</div></div>'
                f'{status}</div>{extra}</div>')
        if not m["ready"] and m["id"] != me["id"]:
            nudge = f"Hi {m['name']}, please add where you start for \"{meetup['title']}\": {link}"
            st.link_button(f"Nudge {md(m['name'])} on WhatsApp", whatsapp_url(nudge), use_container_width=True)

    st.html(f'<div class="mp-sub">{e(PLANS.get(meetup["plan"], "Anywhere"))} · {e(OBJECTIVES.get(meetup["objective"], ""))}'
            f'{" · Rush hour" if meetup["rush"] else ""}</div>')

    absentees(members)
    if am_host:
        with st.expander("Change meetup settings"):
            _settings(c, meetup, me)
        if feature("security"):
            with st.expander("Manage friends and the invite link", expanded=bool(st.session_state.pop("manage_open", False))):
                _manage(c, meetup, me, members)

    st.write("")
    if not me["ready"]:
        if st.button("Add where I start", type="primary", use_container_width=True, key="lobby_trip"):
            go("trip")
        return
    if st.button("Edit my trip", use_container_width=True, key="lobby_edit"):
        go("trip")
    if len(ready) < 2:
        note("Waiting for at least one more friend to add where they start. Share the link above.")
        return
    left_out = [m["name"] for m in coming if not m["ready"]]
    if left_out:
        note(f"{e(', '.join(left_out))} {'has' if len(left_out) == 1 else 'have'} not added a start point yet "
             "and will be left out if you continue now.", warn=True)
    label = f"Find the fair meeting point ({len(ready)} friends)"
    if st.button(label, type="primary", use_container_width=True, key="lobby_find"):
        with st.spinner("Trying lots of places and working out everyone's travel time..."):
            sug = get_suggestion(to_travellers(members), meetup)
        if not sug.best:
            st.error("We could not find any places nearby. Try changing the place type.")
            return
        c.store.start_voting(code, sug.best.place.id, me["id"])
        go("result")


def friends_panel(c, meetup: dict, me: dict, members: list[dict]) -> None:
    """Add or remove friends while planning is under way (the vote screens use this too)."""
    code = meetup["code"]
    with st.expander("Add or remove friends", expanded=bool(st.session_state.pop("manage_open", False))):
        if meetup["status"] == "confirmed":
            st.caption("The place is confirmed. To add a friend, the host reopens planning first.")
        elif meetup["locked"]:
            st.caption("Invites are locked, so nobody new can join.")
        else:
            st.caption("Send this link to a friend to add them. When they add where they start, the host can "
                       "find a new fair spot for everyone.")
            link = invite_link(code)
            msg = f"Join my meetup \"{meetup['title']}\" on Meetpoint Pune: {link}"
            st.link_button("Invite another friend on WhatsApp", whatsapp_url(msg), use_container_width=True)
        if is_host(meetup, me):
            _manage(c, meetup, me, members)
        else:
            st.caption("Only the host can remove a friend.")


def _manage(c, meetup: dict, me: dict, members: list[dict]) -> None:
    code = meetup["code"]
    locked = st.toggle("Lock the invite link", value=bool(meetup["locked"]), key=f"lock_{code}",
                       help="Nobody new can join. Friends already in stay in.")
    if locked != bool(meetup["locked"]):
        c.store.set_locked(code, me["id"], locked)
        st.session_state["manage_open"] = True
        st.rerun()
    others = [m for m in members if m["id"] != me["id"]]
    if not others:
        st.caption("Nobody else has joined yet.")
    for m in others:
        if st.button(f"Remove {md(m['name'])}", key=f"rm_{hk(m['id'])}", use_container_width=True):
            try:
                c.store.remove_member(code, me["id"], m["id"])
            except PermissionDenied as exc:
                st.error(str(exc))
            else:
                st.session_state["manage_open"] = True
                st.rerun()
    st.caption("A removed friend cannot rejoin. Their votes and costs are kept so the record stays correct.")


def _settings(c, meetup: dict, me: dict) -> None:
    code = meetup["code"]
    with st.form(f"settings_{code}", border=False):
        title = st.text_input("Meetup name", value=meetup["title"], max_chars=40)
        plan_keys = list(PLANS)
        plan = st.segmented_control("Place type", plan_keys, default=meetup["plan"], format_func=PLANS.get)
        obj_keys = list(OBJECTIVES)
        objective = st.radio("Fairness", obj_keys, format_func=OBJECTIVES.get,
                             index=obj_keys.index(meetup["objective"]))
        rush = st.toggle("It is rush hour", value=bool(meetup["rush"]))
        if st.form_submit_button("Save settings", use_container_width=True):
            c.store.update_meetup(code, me["id"], title=title or "Meetup", plan=plan or "any", objective=objective,
                                  rush=int(rush))
            st.rerun()


def plan_changed_banner(c, meetup: dict, me: dict) -> None:
    ch = c.store.plan_changes(meetup["code"])
    if not (ch["joined"] or ch["left"]):
        return
    bits = []
    if ch["joined"]:
        bits.append(", ".join(ch["joined"]) + " joined")
    if ch["left"]:
        bits.append(", ".join(ch["left"]) + " left")
    st.warning("The group changed: " + "; ".join(bits) + ". This spot was picked for the earlier group.")
    if is_host(meetup, me):
        if st.button("Find a new fair spot for everyone", type="primary", use_container_width=True, key="replan"):
            c.store.reopen(meetup["code"], me["id"])
            go("lobby")
    else:
        st.caption("The host can find a new fair spot.")

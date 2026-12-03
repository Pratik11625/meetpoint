"""A friend opens the invite link and joins."""
from __future__ import annotations

import streamlit as st

from ...store import InviteLocked, LimitReached, MeetupClosed, PermissionDenied
from ..components import avatar, chip, e, md, note
from ..logic import when_label
from ..state import current_code, feature, go, host_of


def render(c) -> None:
    code = current_code()
    try:
        meetup = c.store.lookup_code(code, c.uid) if code else None
    except LimitReached as exc:
        st.warning(str(exc))
        if st.button("Go to home", use_container_width=True):
            go("home", None)
        return

    if meetup is None:
        st.title("We could not find that meetup")
        st.caption("The link may be old or mistyped. Ask your friend to send it again.")
        manual = st.text_input("Invite code", max_chars=8, placeholder="For example K7P2XQ")
        if st.button("Try this code", use_container_width=True) and manual.strip():
            try:
                found = c.store.lookup_code(manual, c.uid)
            except LimitReached as exc:
                st.error(str(exc))
            else:
                if found:
                    go("join", found["code"])
                st.error("Still not found.")
        if st.button("Go to home", use_container_width=True):
            go("home", None)
        return

    members = c.store.list_members(code)
    existing = c.store.find_member(code, c.uid)
    host_row = host_of(c, meetup, members)
    host = host_row["name"] if host_row else "A friend"

    closed = meetup["status"] not in ("open", "voting") or bool(meetup["locked"])
    if not existing and closed:
        # A stranger to a closed meetup learns nothing about it: no title, no names, no faces.
        st.title("This meetup is closed")
        if meetup["status"] == "cancelled":
            msg = "This meetup was cancelled by the host."
        elif meetup["locked"]:
            msg = "The host locked this invite link. Ask them to unlock it or send you a new meetup."
        else:
            msg = "The meeting place is already confirmed, so new friends cannot join yet. Ask the host to reopen planning."
        note(e(msg), warn=True)
        if st.button("Go to home", use_container_width=True):
            go("home", None)
        return

    st.html(f'<div class="mp-dark"><div class="mp-sub">{e(host)} invited you to</div>'
            f'<div class="mp-big" style="margin:6px 0 4px">{e(meetup["title"])}</div>'
            f'<div class="mp-sub">Pune · {e(when_label(meetup["when_text"]))}</div>'
            f'<div style="margin-top:12px;display:flex;align-items:center">'
            + "".join(f'<span style="margin-left:{0 if i == 0 else -8}px">{avatar(m["name"], m["color"], 34)}</span>'
                      for i, m in enumerate(members[:6]))
            + f'<span class="mp-sub" style="margin-left:10px">{len(members)} already in</span></div></div>')

    if existing:
        st.success(f"You are already in this meetup as {md(existing['name'])}.")
        label = "Continue" if existing["ready"] else "Add where I start"
        if st.button(label, type="primary", use_container_width=True):
            go("lobby" if existing["ready"] else "trip")
        return

    mine = c.store.meetups_for_uid(c.uid)
    default = mine[0]["my_name"] if mine else ""
    name = st.text_input("Your name", value=default, max_chars=30, placeholder="For example Meera")
    if st.button("Join the meetup", type="primary", use_container_width=True):
        if not name.strip():
            st.error("Please add your name.")
            return
        try:
            c.store.join(code, name.strip(), c.uid)
        except MeetupClosed:
            st.error("The meeting place is already confirmed. Ask the host to reopen planning, then use this link again.")
            return
        except InviteLocked:
            st.error("The host locked this invite link.")
            return
        except (LimitReached, PermissionDenied) as exc:
            st.error(str(exc))
            return
        go("trip")

    st.html('<div class="mp-card"><div class="mp-title">What happens next</div>'
            '<div class="mp-sub" style="margin-top:6px">1. Add where you start (type a place, drop a pin, or use GPS)<br>'
            '2. Choose how you will travel and add a stop if you need one<br>'
            '3. Vote on the spot we find. Say yes, or suggest somewhere else nearby.</div></div>')
    st.caption("No sign-up needed." + (" Friends see only the area you start from, not your exact spot, unless you "
                                       "choose to share it." if feature("privacy") else ""))
    _ = chip

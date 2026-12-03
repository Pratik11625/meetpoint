"""The alert bell, "I can't come" sorry notes, and the cancelled-meetup screen."""
from __future__ import annotations

import time

import streamlit as st

from ..store import LimitReached, MeetupClosed, PermissionDenied
from .components import avatar, e, md
from .logic import whatsapp_url
from .state import feature, go, host_of, invite_link, is_host

QUICK = ["Please check our WhatsApp group now", "I am running late", "Plan has changed, please read the chat",
         "I need help"]
OWN = "I will type my own"
SORRY = ["Not feeling well", "Work came up", "Family reason", "Transport problem", "Something urgent"]

_KIND = {
    "important": ("high", "High alert from {name}", "Everyone: please open the WhatsApp group for a short chat."),
    "sorry": ("sorry", "{name} can't come", ""),
    "back": ("back", "{name} can come after all", ""),
    "cancel": ("high", "{name} cancelled the meetup", ""),
    "pay": ("sorry", "Payment reminder from {name}", "Pay by UPI or cash, then ask them to tick Received."),
}


def ago(ts: float) -> str:
    secs = max(0, int(time.time() - float(ts)))
    if secs < 60:
        return "just now"
    if secs < 3600:
        return f"{secs // 60} min ago"
    if secs < 86400:
        return f"{secs // 3600} h ago"
    return f"{secs // 86400} d ago"


def _card(a: dict) -> str:
    tone, title, extra = _KIND.get(a["kind"], _KIND["important"])
    prefix = "Sorry note: " if a["kind"] == "sorry" else ""
    return (f'<div class="mp-alert {tone}" role="alert"><div class="h">{e(title.format(name=a["name"]))}</div>'
            f'<div class="m">{e(prefix + a["message"])}</div>'
            + (f'<div class="t">{e(extra)}</div>' if extra else "")
            + f'<div class="t">{e(ago(a["created_at"]))}</div></div>')


# ---------------------------------------------------------------- the bell
def _send_alert(c, code: str, member_id: str) -> None:
    quick = st.session_state.get("bell_quick", QUICK[0])
    typed = (st.session_state.get("bell_text") or "").strip()
    msg = typed or ("" if quick == OWN else quick)
    try:
        c.store.create_alert(code, member_id, msg)
    except (ValueError, LimitReached, PermissionDenied) as exc:
        st.session_state["bell_result"] = ("error", str(exc))
        return
    st.session_state["bell_text"] = ""
    st.session_state["bell_result"] = ("ok", "The bell is ringing for everyone in this meetup.")
    st.toast("Alert sent to everyone in this meetup.")


@st.fragment(run_every="5s")
def alerts_strip(c, code: str) -> None:
    """Live alerts from friends, the bell button, and what you sent. Refreshes by itself."""
    if not (feature("alerts") or feature("attendance")):
        return
    me = c.store.find_member(code, c.uid)
    if me is None:
        return
    bell = feature("alerts")
    for a in c.store.pending_alerts(code, me["id"]):
        if not bell and a["kind"] == "important":
            continue
        st.html(_card(a))
        with st.container(key=f"alertrow_{a['id']}"):
            cols = st.columns(2)
            with cols[0]:
                if st.button("Got it", key=f"ack_{a['id']}", use_container_width=True):
                    c.store.ack_alert(a["id"], me["id"])
                    st.rerun(scope="fragment")
            with cols[1]:
                if a["kind"] == "important":
                    st.link_button("Open WhatsApp", "https://wa.me/", use_container_width=True)

    if not bell:
        return
    mine = c.store.my_last_alert(code, me["id"])
    if mine:
        st.caption(f"Your alert “{md(mine['message'])}” was seen by {mine['seen']} of {mine['others']} friends.")
        if mine["seen"] < mine["others"]:
            text = (f"Meetpoint alert from {me['name']}: {mine['message']} "
                    f"Please check the group chat. {invite_link(code)}")
            st.link_button("Also send it to my WhatsApp group", whatsapp_url(text), use_container_width=True)

    with st.popover("Alert the group", icon=":material/notifications_active:", use_container_width=True):
        st.caption("Everyone in this meetup sees a high alert with your message until they tap Got it. "
                   "Use it for something important.")
        st.radio("Quick message", QUICK + [OWN], key="bell_quick", label_visibility="collapsed")
        st.text_input("Your message", max_chars=140, key="bell_text",
                      placeholder="Type a short message (optional if you picked one above)")
        st.button("Ring the bell for everyone", type="primary", use_container_width=True, key="bell_send",
                  on_click=_send_alert, args=(c, code, me["id"]))
        result = st.session_state.pop("bell_result", None)
        if result:
            (st.success if result[0] == "ok" else st.error)(result[1])
        st.caption("You can ring the bell 3 times an hour.")


# ---------------------------------------------------------------- can't come, cancel
def absentees(members: list[dict]) -> None:
    for m in members:
        if m.get("attend") == "not_coming":
            st.html(f'<div class="mp-alert sorry"><div class="h">{e(m["name"])} can\'t come</div>'
                    f'<div class="m">Sorry note: {e(m.get("absence_reason") or "")}</div></div>')


def attendance_panel(c, meetup: dict, me: dict, members: list[dict], key: str = "att") -> None:
    """Under the vote and directions: who is not coming, 'I can't come' for friends, 'Cancel' for the host."""
    if not feature("attendance"):
        return
    code = meetup["code"]
    absentees(members)
    if is_host(meetup, me):
        with st.expander("Cancel this meetup for everyone"):
            st.caption("Everyone sees your short sorry note and the meetup is closed. You can reopen it later.")
            reason = st.text_input("Why are you cancelling?", max_chars=140, key=f"{key}_cancel_reason",
                                   placeholder="For example: I am unwell, sorry everyone")
            if st.button("Cancel the meetup", key=f"{key}_cancel", use_container_width=True):
                try:
                    c.store.cancel_meetup(code, me["id"], reason)
                except (ValueError, PermissionDenied) as exc:
                    st.error(str(exc))
                else:
                    go("lobby")
        return
    if me.get("attend") == "not_coming":
        st.html(f'<div class="mp-note">You told the group you can\'t come: {e(me.get("absence_reason") or "")}</div>')
        if st.button("Actually, I can come", key=f"{key}_back", use_container_width=True):
            try:
                c.store.set_attendance(me["id"], True)
            except (LimitReached, MeetupClosed, PermissionDenied) as exc:
                st.error(str(exc))
            else:
                st.rerun()
        return
    with st.expander("I can't come"):
        st.caption("Tell the group in a short note. Your trip is taken out of the plan and your vote is removed.")
        preset = st.pills("Reason", SORRY, key=f"{key}_preset", label_visibility="collapsed")
        text = st.text_input("Or type your reason", max_chars=140, key=f"{key}_text",
                             placeholder="For example: sorry, my exam got moved to that day")
        if st.button("Send sorry note to the group", key=f"{key}_send", use_container_width=True):
            reason = (text or "").strip() or (preset or "")
            try:
                c.store.set_attendance(me["id"], False, reason)
                c.store.settle(code)
            except (ValueError, LimitReached, MeetupClosed, PermissionDenied) as exc:
                st.error(str(exc))
            else:
                st.rerun()


def cancelled_screen(c, meetup: dict, me: dict, members: list[dict]) -> None:
    host = host_of(c, meetup, members)
    st.html(f'<div class="mp-alert high"><div class="h">Meetup cancelled</div>'
            f'<div class="m">{e(meetup["title"])}</div>'
            f'<div class="t">{e(host["name"] if host else "The host")} says: {e(meetup.get("cancel_reason") or "Sorry, plans changed.")}'
            f'</div></div>')
    if me and is_host(meetup, me):
        if st.button("Reopen planning", type="primary", use_container_width=True, key="reopen_cancelled"):
            c.store.reopen(meetup["code"], me["id"])
            go("lobby")
    if st.button("Back to home", use_container_width=True, key="cancelled_home"):
        go("home", None)
    _ = avatar

"""Split costs: fuel, fare or a bill, shared fairly between the friends of this meetup.

The title of each cost is typed by the person adding it. Only friends who are in this meetup can see it.
"""
from __future__ import annotations

import streamlit as st

from ...modes import MODE_LABELS, road_km
from ...split import balances, inr, owed_to, settle, shares
from ...store import LimitReached, PermissionDenied
from ..alerts import alerts_strip
from ..components import avatar, chip, e, md, note, stepper, topbar
from ..logic import venue_of, whatsapp_url
from ..state import go, hk, invite_link, is_host, load_meetup

KINDS = ["Fuel", "Fare", "Bill", "Other"]
FUEL_RATE = {"car": 9.0, "two_wheeler": 3.5}  # rupees per km, a rough starting point the person can change


def _add(c, code: str, me_id: str, going_ids: list[str]) -> None:
    title = st.session_state.get("split_title", "")
    amount = st.session_state.get("split_amount", 0.0)
    kind = st.session_state.get("split_kind") or ""
    paid_by = st.session_state.get("split_paid_by")
    share_with = st.session_state.get("split_with") or []
    try:
        c.store.add_expense(code, me_id, title, amount, paid_by, share_with, kind)
    except (ValueError, LimitReached, PermissionDenied) as exc:
        st.session_state["split_msg"] = ("error", str(exc))
        return
    st.session_state["split_title"] = ""
    st.session_state["split_amount"] = 0.0
    st.session_state["split_kind"] = None
    st.session_state["split_msg"] = ("ok", "Added. Everyone in this meetup can see it.")


def _use_estimate(title: str, amount: float) -> None:
    st.session_state["split_title"] = title
    st.session_state["split_amount"] = float(amount)
    st.session_state["split_kind"] = "Fuel"


def _photo(c, code, me, going, names) -> None:
    marks = {m["member_id"]: m for m in c.store.photo_marks(code)}
    st.subheader("1. Group photo")
    st.html('<div class="mp-note">Before we talk money, take one group photo for the memory. '
            'Meetpoint does not store the photo, take it on your own phone.</div>')
    rows = []
    for m in going:
        mk = marks.get(m["id"])
        state = chip("photo taken", "ok") if mk and not mk["skipped"] else chip("skipped") if mk else chip("waiting", "warn")
        rows.append(f'<div class="mp-row" style="padding:6px 0">{avatar(m["name"], m["color"], 30)}'
                    f'<div class="mp-grow mp-title">{e(m["name"])}</div>{state}</div>')
    st.html('<div class="mp-card">' + "".join(rows) + "</div>")
    if me["id"] not in marks:
        cols = st.columns(2)
        with cols[0]:
            if st.button("We took the photo", type="primary", use_container_width=True, key="photo_yes"):
                c.store.mark_photo(code, me["id"], False)
                st.rerun()
        with cols[1]:
            if st.button("Skip", use_container_width=True, key="photo_skip"):
                c.store.mark_photo(code, me["id"], True)
                st.rerun()


def _poll(c, code, meetup, me, going, names) -> bool:
    """Returns True when the group has chosen to split."""
    st.subheader("2. Split or treat?")
    state = c.store.split_state(code)
    votes = c.store.split_votes(code)
    tally = {k: [names.get(i, "?") for i, v in votes.items() if v == k] for k in ("split", "treat")}
    for label, key in (("Split the costs", "split"), ("One friend treats everyone", "treat")):
        who = ", ".join(tally[key]) or "no votes yet"
        st.html(f'<div class="mp-card"><div class="mp-row"><div class="mp-grow"><div class="mp-title">{label}</div>'
                f'<div class="mp-sub">{e(who)}</div></div>{chip(str(len(tally[key])))}</div></div>')
    if state is None:
        mine = votes.get(me["id"])
        if me["attend"] == "going":
            cols = st.columns(2)
            with cols[0]:
                if st.button("Split the costs", key="sv_split", use_container_width=True,
                             type="primary" if mine == "split" else "secondary"):
                    c.store.cast_split_vote(code, me["id"], "split"); st.rerun()
            with cols[1]:
                if st.button("Let one friend treat", key="sv_treat", use_container_width=True,
                             type="primary" if mine == "treat" else "secondary"):
                    c.store.cast_split_vote(code, me["id"], "treat"); st.rerun()
        note("Nobody is forced to pay. The majority of friends who are coming decides.")
        status = c.store.split_poll_status(code)
        if status.tie and len(votes) == len(going) and is_host(meetup, me):
            st.warning("It is a tie. As host you decide.")
            cols = st.columns(2)
            with cols[0]:
                if st.button("Host picks: split", key="tie_split", use_container_width=True):
                    c.store.decide_split_tie(code, me["id"], "split"); st.rerun()
            with cols[1]:
                if st.button("Host picks: treat", key="tie_treat", use_container_width=True):
                    c.store.decide_split_tie(code, me["id"], "treat"); st.rerun()
        return False
    if state["mode"] == "treat":
        if state["treater"]:
            st.success(f"{md(names.get(state['treater'], 'A friend'))} is treating everyone. Nothing to pay.")
        else:
            st.info("The group chose a treat. Who is treating today?")
            if st.button("I will treat everyone", type="primary", key="treat_me", use_container_width=True):
                c.store.volunteer_treat(code, me["id"]); st.rerun()
        if is_host(meetup, me) and st.button("Re-open the poll", key="reset_poll"):
            c.store.reset_split(code, me["id"]); st.rerun()
        return False
    st.success("The group chose to split the costs.")
    if is_host(meetup, me) and st.button("Re-open the poll", key="reset_poll"):
        c.store.reset_split(code, me["id"]); st.rerun()
    return True


def _recv(c, code, eid, debtor, by) -> None:
    on = st.session_state.get(f"rcv_{eid}_{debtor}", False)
    try:
        c.store.set_received(code, eid, debtor, bool(on), by)
    except (ValueError, PermissionDenied) as exc:
        st.session_state["split_msg"] = ("error", str(exc))


def render(c) -> None:
    meetup, me, _ = load_meetup(c)
    if meetup is None or me is None:
        go("home", None)
        return
    if meetup["status"] == "cancelled":
        go("lobby")
        return
    if meetup["status"] != "confirmed":
        st.warning("Costs can be split once the group has confirmed a meeting place.")
        if st.button("Back to the vote", key="split_back_vote"):
            go("vote")
        return

    code = meetup["code"]
    stepper("directions", meetup, me)
    topbar("Split costs", "directions", "Directions")
    alerts_strip(c, code)
    st.title("Split costs")
    st.caption(f"Fuel, fare or a bill for “{md(meetup['title'])}”. Only friends in this meetup can see it.")

    everyone = c.store.list_members(code, include_removed=True)
    names = {m["id"]: m["name"] for m in everyone}
    live = [m for m in everyone if m["attend"] != "removed"]
    going = [m for m in live if m["attend"] == "going"]
    colors = {m["id"]: m["color"] for m in everyone}
    expenses = c.store.list_expenses(code)
    received = c.store.list_receipts(code)

    _photo(c, code, me, going, names)
    if not _poll(c, code, meetup, me, going, names):
        return
    st.subheader("3. Costs")

    # ---- who owes what ----
    net = balances(expenses, received)
    total = sum(x["amount_paise"] for x in expenses)
    if expenses:
        st.html(f'<div class="mp-card sel"><div class="mp-sub">Total spent</div>'
                f'<div class="mp-big mp-money">{e(inr(total))}</div></div>')
        rows = []
        for mid, v in sorted(net.items(), key=lambda kv: -kv[1]):
            if v > 0:
                state = chip(f"gets back {inr(v)}", "ok")
            elif v < 0:
                state = chip(f"owes {inr(-v)}", "warn")
            else:
                state = chip("settled")
            rows.append(f'<div class="mp-row" style="padding:6px 0">{avatar(names.get(mid, "?"), colors.get(mid, "#999"), 30)}'
                        f'<div class="mp-grow mp-title">{e(names.get(mid, "Former member"))}'
                        f'{" (you)" if mid == me["id"] else ""}</div>{state}</div>')
        st.html('<div class="mp-card">' + "".join(rows) + "</div>")
        pays = settle(net)
        if pays:
            st.subheader("Who pays whom")
            lines = "".join(f'<div style="padding:4px 0"><b>{e(names.get(a, "Former member"))}</b> pays '
                            f'<b>{e(names.get(b, "Former member"))}</b> <span class="mp-money">{e(inr(p))}</span></div>'
                            for a, b, p in pays)
            st.html(f'<div class="mp-card">{lines}</div>')
            note("Pay each other directly (UPI or cash). Meetpoint only keeps the count, it never moves money.")
            summary = "; ".join(f"{names.get(a, 'A friend')} pays {names.get(b, 'a friend')} {inr(p)}" for a, b, p in pays)
            st.link_button("Share who pays whom on WhatsApp",
                           whatsapp_url(f"Split for \"{meetup['title']}\": {summary}. Total {inr(total)}."),
                           use_container_width=True)
        else:
            note("Everyone is settled. Nothing to pay.")
    else:
        note("No costs yet. Add petrol, a cab fare or the bill below and we will split it fairly.")

    # ---- add a cost ----
    st.subheader("Add a cost")
    msg = st.session_state.pop("split_msg", None)
    if msg:
        (st.success if msg[0] == "ok" else st.error)(msg[1])

    _fuel_helper(c, meetup, going)

    st.text_input("Title", key="split_title", max_chars=60, placeholder="For example Petrol, Cab fare, Lunch bill")
    st.pills("Kind (optional)", KINDS, key="split_kind")
    st.number_input("Amount (₹)", min_value=0.0, max_value=100000.0, step=10.0, format="%.2f", key="split_amount")
    ids = [m["id"] for m in live]
    # A friend may have left since the last visit: drop stale choices so the pickers never break.
    if st.session_state.get("split_paid_by") not in ids:
        st.session_state.pop("split_paid_by", None)
    st.selectbox("Who paid?", ids, index=ids.index(me["id"]) if me["id"] in ids else 0,
                 format_func=lambda i: md(names.get(i, "?")) + (" (you)" if i == me["id"] else ""), key="split_paid_by")
    st.caption("Split between")
    gids = {m["id"] for m in going}
    sw = []
    for i in ids:
        if st.checkbox(md(names.get(i, "?")) + (" (you)" if i == me["id"] else ""), value=i in gids,
                       key=f"split_chk_{hk(i)}"):
            sw.append(i)
    st.session_state["split_with"] = sw
    amt = st.session_state.get("split_amount") or 0.0
    if sw and amt > 0:
        each = shares(int(round(amt * 100)), sw)
        st.caption(f"About {inr(max(each.values()))} each for {len(sw)} friend{'s' if len(sw) != 1 else ''}.")
    st.button("Add cost", type="primary", use_container_width=True, key="split_add",
              on_click=_add, args=(c, code, me["id"], ids))

    # ---- remind pending ----
    mine_owed = owed_to(expenses, received, me["id"])
    if mine_owed:
        st.subheader("Still pending")
        total_owed = sum(mine_owed.values())
        note(f"{len(mine_owed)} friend{'s' if len(mine_owed) != 1 else ''} still owe you {inr(total_owed)}.")
        if st.button("Remind pending friends", key="remind_pending", use_container_width=True):
            try:
                text = c.store.remind_pending(code, me["id"])
            except (ValueError, LimitReached) as exc:
                st.error(str(exc))
            else:
                st.session_state["remind_text"] = text
        if st.session_state.get("remind_text"):
            st.success("Reminder sent in the app.")
            st.link_button("Also send it on WhatsApp",
                           whatsapp_url(f"{st.session_state['remind_text']} {invite_link(code)}"),
                           use_container_width=True)

    # ---- the list ----
    if expenses:
        st.subheader("All costs")
        for x in reversed(expenses):
            per = max(shares(x["amount_paise"], x["share_with"]).values() or [0])
            kind = chip(x["kind"]) if x["kind"] else ""
            st.html(f'<div class="mp-card"><div class="mp-row"><div class="mp-grow"><div class="mp-title">{e(x["title"])}</div>'
                    f'<div class="mp-sub">Paid by {e(names.get(x["paid_by"], "Former member"))} · split between '
                    f'{len(x["share_with"])} · about <span class="mp-money">{e(inr(per))}</span> each</div></div>'
                    f'<div class="mp-big mp-money">{e(inr(x["amount_paise"]))}</div></div>'
                    f'<div class="mp-chips">{kind}</div></div>')
            for d in x["share_with"]:
                if d == x["paid_by"]:
                    continue
                st.checkbox(f"{md(names.get(d, 'A friend'))} paid {inr(shares(x['amount_paise'], x['share_with'])[d])}"
                            + ("" if x["paid_by"] == me["id"] else " (only the payer can tick)"),
                            value=(x["id"], d) in received, key=f"rcv_{hk(x['id'] + d)}",
                            disabled=x["paid_by"] != me["id"], on_change=_recv,
                            args=(c, code, x["id"], d, me["id"]))
            if x["created_by"] == me["id"] or is_host(meetup, me):
                if st.button("Remove this cost", key=f"split_del_{hk(x['id'])}", use_container_width=True):
                    try:
                        c.store.delete_expense(code, x["id"], me["id"])
                    except PermissionDenied as exc:
                        st.error(str(exc))
                    else:
                        st.rerun()


def _fuel_helper(c, meetup: dict, going: list[dict]) -> None:
    venue = venue_of(c, meetup)
    drivers = [m for m in going if m["ready"] and m["lat"] is not None and m["mode"] in FUEL_RATE]
    if venue is None or not drivers:
        return
    with st.expander("Estimate fuel for a friend's trip"):
        who = st.selectbox("Whose trip?", [m["id"] for m in drivers], key="fuel_who",
                           format_func=lambda i: md(next(m["name"] for m in drivers if m["id"] == i)))
        m = next(x for x in drivers if x["id"] == who)
        rate = st.number_input("Fuel cost per km (₹)", min_value=0.5, max_value=50.0,
                               value=FUEL_RATE[m["mode"]], step=0.5, key=f"fuel_rate_{m['mode']}")
        both = st.checkbox("Count the way back too", value=True, key="fuel_round")
        km = float(road_km(m["lat"], m["lon"], venue.lat, venue.lon, m["mode"])) * (2 if both else 1)
        est = round(km * rate, 2)
        st.caption(f"About {km:.1f} km by {MODE_LABELS.get(m['mode'], m['mode']).lower()}, so roughly "
                   f"{inr(int(est * 100))}. This is an estimate from straight-line distance, not a bill.")
        st.button("Use this amount", key="fuel_use", use_container_width=True, on_click=_use_estimate,
                  args=(f"Fuel for {m['name']}", est))

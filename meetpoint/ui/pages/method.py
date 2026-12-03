"""'How we found it': the method shown one step at a time on the map."""
from __future__ import annotations

import streamlit as st

from .. import maps
from ..components import chip, e, minutes, stats_row, stepper, topbar
from ..logic import get_suggestion
from ..state import go, load_meetup, to_travellers

STEPS = [
    ("Mark where everyone starts",
     "Every friend's start point goes on the map. If someone starts from another place or has a stop on the way, "
     "we use that too."),
    ("Start with the simple middle",
     "The grey diamond is the plain average of everyone's start points. It is quick to find, but it ignores roads, "
     "metro lines and each friend's travel mode, so one friend can end up with a very long trip."),
    ("Try many possible spots",
     "We lay a grid of 225 boxes over the area. Each box is a possible meeting spot we will test."),
    ("Score every spot by travel time",
     "For each box we work out every friend's trip using their own mode (car, two-wheeler, walk, bus or metro). "
     "Teal boxes are fair to everyone. Orange boxes leave someone with a long trip. Tap a box to see the times."),
    ("Snap to a real place",
     "The best box could be a flyover or a field, so we rank real places (cafes, restaurants, malls, parks, hills) "
     "the same way. Number 1 is the best spot."),
]


def render(c) -> None:
    meetup, me, members = load_meetup(c)
    trav = to_travellers(members)
    if meetup is None or me is None or len(trav) < 2:
        go("home", None)
        return
    sug = get_suggestion(trav, meetup)

    stepper("method", meetup, me)
    topbar("How we found it", "result", "Result")

    step = int(st.session_state.get("method_step", 1))
    step = max(1, min(5, step))
    title, body = STEPS[step - 1]

    st.html('<div style="display:flex;gap:6px;margin:4px 0 8px">' + "".join(
        f'<div style="flex:1;height:6px;border-radius:3px;background:{"#13201B" if i <= step else "#C9D0C8"}"></div>'
        for i in range(1, 6)) + "</div>")
    st.html(f'<div class="mp-sub">Step {step} of 5</div><div class="mp-big">{e(title)}</div>')

    maps.show(maps.method_map(sug, step), key=f"method_{step}_{len(trav)}", height=380)

    if step == 4:
        st.html('<div style="display:flex;height:12px;border-radius:6px;overflow:hidden;margin:2px 0 4px">'
                '<div style="flex:1;background:#0F766E"></div><div style="flex:1;background:#63B5A8"></div>'
                '<div style="flex:1;background:#CFE6DF"></div><div style="flex:1;background:#F6CBA7"></div>'
                '<div style="flex:1;background:#E58A57"></div></div>'
                '<div style="display:flex;justify-content:space-between" class="mp-sub"><span>Fairer for everyone</span>'
                '<span>A long trip for someone</span></div>')
    st.html(f'<div class="mp-note">{e(body)}</div>')

    best = sug.best
    if step == 1:
        stats_row(("Friends", str(len(trav)), False), ("Travel modes", str(len({t.mode for t in trav})), False),
                  ("Stops", str(sum(1 for t in trav if t.stop_kind != "none")), False))
    elif step == 2:
        stats_row(("Longest trip at the middle", minutes(sug.simple_middle_longest), False),
                  ("Friends", str(len(trav)), False), ("Method", "Average", False))
    elif step == 3:
        stats_row(("Spots to test", str(len(sug.cells)), False), ("Trips worked out", str(len(sug.cells) * len(trav)), False),
                  ("Real places", str(len(sug.ranked)), False))
    elif step == 4:
        cell = sug.cells[sug.best_cell]
        stats_row(("Simple middle", minutes(sug.simple_middle_longest), False),
                  ("Best box", minutes(cell.longest), True), ("Gain", minutes(max(0, sug.simple_middle_longest - cell.longest)), False))
    elif best:
        stats_row(("Best place", best.place.name, True), ("Longest trip", minutes(best.longest), False),
                  ("Gap", minutes(best.gap), False))
        rows = [{"#": r.rank, "Place": r.place.name, "Type": r.place.kind, "Longest": f"{r.longest:.0f} min",
                 "Gap": f"{r.gap:.0f} min"} for r in sug.ranked[:6]]
        st.dataframe(rows, hide_index=True, use_container_width=True)

    cols = st.columns(2)
    with cols[0]:
        if st.button("Back", disabled=step == 1, use_container_width=True, key="m_back"):
            st.session_state["method_step"] = step - 1
            st.rerun()
    with cols[1]:
        if step < 5:
            if st.button("Next step", type="primary", use_container_width=True, key="m_next"):
                st.session_state["method_step"] = step + 1
                st.rerun()
        elif st.button("Back to the result", type="primary", use_container_width=True, key="m_done"):
            go("result")
    _ = chip

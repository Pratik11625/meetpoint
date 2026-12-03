"""App state: shared objects, who is using this browser, and page navigation."""
from __future__ import annotations

import hashlib
import os
import uuid
from dataclasses import dataclass

import streamlit as st

from .. import security as sec
from ..directions import build_itinerary  # noqa: F401  (re-exported for pages)
from ..engine import Traveller
from ..metro import MetroNetwork, load_metro
from ..places import Place, load_places
from ..routing import OsrmRouter
from ..store import Store

# Features are switched on one at a time. Split costs, cancel / "I can't come" and the alert bell are on; the others are built but off until their turn.
# Turn more on with MEETPOINT_FEATURES=split,attendance,alerts,privacy,security
FEATURES = {f.strip() for f in os.environ.get("MEETPOINT_FEATURES", "split,attendance,alerts,privacy,security").split(",") if f.strip()}


def feature(name: str) -> bool:
    return name in FEATURES


PAGES = ("home", "create", "join", "lobby", "trip", "result", "method", "nearby", "vote", "directions", "group", "split")


@dataclass
class Ctx:
    store: Store
    places: tuple[Place, ...]
    metro: MetroNetwork
    router: OsrmRouter
    uid: str


@st.cache_resource
def _shared():
    return Store(), load_places(), load_metro(), OsrmRouter()


def hk(value) -> str:
    """A widget key part for an internal id. Streamlit puts widget keys in the page's HTML, so raw member or
    cost ids must never be used in a key: this gives a short per-session hash instead."""
    salt = st.session_state.setdefault("_key_salt", uuid.uuid4().hex)
    return hashlib.sha256((salt + str(value)).encode()).hexdigest()[:10]


def get_uid() -> str | None:
    """A private id for this browser, kept in its local storage so history survives refreshes.

    The id is only ever read from the browser's own storage (or created fresh). It cannot be set from the
    address bar, so nobody can pretend to be someone else by editing a link.
    """
    if "uid" in st.session_state:
        return st.session_state["uid"]
    # Test and development only: fix the id with MEETPOINT_DEV=1 and MEETPOINT_UID=...
    if os.environ.get("MEETPOINT_DEV") == "1" and os.environ.get("MEETPOINT_UID"):
        st.session_state["uid"] = str(os.environ["MEETPOINT_UID"])
        return st.session_state["uid"]
    if st.session_state.get("uid_skip"):
        st.session_state["uid"] = uuid.uuid4().hex
        return st.session_state["uid"]
    try:
        from streamlit_js_eval import streamlit_js_eval

        value = streamlit_js_eval(
            js_expressions=(
                "(function(){function r(){return (window.crypto&&crypto.randomUUID)?crypto.randomUUID():"
                "Array.from(crypto.getRandomValues(new Uint8Array(24))).map(function(x){return ('0'+x.toString(16)).slice(-2)}).join('');}"
                "try{var u=localStorage.getItem('mp_uid');if(!u){u=r();localStorage.setItem('mp_uid',u);}return u;}"
                "catch(e){return r();}})()"
            ),
            key="mp_uid_js",
        )
    except Exception:  # component missing: fall back to a per-session id
        value = uuid.uuid4().hex
    if value:
        # An odd-looking value (edited by hand, too short) is not trusted: use a fresh private id instead.
        st.session_state["uid"] = str(value) if sec.valid_uid(value) else uuid.uuid4().hex
        return st.session_state["uid"]
    return None


def ctx() -> Ctx:
    store, places, metro, router = _shared()
    return Ctx(store, places, metro, router, st.session_state["uid"])


# ---------------- navigation ----------------
def base_url() -> str:
    env = os.environ.get("MEETPOINT_BASE_URL")
    if env:
        return env.rstrip("/")
    try:
        url = st.context.url
        if url:
            return str(url).split("?")[0].rstrip("/")
    except Exception:
        pass
    return "http://localhost:8501"


def invite_link(code: str) -> str:
    return f"{base_url()}/?join={code}"


def init_router() -> None:
    """Decide the first page from the link the user opened."""
    if "page" in st.session_state:
        return
    q = st.query_params
    if q.get("join") and sec.valid_code(q.get("join")):
        st.session_state["page"] = "join"
        st.session_state["code"] = sec.normalize_code(q.get("join"))
    elif q.get("m") and sec.valid_code(q.get("m")) and q.get("p") in PAGES:
        st.session_state["page"] = q.get("p")
        st.session_state["code"] = sec.normalize_code(q.get("m"))
    else:
        st.session_state["page"] = "home"
        st.session_state["code"] = None


def go(page: str, code: str | None = ..., rerun: bool = True) -> None:  # type: ignore[assignment]
    """Move to another page. Keeps the meetup code in the address so a refresh stays put."""
    if code is not ...:
        st.session_state["code"] = code
    st.session_state["page"] = page
    c = st.session_state.get("code")
    try:
        if page in ("home", "create") or not c:
            st.query_params.clear()
        else:
            st.query_params.clear()
            st.query_params["m"] = c
            st.query_params["p"] = page
    except Exception:
        pass
    if rerun:
        st.rerun()


def current_code() -> str | None:
    return st.session_state.get("code")


def load_meetup(c: Ctx) -> tuple[dict | None, dict | None, list[dict]]:
    """(meetup, my member row, all members) for the open meetup."""
    code = current_code()
    if not code:
        return None, None, []
    meetup = c.store.get_meetup(code)
    if meetup is None:
        return None, None, []
    me = c.store.find_member(code, c.uid)
    return meetup, me, c.store.list_members(code)


def host_of(c: Ctx, meetup: dict, members: list[dict]) -> dict | None:
    """The host's member row (the person whose private id created the meetup)."""
    for m in members:
        if m["uid"] == meetup["host_uid"]:
            return m
    return members[0] if members else None


def is_host(meetup: dict, me: dict | None) -> bool:
    return bool(me) and me["uid"] == meetup["host_uid"]


def to_travellers(members: list[dict]) -> list[Traveller]:
    """Friends who are coming and have added where they start. Exact positions: used for the maths only."""
    out = []
    for m in members:
        if not m["ready"] or m["lat"] is None or (m.get("attend") or "going") != "going":
            continue
        out.append(
            Traveller(
                id=m["id"], name=m["name"], lat=m["lat"], lon=m["lon"], mode=m["mode"] or "car",
                stop_kind=m["stop_kind"] or "none", stop_lat=m["stop_lat"], stop_lon=m["stop_lon"],
                stop_label=m["stop_label"] or "", stop_mins=m["stop_mins"] or 0, color=m["color"],
                label=m["place_label"] or "",
            )
        )
    return out


def shows_exact(m: dict, me_id: str) -> bool:
    if not feature("privacy"):
        return True
    return m["id"] == me_id or bool(m.get("show_exact"))


def area_name(c: Ctx, m: dict) -> str:
    """The area a friend starts from, for friends who chose not to share an exact spot."""
    if m.get("area_label"):
        return m["area_label"]
    from ..places import nearest_area

    a = nearest_area(m["lat"], m["lon"], places=c.places) if m.get("lat") is not None else None
    return a.name if a else "Pune"


def view_travellers(c: Ctx, travellers: list[Traveller], members: list[dict], me_id: str) -> list[Traveller]:
    """What to DRAW and SHOW to this viewer. Friends who did not share an exact start appear as their area
    (position snapped to about 550 m, label replaced). The maths always uses the exact positions."""
    from dataclasses import replace

    if not feature("privacy"):
        return travellers
    by_id = {m["id"]: m for m in members}
    out = []
    for t in travellers:
        m = by_id.get(t.id)
        if m is None or shows_exact(m, me_id):
            out.append(t)
            continue
        out.append(replace(
            t, lat=sec.blur(t.lat), lon=sec.blur(t.lon), label=area_name(c, m),
            stop_lat=sec.blur(t.stop_lat) if t.stop_lat is not None else None,
            stop_lon=sec.blur(t.stop_lon) if t.stop_lon is not None else None,
            stop_label="a stop" if t.stop_kind != "none" else ""))
    return out

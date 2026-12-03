"""Meetpoint Pune: find a fair meeting place for friends. Run with:  streamlit run app.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import streamlit as st  # noqa: E402

st.set_page_config(page_title="Meetpoint Pune", page_icon="📍", layout="centered",
                   initial_sidebar_state="collapsed")

from meetpoint.ui import pages, state, theme  # noqa: E402

theme.inject()

uid = state.get_uid()
if not uid:
    st.html('<div class="mp-card"><div class="mp-title">Opening Meetpoint...</div>'
            '<div class="mp-sub">One moment.</div></div>')
    if st.button("Continue without saving my history"):
        st.session_state["uid_skip"] = True
        st.rerun()
    st.stop()

state.init_router()
ctx = state.ctx()

try:
    pages.render(st.session_state["page"], ctx)
except Exception as exc:  # let Streamlit's own control-flow exceptions through
    if type(exc).__module__.startswith("streamlit"):
        raise
    # Details go to a private log file, never to the screen, so nothing internal leaks to a visitor.
    import logging
    import os
    import traceback
    import uuid

    ref = uuid.uuid4().hex[:8]
    try:
        log_dir = Path(__file__).resolve().parent / "data"
        log_dir.mkdir(exist_ok=True)
        log_file = log_dir / "errors.log"
        if log_file.exists() and log_file.stat().st_size > 1_000_000:      # never let a flood of errors fill the disk
            log_file.replace(log_dir / "errors.old.log")
        with open(log_file, "a", encoding="utf-8") as fh:
            fh.write(f"--- {ref}\n{traceback.format_exc()[-4000:]}\n")
        os.chmod(log_file, 0o600)
    except OSError:
        logging.exception("could not write error log")
    st.error(f"Something went wrong on this screen. Your meetup is safe. Reference: {ref}")
    if st.button("Go to home"):
        state.go("home", None)

"""Look and feel: one stylesheet, injected once per page."""
import streamlit as st

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Space+Grotesk:wght@500;600;700&display=swap');
:root{--ink:#13201B;--muted:#4E5D56;--line:#DDE2DC;--soft:#EEF1EC;--accent:#C2410C;--bg:#F5F6F2;--ok:#0B4F49;--okbg:#DDF1EE;--warnbg:#FBE6D8;--warn:#7A2A0A}
html,body,.stApp{font-family:'Inter',system-ui,-apple-system,'Segoe UI',sans-serif}
.stApp :where(p,span,div,label,button,input,textarea,li,a,td,th,summary):not([data-testid="stIconMaterial"]):not(.material-icons){font-family:'Inter',system-ui,-apple-system,'Segoe UI',sans-serif}
[data-testid="stIconMaterial"]{font-family:'Material Symbols Rounded'!important}
.block-container{max-width:640px;padding:1rem 1rem 5rem}
header[data-testid="stHeader"]{background:transparent;height:2.2rem}
#MainMenu,footer,[data-testid="stToolbar"],[data-testid="stDecoration"]{visibility:hidden;height:0}
h1,h2,h3{font-family:'Space Grotesk','Inter',sans-serif;letter-spacing:-0.01em;color:var(--ink)}
h1{font-size:1.8rem!important;line-height:1.15!important;padding-top:.2rem!important}
h2{font-size:1.25rem!important;line-height:1.2!important;padding-top:.6rem!important}
h3{font-size:1.05rem!important}
p,li,label,[data-testid="stMarkdownContainer"]{font-size:.95rem}
[data-testid="stCaptionContainer"]{color:var(--muted)}

/* buttons */
.stButton>button,.stLinkButton>a,.stDownloadButton>button,.stFormSubmitButton>button{border-radius:999px;min-height:48px;font-weight:600;border:1px solid #C9D0C8}
.stButton>button[kind="primary"],.stFormSubmitButton>button[kind="primary"],.stLinkButton>a[kind="primary"]{background:var(--ink);color:#fff;border-color:var(--ink)}
.stButton>button:disabled{background:#E4E8E2;color:#6B7871;border-color:#E4E8E2}
.stButton>button p{font-weight:600}

/* inputs */
[data-baseweb="input"],[data-baseweb="select"]>div,[data-baseweb="textarea"]{border-radius:14px!important}
[data-testid="stTextInput"] input{min-height:46px;font-size:1rem}

/* cards */
.mp-card{background:#fff;border:1px solid var(--line);border-radius:18px;padding:14px 16px;margin:0 0 10px}
.mp-card.sel{border:2px solid var(--ink)}
.mp-dark{background:var(--ink);color:#fff;border-radius:22px;padding:18px;margin:0 0 12px}
.mp-dark a{color:#fff}
.mp-dark .mp-sub{color:#D5DDD7}
.mp-sub{color:var(--muted);font-size:.85rem}
.mp-row{display:flex;align-items:center;gap:12px}
.mp-grow{flex:1;min-width:0}
.mp-title{font-weight:600;font-size:1rem;line-height:1.25}
.mp-big{font-family:'Space Grotesk',sans-serif;font-weight:600;font-size:1.35rem;line-height:1.15}
.mp-avatar{display:inline-flex;align-items:center;justify-content:center;border-radius:50%;color:#fff;font-family:'Space Grotesk',sans-serif;font-weight:700;flex:none;border:2px solid #fff;box-sizing:border-box}
.mp-chip{display:inline-flex;align-items:center;gap:5px;min-height:26px;padding:2px 10px;border-radius:13px;background:var(--soft);font-size:.75rem;font-weight:600;color:var(--ink);white-space:nowrap}
.mp-chip.ok{background:var(--okbg);color:var(--ok)}
.mp-chip.warn{background:var(--warnbg);color:var(--warn)}
.mp-chip.dark{background:var(--ink);color:#fff}
.mp-chip.accent{background:var(--accent);color:#fff}
.mp-chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
.mp-stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:8px 0 12px}
.mp-stat{background:#fff;border:1px solid var(--line);border-radius:14px;padding:10px 12px}
.mp-stat.dark{background:var(--ink);color:#fff;border-color:var(--ink)}
.mp-stat .k{font-size:.75rem;color:var(--muted)}
.mp-stat.dark .k{color:#D5DDD7}
.mp-stat .v{font-family:'Space Grotesk',sans-serif;font-weight:600;font-size:1.2rem;margin-top:2px}
.mp-bar{height:8px;border-radius:4px;background:var(--soft);overflow:hidden;margin-top:8px}
.mp-bar>div{height:100%;background:var(--ink);border-radius:4px}
.mp-note{background:var(--soft);border-radius:14px;padding:12px 14px;font-size:.85rem;line-height:1.5;margin:8px 0}
.mp-warn{background:var(--warnbg);color:var(--warn)}

/* timeline */
.mp-steps{background:#fff;border:1px solid var(--line);border-radius:18px;padding:16px 16px 4px}
.mp-step{position:relative;display:flex;gap:12px;padding-bottom:16px}
.mp-step:not(:last-child):before{content:"";position:absolute;left:13px;top:30px;bottom:2px;width:2px;background:#C9D0C8}
.mp-bubble{flex:none;width:28px;height:28px;border-radius:50%;background:var(--ink);color:#fff;display:flex;align-items:center;justify-content:center;font-size:.8rem;font-weight:700;box-sizing:border-box}
.mp-bubble.end{background:var(--accent)}
.mp-bubble.stop{background:#fff;color:var(--ink);border:2px dashed #BE185D}
.mp-bubble.start{background:#fff;color:var(--ink);border:2px solid var(--ink)}

/* stepper: keep five buttons on one line, even on phones */
.st-key-stepper [data-testid="stHorizontalBlock"]{flex-wrap:nowrap!important;gap:.3rem!important}
.st-key-stepper [data-testid="stColumn"]{min-width:0!important}
.st-key-stepper .stButton>button{min-height:38px;padding:0 4px;font-size:.78rem;border-radius:12px}
.st-key-stepper .stButton>button p{font-size:.78rem}

/* top bar: back button on the left, screen name on the right, one line */
.st-key-topbar [data-testid="stHorizontalBlock"]{flex-wrap:nowrap!important;gap:.5rem!important}
.st-key-topbar [data-testid="stColumn"]{min-width:0!important}
.st-key-topbar .stButton>button{min-height:38px;border-radius:12px;padding:0 10px}

/* keep small action rows on one line on phones */
.st-key-yesno [data-testid="stHorizontalBlock"]{flex-wrap:nowrap!important;gap:.4rem!important}
.st-key-yesno [data-testid="stColumn"]{min-width:0!important}


/* alerts: high alert (red), sorry note (amber), back again (green) */
.mp-alert{border-radius:16px;padding:12px 14px;margin:8px 0 4px;border:2px solid #B91C1C;background:#FEF2F2;color:#7F1D1D}
.mp-alert.sorry{border-color:#B45309;background:#FFFBEB;color:#78350F}
.mp-alert.back{border-color:#0F766E;background:#ECFDF5;color:#065F46}
.mp-alert .h{font-weight:700;font-size:.74rem;letter-spacing:.06em;text-transform:uppercase}
.mp-alert .m{font-size:1rem;font-weight:600;margin-top:2px;overflow-wrap:anywhere}
.mp-alert .t{font-size:.78rem;opacity:.85;margin-top:2px}
[class*="st-key-alertrow_"] [data-testid="stHorizontalBlock"]{flex-wrap:nowrap!important;gap:.4rem!important}
[class*="st-key-alertrow_"] [data-testid="stColumn"]{min-width:0!important}
.mp-money{font-variant-numeric:tabular-nums}

[data-testid="stTabs"] button{font-weight:600}
[data-testid="stExpander"]{border-radius:16px;border-color:var(--line);background:#fff}
iframe{border-radius:16px}
@media (max-width:480px){.block-container{padding-left:.8rem;padding-right:.8rem}}
</style>
"""


def inject() -> None:
    st.html(CSS)

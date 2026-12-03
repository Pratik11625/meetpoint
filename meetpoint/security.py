"""Small safety helpers shared by the store and the screens.

Everything a person types goes through clean_text() before it is saved. Output is escaped again when it
is shown, so a bad value has to get past two layers.
"""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata

# Characters that hide or reorder text (zero width, bidi overrides) plus plain control characters.
_HIDDEN = re.compile("[\\x00-\\x1f\\x7f\\u200b-\\u200f\\u202a-\\u202e\\u2060-\\u2069\\ufeff]")
_UID = re.compile(r"^[A-Za-z0-9_\-]{16,64}$")
_CODE = re.compile(r"^[A-Z2-9]{6,8}$")
_ID = re.compile(r"^[A-Za-z0-9_\-.:]{1,64}$")

# Maharashtra with a margin. The app covers Pune today and Maharashtra for the map.
LAT_RANGE = (15.4, 22.2)
LON_RANGE = (72.5, 81.1)

MAX_NAME = 30
MAX_TITLE = 40
MAX_GROUP = 30
MAX_LABEL = 80
MAX_REASON = 140
MAX_EXPENSE_TITLE = 60
MAX_AMOUNT_PAISE = 10_000_000  # Rs 1,00,000


def clean_text(value, max_len: int, default: str = "") -> str:
    """Trim, drop hidden characters and angle brackets, collapse spaces, cap the length."""
    text = unicodedata.normalize("NFC", str(value if value is not None else ""))
    text = _HIDDEN.sub("", text).replace("<", "").replace(">", "")
    text = " ".join(text.split())
    return text[:max_len].strip() or default


def uid_hash(uid: str) -> str:
    """The database never stores the browser's private id, only this one-way hash of it."""
    uid = str(uid)
    if uid.startswith("h:"):
        return uid
    return "h:" + hashlib.sha256(("meetpoint:" + uid).encode()).hexdigest()[:48]


def valid_uid(uid) -> bool:
    return bool(uid) and bool(_UID.match(str(uid)))


def normalize_code(code) -> str:
    return str(code or "").strip().upper()


def valid_code(code) -> bool:
    return bool(_CODE.match(normalize_code(code)))


def valid_id(value) -> bool:
    return bool(_ID.match(str(value or "")))


def check_point(lat, lon) -> tuple[float, float]:
    """Return (lat, lon) as floats, or raise ValueError if the point is not usable."""
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        raise ValueError("That location is not valid.") from None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise ValueError("That location is not valid.")
    if not (LAT_RANGE[0] <= lat <= LAT_RANGE[1] and LON_RANGE[0] <= lon <= LON_RANGE[1]):
        raise ValueError("That location is outside Maharashtra. Meetpoint covers Maharashtra for now.")
    return lat, lon


def blur(value: float, step: float = 0.005) -> float:
    """Snap a coordinate to a grid of about 550 m, so friends see the area and not the doorstep."""
    return round(round(value / step) * step, 5)

"""Shared storage for meetups, friends, votes, costs and alerts (SQLite).

Every browser that opens the app talks to the same database file, so a friend who opens the invite link
joins the same meetup as the host. For a real launch swap this for a hosted database (the methods are
the API).

Safety rules built in here, not left to the screens:
  * the browser's private id is stored only as a one-way hash;
  * every change names the member who makes it and is checked (member of that meetup, host-only actions,
    only real candidates can be voted for, only while voting is open);
  * every text and coordinate is cleaned and range-checked, and counts are capped;
  * a daily backup is taken before anything is changed, and changes to the table layout only ADD columns,
    so existing data is never dropped.
"""
from __future__ import annotations

import os
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from . import security as sec
from .modes import MODE_ORDER
from .split import to_paise
from .voting import VoteStatus, decide

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "meetpoint.db"
COLORS = ["#1D4ED8", "#BE185D", "#0F766E", "#7E22CE", "#C2410C", "#4D7C0F", "#0369A1", "#A16207"]
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O/1/I/L
CODE_LENGTH = 8  # older 6 letter codes keep working

MAX_MEMBERS = 12
MAX_CANDIDATES = 12
MAX_EXPENSES = 100
MEETUPS_PER_HOUR = 10
_MEETUP_EDITABLE = {"title", "group_name", "objective", "plan", "rush", "when_text"}
MEETUPS_GLOBAL_PER_HOUR = 600   # one id per browser is easy to fake, so the whole app has a ceiling too
ALERTS_PER_HOUR = 3
SORRY_PER_HOUR = 6
LOOKUP_FAILS_PER_10MIN = 15
LOOKUP_FAILS_GLOBAL_PER_10MIN = 300
ALERT_MAX_AGE = 24 * 3600

OBJECTIVE_KEYS = {"fair", "equal", "total"}
PLAN_KEYS = {"any", "indoor", "outdoor"}
STOP_KINDS = {"none", "way", "from"}
ALERT_KINDS = {"important", "sorry", "back", "cancel", "pay"}
SPLIT_CHOICES = ("split", "treat")
REMINDERS_PER_HOUR = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS meetups (
  code TEXT PRIMARY KEY, title TEXT, group_name TEXT, host_uid TEXT, when_text TEXT,
  objective TEXT, rush INTEGER, plan TEXT, status TEXT, proposal_id TEXT, chosen_id TEXT,
  created_at REAL
);
CREATE TABLE IF NOT EXISTS members (
  id TEXT PRIMARY KEY, code TEXT, uid TEXT, name TEXT, color TEXT, joined_at REAL,
  lat REAL, lon REAL, place_label TEXT, mode TEXT DEFAULT 'car',
  stop_kind TEXT DEFAULT 'none', stop_lat REAL, stop_lon REAL, stop_label TEXT, stop_mins INTEGER DEFAULT 0,
  ready INTEGER DEFAULT 0, trip_status TEXT DEFAULT 'waiting', status_at REAL
);
CREATE TABLE IF NOT EXISTS candidates (
  code TEXT, venue_id TEXT, suggested_by TEXT, created_at REAL, PRIMARY KEY (code, venue_id)
);
CREATE TABLE IF NOT EXISTS votes (
  code TEXT, member_id TEXT, venue_id TEXT, created_at REAL, PRIMARY KEY (code, member_id)
);
CREATE TABLE IF NOT EXISTS trip_log (
  code TEXT, member_id TEXT, name TEXT, minutes REAL, created_at REAL, PRIMARY KEY (code, member_id)
);
CREATE TABLE IF NOT EXISTS expenses (
  id TEXT PRIMARY KEY, code TEXT, title TEXT, kind TEXT, amount_paise INTEGER, paid_by TEXT,
  share_with TEXT, created_by TEXT, created_at REAL, deleted INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT, member_id TEXT, kind TEXT, message TEXT, created_at REAL
);
CREATE TABLE IF NOT EXISTS alert_acks (
  alert_id INTEGER, member_id TEXT, created_at REAL, PRIMARY KEY (alert_id, member_id)
);
CREATE TABLE IF NOT EXISTS attempts (kind TEXT, key TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS photo_marks (
  code TEXT, member_id TEXT, skipped INTEGER DEFAULT 0, created_at REAL, PRIMARY KEY (code, member_id)
);
CREATE TABLE IF NOT EXISTS split_votes (
  code TEXT, member_id TEXT, choice TEXT, created_at REAL, PRIMARY KEY (code, member_id)
);
CREATE TABLE IF NOT EXISTS split_state (
  code TEXT PRIMARY KEY, mode TEXT, treater TEXT, decided_at REAL
);
CREATE TABLE IF NOT EXISTS receipts (
  expense_id TEXT, member_id TEXT, created_at REAL, PRIMARY KEY (expense_id, member_id)
);
CREATE INDEX IF NOT EXISTS idx_members_code ON members(code);
CREATE INDEX IF NOT EXISTS idx_members_uid ON members(uid);
CREATE INDEX IF NOT EXISTS idx_expenses_code ON expenses(code);
CREATE INDEX IF NOT EXISTS idx_alerts_code ON alerts(code);
CREATE INDEX IF NOT EXISTS idx_attempts ON attempts(kind, key, ts);
"""

# Columns added after the first release. They are only ever added, never removed.
ADDED_COLUMNS = [
    ("members", "attend", "TEXT DEFAULT 'going'"),
    ("members", "absence_reason", "TEXT DEFAULT ''"),
    ("members", "absence_at", "REAL"),
    ("members", "show_exact", "INTEGER DEFAULT 0"),
    ("members", "area_label", "TEXT DEFAULT ''"),
    ("meetups", "locked", "INTEGER DEFAULT 0"),
    ("meetups", "cancel_reason", "TEXT DEFAULT ''"),
    ("alerts", "to_ids", "TEXT DEFAULT ''"),
    ("meetups", "proposal_members", "TEXT DEFAULT ''"),
]


class MeetupClosed(Exception):
    """The meetup already started voting (or was cancelled), so new friends can no longer join."""


class InviteLocked(Exception):
    """The host locked the invite link."""


class PermissionDenied(Exception):
    """This person is not allowed to do that."""


class LimitReached(Exception):
    """A size or rate limit was hit. The message is safe to show to the person."""


class Store:
    def __init__(self, path: str | os.PathLike | None = None):
        self.path = str(path or os.environ.get("MEETPOINT_DB") or DEFAULT_DB)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._start_up()
        self._lock_down_files()

    def _lock_down_files(self) -> None:
        """Only the account running the app may read the data: it holds friends' locations."""
        try:
            os.chmod(self.path, 0o600)
            for extra in (self.path + "-wal", self.path + "-shm"):
                if os.path.exists(extra):
                    os.chmod(extra, 0o600)
            folder = Path(self.path).parent / "backups"
            if folder.exists():
                os.chmod(folder, 0o700)
                for f in folder.glob("*.db"):
                    os.chmod(f, 0o600)
        except OSError:
            pass  # a read-only or foreign file system: nothing more we can do here

    # ---- start up: backup, layout, migration -------------------------------
    def _start_up(self) -> None:
        existed = Path(self.path).exists() and Path(self.path).stat().st_size > 0
        needs_change = existed and self._needs_migration()
        if existed:
            self._backup(tag="premigrate" if needs_change else "daily")
        with self._tx() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
        with self._tx(write=True) as c:
            for table, col, ddl in ADDED_COLUMNS:
                have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
                if col not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
            # Older rows stored the browser id as it was. Replace it with its hash, keeping the person the same.
            for table, col in (("members", "uid"), ("meetups", "host_uid")):
                for row in c.execute(f"SELECT rowid, {col} FROM {table} WHERE {col} IS NOT NULL "
                                     f"AND {col} NOT LIKE 'h:%' AND {col} NOT LIKE 'gone:%'").fetchall():
                    c.execute(f"UPDATE {table} SET {col}=? WHERE rowid=?", (sec.uid_hash(row[1]), row[0]))
            c.execute("UPDATE members SET attend='going' WHERE attend IS NULL OR attend=''")
            c.execute("UPDATE members SET show_exact=0 WHERE show_exact IS NULL")
        days = int(os.environ.get("MEETPOINT_RETENTION_DAYS", "0") or 0)
        if days > 0:
            self.purge_old(days)

    def _needs_migration(self) -> bool:
        try:
            conn = sqlite3.connect(self.path, timeout=15)
            try:
                have = {r[1] for r in conn.execute("PRAGMA table_info(members)")}
                if have and "attend" not in have:
                    return True
                row = conn.execute("SELECT 1 FROM members WHERE uid NOT LIKE 'h:%' AND uid NOT LIKE 'gone:%' LIMIT 1"
                                   ).fetchone() if have else None
                return row is not None
            finally:
                conn.close()
        except sqlite3.Error:
            return False

    def _backup(self, tag: str = "daily", keep: int = 7) -> Path | None:
        """Copy the database with SQLite's own backup call (safe while the app is running)."""
        src_path = Path(self.path)
        folder = src_path.parent / "backups"
        stamp = time.strftime("%Y%m%d")
        name = folder / (f"{src_path.stem}-{stamp}.db" if tag == "daily"
                         else f"{src_path.stem}-{tag}-{time.strftime('%Y%m%d-%H%M%S')}.db")
        if tag == "daily" and name.exists():
            return None
        try:
            folder.mkdir(parents=True, exist_ok=True)
            src = sqlite3.connect(self.path, timeout=15)
            dst = sqlite3.connect(str(name))
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
            try:
                os.chmod(folder, 0o700)
                os.chmod(name, 0o600)       # a copy of the data must be as private as the data
            except OSError:
                pass
            for old in sorted(folder.glob(f"{src_path.stem}-2*.db"))[:-keep]:
                old.unlink(missing_ok=True)
            return name
        except (sqlite3.Error, OSError):
            return None  # a failed backup must never stop the app

    def backup_now(self) -> Path | None:
        return self._backup(tag="manual")

    def integrity_ok(self) -> bool:
        with self._tx() as c:
            return c.execute("PRAGMA quick_check").fetchone()[0] == "ok"

    @contextmanager
    def _tx(self, write: bool = False):
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=15000")
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            if write:
                conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    # ---- checks used by every change ---------------------------------------
    @staticmethod
    def _hit(conn, kind: str, key: str, limit: int, window: float) -> bool:
        """Count one use of a limited action. False when the limit is already reached."""
        now = time.time()
        conn.execute("DELETE FROM attempts WHERE ts<?", (now - 7200,))
        n = conn.execute("SELECT COUNT(*) FROM attempts WHERE kind=? AND key=? AND ts>?",
                         (kind, key, now - window)).fetchone()[0]
        if n >= limit:
            return False
        conn.execute("INSERT INTO attempts (kind,key,ts) VALUES (?,?,?)", (kind, key, now))
        return True

    @staticmethod
    def _member(conn, code: str, member_id: str):
        row = conn.execute("SELECT * FROM members WHERE id=? AND code=?", (str(member_id), code)).fetchone()
        if row is None or row["attend"] == "removed":
            raise PermissionDenied("You are not part of this meetup.")
        return row

    @staticmethod
    def _meetup(conn, code: str):
        row = conn.execute("SELECT * FROM meetups WHERE code=?", (code,)).fetchone()
        if row is None:
            raise KeyError(code)
        return row

    @staticmethod
    def _require_host(meetup, member) -> None:
        if meetup["host_uid"] != member["uid"]:
            raise PermissionDenied("Only the host can do that.")

    # ---- meetups ------------------------------------------------------
    def _new_code(self, conn) -> str:
        for _ in range(50):
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
            if not conn.execute("SELECT 1 FROM meetups WHERE code=?", (code,)).fetchone():
                return code
        raise RuntimeError("Could not make a unique code")

    def create_meetup(self, title: str, host_name: str, uid: str, group_name: str = "", when_text: str = "",
                      objective: str = "fair", rush: bool = False, plan: str = "any") -> tuple[str, dict]:
        h = sec.uid_hash(uid)
        when = str(when_text or "")
        if len(when) != 16 or when[4] != "-" or when[10] != " " or when[13] != ":":
            when = ""
        with self._tx(write=True) as c:
            if not self._hit(c, "create", h, MEETUPS_PER_HOUR, 3600):
                raise LimitReached("You have created many meetups in the last hour. Please try again later.")
            if not self._hit(c, "create", "*", MEETUPS_GLOBAL_PER_HOUR, 3600):
                raise LimitReached("Meetpoint is very busy right now. Please try again in a few minutes.")
            code = self._new_code(c)
            c.execute(
                "INSERT INTO meetups (code,title,group_name,host_uid,when_text,objective,rush,plan,status,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (code, sec.clean_text(title, sec.MAX_TITLE, "Meetup"), sec.clean_text(group_name, sec.MAX_GROUP),
                 h, when, objective if objective in OBJECTIVE_KEYS else "fair", int(bool(rush)),
                 plan if plan in PLAN_KEYS else "any", "open", time.time()),
            )
        return code, self.join(code, host_name, uid)

    def get_meetup(self, code: str) -> dict | None:
        with self._tx() as c:
            row = c.execute("SELECT * FROM meetups WHERE code=?", (sec.normalize_code(code),)).fetchone()
        return dict(row) if row else None

    def lookup_code(self, code: str, uid: str) -> dict | None:
        """Find a meetup by a code someone typed. Wrong guesses are counted, so codes cannot be brute forced."""
        code = sec.normalize_code(code)
        h = sec.uid_hash(uid)
        with self._tx(write=True) as c:
            now = time.time()
            mine = c.execute("SELECT COUNT(*) FROM attempts WHERE kind='lookup_fail' AND key=? AND ts>?",
                             (h, now - 600)).fetchone()[0]
            allf = c.execute("SELECT COUNT(*) FROM attempts WHERE kind='lookup_fail' AND key='*' AND ts>?",
                             (now - 600,)).fetchone()[0]
            if mine >= LOOKUP_FAILS_PER_10MIN or allf >= LOOKUP_FAILS_GLOBAL_PER_10MIN:
                raise LimitReached("Too many wrong codes. Please wait a few minutes and try again.")
            row = c.execute("SELECT * FROM meetups WHERE code=?", (code,)).fetchone() if sec.valid_code(code) else None
            if row is None:
                c.execute("INSERT INTO attempts (kind,key,ts) VALUES ('lookup_fail',?,?)", (h, now))
                c.execute("INSERT INTO attempts (kind,key,ts) VALUES ('lookup_fail','*',?)", (now,))
                return None
        return dict(row)

    def update_meetup(self, code: str, by_member_id: str, **fields) -> None:
        clean: dict = {}
        if "title" in fields:
            clean["title"] = sec.clean_text(fields["title"], sec.MAX_TITLE, "Meetup")
        if "group_name" in fields:
            clean["group_name"] = sec.clean_text(fields["group_name"], sec.MAX_GROUP)
        if fields.get("objective") in OBJECTIVE_KEYS:
            clean["objective"] = fields["objective"]
        if fields.get("plan") in PLAN_KEYS:
            clean["plan"] = fields["plan"]
        if "rush" in fields:
            clean["rush"] = int(bool(fields["rush"]))
        if "when_text" in fields:
            clean["when_text"] = sec.clean_text(fields["when_text"], 16)
        if not clean:
            return
        with self._tx(write=True) as c:
            meetup = self._meetup(c, code)
            self._require_host(meetup, self._member(c, code, by_member_id))
            assert set(clean) <= _MEETUP_EDITABLE
            sets = ", ".join(f"{k}=?" for k in clean)  # keys are checked against the fixed list, never from input
            c.execute(f"UPDATE meetups SET {sets} WHERE code=?", (*clean.values(), code))

    def set_locked(self, code: str, by_member_id: str, locked: bool) -> None:
        with self._tx(write=True) as c:
            self._require_host(self._meetup(c, code), self._member(c, code, by_member_id))
            c.execute("UPDATE meetups SET locked=? WHERE code=?", (int(bool(locked)), code))

    def cancel_meetup(self, code: str, by_member_id: str, reason: str) -> None:
        reason = sec.clean_text(reason, sec.MAX_REASON)
        if not reason:
            raise ValueError("Please add a short reason so friends know why.")
        with self._tx(write=True) as c:
            member = self._member(c, code, by_member_id)
            self._require_host(self._meetup(c, code), member)
            c.execute("UPDATE meetups SET status='cancelled', cancel_reason=? WHERE code=?", (reason, code))
            c.execute("INSERT INTO alerts (code,member_id,kind,message,created_at) VALUES (?,?,?,?,?)",
                      (code, member["id"], "cancel", reason, time.time()))

    # ---- members ------------------------------------------------------
    def find_member(self, code: str, uid: str) -> dict | None:
        with self._tx() as c:
            row = c.execute("SELECT * FROM members WHERE code=? AND uid=? AND attend!='removed'",
                            (sec.normalize_code(code), sec.uid_hash(uid))).fetchone()
        return dict(row) if row else None

    def get_member(self, member_id: str) -> dict | None:
        with self._tx() as c:
            row = c.execute("SELECT * FROM members WHERE id=?", (str(member_id),)).fetchone()
        return dict(row) if row else None

    def list_members(self, code: str, include_removed: bool = False) -> list[dict]:
        sql = "SELECT * FROM members WHERE code=?" + ("" if include_removed else " AND attend!='removed'")
        with self._tx() as c:
            rows = c.execute(sql + " ORDER BY joined_at, id", (code,)).fetchall()
        return [dict(r) for r in rows]

    def host_member(self, code: str) -> dict | None:
        with self._tx() as c:
            row = c.execute("SELECT m.* FROM members m JOIN meetups t ON t.code=m.code AND t.host_uid=m.uid "
                            "WHERE m.code=?", (code,)).fetchone()
        return dict(row) if row else None

    def join(self, code: str, name: str, uid: str) -> dict:
        code = sec.normalize_code(code)
        h = sec.uid_hash(uid)
        name = sec.clean_text(name, sec.MAX_NAME)
        with self._tx(write=True) as c:
            meetup = c.execute("SELECT * FROM meetups WHERE code=?", (code,)).fetchone()
            if meetup is None:
                raise KeyError(code)
            existing = c.execute("SELECT * FROM members WHERE code=? AND uid=?", (code, h)).fetchone()
            if existing:
                if existing["attend"] == "removed":
                    raise PermissionDenied("The host removed you from this meetup.")
                if name and name != existing["name"]:
                    c.execute("UPDATE members SET name=? WHERE id=?", (name, existing["id"]))
                    existing = c.execute("SELECT * FROM members WHERE id=?", (existing["id"],)).fetchone()
                return dict(existing)
            if meetup["status"] == "cancelled":
                raise MeetupClosed(code)
            if meetup["locked"]:
                raise InviteLocked(code)
            if meetup["status"] not in ("open", "voting"):
                raise MeetupClosed(code)   # confirmed: the host can reopen planning to add a friend
            n = c.execute("SELECT COUNT(*) FROM members WHERE code=? AND attend!='removed'", (code,)).fetchone()[0]
            if n >= MAX_MEMBERS:
                raise LimitReached(f"This meetup is full ({MAX_MEMBERS} friends).")
            member_id = uuid.uuid4().hex[:12]
            c.execute(
                "INSERT INTO members (id,code,uid,name,color,joined_at,attend,show_exact) VALUES (?,?,?,?,?,?,?,?)",
                (member_id, code, h, name or "Friend", COLORS[n % len(COLORS)], time.time(), "going", 0),
            )
            row = c.execute("SELECT * FROM members WHERE id=?", (member_id,)).fetchone()
        return dict(row)

    def remove_member(self, code: str, by_member_id: str, target_member_id: str) -> None:
        """The host removes a friend. The row is kept (marked removed) so costs and history stay intact."""
        with self._tx(write=True) as c:
            host = self._member(c, code, by_member_id)
            self._require_host(self._meetup(c, code), host)
            target = self._member(c, code, target_member_id)
            if target["id"] == host["id"]:
                raise PermissionDenied("The host cannot be removed.")
            c.execute("UPDATE members SET attend='removed', ready=0 WHERE id=?", (target["id"],))
            c.execute("DELETE FROM votes WHERE code=? AND member_id=?", (code, target["id"]))
            c.execute("DELETE FROM trip_log WHERE code=? AND member_id=?", (code, target["id"]))

    def save_trip(self, member_id: str, lat: float, lon: float, label: str, mode: str,
                  stop_kind: str = "none", stop_lat: float | None = None, stop_lon: float | None = None,
                  stop_label: str = "", stop_mins: int = 0, show_exact: bool = False,
                  area_label: str = "") -> None:
        lat, lon = sec.check_point(lat, lon)
        if mode not in MODE_ORDER:
            raise ValueError("Please choose how you will travel.")
        if stop_kind not in STOP_KINDS:
            raise ValueError("Please choose a valid stop.")
        if stop_kind == "none":
            stop_lat = stop_lon = None
            stop_label, stop_mins = "", 0
        else:
            stop_lat, stop_lon = sec.check_point(stop_lat, stop_lon)
            stop_mins = max(0, min(240, int(stop_mins or 0)))
        with self._tx(write=True) as c:
            row = c.execute("SELECT id, attend FROM members WHERE id=?", (str(member_id),)).fetchone()
            if row is None or row["attend"] == "removed":
                raise PermissionDenied("You are not part of this meetup.")
            c.execute(
                "UPDATE members SET lat=?, lon=?, place_label=?, mode=?, stop_kind=?, stop_lat=?, stop_lon=?,"
                " stop_label=?, stop_mins=?, ready=1, show_exact=?, area_label=? WHERE id=?",
                (lat, lon, sec.clean_text(label, sec.MAX_LABEL, "My start"), mode, stop_kind, stop_lat, stop_lon,
                 sec.clean_text(stop_label, sec.MAX_LABEL), stop_mins, int(bool(show_exact)),
                 sec.clean_text(area_label, sec.MAX_LABEL), str(member_id)),
            )

    def set_trip_status(self, member_id: str, status: str) -> None:
        if status not in ("waiting", "left", "arrived"):
            raise ValueError(status)
        with self._tx(write=True) as c:
            row = c.execute("SELECT attend FROM members WHERE id=?", (str(member_id),)).fetchone()
            if row is None or row["attend"] != "going":
                raise PermissionDenied("You are not part of this meetup.")
            c.execute("UPDATE members SET trip_status=?, status_at=? WHERE id=?", (status, time.time(), str(member_id)))

    def set_attendance(self, member_id: str, going: bool, reason: str = "") -> None:
        """A friend says they cannot come (with a short sorry note), or that they can after all."""
        reason = sec.clean_text(reason, sec.MAX_REASON)
        with self._tx(write=True) as c:
            row = c.execute("SELECT * FROM members WHERE id=?", (str(member_id),)).fetchone()
            if row is None or row["attend"] == "removed":
                raise PermissionDenied("You are not part of this meetup.")
            code = row["code"]
            meetup = self._meetup(c, code)
            if meetup["status"] == "cancelled":
                raise MeetupClosed(code)
            if not going:
                if meetup["host_uid"] == row["uid"]:
                    raise PermissionDenied("As the host you can cancel the meetup instead.")
                if not reason:
                    raise ValueError("Please add a short reason so friends know why.")
                if not self._hit(c, "sorry", row["id"], SORRY_PER_HOUR, 3600):
                    raise LimitReached("You changed this a few times already. Please try again in a while.")
                c.execute("UPDATE members SET attend='not_coming', absence_reason=?, absence_at=? WHERE id=?",
                          (reason, time.time(), row["id"]))
                c.execute("DELETE FROM votes WHERE code=? AND member_id=?", (code, row["id"]))
                c.execute("DELETE FROM trip_log WHERE code=? AND member_id=?", (code, row["id"]))
                c.execute("INSERT INTO alerts (code,member_id,kind,message,created_at) VALUES (?,?,?,?,?)",
                          (code, row["id"], "sorry", reason, time.time()))
            elif row["attend"] == "not_coming":
                if not self._hit(c, "sorry", row["id"], SORRY_PER_HOUR, 3600):
                    raise LimitReached("You changed this a few times already. Please try again in a while.")
                c.execute("UPDATE members SET attend='going', absence_reason='', absence_at=NULL WHERE id=?",
                          (row["id"],))
                c.execute("INSERT INTO alerts (code,member_id,kind,message,created_at) VALUES (?,?,?,?,?)",
                          (code, row["id"], "back", "I can come after all.", time.time()))

    # ---- proposal, candidates and votes -------------------------------
    def start_voting(self, code: str, proposal_id: str, by_member_id: str) -> bool:
        if not sec.valid_id(proposal_id):
            raise ValueError("That place is not valid.")
        with self._tx(write=True) as c:
            meetup = self._meetup(c, code)
            self._member(c, code, by_member_id)
            if meetup["status"] != "open":
                return False  # someone else already started voting. Never wipe their votes.
            snap = ",".join(sorted(r["id"] for r in c.execute(
                "SELECT id FROM members WHERE code=? AND ready=1 AND attend='going'", (code,))))
            c.execute("UPDATE meetups SET status='voting', proposal_id=?, chosen_id=NULL, proposal_members=? WHERE code=?",
                      (proposal_id, snap, code))
            c.execute("DELETE FROM candidates WHERE code=?", (code,))
            c.execute("DELETE FROM votes WHERE code=?", (code,))
            c.execute("INSERT INTO candidates (code,venue_id,suggested_by,created_at) VALUES (?,?,?,?)",
                      (code, proposal_id, None, time.time()))
        return True

    def plan_changes(self, code: str) -> dict:
        """Who joined or left (or can no longer come) since the proposed spot was worked out."""
        with self._tx() as c:
            row = c.execute("SELECT status, proposal_members FROM meetups WHERE code=?", (code,)).fetchone()
            if row is None or row["status"] not in ("voting", "confirmed") or not row["proposal_members"]:
                return {"joined": [], "left": []}
            then = set(row["proposal_members"].split(","))
            now = {r["id"]: r["name"] for r in c.execute(
                "SELECT id, name FROM members WHERE code=? AND ready=1 AND attend='going'", (code,))}
            allm = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM members WHERE code=?", (code,))}
        return {"joined": sorted(n for i, n in now.items() if i not in then),
                "left": sorted(allm.get(i, "A friend") for i in then if i not in now)}

    def add_candidate(self, code: str, venue_id: str, by_member_id: str) -> bool:
        if not sec.valid_id(venue_id):
            raise ValueError("That place is not valid.")
        with self._tx(write=True) as c:
            meetup = self._meetup(c, code)
            member = self._member(c, code, by_member_id)
            if meetup["status"] != "voting" or member["attend"] != "going":
                return False
            n = c.execute("SELECT COUNT(*) FROM candidates WHERE code=?", (code,)).fetchone()[0]
            if n >= MAX_CANDIDATES and not c.execute("SELECT 1 FROM candidates WHERE code=? AND venue_id=?",
                                                     (code, venue_id)).fetchone():
                raise LimitReached(f"There are already {MAX_CANDIDATES} places to vote on.")
            c.execute("INSERT OR IGNORE INTO candidates (code,venue_id,suggested_by,created_at) VALUES (?,?,?,?)",
                      (code, venue_id, member["id"], time.time()))
        return True

    def list_candidates(self, code: str) -> list[dict]:
        with self._tx() as c:
            rows = c.execute("SELECT * FROM candidates WHERE code=? ORDER BY created_at, venue_id",
                             (code,)).fetchall()
        return [dict(r) for r in rows]

    def cast_vote(self, code: str, member_id: str, venue_id: str) -> bool:
        """Record a vote. Only a friend who is coming can vote, only for a real candidate, only while voting."""
        with self._tx(write=True) as c:
            meetup = self._meetup(c, code)
            member = self._member(c, code, member_id)
            if meetup["status"] != "voting" or member["attend"] != "going":
                return False
            if not c.execute("SELECT 1 FROM candidates WHERE code=? AND venue_id=?", (code, venue_id)).fetchone():
                raise ValueError("That place is not on the list.")
            c.execute("INSERT OR REPLACE INTO votes (code,member_id,venue_id,created_at) VALUES (?,?,?,?)",
                      (code, member["id"], venue_id, time.time()))
        return True

    def votes(self, code: str) -> dict[str, str]:
        with self._tx() as c:
            rows = c.execute("SELECT member_id, venue_id FROM votes WHERE code=?", (code,)).fetchall()
        return {r["member_id"]: r["venue_id"] for r in rows}

    @staticmethod
    def _status(c, code: str) -> VoteStatus:
        cands = [r["venue_id"] for r in c.execute(
            "SELECT venue_id FROM candidates WHERE code=? ORDER BY created_at, venue_id", (code,))]
        voters = [r["id"] for r in c.execute(
            "SELECT id FROM members WHERE code=? AND ready=1 AND attend='going'", (code,))]
        votes = {r["member_id"]: r["venue_id"] for r in c.execute(
            "SELECT member_id, venue_id FROM votes WHERE code=?", (code,))}
        return decide(cands, votes, voters)

    def status(self, code: str) -> VoteStatus:
        with self._tx() as c:
            return self._status(c, code)

    def settle(self, code: str, minutes_by_venue: dict | None = None) -> VoteStatus:
        """Apply the vote rules; confirm the meetup if a place has won (all in one step, so it happens once)."""
        with self._tx(write=True) as c:
            meetup = c.execute("SELECT status FROM meetups WHERE code=?", (code,)).fetchone()
            st = self._status(c, code)
            if meetup and meetup["status"] == "voting" and st.decided:
                c.execute("UPDATE meetups SET status='confirmed', chosen_id=? WHERE code=?", (st.decided, code))
        return st

    def confirm(self, code: str, venue_id: str, by_member_id: str) -> None:
        """The host settles a tie."""
        with self._tx(write=True) as c:
            meetup = self._meetup(c, code)
            self._require_host(meetup, self._member(c, code, by_member_id))
            if meetup["status"] != "voting":
                return
            if not c.execute("SELECT 1 FROM candidates WHERE code=? AND venue_id=?", (code, venue_id)).fetchone():
                raise ValueError("That place is not on the list.")
            c.execute("UPDATE meetups SET status='confirmed', chosen_id=? WHERE code=?", (venue_id, code))

    def log_trip_minutes(self, code: str, minutes_by_member: dict[str, float]) -> None:
        """Remember how long each friend travels (for the fairness ledger)."""
        with self._tx(write=True) as c:
            names = {r["id"]: r["name"] for r in c.execute("SELECT id,name FROM members WHERE code=?", (code,))}
            for mid, mins in minutes_by_member.items():
                if mid not in names:
                    continue
                c.execute("INSERT OR REPLACE INTO trip_log (code,member_id,name,minutes,created_at) VALUES (?,?,?,?,?)",
                          (code, mid, names[mid], float(mins), time.time()))

    def has_trip_log(self, code: str) -> bool:
        with self._tx() as c:
            return c.execute("SELECT 1 FROM trip_log WHERE code=? LIMIT 1", (code,)).fetchone() is not None

    def reopen(self, code: str, by_member_id: str) -> None:
        """Back to planning. Clears votes. Costs, alerts and trips stay. A cancelled meetup needs the host."""
        with self._tx(write=True) as c:
            meetup = self._meetup(c, code)
            member = self._member(c, code, by_member_id)
            if meetup["status"] == "cancelled":
                self._require_host(meetup, member)
            c.execute("UPDATE meetups SET status='open', proposal_id=NULL, chosen_id=NULL, cancel_reason='' "
                      "WHERE code=?", (code,))
            c.execute("DELETE FROM candidates WHERE code=?", (code,))
            c.execute("DELETE FROM votes WHERE code=?", (code,))
            c.execute("DELETE FROM trip_log WHERE code=?", (code,))
            c.execute("UPDATE members SET trip_status='waiting', status_at=NULL WHERE code=?", (code,))

    # ---- shared costs ---------------------------------------------------
    def add_expense(self, code: str, by_member_id: str, title: str, amount, paid_by: str,
                    share_with: list[str], kind: str = "") -> str:
        paise = to_paise(amount)
        if paise <= 0:
            raise ValueError("The amount must be more than zero.")
        if paise > sec.MAX_AMOUNT_PAISE:
            raise ValueError("That amount is too large. The limit is ₹1,00,000 per cost.")
        title = sec.clean_text(title, sec.MAX_EXPENSE_TITLE)
        if not title:
            raise ValueError("Please type a title, for example Petrol or Cab fare.")
        kind = kind if kind in ("Fuel", "Fare", "Bill", "Other") else ""
        with self._tx(write=True) as c:
            meetup = self._meetup(c, code)
            member = self._member(c, code, by_member_id)
            if meetup["status"] != "confirmed":
                raise PermissionDenied("Costs can be added once the meeting place is confirmed.")
            sp = c.execute("SELECT mode FROM split_state WHERE code=?", (code,)).fetchone()
            if sp is None or sp["mode"] != "split":
                raise PermissionDenied("Costs open once the group chooses to split in the poll.")
            live = {r["id"] for r in c.execute("SELECT id FROM members WHERE code=? AND attend!='removed'", (code,))}
            share = sorted({m for m in share_with if m in live})
            if not share:
                raise ValueError("Choose at least one friend to split with.")
            if paid_by not in live:
                raise ValueError("Choose who paid.")
            n = c.execute("SELECT COUNT(*) FROM expenses WHERE code=? AND deleted=0", (code,)).fetchone()[0]
            if n >= MAX_EXPENSES:
                raise LimitReached(f"This meetup already has {MAX_EXPENSES} costs.")
            exp_id = uuid.uuid4().hex[:12]
            c.execute("INSERT INTO expenses (id,code,title,kind,amount_paise,paid_by,share_with,created_by,created_at)"
                      " VALUES (?,?,?,?,?,?,?,?,?)",
                      (exp_id, code, title, kind, paise, paid_by, ",".join(share), member["id"], time.time()))
        return exp_id

    def list_expenses(self, code: str) -> list[dict]:
        with self._tx() as c:
            rows = c.execute("SELECT * FROM expenses WHERE code=? AND deleted=0 ORDER BY created_at, id",
                             (code,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["share_with"] = [x for x in (d["share_with"] or "").split(",") if x]
            out.append(d)
        return out

    def delete_expense(self, code: str, expense_id: str, by_member_id: str) -> None:
        """The person who added a cost, or the host, can remove it. It is hidden, not erased."""
        with self._tx(write=True) as c:
            meetup = self._meetup(c, code)
            member = self._member(c, code, by_member_id)
            row = c.execute("SELECT created_by FROM expenses WHERE id=? AND code=?", (expense_id, code)).fetchone()
            if row is None:
                return
            if row["created_by"] != member["id"] and meetup["host_uid"] != member["uid"]:
                raise PermissionDenied("Only the person who added it, or the host, can remove a cost.")
            c.execute("UPDATE expenses SET deleted=1 WHERE id=?", (expense_id,))

    # ---- split flow: photo, poll, treat, received ticks -------------------
    def mark_photo(self, code: str, member_id: str, skipped: bool = False) -> None:
        with self._tx(write=True) as c:
            member = self._member(c, code, member_id)
            if self._meetup(c, code)["status"] != "confirmed":
                raise PermissionDenied("The photo step opens once the place is confirmed.")
            c.execute("INSERT OR REPLACE INTO photo_marks (code,member_id,skipped,created_at) VALUES (?,?,?,?)",
                      (code, member["id"], int(bool(skipped)), time.time()))

    def photo_marks(self, code: str) -> list[dict]:
        with self._tx() as c:
            rows = c.execute("SELECT * FROM photo_marks WHERE code=? ORDER BY created_at", (code,)).fetchall()
        return [dict(r) for r in rows]

    def split_state(self, code: str) -> dict | None:
        with self._tx() as c:
            row = c.execute("SELECT * FROM split_state WHERE code=?", (code,)).fetchone()
        return dict(row) if row else None

    def split_votes(self, code: str) -> dict[str, str]:
        with self._tx() as c:
            rows = c.execute("SELECT member_id, choice FROM split_votes WHERE code=?", (code,)).fetchall()
        return {r["member_id"]: r["choice"] for r in rows}

    @staticmethod
    def _split_status(c, code: str) -> VoteStatus:
        voters = [r["id"] for r in c.execute("SELECT id FROM members WHERE code=? AND attend='going'", (code,))]
        votes = {r["member_id"]: r["choice"] for r in c.execute(
            "SELECT member_id, choice FROM split_votes WHERE code=?", (code,))}
        return decide(list(SPLIT_CHOICES), votes, voters)

    def split_poll_status(self, code: str) -> VoteStatus:
        with self._tx() as c:
            return self._split_status(c, code)

    def cast_split_vote(self, code: str, member_id: str, choice: str) -> bool:
        """Poll: split the costs, or let one friend treat. Nobody is forced to pay."""
        if choice not in SPLIT_CHOICES:
            raise ValueError("Choose split or treat.")
        with self._tx(write=True) as c:
            meetup = self._meetup(c, code)
            member = self._member(c, code, member_id)
            if meetup["status"] != "confirmed" or member["attend"] != "going":
                return False
            if c.execute("SELECT 1 FROM split_state WHERE code=?", (code,)).fetchone():
                return False  # already decided
            c.execute("INSERT OR REPLACE INTO split_votes (code,member_id,choice,created_at) VALUES (?,?,?,?)",
                      (code, member["id"], choice, time.time()))
            st = self._split_status(c, code)
            if st.decided:
                c.execute("INSERT OR REPLACE INTO split_state (code,mode,treater,decided_at) VALUES (?,?,?,?)",
                          (code, st.decided, None, time.time()))
        return True

    def decide_split_tie(self, code: str, by_member_id: str, choice: str) -> None:
        """A tied poll goes to the host."""
        if choice not in SPLIT_CHOICES:
            raise ValueError("Choose split or treat.")
        with self._tx(write=True) as c:
            self._require_host(self._meetup(c, code), self._member(c, code, by_member_id))
            if c.execute("SELECT 1 FROM split_state WHERE code=?", (code,)).fetchone():
                return
            c.execute("INSERT INTO split_state (code,mode,treater,decided_at) VALUES (?,?,?,?)",
                      (code, choice, None, time.time()))

    def volunteer_treat(self, code: str, member_id: str) -> bool:
        """After the group picks 'treat', the first friend to offer pays for everyone. First one wins."""
        with self._tx(write=True) as c:
            member = self._member(c, code, member_id)
            row = c.execute("SELECT * FROM split_state WHERE code=?", (code,)).fetchone()
            if row is None or row["mode"] != "treat" or row["treater"]:
                return False
            c.execute("UPDATE split_state SET treater=? WHERE code=?", (member["id"], code))
        return True

    def reset_split(self, code: str, by_member_id: str) -> None:
        """The host re-opens the poll. Costs already added stay."""
        with self._tx(write=True) as c:
            self._require_host(self._meetup(c, code), self._member(c, code, by_member_id))
            c.execute("DELETE FROM split_state WHERE code=?", (code,))
            c.execute("DELETE FROM split_votes WHERE code=?", (code,))

    def list_receipts(self, code: str) -> set[tuple[str, str]]:
        with self._tx() as c:
            rows = c.execute("SELECT r.expense_id, r.member_id FROM receipts r JOIN expenses e ON e.id=r.expense_id "
                             "WHERE e.code=? AND e.deleted=0", (code,)).fetchall()
        return {(r["expense_id"], r["member_id"]) for r in rows}

    def set_received(self, code: str, expense_id: str, debtor_id: str, received: bool, by_member_id: str) -> None:
        """Only the friend who paid can tick 'received' for a friend's share."""
        with self._tx(write=True) as c:
            member = self._member(c, code, by_member_id)
            ex = c.execute("SELECT * FROM expenses WHERE id=? AND code=? AND deleted=0", (expense_id, code)).fetchone()
            if ex is None:
                raise ValueError("That cost was not found.")
            if ex["paid_by"] != member["id"]:
                raise PermissionDenied("Only the friend who paid can tick Received.")
            if debtor_id == member["id"] or debtor_id not in (ex["share_with"] or "").split(","):
                raise ValueError("That friend does not owe a share of this cost.")
            if received:
                c.execute("INSERT OR IGNORE INTO receipts (expense_id,member_id,created_at) VALUES (?,?,?)",
                          (expense_id, debtor_id, time.time()))
            else:
                c.execute("DELETE FROM receipts WHERE expense_id=? AND member_id=?", (expense_id, debtor_id))

    def remind_pending(self, code: str, by_member_id: str) -> str:
        """The friend who is owed money sends a reminder to the friends who have not paid yet."""
        from .split import inr, owed_to

        with self._tx(write=True) as c:
            member = self._member(c, code, by_member_id)
            rows = c.execute("SELECT * FROM expenses WHERE code=? AND deleted=0", (code,)).fetchall()
            exps = []
            for r in rows:
                d = dict(r)
                d["share_with"] = [x for x in (d["share_with"] or "").split(",") if x]
                exps.append(d)
            got = {(r["expense_id"], r["member_id"]) for r in c.execute(
                "SELECT r.expense_id, r.member_id FROM receipts r JOIN expenses e ON e.id=r.expense_id WHERE e.code=?",
                (code,))}
            owed = owed_to(exps, got, member["id"])
            if not owed:
                raise ValueError("Nobody owes you anything right now.")
            if not self._hit(c, "pay", member["id"], REMINDERS_PER_HOUR, 3600):
                raise LimitReached(f"You can send {REMINDERS_PER_HOUR} payment reminders an hour. Please wait a little.")
            names = {r["id"]: r["name"] for r in c.execute("SELECT id,name FROM members WHERE code=?", (code,))}
            parts = ", ".join(f"{names.get(m, 'a friend')} {inr(p)}" for m, p in sorted(owed.items(), key=lambda kv: -kv[1]))
            message = sec.clean_text(f"Still to pay me: {parts}. Please pay by UPI or cash.", sec.MAX_REASON)
            to_ids = "," + ",".join(owed) + ","
            c.execute("INSERT INTO alerts (code,member_id,kind,message,created_at,to_ids) VALUES (?,?,?,?,?,?)",
                      (code, member["id"], "pay", message, time.time(), to_ids))
        return message

    # ---- alerts (the bell) ----------------------------------------------
    def create_alert(self, code: str, by_member_id: str, message: str, kind: str = "important") -> int:
        message = sec.clean_text(message, sec.MAX_REASON)
        if not message:
            raise ValueError("Please add a short message.")
        if kind not in ALERT_KINDS:
            kind = "important"
        with self._tx(write=True) as c:
            member = self._member(c, code, by_member_id)
            if not self._hit(c, "alert", member["id"], ALERTS_PER_HOUR, 3600):
                raise LimitReached(f"You can ring the bell {ALERTS_PER_HOUR} times an hour. Please wait a little.")
            cur = c.execute("INSERT INTO alerts (code,member_id,kind,message,created_at) VALUES (?,?,?,?,?)",
                            (code, member["id"], kind, message, time.time()))
            return int(cur.lastrowid)

    def pending_alerts(self, code: str, member_id: str) -> list[dict]:
        """Alerts from other friends that this friend has not tapped 'Got it' on yet (last 24 hours)."""
        with self._tx() as c:
            rows = c.execute(
                "SELECT a.id, a.kind, a.message, a.created_at, m.name AS name FROM alerts a "
                "JOIN members m ON m.id=a.member_id "
                "WHERE a.code=? AND a.member_id!=? AND a.created_at>? "
                "AND (a.to_ids IS NULL OR a.to_ids='' OR a.to_ids LIKE '%,' || ? || ',%') "
                "AND NOT EXISTS (SELECT 1 FROM alert_acks k WHERE k.alert_id=a.id AND k.member_id=?) "
                "ORDER BY a.id DESC LIMIT 5",
                (code, member_id, time.time() - ALERT_MAX_AGE, member_id, member_id)).fetchall()
        return [dict(r) for r in rows]

    def ack_alert(self, alert_id: int, member_id: str) -> None:
        with self._tx(write=True) as c:
            a = c.execute("SELECT code FROM alerts WHERE id=?", (int(alert_id),)).fetchone()
            if a is None:
                return
            self._member(c, a["code"], member_id)
            c.execute("INSERT OR IGNORE INTO alert_acks (alert_id,member_id,created_at) VALUES (?,?,?)",
                      (int(alert_id), member_id, time.time()))

    def my_last_alert(self, code: str, member_id: str) -> dict | None:
        """The newest important alert this friend sent, and how many friends have seen it."""
        with self._tx() as c:
            a = c.execute("SELECT * FROM alerts WHERE code=? AND member_id=? AND kind='important' AND created_at>? "
                          "ORDER BY id DESC LIMIT 1", (code, member_id, time.time() - ALERT_MAX_AGE)).fetchone()
            if a is None:
                return None
            others = c.execute("SELECT COUNT(*) FROM members WHERE code=? AND id!=? AND attend!='removed'",
                               (code, member_id)).fetchone()[0]
            seen = c.execute("SELECT COUNT(*) FROM alert_acks WHERE alert_id=?", (a["id"],)).fetchone()[0]
        d = dict(a)
        d["seen"], d["others"] = seen, others
        return d

    def unseen_alert_count(self, code: str, member_id: str) -> int:
        return len(self.pending_alerts(code, member_id))

    # ---- history for the home page ------------------------------------
    def meetups_for_uid(self, uid: str) -> list[dict]:
        with self._tx() as c:
            rows = c.execute(
                "SELECT m.*, (SELECT COUNT(*) FROM members x WHERE x.code=m.code AND x.attend!='removed') AS member_count,"
                " me.id AS my_member_id, me.name AS my_name"
                " FROM meetups m JOIN members me ON me.code=m.code AND me.uid=? AND me.attend!='removed'"
                " ORDER BY m.created_at DESC", (sec.uid_hash(uid),)).fetchall()
        return [dict(r) for r in rows]

    def ledger(self, group_name: str, uid: str) -> list[dict]:
        """Total travel minutes per friend over finished meetups of a group."""
        with self._tx() as c:
            rows = c.execute(
                "SELECT t.name AS name, SUM(t.minutes) AS minutes, COUNT(*) AS trips, MAX(t.minutes) AS longest"
                " FROM trip_log t JOIN meetups m ON m.code=t.code"
                " WHERE m.group_name=? AND m.code IN (SELECT code FROM members WHERE uid=?)"
                " GROUP BY t.name ORDER BY minutes DESC", (group_name, sec.uid_hash(uid))).fetchall()
        return [dict(r) for r in rows]

    # ---- privacy and clean-up -------------------------------------------
    def forget_me(self, uid: str) -> int:
        """Erase this person's locations, name and sign-in link from every meetup. Their votes and costs
        stay (as 'Former member') so the rest of the group keeps a correct record. This cannot be undone."""
        h = sec.uid_hash(uid)
        with self._tx(write=True) as c:
            ids = [r["id"] for r in c.execute("SELECT id FROM members WHERE uid=?", (h,))]
            for mid in ids:
                c.execute("UPDATE members SET uid=?, name='Former member', lat=NULL, lon=NULL, place_label='', "
                          "area_label='', stop_lat=NULL, stop_lon=NULL, stop_label='', ready=0, show_exact=0, "
                          "absence_reason='' WHERE id=?", ("gone:" + mid, mid))
                c.execute("DELETE FROM votes WHERE member_id=?", (mid,))
                c.execute("DELETE FROM trip_log WHERE member_id=?", (mid,))
            c.execute("UPDATE meetups SET host_uid='gone:' || host_uid WHERE host_uid=?", (h,))
        return len(ids)

    def purge_old(self, days: int) -> int:
        """Delete meetups older than `days` (only when the owner switches this on)."""
        cutoff = time.time() - days * 86400
        with self._tx(write=True) as c:
            codes = [r["code"] for r in c.execute("SELECT code FROM meetups WHERE created_at<?", (cutoff,))]
            for code in codes:
                for table in ("members", "candidates", "votes", "trip_log", "expenses", "alerts"):
                    c.execute(f"DELETE FROM {table} WHERE code=?", (code,))
                c.execute("DELETE FROM meetups WHERE code=?", (code,))
            c.execute("DELETE FROM alert_acks WHERE alert_id NOT IN (SELECT id FROM alerts)")
        return len(codes)

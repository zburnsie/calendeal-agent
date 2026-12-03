"""Per-user state: profile, the deals on their CalenDeal calendar, deals they dismissed, subscribe link.

Each user has a few small named records:

    profile.json     their intake answers
    calendar.json    deals currently on their calendar
    dismissed.json   deal ids they removed (never suggest again)
    feed_token       secret for their calendar subscribe link (calendeal/feed.py)

Where they live:
  - On your computer (default): files under data/users/<user>/ (git-ignored).
  - On a server (DATABASE_URL set, e.g. Render's free Postgres): one table, `calendeal_user_data`,
    so profiles, calendars and subscribe links survive restarts. Free servers wipe their disk
    when they restart or go to sleep, which would otherwise break everyone's subscribe link.
    `sqlite:///path/to.db` also works (tests use it).

The .ics file for the one-time download is always regenerated locally from calendar.json, so
removing a deal removes it from the calendar too (subscribers update automatically).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path

from calendeal.ics import write_ics
from calendeal.models import Deal, UserProfile

ROOT = Path(__file__).resolve().parents[1]
USERS = Path(os.getenv("CALENDEAL_USERS_DIR") or ROOT / "data" / "users")  # tests point this at a temp dir
TABLE = "calendeal_user_data"


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "user"


def user_dir(user: str) -> Path:
    """Local folder for this user's data files when there's no database. Never served over HTTP."""
    d = USERS / slug(user)
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------- where records live: files, or a database when DATABASE_URL is set ----------

class _SQL:
    """A tiny key-value table in Postgres (psycopg) or SQLite. One connection, re-opened if it drops."""

    def __init__(self, url: str):
        self.url = url
        self.sqlite = url.startswith("sqlite:")
        self.ph = "?" if self.sqlite else "%s"
        self.lock = threading.Lock()
        self.conn = None

    def _connect(self):
        if self.sqlite:
            import sqlite3

            conn = sqlite3.connect(self.url.split("sqlite:///", 1)[1], check_same_thread=False, isolation_level=None)
        else:
            import psycopg

            conn = psycopg.connect(self.url, autocommit=True)
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS {TABLE} (user_slug TEXT NOT NULL, name TEXT NOT NULL, "
            "body TEXT NOT NULL, PRIMARY KEY (user_slug, name))"
        )
        return conn

    def run(self, sql: str, params: tuple = (), fetch: bool = False):
        sql = sql.replace("?", self.ph)
        with self.lock:
            for attempt in range(2):
                try:
                    if self.conn is None:
                        self.conn = self._connect()
                    cur = self.conn.execute(sql, params)
                    if not fetch:
                        return None
                    # some Postgres setups (SQL_ASCII encoding) hand text back as bytes
                    return [tuple(v.decode() if isinstance(v, bytes) else v for v in row) for row in cur.fetchall()]
                except Exception:
                    self.conn = None  # dropped connection (free databases close idle ones): reconnect once
                    if attempt:
                        raise

    def get(self, user: str, name: str) -> str | None:
        rows = self.run(f"SELECT body FROM {TABLE} WHERE user_slug = ? AND name = ?", (user, name), fetch=True)
        return rows[0][0] if rows else None

    def put(self, user: str, name: str, body: str) -> None:
        self.run(
            f"INSERT INTO {TABLE} (user_slug, name, body) VALUES (?, ?, ?) "
            "ON CONFLICT (user_slug, name) DO UPDATE SET body = excluded.body",
            (user, name, body),
        )

    def all(self, name: str) -> list[tuple[str, str]]:
        return [tuple(r) for r in self.run(
            f"SELECT user_slug, body FROM {TABLE} WHERE name = ? ORDER BY user_slug", (name,), fetch=True)]


_db: _SQL | None = None
_db_url: str | None = None


def _backend() -> _SQL | None:
    """The database if DATABASE_URL is set, else None (files)."""
    global _db, _db_url
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        return None
    if _db is None or url != _db_url:
        _db, _db_url = _SQL(url), url
    return _db


def _get(user: str, name: str) -> str | None:
    db = _backend()
    if db:
        return db.get(slug(user), name)
    path = USERS / slug(user) / name
    return path.read_text() if path.exists() else None


def _put(user: str, name: str, body: str) -> None:
    db = _backend()
    if db:
        db.put(slug(user), name, body)
    else:
        (user_dir(user) / name).write_text(body)


def _all(name: str) -> list[tuple[str, str]]:
    """(user, body) for every user that has this record."""
    db = _backend()
    if db:
        return db.all(name)
    if not USERS.exists():
        return []
    return sorted((p.parent.name, p.read_text()) for p in USERS.glob(f"*/{name}"))


def _read_json(user: str, name: str, default):
    raw = _get(user, name)
    try:
        return json.loads(raw) if raw else default
    except json.JSONDecodeError:
        return default


# ---------- profile ----------

def save_profile(profile: UserProfile) -> None:
    _put(profile.name, "profile.json", json.dumps(asdict(profile), indent=1))


def load_profile(user: str) -> UserProfile | None:
    data = _read_json(user, "profile.json", None)
    return UserProfile(**data) if data else None


def list_users() -> list[str]:
    return [u for u, _ in _all("profile.json")]


# ---------- calendar ----------

def calendar(user: str) -> list[Deal]:
    return [Deal.from_dict(d) for d in _read_json(user, "calendar.json", [])]


def _save_calendar(user: str, deals: list[Deal]) -> None:
    _put(user, "calendar.json", json.dumps([x.to_dict() | {"reason": x.reason} for x in deals], indent=1))


# The one-time .ics downloads live in one private temp folder per process, outside data/users, one
# subfolder per user named by a keyed hash, so the path reveals no name and can't be guessed.
_ICS_ROOT = Path(tempfile.mkdtemp(prefix="calendeal-ics-"))
_ICS_SECRET = secrets.token_hex(16)


def ics_path(user: str) -> Path:
    """The user's calendar as an .ics file for the one-time download (same path on every call)."""
    folder = _ICS_ROOT / hashlib.sha256((_ICS_SECRET + slug(user)).encode()).hexdigest()[:24]
    folder.mkdir(exist_ok=True)
    final = folder / "calendeal.ics"
    tmp = write_ics(sorted(calendar(user), key=lambda x: x.start), folder / f".calendeal-{secrets.token_hex(4)}.tmp")
    os.replace(tmp, final)  # atomic: a download never sees a half-written file
    return final


def add(user: str, deals: list[Deal], limit: int | None = None, today: date | None = None,
        bring_back: bool = False) -> list[Deal]:
    """Add deals (skipping duplicates and dismissed ones). Respects the weekly limit if given.

    Deals the user removed are skipped, so suggestions and auto-add never put them back. bring_back=True
    is for when the user picks the deal themselves (an Add button, or asking in chat): it's added again
    and no longer counts as removed.

    If the user said when they're free for in-person deals, each in-person deal gets a time on its way
    in (calendeal/scheduling.py, D27), so every add path (This week, Monitoring, chat) schedules alike.
    """
    from calendeal import scheduling

    current = calendar(user)
    have = {d.deal_id for d in current}
    gone = dismissed(user)
    profile = load_profile(user)
    added = []
    returning = set()
    for d in deals:
        if d.deal_id in have or (d.deal_id in gone and not bring_back):
            continue
        if limit is not None and len(current) >= limit:
            break
        d = scheduling.assign([d], profile, current, today=today)[0]
        if d.deal_id in gone:
            returning.add(d.deal_id)
        current.append(d)
        have.add(d.deal_id)
        added.append(d)
    if returning:
        _put(user, "dismissed.json", json.dumps(sorted(gone - returning)))
    _save_calendar(user, current)
    return added


def reschedule(user: str, deal_id: str, when: str) -> Deal | None:
    """Set when to go for a deal already on the calendar ("" = back to all-day). None if it isn't on it."""
    current = calendar(user)
    for i, d in enumerate(current):
        if d.deal_id == deal_id:
            current[i] = replace(d, when=when)
            _save_calendar(user, current)
            return current[i]
    return None


def remove(user: str, deal_id: str, dismiss: bool = True) -> bool:
    current = calendar(user)
    keep = [d for d in current if d.deal_id != deal_id]
    if dismiss:
        _put(user, "dismissed.json", json.dumps(sorted(dismissed(user) | {deal_id})))
    _save_calendar(user, keep)
    return len(keep) != len(current)


def clear(user: str) -> None:
    _save_calendar(user, [])


def dismissed(user: str) -> set[str]:
    return set(_read_json(user, "dismissed.json", []))


# ---------- deal goals ----------

def goals(user: str) -> list[dict]:
    """Saved, time-bounded monitoring goals for this user."""
    return _read_json(user, "goals.json", [])


def save_goals(user: str, goals: list[dict]) -> None:
    _put(user, "goals.json", json.dumps(goals, indent=1))


# ---------- reminders already sent (so nobody gets the same text twice) ----------

def sent_reminders(user: str) -> set[str]:
    """Keys like '<deal_id>:start:2026-11-23' (reminders.reminder_key)."""
    return set(_read_json(user, "reminders_sent.json", []))


def mark_reminder_sent(user: str, key: str) -> None:
    _put(user, "reminders_sent.json", json.dumps(sorted(sent_reminders(user) | {key})))


# ---------- subscribe link ----------

def feed_token(user: str) -> str:
    """The secret in this user's calendar subscribe URL. Created on first use, then stable."""
    token = (_get(user, "feed_token") or "").strip()
    if token:
        return token
    token = secrets.token_urlsafe(18)
    _put(user, "feed_token", token)
    return token


def user_for_token(token: str) -> str | None:
    """Which user a subscribe token belongs to (None if it's unknown)."""
    if not token:
        return None
    for user, saved in _all("feed_token"):
        if hmac.compare_digest(saved.strip(), token):
            return user
    return None

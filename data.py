# Copyright 2026 jonahxk8
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Storage for VanityWatch v2 — SQLite, with a JSON fallback.

SQLite file: <DATA_DIR>/vanity.db  (default: data/vanity.db)
Tables:
    watchlist       code, status, channel_id, added_at
    custom_words    word
    history         code, status, found_at  (available finds)
    stats           key, value              (checks_done, ...)
    settings        key, value              (alert_channel_id, ...)
    trending_cache  key, payload, cached_at (1-hour trending cache)
    checked_words   code, status, checked_at (v2.3: dedup — every
                    invite check is logged so trending/scan runs
                    can skip words already checked in the last 24h)

If SQLite cannot be opened (read-only disk, etc.) the Store falls
back to the v1 JSON file <DATA_DIR>/vanity.json with the same
methods, so the bot keeps working.

The plain-dict helpers (load / save / add_watch / ...) are kept
from v1 for backwards compatibility and for the offline tests.
"""

import json
import os
import sqlite3
import time

from checker import MAX_WATCHLIST, validate_code

DEFAULT_FILENAME = "vanity.json"
DEFAULT_DB = "vanity.db"


# --- v1 plain-dict helpers (kept for compatibility + tests) ---------------

def _path(data_dir):
    return os.path.join(data_dir, DEFAULT_FILENAME)


def _blank():
    return {"watchlist": {}, "custom_words": [], "alert_channel_id": None}


def load(data_dir):
    """Load state from disk, or a blank state if there is none."""
    path = _path(data_dir)
    if not os.path.exists(path):
        return _blank()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return _blank()
    blank = _blank()
    blank.update({k: v for k, v in data.items() if k in blank})
    if not isinstance(blank["watchlist"], dict):
        blank["watchlist"] = {}
    if not isinstance(blank["custom_words"], list):
        blank["custom_words"] = []
    return blank


def save(data_dir, state):
    """Save state to disk (creates the folder if needed)."""
    os.makedirs(data_dir, exist_ok=True)
    path = _path(data_dir)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, path)


def add_watch(state, code, channel_id=None):
    """Add a code to a plain-dict state. Returns (ok, message)."""
    ok, clean = validate_code(code)
    if not ok:
        return False, clean
    if clean in state["watchlist"]:
        return False, f"`{clean}` is already on your watchlist."
    if len(state["watchlist"]) >= MAX_WATCHLIST:
        return (
            False,
            f"Watchlist is full ({MAX_WATCHLIST} max). "
            "Remove one with `!vanity unwatch <code>` first.",
        )
    state["watchlist"][clean] = {"status": "unknown", "channel_id": channel_id}
    return True, clean


def remove_watch(state, code):
    """Remove a code from a plain-dict state. Returns (ok, message)."""
    ok, clean = validate_code(code)
    if not ok:
        return False, clean
    if clean not in state["watchlist"]:
        return False, f"`{clean}` is not on your watchlist."
    del state["watchlist"][clean]
    return True, clean


def add_custom_word(state, word):
    """Add a word to a plain-dict state's custom words."""
    ok, clean = validate_code(word)
    if not ok:
        return False, clean
    if clean in state["custom_words"]:
        return False, f"`{clean}` is already in your custom words."
    state["custom_words"].append(clean)
    return True, clean


def set_status(state, code, status):
    """Record the last known status for a watched code (dict state)."""
    if code in state["watchlist"]:
        state["watchlist"][code]["status"] = status


# --- SQLite Store -----------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS watchlist (
    code TEXT PRIMARY KEY, status TEXT DEFAULT 'unknown',
    channel_id INTEGER, added_at REAL
);
CREATE TABLE IF NOT EXISTS custom_words (
    word TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT, status TEXT, found_at REAL
);
CREATE TABLE IF NOT EXISTS stats (
    key TEXT PRIMARY KEY, value INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY, value TEXT
);
CREATE TABLE IF NOT EXISTS trending_cache (
    key TEXT PRIMARY KEY, payload TEXT, cached_at REAL
);
CREATE TABLE IF NOT EXISTS checked_words (
    code TEXT PRIMARY KEY, status TEXT, checked_at REAL
);
"""


class Store:
    """SQLite-backed storage. Falls back to JSON if SQLite fails."""

    def __init__(self, data_dir="data"):
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self._use_sqlite = True
        self._conn = None
        try:
            self._conn = sqlite3.connect(
                os.path.join(data_dir, DEFAULT_DB), check_same_thread=False)
            self._conn.executescript(_SCHEMA)
            self._conn.commit()
        except (sqlite3.Error, OSError):
            self._use_sqlite = False
            self._conn = None
        if not self._use_sqlite:
            self._state = load(data_dir)

    # -- internals ---------------------------------------------------------
    def _save_json(self):
        if not self._use_sqlite:
            save(self.data_dir, self._state)

    # -- watchlist ---------------------------------------------------------
    def add_watch(self, code, channel_id=None):
        ok, clean = validate_code(code)
        if not ok:
            return False, clean
        if self._use_sqlite:
            row = self._conn.execute(
                "SELECT 1 FROM watchlist WHERE code=?", (clean,)).fetchone()
            if row:
                return False, f"`{clean}` is already on your watchlist."
            count = self._conn.execute(
                "SELECT COUNT(*) FROM watchlist").fetchone()[0]
            if count >= MAX_WATCHLIST:
                return False, (
                    f"Watchlist is full ({MAX_WATCHLIST} max). "
                    "Remove one with `!vanity unwatch <code>` first.")
            self._conn.execute(
                "INSERT INTO watchlist VALUES (?, 'unknown', ?, ?)",
                (clean, channel_id, time.time()))
            self._conn.commit()
            return True, clean
        return self._json_add_watch(code, channel_id)

    def _json_add_watch(self, code, channel_id=None):
        ok, result = add_watch(self._state, code, channel_id=channel_id)
        if ok:
            self._save_json()
        return ok, result

    def remove_watch(self, code):
        ok, clean = validate_code(code)
        if not ok:
            return False, clean
        if self._use_sqlite:
            cur = self._conn.execute(
                "DELETE FROM watchlist WHERE code=?", (clean,))
            self._conn.commit()
            if cur.rowcount == 0:
                return False, f"`{clean}` is not on your watchlist."
            return True, clean
        ok, result = remove_watch(self._state, code)
        if ok:
            self._save_json()
        return ok, result

    def list_watchlist(self):
        """{code: {"status": ..., "channel_id": ...}} sorted by code."""
        if self._use_sqlite:
            rows = self._conn.execute(
                "SELECT code, status, channel_id FROM watchlist "
                "ORDER BY code").fetchall()
            return {code: {"status": status, "channel_id": ch}
                    for code, status, ch in rows}
        return dict(self._state["watchlist"])

    def watchlist_size(self):
        return len(self.list_watchlist())

    def set_status(self, code, status):
        if self._use_sqlite:
            self._conn.execute(
                "UPDATE watchlist SET status=? WHERE code=?",
                (status, code))
            self._conn.commit()
        elif code in self._state["watchlist"]:
            set_status(self._state, code, status)
            self._save_json()

    def get_status(self, code):
        entry = self.list_watchlist().get(code)
        return entry["status"] if entry else "unknown"

    # -- custom words ------------------------------------------------------
    def add_custom_word(self, word):
        ok, clean = validate_code(word)
        if not ok:
            return False, clean
        if self._use_sqlite:
            row = self._conn.execute(
                "SELECT 1 FROM custom_words WHERE word=?",
                (clean,)).fetchone()
            if row:
                return False, f"`{clean}` is already in your custom words."
            self._conn.execute(
                "INSERT INTO custom_words VALUES (?)", (clean,))
            self._conn.commit()
            return True, clean
        ok, result = add_custom_word(self._state, word)
        if ok:
            self._save_json()
        return ok, result

    def custom_words(self):
        if self._use_sqlite:
            rows = self._conn.execute(
                "SELECT word FROM custom_words ORDER BY word").fetchall()
            return [row[0] for row in rows]
        return list(self._state["custom_words"])

    # -- alert channel / settings ------------------------------------------
    def set_alert_channel(self, channel_id):
        self.set_setting("alert_channel_id", str(channel_id))

    def get_alert_channel(self):
        value = self.get_setting("alert_channel_id")
        try:
            return int(value) if value is not None else None
        except ValueError:
            return None

    def set_setting(self, key, value):
        if self._use_sqlite:
            self._conn.execute(
                "INSERT INTO settings VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)))
            self._conn.commit()
        else:
            if key == "alert_channel_id":
                try:
                    self._state["alert_channel_id"] = int(value)
                except (TypeError, ValueError):
                    self._state["alert_channel_id"] = None
            self._save_json()

    def get_setting(self, key, default=None):
        if self._use_sqlite:
            row = self._conn.execute(
                "SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return row[0] if row else default
        if key == "alert_channel_id":
            value = self._state.get("alert_channel_id")
            return str(value) if value is not None else default
        return default

    # -- history -----------------------------------------------------------
    def record_found(self, code, status="available"):
        """Log an available find with a timestamp."""
        now = time.time()
        if self._use_sqlite:
            self._conn.execute(
                "INSERT INTO history (code, status, found_at) "
                "VALUES (?, ?, ?)", (code, status, now))
            self._conn.commit()
        else:
            self._state.setdefault("history", []).append(
                {"code": code, "status": status, "found_at": now})
            self._save_json()

    def history(self, limit=20):
        """Newest-first list of {"code", "status", "found_at"}."""
        if self._use_sqlite:
            rows = self._conn.execute(
                "SELECT code, status, found_at FROM history "
                "ORDER BY found_at DESC LIMIT ?", (limit,)).fetchall()
            return [{"code": c, "status": s, "found_at": t}
                    for c, s, t in rows]
        items = list(self._state.get("history", []))
        items.sort(key=lambda item: item.get("found_at", 0), reverse=True)
        return items[:limit]

    # -- checked words (v2.3 dedup) ---------------------------------------
    def record_checked(self, code, status="unknown"):
        """Log that `code` was checked (any result), with a timestamp.

        Trending / scan / unique runs skip codes recorded here in
        the last 24h. An explicit `!vanity check <code>` still
        checks immediately — it just also records the check.
        """
        now = time.time()
        if self._use_sqlite:
            self._conn.execute(
                "INSERT INTO checked_words VALUES (?, ?, ?) "
                "ON CONFLICT(code) DO UPDATE SET status=excluded.status, "
                "checked_at=excluded.checked_at",
                (code, status, now))
            self._conn.commit()
        else:
            checked = self._state.setdefault("checked_words", {})
            checked[code] = {"status": status, "checked_at": now}
            self._save_json()

    def recently_checked(self, hours=24):
        """Set of codes checked in the last `hours` hours."""
        cutoff = time.time() - hours * 3600
        if self._use_sqlite:
            rows = self._conn.execute(
                "SELECT code FROM checked_words WHERE checked_at >= ?",
                (cutoff,)).fetchall()
            return {row[0] for row in rows}
        checked = self._state.get("checked_words", {})
        return {code for code, info in checked.items()
                if info.get("checked_at", 0) >= cutoff}

    # -- stats -------------------------------------------------------------
    def bump_stat(self, key, amount=1):
        if self._use_sqlite:
            self._conn.execute(
                "INSERT INTO stats VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=value+excluded.value",
                (key, amount))
            self._conn.commit()
        else:
            stats = self._state.setdefault("stats", {})
            stats[key] = stats.get(key, 0) + amount
            self._save_json()

    def get_stats(self):
        if self._use_sqlite:
            rows = self._conn.execute(
                "SELECT key, value FROM stats").fetchall()
            return {key: value for key, value in rows}
        return dict(self._state.get("stats", {}))

    # -- trending cache ----------------------------------------------------
    def cache_trending(self, key, payload):
        """Store a trending run (payload is a JSON string)."""
        now = time.time()
        if self._use_sqlite:
            self._conn.execute(
                "INSERT INTO trending_cache VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET payload=excluded.payload, "
                "cached_at=excluded.cached_at",
                (key, payload, now))
            self._conn.commit()
        else:
            self._state.setdefault("trending_cache", {})[key] = {
                "payload": payload, "cached_at": now}
            self._save_json()

    def get_trending_cache(self, key, max_age=3600):
        """Return the cached payload string, or None if stale/missing."""
        if self._use_sqlite:
            row = self._conn.execute(
                "SELECT payload, cached_at FROM trending_cache WHERE key=?",
                (key,)).fetchone()
            if not row:
                return None
            payload, cached_at = row
            if time.time() - cached_at > max_age:
                return None
            return payload
        entry = self._state.get("trending_cache", {}).get(key)
        if not entry:
            return None
        if time.time() - entry.get("cached_at", 0) > max_age:
            return None
        return entry.get("payload")

    def close(self):
        if self._conn is not None:
            self._conn.close()
            self._conn = None

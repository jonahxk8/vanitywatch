#!/usr/bin/env python3
"""vanity_core.py — Discord invite watcher. Logic only, zero UX.

Contract with the wrapper:
  * every subcommand writes ONE JSON object to stdout (daemon: NDJSON)
  * exit 0 ok | 1 error | 2 usage | 3 rate-limit abort
  * no prompts, no colors, no menus, no argparse help text aimed at humans

Env: VW_DB VW_TOKEN VW_GUILD_ID VW_WEBHOOK VW_CHANNEL_ID
     VW_MIN_INTERVAL VW_TIMEOUT VW_SWEEP_INTERVAL VW_PING_INTERVAL
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sqlite3
import sys
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import requests

API_ROOT = "https://discord.com/api/v10"
DB_PATH = Path(os.environ.get("VW_DB")
               or Path.home() / ".local/share/vanitywatch/watch.db")
BOT_TOKEN = os.environ.get("VW_TOKEN", "")
GUILD_ID = os.environ.get("VW_GUILD_ID", "")
WEBHOOK = os.environ.get("VW_WEBHOOK", "")
CHANNEL_ID = os.environ.get("VW_CHANNEL_ID", "")
MIN_INTERVAL = float(os.environ.get("VW_MIN_INTERVAL", "1.5"))
TIMEOUT = float(os.environ.get("VW_TIMEOUT", "10"))
SWEEP_INTERVAL = int(os.environ.get("VW_SWEEP_INTERVAL", "30"))
PING_INTERVAL = int(os.environ.get("VW_PING_INTERVAL", "900"))

CODE_RE = re.compile(r"^[A-Za-z0-9-]{2,64}$")
SCHEMA = """
CREATE TABLE IF NOT EXISTS watchlist (
    code        TEXT PRIMARY KEY,
    status      TEXT NOT NULL DEFAULT 'unknown',
    attempts    INTEGER NOT NULL DEFAULT 0,
    first_seen  TEXT NOT NULL,
    last_checked TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    code   TEXT NOT NULL,
    status TEXT NOT NULL,
    at     TEXT NOT NULL
);
"""


# ---------- output / errors ----------

def emit(obj) -> None:
    print(json.dumps(obj, separators=(",", ":")), flush=True)


def die(msg: str, code: int = 1) -> int:
    emit({"ok": False, "error": msg})
    return code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JsonArgumentParser(argparse.ArgumentParser):
    """argparse that honours the contract: usage errors are JSON on stdout."""

    def error(self, message: str) -> None:
        emit({"ok": False, "error": message, "usage": self.prog})
        raise SystemExit(2)


# ---------- storage ----------

def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    return db


def normalise(raw: str) -> str:
    """Accept full invite URLs, bare codes, or vanity slugs.

    Invite codes are case-insensitive on Discord, so everything is stored
    lowercase — otherwise 'ABC' and 'abc' would be watched as two codes.
    """
    code = raw.strip().rstrip("/").rsplit("/", 1)[-1].lower()
    if not CODE_RE.match(code):
        raise ValueError(f"invalid code: {raw!r}")
    return code


# ---------- pacing ----------

class Limiter:
    """Global spacing + jitter. Discord's invite route is per-IP and unforgiving."""

    def __init__(self, interval: float = MIN_INTERVAL):
        self.interval = interval
        self._last = 0.0

    def wait(self) -> None:
        delay = self.interval - (time.monotonic() - self._last)
        if delay > 0:
            time.sleep(delay + random.uniform(0, self.interval * 0.25))
        self._last = time.monotonic()


def session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = "vanitywatch/2.0 (+https://venice.ai)"
    if BOT_TOKEN:
        s.headers["Authorization"] = f"Bot {BOT_TOKEN}"
    return s


# ---------- core check ----------

def check_one(http: requests.Session, lim: Limiter, code: str,
              retries: int = 3) -> tuple[str, dict]:
    """Returns (status, detail) where status is one of
    'taken' | 'unused' | 'error' | 'rate-limited'."""
    for _ in range(retries):
        lim.wait()
        try:
            r = http.get(f"{API_ROOT}/invites/{code}", timeout=TIMEOUT)
        except requests.RequestException as exc:
            return "error", {"detail": type(exc).__name__}

        if r.status_code == 429:
            try:
                wait = float(r.json().get("retry_after", 5))
            except (ValueError, AttributeError, requests.RequestException):
                wait = 5.0
            time.sleep(min(max(wait, 0.0), 60) + random.uniform(0, 1))
            continue
        if r.status_code == 200:
            try:
                body = r.json()
            except (ValueError, requests.RequestException):
                return "error", {"detail": "bad json"}
            return "taken", {
                "guild": (body.get("guild") or {}).get("name"),
                "channel": (body.get("channel") or {}).get("name"),
                "uses": body.get("uses"),
            }
        if r.status_code == 404:
            return "unused", {}
        if r.status_code in (401, 403):
            # Reachable but not claimable from our vantage point; for a
            # claimability watcher that counts as taken.
            return "taken", {"detail": f"http {r.status_code}"}
        return "error", {"detail": f"http {r.status_code}"}

    return "rate-limited", {"detail": "rate-limited"}


def record(db: sqlite3.Connection, code: str, status: str) -> bool:
    """Persist a result. Returns True when the status actually changed.

    Only real states ('taken'/'unused') overwrite the stored status and can
    fire change events — transient outcomes like 'error' or 'rate-limited'
    still bump attempts/last_checked but must not corrupt the status column,
    otherwise a rate-limit hiccup would register as a false availability
    transition on the next successful check.
    """
    row = db.execute("SELECT status FROM watchlist WHERE code=?", (code,)).fetchone()
    if row is None:
        return False
    real = status in ("taken", "unused")
    changed = real and row["status"] != status
    db.execute(
        "UPDATE watchlist SET status=?, attempts=attempts+1, last_checked=? WHERE code=?",
        (status if real else row["status"], now(), code),
    )
    if changed:
        db.execute("INSERT INTO events (code,status,at) VALUES (?,?,?)",
                   (code, status, now()))
    db.commit()
    return changed


def notify(payload: dict) -> bool:
    if not WEBHOOK:
        return False
    try:
        requests.post(WEBHOOK, json=payload, timeout=TIMEOUT)
        return True
    except requests.RequestException:
        return False


# ---------- commands ----------

def cmd_verify(_a) -> int:
    if not BOT_TOKEN:
        return die("VW_TOKEN unset")
    try:
        r = requests.get(f"{API_ROOT}/users/@me",
                         headers={"Authorization": f"Bot {BOT_TOKEN}"},
                         timeout=TIMEOUT)
    except requests.RequestException as exc:
        return die(f"verify failed: {type(exc).__name__}")
    if r.status_code != 200:
        return die(f"token rejected (http {r.status_code})")
    me = r.json()
    emit({"ok": True, "bot": me.get("username"), "id": me.get("id")})
    return 0


def cmd_add(a) -> int:
    try:
        codes = [normalise(c) for c in a.codes]
    except ValueError as exc:
        return die(str(exc), 2)
    with closing(connect()) as db:
        added, skipped = [], []
        for code in codes:
            cur = db.execute(
                "INSERT OR IGNORE INTO watchlist (code, first_seen) VALUES (?,?)",
                (code, now()),
            )
            (added if cur.rowcount else skipped).append(code)
        db.commit()
    emit({"ok": True, "added": added, "skipped": skipped})
    return 0


def cmd_remove(a) -> int:
    try:
        codes = [normalise(c) for c in a.codes]
    except ValueError as exc:
        return die(str(exc), 2)
    with closing(connect()) as db:
        gone = []
        for code in codes:
            cur = db.execute("DELETE FROM watchlist WHERE code=?", (code,))
            if cur.rowcount:
                gone.append(code)
        db.commit()
    emit({"ok": True, "removed": gone})
    return 0


def cmd_list(_a) -> int:
    with closing(connect()) as db:
        rows = db.execute(
            "SELECT code,status,attempts,first_seen,last_checked "
            "FROM watchlist ORDER BY status, code"
        ).fetchall()
    emit({"ok": True, "count": len(rows), "items": [dict(r) for r in rows]})
    return 0


def cmd_check(a) -> int:
    try:
        code = normalise(a.code)
    except ValueError as exc:
        return die(str(exc), 2)
    with closing(connect()) as db, session() as http:
        # probing a code registers it, so the next sweep keeps watching it
        db.execute("INSERT OR IGNORE INTO watchlist (code, first_seen) VALUES (?,?)",
                   (code, now()))
        db.commit()
        status, detail = check_one(http, Limiter(), code)
        changed = record(db, code, status)
    emit({"ok": status not in ("error", "rate-limited"), "code": code,
          "status": status, "changed": changed, **detail})
    if status == "rate-limited":
        return 3
    return 0 if status != "error" else 1


def cmd_sweep(_a) -> int:
    with closing(connect()) as db, session() as http:
        lim = Limiter()
        rows = db.execute("SELECT code FROM watchlist").fetchall()
        results, hits = [], []
        ratelimited = False
        for row in rows:
            code = row["code"]
            status, detail = check_one(http, lim, code)
            if status == "rate-limited":
                ratelimited = True
            if record(db, code, status) and status == "unused":
                hits.append(code)
                notify({"content": f"**{code}** dropped to unused",
                        "embeds": [{"title": f"discord.gg/{code}",
                                    "color": 0x57F287}]})
            results.append({"code": code, "status": status, **detail})
    emit({"ok": True, "checked": len(results),
          "unused": [r["code"] for r in results if r["status"] == "unused"],
          "results": results})
    return 3 if ratelimited else 0


SEEDS = ("discord", "vanity", "channel", "role", "invite", "server", "gg")
TAILS = ("", *map(str, range(10)), "v", "x", "hq", "gg", "bot")


def build_candidates(wordlist: Path | None, limit: int | None) -> list[str]:
    if wordlist:
        words = [w.strip() for w in wordlist.read_text().splitlines() if w.strip()]
        pool = [normalise(w) for w in words if CODE_RE.match(w)]
    else:
        pool = [f"{s}{t}" for s in SEEDS for t in TAILS]
    seen, out = set(), []
    for code in pool:
        if code not in seen:
            seen.add(code)
            out.append(code)
    if limit is not None:
        out = out[:max(limit, 0)] if limit >= 0 else out
    return out


def cmd_scan(a) -> int:
    try:
        candidates = build_candidates(Path(a.wordlist) if a.wordlist else None, a.limit)
    except (OSError, ValueError) as exc:
        return die(str(exc), 2)
    if not candidates:
        return die("no candidates", 2)

    with closing(connect()) as db, session() as http:
        lim = Limiter()
        known = {r["code"] for r in db.execute("SELECT code FROM watchlist")}
        free, ratelimited = [], False
        for code in candidates:
            if code in known:
                continue
            status, _ = check_one(http, lim, code)
            if status == "rate-limited":
                ratelimited = True
                break  # keep hammering a 429-ing route is how you get banned
            if status == "unused":
                free.append(code)
                db.execute("INSERT OR IGNORE INTO watchlist (code,status,first_seen) "
                           "VALUES (?,?,?)", (code, "unused", now()))
        db.commit()
    emit({"ok": True, "scanned": len(candidates), "free": free})
    return 3 if ratelimited else 0


def cmd_apply(a) -> int:
    if not (BOT_TOKEN and GUILD_ID):
        return die("VW_TOKEN and VW_GUILD_ID required", 2)
    with session() as http:
        h = {"Authorization": f"Bot {BOT_TOKEN}"}
        if a.role_id:
            role_id, role_name = a.role_id, a.role or a.role_id
        else:
            if not a.role:
                return die("one of --role or --role-id required", 2)
            try:
                r = http.get(f"{API_ROOT}/guilds/{GUILD_ID}/roles", headers=h,
                             timeout=TIMEOUT)
            except requests.RequestException as exc:
                return die(f"roles fetch failed: {type(exc).__name__}")
            if r.status_code != 200:
                return die(f"roles fetch failed (http {r.status_code})")
            roles = r.json()
            if not isinstance(roles, list):
                return die("roles fetch returned an unexpected payload")
            match = [x for x in roles
                     if isinstance(x, dict)
                     and str(x.get("name", "")).lower() == a.role.lower()]
            if not match:
                return die(f"role not found: {a.role}")
            role_id = match[0]["id"]
            role_name = a.role
        try:
            r = http.put(
                f"{API_ROOT}/guilds/{GUILD_ID}/members/{a.user}/roles/{role_id}",
                headers=h, timeout=TIMEOUT)
        except requests.RequestException as exc:
            return die(f"role assign failed: {type(exc).__name__}")
        if r.status_code not in (200, 204):
            return die(f"role assign failed (http {r.status_code})")
    emit({"ok": True, "user": a.user, "role": role_name, "role_id": role_id})
    return 0


def cmd_daemon(a) -> int:
    """NDJSON stream. One object per line, forever."""
    emit({"ok": True, "event": "start",
          "sweep_interval": SWEEP_INTERVAL, "ping_interval": PING_INTERVAL})
    next_sweep = time.monotonic()
    next_ping = time.monotonic() + PING_INTERVAL
    try:
        while True:
            mono = time.monotonic()
            if mono >= next_sweep:
                try:
                    with closing(connect()) as db, session() as http:
                        lim = Limiter()
                        for row in db.execute("SELECT code FROM watchlist").fetchall():
                            code = row["code"]
                            status, detail = check_one(http, lim, code)
                            if record(db, code, status) and status == "unused":
                                emit({"event": "hit", "code": code})
                                notify({"content": f"**{code}** is free"})
                            elif status == "rate-limited":
                                emit({"event": "ratelimit", "code": code})
                            else:
                                emit({"event": "tick", "code": code,
                                      "status": status, **detail})
                except Exception as exc:  # keep the daemon alive; report on stream
                    emit({"ok": False, "event": "error",
                          "detail": f"{type(exc).__name__}: {exc}"})
                next_sweep = time.monotonic() + SWEEP_INTERVAL
            if mono >= next_ping:
                if CHANNEL_ID and BOT_TOKEN:
                    try:
                        requests.post(
                            f"{API_ROOT}/channels/{CHANNEL_ID}/messages",
                            headers={"Authorization": f"Bot {BOT_TOKEN}"},
                            json={"content": "alive"}, timeout=TIMEOUT)
                    except requests.RequestException:
                        pass
                emit({"event": "ping"})
                next_ping = time.monotonic() + PING_INTERVAL
            time.sleep(0.5)
    except KeyboardInterrupt:
        emit({"ok": True, "event": "stop"})
        return 0


# ---------- entry ----------

def main(argv=None) -> int:
    p = JsonArgumentParser(prog="vanity_core", add_help=False)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("verify")
    for name in ("add", "remove"):
        sp = sub.add_parser(name)
        sp.add_argument("codes", nargs="+")
    sub.add_parser("list")
    sp = sub.add_parser("check"); sp.add_argument("code")
    sub.add_parser("sweep")
    sp = sub.add_parser("scan")
    sp.add_argument("--wordlist"); sp.add_argument("--limit", type=int)
    sp = sub.add_parser("apply")
    sp.add_argument("--user", required=True)
    sp.add_argument("--role")  # required in handler unless --role-id given
    sp.add_argument("--role-id")
    sub.add_parser("daemon")

    a = p.parse_args(argv)
    handler = {
        "verify": cmd_verify, "add": cmd_add, "remove": cmd_remove,
        "list": cmd_list, "check": cmd_check, "sweep": cmd_sweep,
        "scan": cmd_scan, "apply": cmd_apply, "daemon": cmd_daemon,
    }[a.cmd]
    try:
        return handler(a)
    except SystemExit:
        raise
    except sqlite3.Error as exc:
        return die(f"db: {exc}")
    except (OSError, ValueError) as exc:
        return die(str(exc), 2)
    except Exception as exc:  # contract: exactly one JSON object, always
        return die(f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    sys.exit(main())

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
"""Vanity availability checker — read-only, tracker only.

Uses the public invite lookup, no token at all for this call:
    GET https://discord.com/api/v10/invites/<code>

    200 -> taken (someone is using that vanity / invite code)
    404 -> available / free
    429 -> rate-limited, back off for Retry-After seconds
    anything else -> error

VanityWatch NEVER sets a vanity URL and NEVER claims anything.
If a code shows available, a human claims it by hand in Discord:
Server Settings > Vanity URL (needs a Level 3 boosted server).

Throttling, on purpose:
- 1 check per ~2 seconds (CHECK_DELAY_SECONDS / RateLimiter)
- max ~60 checks per scan run (MAX_CHECKS_PER_SCAN)
- invite-check results are cached briefly (CheckCache) so a
  trending run never re-hits Discord for the same code twice
- 429 responses use exponential backoff on Retry-After
- background tasks only re-check the watchlist, never the
  whole dictionary — scanning the whole dictionary automatically
  would get rate-limited and is not what this bot is for.
"""

import asyncio
import re
import time

import aiohttp

INVITE_URL = "https://discord.com/api/v10/invites/{code}"
CHECK_DELAY_SECONDS = 2.0
MAX_CHECKS_PER_SCAN = 60
MAX_WATCHLIST = 25
CHECK_CACHE_TTL = 300  # 5 minutes

_CODE_RE = re.compile(r"^[a-z0-9_-]{2,32}$")
_CODE_45_RE = re.compile(r"^[a-z0-9_-]{4,5}$")
_CODE_456_RE = re.compile(r"^[a-z0-9_-]{4,6}$")

# Statuses returned by check_code().
TAKEN = "taken"
AVAILABLE = "available"
RATE_LIMITED = "rate_limited"
ERROR = "error"


def validate_code(code):
    """Return (ok, clean_code_or_error_message).

    Valid vanity: lowercase, 2-32 chars, a-z 0-9 hyphen underscore only.
    """
    if not isinstance(code, str):
        return False, "Give me a word, like `!vanity check aura`."
    clean = code.strip().lower()
    if not clean:
        return False, "Give me a word, like `!vanity check aura`."
    if len(clean) < 2:
        return False, f"`{clean}` is too short — vanity codes need at least 2 characters."
    if len(clean) > 32:
        return False, f"`{clean}` is too long — vanity codes max out at 32 characters."
    if not _CODE_RE.match(clean):
        return (
            False,
            f"`{clean}` is not a valid vanity — use lowercase letters, "
            "numbers, `-` and `_` only, no spaces or symbols.",
        )
    return True, clean


def validate_code_45(code):
    """Validate a 4-5 letter code. Kept for backwards compat."""
    ok, clean = validate_code(code)
    if not ok:
        return False, clean
    if not _CODE_45_RE.match(clean):
        return False, f"`{clean}` is not 4-5 letters."
    return True, clean


def validate_code_456(code):
    """Validate a 4-6 letter code (trending / cool commands).

    Returns (ok, clean_code_or_error_message)."""
    ok, clean = validate_code(code)
    if not ok:
        return False, clean
    if not _CODE_456_RE.match(clean):
        return (
            False,
            f"`{clean}` is not 4-6 letters — trending and cool "
            "commands only check 4-6 letter codes.",
        )
    return True, clean


def limit_scan(codes, max_checks=MAX_CHECKS_PER_SCAN):
    """Cap a scan run. Returns (codes_to_check, skipped_count)."""
    codes = list(codes)
    if len(codes) <= max_checks:
        return codes, 0
    return codes[:max_checks], len(codes) - max_checks


def parse_retry_after(resp, data=None):
    """Retry-After in seconds from a 429 body or header, or None."""
    retry_after = None
    if isinstance(data, dict):
        try:
            retry_after = float(data.get("retry_after", 0) or 0)
        except (TypeError, ValueError):
            retry_after = None
    if not retry_after:
        header = None
        try:
            header = resp.headers.get("Retry-After")
        except Exception:
            header = None
        if header:
            try:
                retry_after = float(header)
            except ValueError:
                retry_after = None
    return retry_after or None


class RateLimiter:
    """Token-bucket limiter: 1 check per `delay` seconds, async-safe.

    `acquire()` waits until a check is allowed, then returns the
    number of seconds it waited (0 if it did not have to wait).
    """

    def __init__(self, delay=CHECK_DELAY_SECONDS):
        self.delay = delay
        self._lock = asyncio.Lock()
        self._next_allowed = 0.0

    async def acquire(self):
        async with self._lock:
            loop = asyncio.get_running_loop()
            now = loop.time()
            wait = max(0.0, self._next_allowed - now)
            if wait:
                await asyncio.sleep(wait)
                now = loop.time()
            self._next_allowed = now + self.delay
            return wait

    def backoff_delay(self, retry_after, attempt=0):
        """Exponential backoff for a 429: Retry-After, doubled per
        retry, capped at 5 minutes. `attempt` is 0-based."""
        base = retry_after if retry_after else self.delay
        return min(base * (2 ** attempt), 300.0)


class CheckCache:
    """Short-lived cache for invite-check results (default 5 min),
    so a trending run and a scan never check the same code twice."""

    def __init__(self, ttl=CHECK_CACHE_TTL):
        self.ttl = ttl
        self._store = {}

    def get(self, code):
        entry = self._store.get(code)
        if not entry:
            return None
        status, _retry, at = entry
        if time.time() - at > self.ttl:
            del self._store[code]
            return None
        return status

    def set(self, code, status):
        self._store[code] = (status, None, time.time())

    def clear(self):
        self._store.clear()


async def check_code(session, code):
    """Check one code. Returns (status, retry_after_seconds_or_None).

    `session` is an aiohttp.ClientSession (or a test double with
    the same .get() shape). No auth header is sent.
    """
    ok, clean = validate_code(code)
    if not ok:
        return ERROR, None
    try:
        async with session.get(
            INVITE_URL.format(code=clean),
            headers={"User-Agent": "VanityWatch/2.0 (availability tracker)"},
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status == 200:
                return TAKEN, None
            if resp.status == 404:
                return AVAILABLE, None
            if resp.status == 429:
                data = None
                try:
                    data = await resp.json()
                except Exception:
                    data = None
                return RATE_LIMITED, parse_retry_after(resp, data)
            return ERROR, None
    except Exception:
        return ERROR, None


async def check_code_cached(session, code, cache=None, limiter=None,
                            retries=1):
    """check_code with a cache and a rate limiter.

    Returns (status, retry_after). On a 429 it waits the backoff
    delay and retries once (unless retries=0)."""
    ok, clean = validate_code(code)
    if not ok:
        return ERROR, None
    if cache is not None:
        cached = cache.get(clean)
        if cached is not None:
            return cached, None
    if limiter is not None:
        await limiter.acquire()
    status, retry_after = await check_code(session, clean)
    attempt = 0
    while status == RATE_LIMITED and attempt < retries:
        delay = (limiter.backoff_delay(retry_after, attempt)
                 if limiter is not None
                 else (retry_after or CHECK_DELAY_SECONDS))
        await asyncio.sleep(delay)
        if limiter is not None:
            await limiter.acquire()
        status, retry_after = await check_code(session, clean)
        attempt += 1
    if cache is not None and status in (TAKEN, AVAILABLE):
        cache.set(clean, status)
    return status, retry_after

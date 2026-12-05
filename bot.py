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
"""VanityWatch v2.3 — Discord vanity availability TRACKER. Not a sniper.

What it does:
- Checks if a vanity / invite code looks taken or available, using
  the public invite lookup (GET /api/v10/invites/<code>).
v2.3: finds UNIQUE / WILD words too — 700+ real, uncommon
6-10 letter words (leftover, wildfire, moonlight, midnight,
stardust, blackout, daydream). No gibberish combos anymore:
suggestions are REAL WORDS ONLY, never padded stems like
"middd". Trending pulls 4-9 letter words, and trending/scan
runs skip words already checked in the last 24h, so repeated
runs surface new words instead of the same list every time.
- Finds TRENDING words (Google Trends, Reddit, Urban
  Dictionary, Hacker News — no paid keys) and checks if they are
  available as discord.gg/<code>.
- Watches up to 25 codes and pings you when one flips to Available.
- Scans its built-in dictionary of 2,000+ 4-5 letter words plus
  700+ unique 6-10 letter words.

What it NEVER does:
- No auto-claim, no auto-sniping, no setting a vanity URL.
- No user token / selfbot — only a normal BOT token (DISCORD_TOKEN).
- If a code shows Available, YOU claim it by hand in Discord:
  Server Settings > Vanity URL (needs a Level 3 boosted server).

Setup: see README.md. Phone-first steps, no computer needed.
Licensed under the Apache License, Version 2.0 — see LICENSE.
"""

import asyncio
import datetime
import json
import os
import time

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from checker import (
    AVAILABLE,
    CHECK_DELAY_SECONDS,
    ERROR,
    MAX_CHECKS_PER_SCAN,
    MAX_WATCHLIST,
    RATE_LIMITED,
    TAKEN,
    CheckCache,
    RateLimiter,
    check_code,
    check_code_cached,
    limit_scan,
    validate_code,
    validate_code_45,
)
from data import Store
from dictionary import (
    CATEGORIES,
    all_words,
    category_list,
    count_by_length,
    count_unique,
    unique_words,
    words_for,
    words_of_length,
)
from scoring import brand_score, uniqueness_score
from trending import (
    DEFAULT_LENGTHS,
    TrendingEngine,
    filter_recently_checked,
    generate_candidates,
    offline_trending,
    rank_unique_words,
    rotate_unique_list,
)

TOKEN = os.environ.get("DISCORD_TOKEN")
DATA_DIR = os.environ.get("DATA_DIR", "data")
SCAN_HOURS = float(os.environ.get("SCAN_HOURS", "6"))
TRENDING_HOURS = float(os.environ.get("TRENDING_HOURS", "6"))

CLAIM_NOTE = (
    "Claim it yourself: Server Settings > Vanity URL "
    "(needs a Level 3 boosted server). VanityWatch never claims anything."
)
FOOTER = "VanityWatch v2.3 — tracker only, never claims. " + CLAIM_NOTE

STATUS_EMOJI = {
    TAKEN: "Taken",
    AVAILABLE: "AVAILABLE",
    RATE_LIMITED: "Rate-limited",
    ERROR: "Error",
    "unknown": "Not checked yet",
}

intents = discord.Intents.default()
intents.message_content = True  # needed for ! commands

bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)
store = Store(DATA_DIR)
limiter = RateLimiter()
check_cache = CheckCache()
engine = TrendingEngine()


# --- helpers ----------------------------------------------------------------

def _embed(title, description="", colour=0xE8B44A):
    embed = discord.Embed(title=title, description=description,
                          colour=colour)
    embed.set_footer(text=FOOTER)
    return embed


async def _send_paged(ctx, title, lines, per_page=10, colour=0xE8B44A):
    """Send `lines` as one embed per 10 lines (Discord embed limits)."""
    if not lines:
        await ctx.send(embed=_embed(title, "Nothing to show.", colour))
        return
    pages = [lines[i:i + per_page] for i in range(0, len(lines), per_page)]
    for index, page in enumerate(pages):
        suffix = f" (page {index + 1}/{len(pages)})" if len(pages) > 1 else ""
        await ctx.send(embed=_embed(title + suffix, "\n".join(page), colour))


async def _check_many(session, codes):
    """Check codes with cache + limiter. Returns (results, rate_limited).

    results: [(code, status), ...]. Updates stats and history for
    anything found available.
    """
    results = []
    rate_limited = False
    for code in codes:
        status, _retry = await check_code_cached(
            session, code, cache=check_cache, limiter=limiter)
        store.bump_stat("checks_done")
        store.record_checked(code, status)  # v2.3 dedup: log every check
        if status == RATE_LIMITED:
            store.bump_stat("rate_limited")
            rate_limited = True
            break
        if status == AVAILABLE:
            store.bump_stat("available_found")
            store.record_found(code, AVAILABLE)
        results.append((code, status))
    return results, rate_limited


def _alert_channel():
    channel_id = store.get_alert_channel()
    if channel_id:
        channel = bot.get_channel(channel_id)
        if channel is not None:
            return channel
    return None


async def _send_alert(message, fallback_channel_id=None):
    target = _alert_channel()
    if target is None and fallback_channel_id:
        target = bot.get_channel(fallback_channel_id)
    if target is not None:
        try:
            await target.send(message)
            return True
        except Exception as exc:
            print(f"Could not send alert: {exc}")
    print(f"ALERT (no channel): {message}")
    return False


def _parse_trending_args(args):
    """Parse !vanity trending args -> (lengths, limit, category_or_None).

    Accepts: 4 | 5 | both | <category> | <limit> in any order-ish.
    """
    lengths = DEFAULT_LENGTHS  # v2.3: trending pulls 4-9 letters
    limit = 20
    category = None
    for arg in args:
        low = str(arg).lower()
        if low in ("4", "four"):
            lengths = (4,)
        elif low in ("5", "five"):
            lengths = (5,)
        elif low in ("both", "all", "45"):
            lengths = DEFAULT_LENGTHS
        elif low in ("long", "unique", "wild"):
            lengths = (6, 7, 8, 9)
            if low in ("unique", "wild"):
                category = "unique"
        elif low in CATEGORIES:
            category = low
        elif low.isdigit():
            limit = max(1, min(int(low), MAX_CHECKS_PER_SCAN))
    return lengths, limit, category


# --- events / background tasks ----------------------------------------------

@bot.event
async def on_ready():
    print(f"VanityWatch v2.3 is online as {bot.user} (tracker only, no claiming)")
    try:
        synced = await bot.tree.sync()
        print(f"Synced {len(synced)} slash commands")
    except Exception as exc:
        print(f"Slash sync failed (prefix commands still work): {exc}")
    if not watch_scan.is_running():
        watch_scan.start()
    if not trending_scan.is_running():
        trending_scan.start()


@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandOnCooldown):
        await ctx.send(
            f"Slow down — try again in {int(error.retry_after)}s. "
            "Scans are limited so Discord does not rate-limit the bot.")
    elif isinstance(error, commands.CommandNotFound):
        pass
    else:
        print(f"Command error: {error}")


@tasks.loop(hours=SCAN_HOURS)
async def watch_scan():
    """Re-check the WATCHLIST only, every SCAN_HOURS. Never the
    whole dictionary — that would rate-limit."""
    await bot.wait_until_ready()
    watchlist = store.list_watchlist()
    if not watchlist:
        return
    async with aiohttp.ClientSession(trust_env=True) as session:
        for code in sorted(watchlist):
            before = watchlist[code].get("status", "unknown")
            status, _retry = await check_code_cached(
                session, code, cache=check_cache, limiter=limiter)
            store.bump_stat("checks_done")
            if status == RATE_LIMITED:
                store.bump_stat("rate_limited")
                print(f"Rate-limited while checking {code}, backing off.")
                break
            store.set_status(code, status)
            if status == AVAILABLE and before != AVAILABLE:
                store.record_found(code, AVAILABLE)
                await _send_alert(
                    f"**`{code}` is AVAILABLE now.**\n{CLAIM_NOTE}",
                    fallback_channel_id=watchlist[code].get("channel_id"))
            # No extra sleep here — the RateLimiter already paces
            # checks to 1 per ~2 seconds.


@tasks.loop(hours=TRENDING_HOURS)
async def trending_scan():
    """Auto trending scan every TRENDING_HOURS: pull trending
    4-5 letter words, check the top 20, alert on newly available
    ones. Never claims anything — alerts only."""
    await bot.wait_until_ready()
    async with aiohttp.ClientSession(trust_env=True) as session:
        ranked, live = await engine.get_trending(
            session, limit=20, lengths=DEFAULT_LENGTHS)
    if not ranked:
        return
    store.set_setting("last_trending_at", str(int(time.time())))
    store.set_setting("last_trending_live", "live" if live else "offline")
    store.set_setting("last_trending_count", str(len(ranked)))
    # v2.3 dedup: skip anything checked in the last 24h, not just
    # things we already alerted about.
    recent = store.recently_checked(hours=24)
    codes, _seen = filter_recently_checked(
        [item["word"] for item in ranked], recent)
    async with aiohttp.ClientSession(trust_env=True) as session:
        results, _limited = await _check_many(session, codes)
    available = [code for code, status in results
                 if status == AVAILABLE and code not in recent]
    if available:
        lines = "\n".join(f"- `{code}`" for code in available)
        await _send_alert(
            "**Trending codes that look AVAILABLE right now:**\n"
            + lines + f"\n\n{CLAIM_NOTE}")


# --- prefix command group ---------------------------------------------------

@bot.group(name="vanity", invoke_without_command=True)
async def vanity(ctx):
    """VanityWatch commands. Try `!vanity help`."""
    await ctx.send(
        "VanityWatch v2.3 — tracker only, it never claims anything.\n"
        "Try `!vanity help` for the full list, `!vanity unique` for "
        "unique wild words like leftover / wildfire, or "
        "`!vanity trending` for trending words."
    )


@vanity.command(name="help")
async def vanity_help(ctx):
    counts = count_by_length()
    await ctx.send(
        "**VanityWatch v2.3 — tracker only**\n"
        "It checks if a vanity looks taken or available, finds "
        "unique wild words and trending words, and pings you when a "
        "watched one frees up. You claim it yourself:\n"
        "Server Settings > Vanity URL (needs a Level 3 boosted server).\n\n"
        "**Unique / wild (new in v2.3) — real words only, no gibberish:**\n"
        "`!vanity unique [limit]` — unique 6-10 letter words, checked live\n"
        "`!vanity wild [limit]` — same, shuffled differently each run\n"
        "`!vanity scanunique` — scan the unique list in batches\n\n"
        "**Trending:**\n"
        "`!vanity trending [4|5|long|both] [limit]` — trending words, checked live\n"
        "`!vanity trending4` / `!vanity trending5` — shortcuts\n"
        "`!vanity scan4` / `!vanity scan5` — scan the full 4- or 5-letter list\n\n"
        "**Checking & watching:**\n"
        "`!vanity check <code>` — check one code right now\n"
        "`!vanity watch <code>` — watch a code (max 25)\n"
        "`!vanity unwatch <code>` — stop watching a code\n"
        "`!vanity list` — your watchlist + last known status\n"
        "`!vanity add <word>` — add your own word to check later\n\n"
        "**Dictionary & info:**\n"
        "`!vanity scan [category]` — scan a dictionary category\n"
        "`!vanity trending <category>` — words in a category\n"
        "`!vanity stats` — checks done, finds, rate-limit status\n"
        "`!vanity history` — last available finds\n"
        "`!vanity alerts` — where alerts go\n"
        "`!vanity setup #channel` — set the alert channel\n\n"
        f"Dictionary: {len(all_words())} short words "
        f"({counts['4']} x 4-letter, {counts['5']} x 5-letter) + "
        f"{count_unique()} unique 6-10 letter words. "
        "Categories: " + ", ".join(CATEGORIES) + ", unique\n"
        "Codes are lowercase, 2-32 chars, letters / numbers / `-` / `_` only.\n"
        "Trending and scan runs skip words checked in the last 24h, "
        "so repeated runs show you NEW words instead of the same list."
    )


@vanity.command(name="check")
async def vanity_check(ctx, code: str = None):
    if not code:
        await ctx.send("Usage: `!vanity check <code>` — e.g. `!vanity check aura`")
        return
    ok, clean = validate_code(code)
    if not ok:
        await ctx.send(clean)
        return
    async with aiohttp.ClientSession(trust_env=True) as session:
        status, retry_after = await check_code_cached(
            session, clean, cache=check_cache, limiter=limiter)
    store.bump_stat("checks_done")
    store.record_checked(clean, status)  # v2.3 dedup
    if status == TAKEN:
        await ctx.send(f"`{clean}` — **Taken**.")
    elif status == AVAILABLE:
        store.bump_stat("available_found")
        store.record_found(clean, AVAILABLE)
        await ctx.send(f"`{clean}` — **AVAILABLE.**\n{CLAIM_NOTE}")
    elif status == RATE_LIMITED:
        store.bump_stat("rate_limited")
        wait = f" — try again in about {int(retry_after)}s" if retry_after else ""
        await ctx.send(f"`{clean}` — **Rate-limited by Discord**{wait}.")
    else:
        await ctx.send(f"`{clean}` — **Could not check right now**, try again in a bit.")


@vanity.command(name="watch")
async def vanity_watch(ctx, code: str = None):
    if not code:
        await ctx.send("Usage: `!vanity watch <code>` — e.g. `!vanity watch aura`")
        return
    ok, result = store.add_watch(code, channel_id=ctx.channel.id)
    if not ok:
        await ctx.send(result)
        return
    await ctx.send(
        f"Watching `{result}` (max {MAX_WATCHLIST}). "
        "I will ping this channel if it flips to Available — "
        "then you claim it yourself in Server Settings > Vanity URL."
    )


@vanity.command(name="add")
async def vanity_add(ctx, word: str = None):
    if not word:
        await ctx.send("Usage: `!vanity add <word>` — e.g. `!vanity add myword`")
        return
    ok, result = store.add_custom_word(word)
    if not ok:
        await ctx.send(result)
        return
    await ctx.send(
        f"Added `{result}` to your custom words. "
        f"Check it with `!vanity check {result}` or watch it with "
        f"`!vanity watch {result}`."
    )


@vanity.command(name="unwatch")
async def vanity_unwatch(ctx, code: str = None):
    if not code:
        await ctx.send("Usage: `!vanity unwatch <code>`")
        return
    ok, result = store.remove_watch(code)
    if not ok:
        await ctx.send(result)
        return
    await ctx.send(f"Stopped watching `{result}`.")


@vanity.command(name="list")
async def vanity_list(ctx):
    watchlist = store.list_watchlist()
    if not watchlist:
        await ctx.send(
            "Your watchlist is empty. Add one with `!vanity watch <code>`.")
        return
    lines = ["**Your watchlist:**"]
    for code, info in sorted(watchlist.items()):
        status = STATUS_EMOJI.get(info.get("status", "unknown"),
                                  "Not checked yet")
        lines.append(f"- `{code}` — {status}")
    lines.append(f"\n{len(watchlist)}/{MAX_WATCHLIST} watched. "
                 "Checked again automatically every "
                 f"{SCAN_HOURS:g} hours.")
    await ctx.send("\n".join(lines))


async def _run_trending(ctx, lengths, limit):
    """Shared body for !vanity trending / trending4 / trending5."""
    label = (f"{lengths[0]}-{lengths[-1]} letter"
             if len(lengths) > 1 else f"{lengths[0]}-letter")
    await ctx.send(
        f"Pulling trending {label} words and checking the top "
        f"{limit} live — about 2 seconds per check, so give it a "
        "moment. Words checked in the last 24h are skipped, so "
        "you see new ones.")
    async with aiohttp.ClientSession(trust_env=True) as session:
        ranked, live = await engine.get_trending(
            session, limit=limit, lengths=lengths)
    if not ranked:
        await ctx.send(
            "Could not pull trending words right now — try again in a bit.")
        return
    source_note = "live sources" if live else "offline seed (no network)"
    store.set_setting("last_trending_at", str(int(time.time())))
    store.set_setting("last_trending_live", "live" if live else "offline")
    store.set_setting("last_trending_count", str(len(ranked)))
    # v2.3 dedup: skip words already checked in the last 24h, so a
    # repeat run shows NEW words instead of the same list.
    recent = store.recently_checked(hours=24)
    fresh_codes, already_seen = filter_recently_checked(
        [item["word"] for item in ranked], recent)
    ranked = [item for item in ranked if item["word"] in fresh_codes]
    codes = fresh_codes
    to_check, skipped = limit_scan(codes)
    async with aiohttp.ClientSession(trust_env=True) as session:
        results, rate_limited = await _check_many(session, to_check)
    by_code = dict(results)
    available = [item for item in ranked
                 if by_code.get(item["word"]) == AVAILABLE]
    taken = [item for item in ranked
             if by_code.get(item["word"]) == TAKEN]
    lines = [f"**Trending {label} words** ({source_note}, "
             f"top {len(to_check)} checked, "
             f"{len(already_seen)} already checked in the last 24h skipped):"]
    if available:
        lines.append("\n**AVAILABLE — claim by hand if you want one:**")
        for item in available:
            lines.append(
                f"- `{item['word']}` — trend {item['trend_score']}, "
                f"brand {item['brand_score']}/100")
        lines.append(f"\n{CLAIM_NOTE}")
    else:
        lines.append("\nNo available finds in the top "
                     f"{len(to_check)} — all taken or unchecked.")
    if taken:
        lines.append("\n**Taken (for reference):**")
        for item in taken[:10]:
            lines.append(
                f"- `{item['word']}` — trend {item['trend_score']}, "
                f"brand {item['brand_score']}/100")
        if len(taken) > 10:
            lines.append(f"- ...and {len(taken) - 10} more taken")
    if skipped:
        lines.append(f"\nSkipped {skipped} words — max "
                     f"{MAX_CHECKS_PER_SCAN} per run.")
    if rate_limited:
        lines.append("\nStopped early — Discord rate-limited me. "
                     "Try again later.")
    # Real-word combos from the trending stems, unchecked.
    # v2.3: generate_candidates returns REAL WORDS ONLY — no
    # padded stems, no "middd". A combo is only suggested if it
    # is a real word (or a real compound like wildfire).
    combos = generate_candidates(codes[:10], limit=10)
    if combos:
        lines.append("\n**Real-word combos from these trends "
                     "(check with `!vanity check <code>`):**")
        lines.append(", ".join(f"`{c}`" for c in combos))
    await _send_paged(ctx, "Trending", lines)


@vanity.command(name="trending")
@commands.cooldown(1, 60, commands.BucketType.guild)
async def vanity_trending(ctx, *args):
    lengths, limit, category = _parse_trending_args(args)
    if category == "unique":
        await _run_unique(ctx, limit, shuffle=False)
        return
    if category is not None:
        words = words_for(category)
        await ctx.send(
            f"**{category}** ({len(words)} words):\n"
            + ", ".join(f"`{w}`" for w in words)
            + f"\n\nScan it with `!vanity scan {category}`"
        )
        return
    await _run_trending(ctx, lengths, limit)


@vanity.command(name="trending4")
@commands.cooldown(1, 60, commands.BucketType.guild)
async def vanity_trending4(ctx, limit: int = 20):
    await _run_trending(ctx, (4,), max(1, min(limit, MAX_CHECKS_PER_SCAN)))


@vanity.command(name="trending5")
@commands.cooldown(1, 60, commands.BucketType.guild)
async def vanity_trending5(ctx, limit: int = 20):
    await _run_trending(ctx, (5,), max(1, min(limit, MAX_CHECKS_PER_SCAN)))


async def _run_scan_length(ctx, length):
    words = words_of_length(length)
    # v2.3 dedup: filter out words checked in the last 24h BEFORE
    # capping at 60, so a repeat run moves on to the next batch
    # instead of re-checking the same first 60.
    recent = store.recently_checked(hours=24)
    fresh, already_seen = filter_recently_checked(words, recent)
    words = fresh
    to_check, skipped = limit_scan(words)
    await ctx.send(
        f"Scanning **{length}-letter words** — {len(to_check)} of "
        f"{len(words)} (max {MAX_CHECKS_PER_SCAN} per run), about "
        "2 seconds per check. I will only report the available ones.")
    async with aiohttp.ClientSession(trust_env=True) as session:
        results, rate_limited = await _check_many(session, to_check)
    available = [code for code, status in results if status == AVAILABLE]
    if available:
        lines = [f"**Available {length}-letter words "
                 f"({len(available)} of {len(to_check)} checked):**"]
        lines += [f"- `{w}` (brand {brand_score(w)}/100)" for w in available]
        lines.append(f"\n{CLAIM_NOTE}")
    else:
        lines = [f"Checked {len(to_check)} {length}-letter words — "
                 "none looked available."]
    if already_seen:
        lines.append(f"\nSkipped {len(already_seen)} words already "
                     "checked in the last 24h — new words this run.")
    if skipped:
        lines.append(f"Skipped {skipped} words — max "
                     f"{MAX_CHECKS_PER_SCAN} per scan. Run it again "
                     "later for the next batch.")
    if rate_limited:
        lines.append("\nStopped early — Discord rate-limited me. "
                     "Try again later.")
    await _send_paged(ctx, f"Scan {length}-letter", lines)


@vanity.command(name="scan4")
@commands.cooldown(1, 120, commands.BucketType.guild)
async def vanity_scan4(ctx):
    await _run_scan_length(ctx, 4)


@vanity.command(name="scan5")
@commands.cooldown(1, 120, commands.BucketType.guild)
async def vanity_scan5(ctx):
    await _run_scan_length(ctx, 5)


@vanity.command(name="scan")
@commands.cooldown(1, 120, commands.BucketType.guild)
async def vanity_scan(ctx, category: str = None):
    if category and category.lower() == "unique":
        await _run_scan_unique(ctx)
        return
    if category and category.lower() not in CATEGORIES:
        await ctx.send(
            f"No category called `{category}`. Categories: "
            + ", ".join(CATEGORIES)
            + " — or use `!vanity scan4` / `!vanity scan5`."
        )
        return
    words = words_for(category)
    recent = store.recently_checked(hours=24)
    fresh, already_seen = filter_recently_checked(words, recent)
    words = fresh
    to_check, skipped = limit_scan(words)
    label = category.lower() if category else "all categories"
    await ctx.send(
        f"Scanning **{label}** — {len(to_check)} words, "
        "about 2 seconds per check, so this takes a bit. "
        "I will only report the ones that look available."
    )
    async with aiohttp.ClientSession(trust_env=True) as session:
        results, rate_limited = await _check_many(session, to_check)
    available = [code for code, status in results if status == AVAILABLE]
    if available:
        lines = [f"**Available ({len(available)} of {len(to_check)} checked):**"]
        lines += [f"- `{w}`" for w in available]
        lines.append(f"\n{CLAIM_NOTE}")
    else:
        lines = [f"Checked {len(to_check)} words in **{label}** — none looked available."]
    if already_seen:
        lines.append(f"Skipped {len(already_seen)} words already "
                     "checked in the last 24h — new words this run.")
    if skipped:
        lines.append(f"Skipped {skipped} words — max {MAX_CHECKS_PER_SCAN} per scan.")
    if rate_limited:
        lines.append("Stopped early — Discord rate-limited me. Try again later.")
    await _send_paged(ctx, "Scan", lines)



# --- unique / wild words (v2.3) ---------------------------------------------

async def _run_unique(ctx, limit, shuffle=False):
    """Shared body for !vanity unique / !vanity wild.

    Rotates the unique list per run (date + run counter, or a fresh
    shuffle for `wild`), skips words checked in the last 24h, then
    checks the top `limit` live. Available first, ranked by
    uniqueness + brandability.
    """
    limit = max(1, min(int(limit), MAX_CHECKS_PER_SCAN))
    words = unique_words()
    if shuffle:
        # `wild`: a fresh shuffle every time.
        rotated = rotate_unique_list(words, seed=str(time.time()))
    else:
        # `unique`: deterministic rotation — same day + run number
        # gives the same order, the next run moves on.
        try:
            run_no = int(store.get_setting("unique_run_count", "0") or 0) + 1
        except ValueError:
            run_no = 1
        store.set_setting("unique_run_count", str(run_no))
        seed = f"{datetime.date.today().isoformat()}#{run_no}"
        rotated = rotate_unique_list(words, seed=seed)
    recent = store.recently_checked(hours=24)
    fresh, already_seen = filter_recently_checked(rotated, recent)
    ranked = rank_unique_words(fresh, limit=limit)
    codes = [item["word"] for item in ranked]
    to_check, skipped = limit_scan(codes)
    await ctx.send(
        f"Checking **unique wild words** — {len(to_check)} new ones "
        f"this run ({len(already_seen)} already checked in the last "
        "24h skipped), about 2 seconds per check. Real words only — "
        "leftover, wildfire, moonlight, that kind of word.")
    async with aiohttp.ClientSession(trust_env=True) as session:
        results, rate_limited = await _check_many(session, to_check)
    by_code = dict(results)
    available = [item for item in ranked
                 if by_code.get(item["word"]) == AVAILABLE]
    taken = [item for item in ranked
             if by_code.get(item["word"]) == TAKEN]
    lines = [f"**Unique wild words** ({len(to_check)} new checked):"]
    if available:
        lines.append("\n**AVAILABLE — claim by hand if you want one:**")
        for item in available:
            lines.append(
                f"- `{item['word']}` — uniqueness {item['uniqueness']}, "
                f"brand {item['brand_score']}/100")
        lines.append(f"\n{CLAIM_NOTE}")
    else:
        lines.append("\nNo available finds in this batch — all taken "
                     "or unchecked. Run it again for the next batch.")
    if taken:
        lines.append("\n**Taken (for reference):**")
        for item in taken[:10]:
            lines.append(
                f"- `{item['word']}` — uniqueness {item['uniqueness']}, "
                f"brand {item['brand_score']}/100")
        if len(taken) > 10:
            lines.append(f"- ...and {len(taken) - 10} more taken")
    if skipped:
        lines.append(f"\nSkipped {skipped} words — max "
                     f"{MAX_CHECKS_PER_SCAN} per run.")
    if rate_limited:
        lines.append("\nStopped early — Discord rate-limited me. "
                     "Try again later.")
    await _send_paged(ctx, "Unique", lines)


async def _run_scan_unique(ctx):
    """Scan the unique list in batches, skipping recently checked."""
    words = unique_words()
    try:
        run_no = int(store.get_setting("unique_run_count", "0") or 0) + 1
    except ValueError:
        run_no = 1
    store.set_setting("unique_run_count", str(run_no))
    seed = f"{datetime.date.today().isoformat()}#scan{run_no}"
    rotated = rotate_unique_list(words, seed=seed)
    recent = store.recently_checked(hours=24)
    fresh, already_seen = filter_recently_checked(rotated, recent)
    to_check, skipped = limit_scan(fresh)
    await ctx.send(
        f"Scanning **unique wild words** — {len(to_check)} new ones "
        f"of {len(words)} ({len(already_seen)} already checked in "
        "the last 24h skipped), about 2 seconds per check. "
        "I will only report the available ones.")
    async with aiohttp.ClientSession(trust_env=True) as session:
        results, rate_limited = await _check_many(session, to_check)
    available = [code for code, status in results if status == AVAILABLE]
    if available:
        lines = [f"**Available unique words "
                 f"({len(available)} of {len(to_check)} checked):**"]
        lines += [f"- `{w}` (uniqueness {uniqueness_score(w)}, "
                  f"brand {brand_score(w)}/100)" for w in available]
        lines.append(f"\n{CLAIM_NOTE}")
    else:
        lines = [f"Checked {len(to_check)} unique words — "
                 "none looked available. Run it again for the next batch."]
    if already_seen:
        lines.append(f"\nSkipped {len(already_seen)} words already "
                     "checked in the last 24h.")
    if skipped:
        lines.append(f"Skipped {skipped} words — max "
                     f"{MAX_CHECKS_PER_SCAN} per scan.")
    if rate_limited:
        lines.append("\nStopped early — Discord rate-limited me. "
                     "Try again later.")
    await _send_paged(ctx, "Scan unique", lines)


@vanity.command(name="unique")
@commands.cooldown(1, 60, commands.BucketType.guild)
async def vanity_unique(ctx, limit: int = 20):
    await _run_unique(ctx, limit, shuffle=False)


@vanity.command(name="wild")
@commands.cooldown(1, 60, commands.BucketType.guild)
async def vanity_wild(ctx, limit: int = 20):
    await _run_unique(ctx, limit, shuffle=True)


@vanity.command(name="scanunique")
@commands.cooldown(1, 120, commands.BucketType.guild)
async def vanity_scanunique(ctx):
    await _run_scan_unique(ctx)


@vanity.command(name="setup")
async def vanity_setup(ctx, channel: discord.TextChannel = None):
    if channel is None:
        await ctx.send("Usage: `!vanity setup #channel` — e.g. `!vanity setup #alerts`")
        return
    store.set_alert_channel(channel.id)
    await ctx.send(
        f"Watch alerts will go to {channel.mention}. "
        "When a watched code flips to Available, I will post there."
    )


@vanity.command(name="alerts")
async def vanity_alerts(ctx):
    channel_id = store.get_alert_channel()
    if channel_id:
        channel = bot.get_channel(channel_id)
        where = channel.mention if channel else f"<#{channel_id}>"
    else:
        where = "not set — alerts go to the channel where you ran `!vanity watch`"
    await ctx.send(
        "**Vanity alerts**\n"
        f"Alert channel: {where}\n"
        f"Watchlist re-check: every {SCAN_HOURS:g} hours\n"
        f"Auto trending scan: every {TRENDING_HOURS:g} hours\n"
        "Set the channel with `!vanity setup #channel`.\n"
        "Alerts only ever tell YOU to claim a code by hand — "
        "VanityWatch never claims anything."
    )


@vanity.command(name="stats")
async def vanity_stats(ctx):
    stats = store.get_stats()
    counts = count_by_length()
    last_at = store.get_setting("last_trending_at")
    last_live = store.get_setting("last_trending_live", "never run")
    last_count = store.get_setting("last_trending_count", "0")
    if last_at:
        last_run = f"<t:{last_at}:R> ({last_live}, {last_count} words)"
    else:
        last_run = "never run yet"
    await ctx.send(embed=_embed(
        "VanityWatch stats",
        f"Checks done: **{stats.get('checks_done', 0)}**\n"
        f"Available found: **{stats.get('available_found', 0)}**\n"
        f"Rate-limited hits: **{stats.get('rate_limited', 0)}**\n"
        f"Watchlist: **{store.watchlist_size()}/{MAX_WATCHLIST}**\n"
        f"Custom words: **{len(store.custom_words())}**\n"
        f"Dictionary: **{len(all_words())}** words "
        f"({counts['4']} x 4-letter, {counts['5']} x 5-letter) + "
        f"**{count_unique()}** unique 6-10 letter words\n"
        f"Checked in the last 24h: **{len(store.recently_checked())}**\n"
        f"Last trending run: {last_run}\n"
        f"Check cache: {len(check_cache._store)} entries "
        "(5-minute TTL)\n"
        f"Rate limiter: 1 check per {CHECK_DELAY_SECONDS:g}s, "
        f"max {MAX_CHECKS_PER_SCAN} per scan",
        colour=0xE8B44A))


@vanity.command(name="history")
async def vanity_history(ctx):
    items = store.history(limit=20)
    if not items:
        await ctx.send(
            "No available finds recorded yet. Run `!vanity trending` "
            "or `!vanity scan4` to look for some.")
        return
    lines = ["**Last available finds:**"]
    for item in items:
        found_at = int(item.get("found_at", 0))
        when = f"<t:{found_at}:R>" if found_at else "unknown time"
        lines.append(f"- `{item['code']}` — {when}")
    lines.append(f"\n{CLAIM_NOTE}")
    await _send_paged(ctx, "History", lines)


# --- slash commands (same features, /vanity ...) -----------------------------

vanity_slash = app_commands.Group(name="vanity",
                                  description="VanityWatch — tracker only")


@vanity_slash.command(name="check", description="Check if one code looks available")
@app_commands.describe(code="The 4-5 letter code to check, e.g. aura")
async def slash_check(interaction: discord.Interaction, code: str):
    await interaction.response.defer()
    ok, clean = validate_code(code)
    if not ok:
        await interaction.followup.send(clean)
        return
    async with aiohttp.ClientSession(trust_env=True) as session:
        status, retry_after = await check_code_cached(
            session, clean, cache=check_cache, limiter=limiter)
    store.bump_stat("checks_done")
    store.record_checked(clean, status)  # v2.3 dedup
    if status == TAKEN:
        await interaction.followup.send(f"`{clean}` — **Taken**.")
    elif status == AVAILABLE:
        store.bump_stat("available_found")
        store.record_found(clean, AVAILABLE)
        await interaction.followup.send(f"`{clean}` — **AVAILABLE.**\n{CLAIM_NOTE}")
    elif status == RATE_LIMITED:
        store.bump_stat("rate_limited")
        wait = f" — try again in about {int(retry_after)}s" if retry_after else ""
        await interaction.followup.send(
            f"`{clean}` — **Rate-limited by Discord**{wait}.")
    else:
        await interaction.followup.send(
            f"`{clean}` — **Could not check right now**, try again in a bit.")


@vanity_slash.command(name="trending",
                      description="Trending 4-9 letter words, checked live")
@app_commands.describe(length="4, 5 or both",
                       limit="How many trending words to check (max 60)")
@app_commands.choices(length=[
    app_commands.Choice(name="both", value="both"),
    app_commands.Choice(name="4 letters", value="4"),
    app_commands.Choice(name="5 letters", value="5"),
])
async def slash_trending(interaction: discord.Interaction,
                         length: str = "both", limit: int = 20):
    await interaction.response.defer()
    lengths = (4, 5) if length == "both" else (int(length),)
    limit = max(1, min(limit, MAX_CHECKS_PER_SCAN))
    ctx = await commands.Context.from_interaction(interaction)
    await _run_trending(ctx, lengths, limit)


@vanity_slash.command(name="unique",
                      description="Unique wild words (6-10 letters), checked live")
@app_commands.describe(limit="How many unique words to check (max 60)")
async def slash_unique(interaction: discord.Interaction, limit: int = 20):
    await interaction.response.defer()
    ctx = await commands.Context.from_interaction(interaction)
    await _run_unique(ctx, limit, shuffle=False)


@vanity_slash.command(name="stats", description="VanityWatch stats")
async def slash_stats(interaction: discord.Interaction):
    await interaction.response.defer()
    ctx = await commands.Context.from_interaction(interaction)
    await vanity_stats(ctx)


@vanity_slash.command(name="help", description="VanityWatch command list")
async def slash_help(interaction: discord.Interaction):
    await interaction.response.defer()
    ctx = await commands.Context.from_interaction(interaction)
    await vanity_help(ctx)


bot.tree.add_command(vanity_slash)


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("Missing DISCORD_TOKEN — set it in Railway variables (see README.md).")
    bot.run(TOKEN)

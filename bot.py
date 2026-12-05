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
"""VanityWatch v2.4 — Discord vanity availability TRACKER. Not a sniper.

Cool, nonchalant 4, 5 and 6 letter words only. Nothing else.
No hype, no emojis, no corny words. Clean, minimal, lowercase.

What it does:
- Checks if a vanity looks taken or available, using the public
  invite lookup (GET /api/v10/invites/<code>).
- Finds cool trending 4-6 letter words and checks them live.
- Checks the cool list (547 words) live, rotated so repeat runs
  show different words, skipping anything checked in the last 24h.
- Watches up to 25 codes and alerts you when one flips to available.
- Keeps one live board message in your alert channel and edits it
  in place on every scan, instead of spamming new messages.

What it NEVER does:
- No auto-claim, no auto-sniping, no setting a vanity URL.
- No user token / selfbot — only a normal BOT token (DISCORD_TOKEN).
- If a code shows available, YOU claim it by hand in Discord:
  server settings > vanity url (needs a level 3 boosted server).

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
    check_code_cached,
    limit_scan,
    validate_code,
)
from data import Store
from dictionary import all_words, count_by_length, count_cool, words_of_length
from embeds import (
    BLACK,
    BRONZE,
    GREEN,
    RED,
    YELLOW,
    PagedView,
    build_live_board,
    build_pages,
    make_embed,
    word_lines,
)
from scoring import cool_score
from trending import (
    DEFAULT_LENGTHS,
    TrendingEngine,
    filter_recently_checked,
    rank_cool_words,
    rotate_cool_list,
)

TOKEN = os.environ.get("DISCORD_TOKEN")
DATA_DIR = os.environ.get("DATA_DIR", "data")
SCAN_HOURS = float(os.environ.get("SCAN_HOURS", "6"))
TRENDING_HOURS = float(os.environ.get("TRENDING_HOURS", "1"))

CORE_COMMANDS = [
    "check", "trending", "cool", "watch", "unwatch", "list",
    "setup", "live", "stats", "help",
]

intents = discord.Intents.default()
intents.message_content = True  # needed for ! commands

bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)
store = Store(DATA_DIR)
limiter = RateLimiter()
check_cache = CheckCache()
engine = TrendingEngine()


# --- helpers ----------------------------------------------------------------

def _requested(ctx):
    try:
        return str(ctx.author)
    except Exception:
        return None


async def _send_paged(ctx, title, lines, colour=BRONZE):
    """Send lines as paged embeds, 10 per page, prev/next buttons."""
    pages = build_pages(title, lines, colour=colour,
                        requested_by=_requested(ctx))
    if len(pages) == 1:
        await ctx.send(embed=pages[0])
        return
    view = PagedView(pages, timeout=300)
    await ctx.send(embed=pages[0], view=view)


async def _check_many(session, codes):
    """Check codes with cache + limiter. Returns (results, rate_limited)."""
    results = []
    rate_limited = False
    for code in codes:
        status, _retry = await check_code_cached(
            session, code, cache=check_cache, limiter=limiter)
        store.bump_stat("checks_done")
        store.record_checked(code, status)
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


async def _send_alert(text, colour=GREEN):
    """Short alert to the alert channel. Lowercase, no hype, no emojis."""
    target = _alert_channel()
    embed = make_embed("alert", text, colour=colour)
    if target is not None:
        try:
            await target.send(embed=embed)
            return True
        except Exception as exc:
            print(f"could not send alert: {exc}")
    print(f"alert (no channel): {text}")
    return False


def _last_available():
    raw = store.get_setting("last_available_json", "[]")
    try:
        items = json.loads(raw)
    except Exception:
        items = []
    return [i for i in items if isinstance(i, dict) and "word" in i]


def _save_last_available(items):
    store.set_setting("last_available_json", json.dumps(items[:20]))


async def _update_live_board():
    """Edit the live board message in place, or post it if missing."""
    channel_id = store.get_setting("live_board_channel_id")
    message_id = store.get_setting("live_board_message_id")
    channel = None
    if channel_id:
        try:
            channel = bot.get_channel(int(channel_id))
        except Exception:
            channel = None
    if channel is None:
        channel = _alert_channel()
    if channel is None:
        return False
    last_at = store.get_setting("last_trending_at")
    next_trending = store.get_setting("next_trending_at")
    next_scan = None
    for key in ("next_trending_at", "next_watch_at"):
        value = store.get_setting(key)
        if value:
            try:
                ts = int(value)
            except ValueError:
                continue
            next_scan = ts if next_scan is None else min(next_scan, ts)
    embed = build_live_board(
        _last_available(), store.list_watchlist(),
        int(last_at) if last_at else None, next_scan)
    message = None
    if message_id:
        try:
            message = await channel.fetch_message(int(message_id))
        except Exception:
            message = None
    try:
        if message is not None:
            await message.edit(embed=embed)
        else:
            message = await channel.send(embed=embed)
            store.set_setting("live_board_channel_id", str(channel.id))
            store.set_setting("live_board_message_id", str(message.id))
            try:
                await message.pin()
            except Exception:
                pass
        return True
    except Exception as exc:
        print(f"could not update live board: {exc}")
        return False


async def _check_watchlist(session, alert=True):
    """Re-check the watchlist, alert on any flip to available.
    Returns the list of newly available codes."""
    watchlist = store.list_watchlist()
    newly = []
    for code in sorted(watchlist):
        before = watchlist[code].get("status", "unknown")
        status, _retry = await check_code_cached(
            session, code, cache=check_cache, limiter=limiter)
        store.bump_stat("checks_done")
        store.record_checked(code, status)
        if status == RATE_LIMITED:
            store.bump_stat("rate_limited")
            break
        store.set_status(code, status)
        if status == AVAILABLE and before != AVAILABLE:
            store.record_found(code, AVAILABLE)
            newly.append(code)
            if alert:
                await _send_alert(
                    f"`{code}` is available now.\n"
                    "server settings > vanity url")
    return newly


# --- events / background tasks ----------------------------------------------

@bot.event
async def on_ready():
    print(f"vanitywatch v2.4 is online as {bot.user} (tracker only)")
    try:
        synced = await bot.tree.sync()
        print(f"synced {len(synced)} slash commands")
    except Exception as exc:
        print(f"slash sync failed (prefix commands still work): {exc}")
    if not watch_scan.is_running():
        watch_scan.start()
    if not trending_scan.is_running():
        trending_scan.start()


@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandOnCooldown):
        await ctx.send(
            f"slow down — try again in {int(error.retry_after)}s.")
    elif isinstance(error, commands.CommandNotFound):
        pass
    else:
        print(f"command error: {error}")


@tasks.loop(hours=SCAN_HOURS)
async def watch_scan():
    """Re-check the watchlist every SCAN_HOURS (default 6h)."""
    await bot.wait_until_ready()
    if not store.list_watchlist():
        return
    async with aiohttp.ClientSession(trust_env=True) as session:
        await _check_watchlist(session, alert=True)
    store.set_setting("next_watch_at",
                      str(int(time.time() + SCAN_HOURS * 3600)))
    await _update_live_board()


@tasks.loop(hours=TRENDING_HOURS)
async def trending_scan():
    """Auto trending scan every TRENDING_HOURS (default 1h):
    pull trending cool words, check the top 20, update the live
    board in place. Also re-checks the watchlist so a flip is
    caught within the hour, not only every 6 hours."""
    await bot.wait_until_ready()
    async with aiohttp.ClientSession(trust_env=True) as session:
        ranked, live = await engine.get_trending(
            session, limit=20, lengths=DEFAULT_LENGTHS)
    if not ranked:
        return
    now = int(time.time())
    store.set_setting("last_trending_at", str(now))
    store.set_setting("last_trending_live", "live" if live else "offline")
    store.set_setting("next_trending_at",
                      str(int(now + TRENDING_HOURS * 3600)))
    recent = store.recently_checked(hours=24)
    codes, _seen = filter_recently_checked(
        [item["word"] for item in ranked], recent)
    async with aiohttp.ClientSession(trust_env=True) as session:
        results, _limited = await _check_many(session, codes)
        await _check_watchlist(session, alert=True)
    by_code = dict(results)
    available = [{"word": item["word"],
                  "brand_score": item["brand_score"]}
                 for item in ranked
                 if by_code.get(item["word"]) == AVAILABLE]
    if available:
        _save_last_available(available)
    await _update_live_board()


# --- prefix command group ---------------------------------------------------

@bot.group(name="vanity", invoke_without_command=True)
async def vanity(ctx):
    """VanityWatch commands. Try `!vanity help`."""
    await ctx.send(embed=make_embed(
        "vanitywatch",
        "tracker only, never claims.\n"
        "try `!vanity help` for the list, `!vanity cool` for cool "
        "4-6 letter words, or `!vanity trending` for trending words.",
        colour=BRONZE, requested_by=_requested(ctx)))


@vanity.command(name="help")
async def vanity_help(ctx):
    counts = count_by_length()
    await ctx.send(embed=make_embed(
        "vanitywatch — help",
        "`!vanity check <code>` — check one code\n"
        "`!vanity trending [limit]` — trending cool words, checked live\n"
        "`!vanity cool [limit]` — cool 4-6 letter words, checked live\n"
        "`!vanity watch <code>` — watch a code (max 25)\n"
        "`!vanity unwatch <code>` — stop watching a code\n"
        "`!vanity list` — your watchlist\n"
        "`!vanity setup #channel` — alert channel + live board\n"
        "`!vanity live` — post the live board here\n"
        "`!vanity stats` — checks, finds, last scan\n"
        "\n"
        f"{count_cool()} cool words "
        f"({counts['4']} x 4, {counts['5']} x 5, {counts['6']} x 6). "
        "all lowercase, 4-6 letters only.\n"
        "claim by hand: server settings > vanity url "
        "(level 3 boosted server).",
        colour=BRONZE, requested_by=_requested(ctx)))


@vanity.command(name="check")
async def vanity_check(ctx, code: str = None):
    if not code:
        await ctx.send("usage: `!vanity check <code>`")
        return
    ok, clean = validate_code(code)
    if not ok:
        await ctx.send(clean)
        return
    async with aiohttp.ClientSession(trust_env=True) as session:
        status, retry_after = await check_code_cached(
            session, clean, cache=check_cache, limiter=limiter)
    store.bump_stat("checks_done")
    store.record_checked(clean, status)
    if status == TAKEN:
        await ctx.send(embed=make_embed(
            "check", f"`{clean}` — taken.", colour=BLACK,
            requested_by=_requested(ctx)))
    elif status == AVAILABLE:
        store.bump_stat("available_found")
        store.record_found(clean, AVAILABLE)
        await ctx.send(embed=make_embed(
            "check", f"`{clean}` — available.\n"
            "server settings > vanity url",
            colour=GREEN, requested_by=_requested(ctx)))
    elif status == RATE_LIMITED:
        store.bump_stat("rate_limited")
        wait = f" — try again in about {int(retry_after)}s" if retry_after else ""
        await ctx.send(embed=make_embed(
            "check", f"`{clean}` — rate-limited by discord{wait}.",
            colour=YELLOW, requested_by=_requested(ctx)))
    else:
        await ctx.send(embed=make_embed(
            "check", f"`{clean}` — could not check right now.",
            colour=RED, requested_by=_requested(ctx)))


@vanity.command(name="watch")
async def vanity_watch(ctx, code: str = None):
    if not code:
        await ctx.send("usage: `!vanity watch <code>`")
        return
    ok, result = store.add_watch(code, channel_id=ctx.channel.id)
    if not ok:
        await ctx.send(result)
        return
    await ctx.send(embed=make_embed(
        "watch", f"watching `{result}` ({store.watchlist_size()}/"
        f"{MAX_WATCHLIST}).\n"
        "i will post here if it flips to available.",
        colour=BRONZE, requested_by=_requested(ctx)))
    await _update_live_board()


@vanity.command(name="unwatch")
async def vanity_unwatch(ctx, code: str = None):
    if not code:
        await ctx.send("usage: `!vanity unwatch <code>`")
        return
    ok, result = store.remove_watch(code)
    if not ok:
        await ctx.send(result)
        return
    await ctx.send(embed=make_embed(
        "unwatch", f"stopped watching `{result}`.",
        colour=BRONZE, requested_by=_requested(ctx)))
    await _update_live_board()


@vanity.command(name="list")
async def vanity_list(ctx):
    watchlist = store.list_watchlist()
    if not watchlist:
        await ctx.send(embed=make_embed(
            "watchlist", "empty — add one with `!vanity watch <code>`.",
            colour=BRONZE, requested_by=_requested(ctx)))
        return
    lines = [f"`{code}` — {info.get('status', 'unknown')}"
             for code, info in sorted(watchlist.items())]
    lines.append(f"{len(watchlist)}/{MAX_WATCHLIST} watched. "
                 f"re-checked every {SCAN_HOURS:g}h.")
    await _send_paged(ctx, "watchlist", lines)


async def _run_trending(ctx, limit=20):
    """Shared body for !vanity trending."""
    limit = max(1, min(int(limit), MAX_CHECKS_PER_SCAN))
    async with aiohttp.ClientSession(trust_env=True) as session:
        ranked, live = await engine.get_trending(
            session, limit=limit, lengths=DEFAULT_LENGTHS)
    # Defensive: only 4-6 letter words ever reach output, even if
    # a source returns something longer.
    ranked = [item for item in ranked
              if len(item.get("word", "")) in (4, 5, 6)]
    if not ranked:
        await ctx.send(embed=make_embed(
            "trending", "could not pull trending words right now.",
            colour=RED, requested_by=_requested(ctx)))
        return
    source_note = "live" if live else "offline"
    now = int(time.time())
    store.set_setting("last_trending_at", str(now))
    store.set_setting("last_trending_live", "live" if live else "offline")
    recent = store.recently_checked(hours=24)
    fresh_codes, already_seen = filter_recently_checked(
        [item["word"] for item in ranked], recent)
    ranked = [item for item in ranked if item["word"] in fresh_codes]
    to_check, skipped = limit_scan(fresh_codes)
    async with aiohttp.ClientSession(trust_env=True) as session:
        results, rate_limited = await _check_many(session, to_check)
    by_code = dict(results)
    available = [item for item in ranked
                 if by_code.get(item["word"]) == AVAILABLE]
    taken = [item for item in ranked
             if by_code.get(item["word"]) == TAKEN]
    lines = [f"trending 4-6 letter words ({source_note}, "
             f"{len(to_check)} checked, "
             f"{len(already_seen)} skipped — checked in the last 24h)"]
    if available:
        lines.append("")
        lines.append("available")
        lines += word_lines(available)
        lines.append("server settings > vanity url")
        _save_last_available(
            [{"word": i["word"], "brand_score": i["brand_score"]}
             for i in available])
    else:
        lines.append("")
        lines.append("nothing available in this batch.")
    if taken:
        lines.append("")
        lines.append("taken")
        lines += word_lines(taken[:10])
    if skipped:
        lines.append(f"skipped {skipped} — max {MAX_CHECKS_PER_SCAN} per run.")
    if rate_limited:
        lines.append("stopped early — rate-limited by discord.")
    colour = GREEN if available else BRONZE
    await _send_paged(ctx, "trending", lines, colour=colour)
    await _update_live_board()


@vanity.command(name="trending")
@commands.cooldown(1, 60, commands.BucketType.guild)
async def vanity_trending(ctx, limit: int = 20):
    await _run_trending(ctx, limit)


async def _run_cool(ctx, limit=20):
    """Shared body for !vanity cool."""
    limit = max(1, min(int(limit), MAX_CHECKS_PER_SCAN))
    words = all_words()
    try:
        run_no = int(store.get_setting("cool_run_count", "0") or 0) + 1
    except ValueError:
        run_no = 1
    store.set_setting("cool_run_count", str(run_no))
    seed = f"{datetime.date.today().isoformat()}#{run_no}"
    rotated = rotate_cool_list(words, seed=seed)
    recent = store.recently_checked(hours=24)
    fresh, already_seen = filter_recently_checked(rotated, recent)
    ranked = rank_cool_words(fresh, limit=limit)
    codes = [item["word"] for item in ranked]
    to_check, skipped = limit_scan(codes)
    async with aiohttp.ClientSession(trust_env=True) as session:
        results, rate_limited = await _check_many(session, to_check)
    by_code = dict(results)
    available = [item for item in ranked
                 if by_code.get(item["word"]) == AVAILABLE]
    taken = [item for item in ranked
             if by_code.get(item["word"]) == TAKEN]
    lines = [f"cool 4-6 letter words ({len(to_check)} checked, "
             f"{len(already_seen)} skipped — checked in the last 24h)"]
    if available:
        lines.append("")
        lines.append("available")
        lines += word_lines(available)
        lines.append("server settings > vanity url")
        _save_last_available(
            [{"word": i["word"], "brand_score": i["brand_score"]}
             for i in available])
    else:
        lines.append("")
        lines.append("nothing available in this batch — run it again "
                     "for the next batch.")
    if taken:
        lines.append("")
        lines.append("taken")
        lines += word_lines(taken[:10])
    if skipped:
        lines.append(f"skipped {skipped} — max {MAX_CHECKS_PER_SCAN} per run.")
    if rate_limited:
        lines.append("stopped early — rate-limited by discord.")
    colour = GREEN if available else BRONZE
    await _send_paged(ctx, "cool", lines, colour=colour)
    await _update_live_board()


@vanity.command(name="cool")
@commands.cooldown(1, 60, commands.BucketType.guild)
async def vanity_cool(ctx, limit: int = 20):
    await _run_cool(ctx, limit)


@vanity.command(name="setup")
async def vanity_setup(ctx, channel: discord.TextChannel = None):
    if channel is None:
        await ctx.send("usage: `!vanity setup #channel`")
        return
    store.set_alert_channel(channel.id)
    store.set_setting("live_board_channel_id", str(channel.id))
    await ctx.send(embed=make_embed(
        "setup", f"alerts + live board go to {channel.mention}.",
        colour=BRONZE, requested_by=_requested(ctx)))
    # Post the live board in the new channel.
    try:
        embed = build_live_board(
            _last_available(), store.list_watchlist(),
            None, None, requested_by=_requested(ctx))
        message = await channel.send(embed=embed)
        store.set_setting("live_board_message_id", str(message.id))
        try:
            await message.pin()
        except Exception:
            pass
    except Exception as exc:
        print(f"could not post live board: {exc}")


@vanity.command(name="live")
async def vanity_live(ctx):
    """Post (or refresh) the live board in this channel."""
    store.set_setting("live_board_channel_id", str(ctx.channel.id))
    ok = await _update_live_board()
    if not ok:
        await ctx.send(embed=make_embed(
            "live board", "could not post the live board here.",
            colour=RED, requested_by=_requested(ctx)))
        return
    await ctx.send(embed=make_embed(
        "live board", "live board is up — it updates in place on "
        "every scan.",
        colour=BRONZE, requested_by=_requested(ctx)))


@vanity.command(name="stats")
async def vanity_stats(ctx):
    stats = store.get_stats()
    counts = count_by_length()
    last_at = store.get_setting("last_trending_at")
    last_live = store.get_setting("last_trending_live", "never run")
    next_trending = store.get_setting("next_trending_at")
    next_watch = store.get_setting("next_watch_at")
    lines = [
        f"checks done: {stats.get('checks_done', 0)}",
        f"available found: {stats.get('available_found', 0)}",
        f"rate-limited: {stats.get('rate_limited', 0)}",
        f"watchlist: {store.watchlist_size()}/{MAX_WATCHLIST}",
        f"cool words: {count_cool()} "
        f"({counts['4']} x 4, {counts['5']} x 5, {counts['6']} x 6)",
        f"checked in the last 24h: {len(store.recently_checked())}",
        f"last trending run: "
        f"{f'<t:{last_at}:R>' if last_at else 'never run'} ({last_live})",
        f"next trending scan: "
        f"{f'<t:{next_trending}:R>' if next_trending else '—'}",
        f"next watchlist re-check: "
        f"{f'<t:{next_watch}:R>' if next_watch else '—'}",
        f"rate limit: 1 check per {CHECK_DELAY_SECONDS:g}s, "
        f"max {MAX_CHECKS_PER_SCAN} per scan",
    ]
    await _send_paged(ctx, "stats", lines)


# --- slash commands ---------------------------------------------------------

vanity_slash = app_commands.Group(name="vanity",
                                  description="vanitywatch — tracker only")


def _slash_ctx(interaction):
    # Context.from_interaction is sync in discord.py 2.7.
    return commands.Context.from_interaction(interaction)


@vanity_slash.command(name="check", description="check if one code looks available")
@app_commands.describe(code="the code to check, e.g. aura")
async def slash_check(interaction: discord.Interaction, code: str):
    await interaction.response.defer()
    ctx = _slash_ctx(interaction)
    await vanity_check.callback(ctx, code)


@vanity_slash.command(name="trending", description="trending cool 4-6 letter words, checked live")
@app_commands.describe(limit="how many to check (max 60)")
async def slash_trending(interaction: discord.Interaction, limit: int = 20):
    await interaction.response.defer()
    ctx = _slash_ctx(interaction)
    await _run_trending(ctx, limit)


@vanity_slash.command(name="cool", description="cool 4-6 letter words, checked live")
@app_commands.describe(limit="how many to check (max 60)")
async def slash_cool(interaction: discord.Interaction, limit: int = 20):
    await interaction.response.defer()
    ctx = _slash_ctx(interaction)
    await _run_cool(ctx, limit)


@vanity_slash.command(name="watch", description="watch a code")
@app_commands.describe(code="the code to watch")
async def slash_watch(interaction: discord.Interaction, code: str):
    await interaction.response.defer()
    ctx = _slash_ctx(interaction)
    await vanity_watch.callback(ctx, code)


@vanity_slash.command(name="unwatch", description="stop watching a code")
@app_commands.describe(code="the code to stop watching")
async def slash_unwatch(interaction: discord.Interaction, code: str):
    await interaction.response.defer()
    ctx = _slash_ctx(interaction)
    await vanity_unwatch.callback(ctx, code)


@vanity_slash.command(name="list", description="your watchlist")
async def slash_list(interaction: discord.Interaction):
    await interaction.response.defer()
    ctx = _slash_ctx(interaction)
    await vanity_list.callback(ctx)


@vanity_slash.command(name="setup", description="set the alert channel + live board")
@app_commands.describe(channel="the channel for alerts and the live board")
async def slash_setup(interaction: discord.Interaction,
                      channel: discord.TextChannel):
    await interaction.response.defer()
    ctx = _slash_ctx(interaction)
    await vanity_setup.callback(ctx, channel)


@vanity_slash.command(name="live", description="post the live board here")
async def slash_live(interaction: discord.Interaction):
    await interaction.response.defer()
    ctx = _slash_ctx(interaction)
    await vanity_live.callback(ctx)


@vanity_slash.command(name="stats", description="vanitywatch stats")
async def slash_stats(interaction: discord.Interaction):
    await interaction.response.defer()
    ctx = _slash_ctx(interaction)
    await vanity_stats.callback(ctx)


@vanity_slash.command(name="help", description="command list")
async def slash_help(interaction: discord.Interaction):
    await interaction.response.defer()
    ctx = _slash_ctx(interaction)
    await vanity_help.callback(ctx)


bot.tree.add_command(vanity_slash)


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("missing DISCORD_TOKEN — set it in railway variables (see README.md).")
    bot.run(TOKEN)

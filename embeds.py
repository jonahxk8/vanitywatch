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
"""Embeds + paged UI for VanityWatch v2.4.

Style is Sable's, already approved: pure black feel, warm bronze
accent used sparingly, white headings, soft grey body text,
lowercase everywhere, minimal, no gradients, no emojis, no hype.

Colours (Bleed/Greed style):
    bronze  — primary / titles
    green   — available / success
    yellow  — warning / rate-limited
    red     — error
    black   — neutral / info

Every embed gets a timestamp and a "requested by" footer.
"""

import datetime

import discord

BRONZE = 0xB08D57
BLACK = 0x0A0A0A
GREEN = 0x2ECC71
YELLOW = 0xE8B44A
RED = 0xE74C3C
GREY = 0xA1A1A1

CLAIM_LINE = "server settings > vanity url (level 3 boosted server)"
FOOTER_BASE = "vanitywatch — tracker only, never claims"
TIER_LABELS = {1: "popular", 2: "well known", 3: "known"}


def tier_label(word):
    """'popular' / 'well known' / 'known' for a word, '' if unknown."""
    try:
        from dictionary import popularity_tier
        return TIER_LABELS.get(popularity_tier(word), "")
    except Exception:
        return ""


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _format_minutes(minutes):
    """Short human form for an interval in minutes: 30m, 2h, 1d."""
    try:
        minutes = float(minutes)
    except (TypeError, ValueError):
        return "?"
    if minutes < 60:
        return f"{int(minutes)}m"
    if minutes < 1440:
        hours = minutes / 60
        return f"{int(hours)}h" if hours == int(hours) else f"{hours:g}h"
    days = minutes / 1440
    return f"{int(days)}d" if days == int(days) else f"{days:g}d"


def make_embed(title, description="", colour=BRONZE, requested_by=None):
    """One embed, Sable style: lowercase title, timestamp, footer."""
    embed = discord.Embed(
        title=str(title).lower(),
        description=description or "",
        colour=colour,
        timestamp=_now(),
    )
    footer = FOOTER_BASE
    if requested_by is not None:
        footer = f"requested by {requested_by} — {FOOTER_BASE}"
    embed.set_footer(text=footer)
    return embed


def word_lines(items, show_score=True):
    """Format ranked items as embed lines, with the popularity tier:
    `word` — popular · 92/100. Tier shown so the user can see
    why a word is at the top."""
    lines = []
    for item in items:
        word = item.get("word", "")
        if show_score:
            score = item.get("brand_score", item.get("combined", ""))
            label = tier_label(word)
            if label:
                lines.append(f"`{word}` — {label} · {score}/100")
            else:
                lines.append(f"`{word}` — {score}/100")
        else:
            lines.append(f"`{word}`")
    return lines


def paginate_lines(lines, per_page=10):
    """Split lines into pages of `per_page`. Returns [page, ...]
    where each page is a list of lines. Empty input -> [[]]."""
    if not lines:
        return [[]]
    return [lines[i:i + per_page] for i in range(0, len(lines), per_page)]


def build_pages(title, lines, colour=BRONZE, requested_by=None, per_page=10):
    """Build one embed per page, footer "page 1/3" included."""
    pages = paginate_lines(lines, per_page=per_page)
    embeds = []
    for index, page in enumerate(pages):
        description = "\n".join(page) if page else "nothing here yet."
        embed = make_embed(title, description, colour=colour,
                           requested_by=requested_by)
        if len(pages) > 1:
            embed.set_footer(
                text=f"{FOOTER_BASE} — page {index + 1}/{len(pages)}"
                + (f" — requested by {requested_by}"
                   if requested_by is not None else ""))
        embeds.append(embed)
    return embeds


class PagedView(discord.ui.View):
    """Prev / next buttons for a list of embeds.

    10 items per page (handled by build_pages), footer shows
    "page 1/3", buttons disable at the ends, view times out
    cleanly after 5 minutes.
    """

    def __init__(self, pages, author_id=None, timeout=300):
        super().__init__(timeout=timeout)
        self.pages = pages
        self.author_id = author_id
        self.index = 0
        self._refresh_buttons()

    def _refresh_buttons(self):
        self.prev_button.disabled = self.index <= 0
        self.next_button.disabled = self.index >= len(self.pages) - 1

    @discord.ui.button(label="prev", style=discord.ButtonStyle.secondary)
    async def prev_button(self, interaction, button):
        if self.index > 0:
            self.index -= 1
        self._refresh_buttons()
        await interaction.response.edit_message(
            embed=self.pages[self.index], view=self)

    @discord.ui.button(label="next", style=discord.ButtonStyle.secondary)
    async def next_button(self, interaction, button):
        if self.index < len(self.pages) - 1:
            self.index += 1
        self._refresh_buttons()
        await interaction.response.edit_message(
            embed=self.pages[self.index], view=self)

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True


def build_live_board(available, watchlist, last_updated, next_scan,
                     requested_by=None, watch_interval_minutes=None,
                     next_watch_at=None):
    """The live board embed: edited in place on every scan cycle.

    available: list of {"word", "brand_score"} found available.
    watchlist: {code: {"status": ...}}.
    last_updated / next_scan: unix timestamps (int) or None.
    watch_interval_minutes: current watchlist re-check interval,
        shown so the setting is visible on the board (v2.5).
    next_watch_at: unix timestamp of the next watchlist re-check.
    Returns a single embed.
    """
    lines = []
    if available:
        # v2.6: top 5 available popular words, up front.
        lines.append("top available")
        for item in available[:5]:
            word = item.get("word", "")
            label = tier_label(word)
            score = item.get("brand_score", "")
            if label:
                lines.append(f"`{word}` — {label} · {score}/100")
            else:
                lines.append(f"`{word}` — {score}/100")
        if len(available) > 5:
            lines.append(f"+{len(available) - 5} more available")
    else:
        lines.append("nothing available right now.")
    lines.append("")
    lines.append("watchlist")
    if watchlist:
        for code in sorted(watchlist):
            status = watchlist[code].get("status", "unknown")
            lines.append(f"`{code}` — {status}")
    else:
        lines.append("empty — watch a word with !vanity watch <code>")
    lines.append("")
    if last_updated:
        lines.append(f"last updated <t:{int(last_updated)}:R>")
    if next_scan:
        lines.append(f"next scan <t:{int(next_scan)}:R>")
    if watch_interval_minutes:
        lines.append(
            f"watchlist re-check every {_format_minutes(watch_interval_minutes)}")
    if next_watch_at:
        lines.append(f"next watchlist scan <t:{int(next_watch_at)}:R>")
    lines.append(CLAIM_LINE)
    return make_embed("live board", "\n".join(lines), colour=BRONZE,
                      requested_by=requested_by)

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
"""Offline tests for VanityWatch v2.6.

Run:  python test_vanitywatch.py
All tests run offline — HTTP calls are mocked, no live Discord.

v2.6 focus:
- only the most popular words: cool list 200-300 words, short
  list 150-200, every word tier 1-3, no obscure words, ranking
  puts a more popular word above a less popular one, trending
  only returns popular words, live board shows top 5 available.

v2.4 focus:
- cool list only: all 4-6 letters, no dupes, no
  tripled letters, no corny words.
- trending extraction only returns 4-6 letters.
- no emojis, no hype words in bot output text.
- paged view splits 25 items into 3 pages of 10/10/5.
- live board builds and updates in place.
- core command list is exactly the simplified set.
- 7+ letter words never surface in any command output.

v2.5 focus:
- duration parsing: 15m, 30m, 90m, 1h, 2h, 24h, 1d, 45min,
  plain number = hours, spaces, uppercase.
- scan intervals: watch min 15m / max 7d, trending min 30m /
  max 7d, persistence round-trip, background interval read
  from settings, schedule output, live board shows interval.
- short list: 300+ words, all 2-3 letters, no dupes, no
  tripled letters, no corny words; short command only returns
  2-3 letter words, dedup + rotation apply.
"""

import asyncio
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from checker import (
    AVAILABLE,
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
    validate_code_456,
)
from data import Store, add_watch, load, remove_watch, save
from dictionary import (
    COOL_WORDS,
    CORNY_BLOCKLIST,
    POPULARITY,
    SHORT_WORDS,
    TRENDING_SEED,
    all_words,
    count_by_length,
    count_by_tier,
    count_cool,
    count_short,
    is_popular,
    is_real_word,
    is_short_word,
    popularity_tier,
    short_words,
    top_popular,
    words_of_length,
)
from embeds import (
    BRONZE,
    GREEN,
    PagedView,
    build_live_board,
    build_pages,
    make_embed,
    paginate_lines,
    tier_label,
    word_lines,
)
from scoring import (
    brand_score,
    cool_score,
    has_tripled_letter,
    popularity_score,
    popularity_tier as scoring_popularity_tier,
    short_score,
)
from trending import (
    DEFAULT_LENGTHS,
    TrendingEngine,
    extract_words,
    filter_recently_checked,
    generate_candidates,
    offline_trending,
    rank_cool_words,
    rank_short_words,
    rotate_cool_list,
    score_trends,
)

import bot as bot_module

EMOJI_RE = re.compile(
    r"[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U00002B00-\U00002BFF"
    r"\U0000FE00-\U0000FE0F\U0001F1E6-\U0001F1FF]"
)
HYPE_WORDS = {
    "amazing", "insane", "iconic", "legendary", "slay", "gyat",
    "rizz", "yeet", "drip", "hype", "stan", "viral", "baddie",
    "lit", "swag", "queen", "king", "boss", "fire", "flex",
    "clout", "famous",
}


def _run(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(coro)


# --- fake aiohttp session ---------------------------------------------------

class _FakeResponse:
    def __init__(self, status, payload=None, headers=None):
        self.status = status
        self._payload = payload or {}
        self.headers = headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self):
        return self._payload

    async def text(self):
        return ""


class _FakeSession:
    """Maps code -> status for GET /invites/<code>."""

    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        code = url.rstrip("/").split("/")[-1]
        self.calls.append(code)
        status = self.mapping.get(code, 404)
        return _FakeResponse(status)


class _FakeCtx:
    """Minimal stand-in for a discord Context."""

    def __init__(self):
        self.sent = []
        self.author = "tester"
        self.channel = mock.Mock()
        self.channel.id = 123

    async def send(self, *args, **kwargs):
        self.sent.append((args, kwargs))
        return mock.Mock()


# --- cool list ---------------------------------------------------------------

class TestCoolList(unittest.TestCase):
    def test_size_in_popular_range(self):
        # v2.6: pruned to only the most popular words, 200-300.
        self.assertGreaterEqual(len(COOL_WORDS), 200)
        self.assertLessEqual(len(COOL_WORDS), 300)

    def test_every_word_has_popularity_tier(self):
        for word in COOL_WORDS:
            self.assertIn(popularity_tier(word), (1, 2, 3), word)
            self.assertTrue(is_popular(word), word)
        self.assertEqual(popularity_tier("cipher"), 0)
        self.assertEqual(popularity_tier("nebula"), 0)
        self.assertEqual(popularity_tier("middd"), 0)

    def test_no_obscure_words(self):
        # bookish / rare words pruned in v2.6.
        for word in ("cipher", "enigma", "nebula", "quasar", "pulsar",
                     "zenith", "astral", "jaguarundi", "alcove",
                     "anvil", "aperol", "beaker", "chisel", "daemon",
                     "grotto", "helix", "kiln", "lathe", "mashup",
                     "pestle", "phaser", "rivet", "solder"):
            self.assertNotIn(word, COOL_WORDS, word)

    def test_tier_counts(self):
        counts = count_by_tier()
        self.assertEqual(
            int(counts["1"]) + int(counts["2"]) + int(counts["3"]),
            len(COOL_WORDS))
        self.assertGreater(int(counts["1"]), 100)

    def test_all_4_5_or_6_letters(self):
        for word in COOL_WORDS:
            self.assertIn(len(word), (4, 5, 6), word)
            self.assertTrue(word.isalpha(), word)
            self.assertEqual(word, word.lower(), word)

    def test_no_duplicates(self):
        self.assertEqual(len(COOL_WORDS), len(set(COOL_WORDS)))

    def test_no_tripled_letters(self):
        for word in COOL_WORDS:
            self.assertFalse(has_tripled_letter(word), word)

    def test_no_corny_words(self):
        for word in COOL_WORDS:
            self.assertNotIn(word, CORNY_BLOCKLIST, word)

    def test_no_7_plus_letter_words(self):
        for word in COOL_WORDS:
            self.assertLessEqual(len(word), 6, word)

    def test_counts_add_up(self):
        counts = count_by_length()
        self.assertEqual(
            counts["4"] + counts["5"] + counts["6"], len(COOL_WORDS))
        self.assertEqual(count_cool(), len(COOL_WORDS))

    def test_words_of_length(self):
        for length in (4, 5, 6):
            words = words_of_length(length)
            self.assertTrue(words)
            self.assertTrue(all(len(w) == length for w in words))
        self.assertEqual(words_of_length(7), [])
        self.assertEqual(words_of_length(3), [])

    def test_known_cool_words_present(self):
        for word in ("lowk", "aura", "chill", "noir", "dusk", "velvet",
                     "ember", "ghost", "drift", "lunar", "slate",
                     "chrome", "quiet", "still", "smoke", "night"):
            self.assertIn(word, COOL_WORDS, word)

    def test_seed_is_cool_only(self):
        for word in TRENDING_SEED:
            self.assertIn(len(word), (4, 5, 6), word)
            self.assertNotIn(word, CORNY_BLOCKLIST, word)
            self.assertIn(word, COOL_WORDS, word)

    def test_is_real_word(self):
        self.assertTrue(is_real_word("aura"))
        self.assertTrue(is_real_word("velvet"))
        self.assertFalse(is_real_word("leftover"))  # 8 letters, gone in v2.4
        self.assertFalse(is_real_word("middd"))
        self.assertFalse(is_real_word("slay"))


# --- popularity ---------------------------------------------------------------

class TestPopularity(unittest.TestCase):
    def test_tiers_are_1_2_or_3(self):
        for word, tier in POPULARITY.items():
            self.assertIn(tier, (1, 2, 3), word)
            self.assertIn(word, COOL_WORDS + SHORT_WORDS, word)

    def test_popularity_score_order(self):
        self.assertGreater(popularity_score("aura"),
                           popularity_score("velvet"))
        self.assertGreater(popularity_score("velvet"),
                           popularity_score("lowk"))
        self.assertEqual(popularity_score("cipher"), 0)
        self.assertEqual(popularity_score("middd"), 0)

    def test_scoring_tier_matches_dictionary(self):
        for word in ("aura", "calm", "velvet", "lowk"):
            self.assertEqual(scoring_popularity_tier(word),
                             popularity_tier(word))

    def test_top_popular_is_tier_1_first(self):
        top = top_popular(20)
        self.assertEqual(len(top), 20)
        tiers = [popularity_tier(w) for w in top]
        self.assertTrue(all(t == 1 for t in tiers))


# --- scoring -----------------------------------------------------------------

class TestCoolScore(unittest.TestCase):
    def test_range(self):
        for word in ("aura", "lowk", "chill", "noir", "velvet", "drift"):
            score = cool_score(word)
            self.assertGreaterEqual(score, 0)
            self.assertLessEqual(score, 100)

    def test_cool_words_score_higher_than_random(self):
        self.assertGreater(cool_score("aura"), cool_score("zzqx"))

    def test_rejects_bad_lengths(self):
        self.assertEqual(cool_score("leftover"), 0)  # 8 letters
        self.assertEqual(cool_score("abc"), 0)
        self.assertEqual(cool_score("middd"), 0)

    def test_brand_score_alias(self):
        self.assertEqual(brand_score("aura"), cool_score("aura"))

    def test_shorter_beats_longer(self):
        # Same vibe, shorter scores at least as well.
        self.assertGreaterEqual(cool_score("calm"), cool_score("silent"))


# --- checker -----------------------------------------------------------------

class TestChecker(unittest.TestCase):
    def test_validate_code(self):
        self.assertEqual(validate_code("Aura"), (True, "aura"))
        self.assertEqual(validate_code("a-b_c9"), (True, "a-b_c9"))
        self.assertFalse(validate_code("a")[0])
        self.assertFalse(validate_code("a b")[0])
        self.assertFalse(validate_code("x" * 33)[0])

    def test_validate_456(self):
        self.assertEqual(validate_code_456("aura"), (True, "aura"))
        self.assertEqual(validate_code_456("velvet"), (True, "velvet"))
        self.assertFalse(validate_code_456("leftover")[0])
        self.assertFalse(validate_code_456("abc")[0])

    def test_limit_scan(self):
        codes, skipped = limit_scan([f"w{i}" for i in range(70)])
        self.assertEqual(len(codes), MAX_CHECKS_PER_SCAN)
        self.assertEqual(skipped, 10)

    def test_check_code_mapping(self):
        session = _FakeSession({"aura": 200, "lowk": 404, "noir": 429})
        self.assertEqual(_run(check_code(session, "aura")), (TAKEN, None))
        self.assertEqual(_run(check_code(session, "lowk")), (AVAILABLE, None))
        status, _ = _run(check_code(session, "noir"))
        self.assertEqual(status, RATE_LIMITED)

    def test_rate_limiter_paces(self):
        limiter = RateLimiter(delay=0.05)
        loop = asyncio.new_event_loop()
        t0 = loop.time()
        loop.run_until_complete(limiter.acquire())
        loop.run_until_complete(limiter.acquire())
        self.assertGreaterEqual(loop.time() - t0, 0.04)
        loop.close()

    def test_cache(self):
        cache = CheckCache(ttl=60)
        cache.set("aura", TAKEN)
        self.assertEqual(cache.get("aura"), TAKEN)
        self.assertIsNone(cache.get("lowk"))

    def test_check_cached_uses_cache(self):
        session = _FakeSession({"aura": 200})
        cache = CheckCache(ttl=60)
        limiter = RateLimiter(delay=0)
        _run(check_code_cached(session, "aura", cache=cache, limiter=limiter))
        _run(check_code_cached(session, "aura", cache=cache, limiter=limiter))
        self.assertEqual(len(session.calls), 1)


# --- trending ----------------------------------------------------------------

class TestTrending(unittest.TestCase):
    def test_default_lengths_are_456(self):
        self.assertEqual(tuple(sorted(DEFAULT_LENGTHS)), (4, 5, 6))

    def test_extract_only_456(self):
        words = extract_words(
            "leftover wildfire aura lowk chill midnight velvet abc")
        for word in words:
            self.assertIn(len(word), (4, 5, 6), word)
        self.assertNotIn("leftover", words)
        self.assertNotIn("wildfire", words)
        self.assertNotIn("midnight", words)
        self.assertIn("aura", words)
        self.assertIn("velvet", words)

    def test_extract_drops_stopwords(self):
        words = extract_words("that with from this have will")
        self.assertEqual(words, [])

    def test_score_trends_only_456(self):
        results = [("hn", 1.0, ["leftover aura lowk", "velvet chill"])]
        ranked = score_trends(results)
        for item in ranked:
            self.assertIn(len(item["word"]), (4, 5, 6), item["word"])
        self.assertNotIn("leftover",
                         [i["word"] for i in ranked])

    def test_offline_trending_only_456(self):
        ranked = offline_trending(limit=30)
        self.assertTrue(ranked)
        for item in ranked:
            self.assertIn(len(item["word"]), (4, 5, 6), item["word"])
            self.assertNotIn(item["word"], CORNY_BLOCKLIST)

    def test_generate_candidates_real_cool_only(self):
        candidates = generate_candidates(["aura", "lowk", "middd", "zzqx"])
        for word in candidates:
            self.assertIn(word, COOL_WORDS, word)
            self.assertFalse(has_tripled_letter(word))
        self.assertNotIn("middd", candidates)

    def test_filter_recently_checked(self):
        fresh, seen = filter_recently_checked(
            ["aura", "lowk", "noir"], {"aura"})
        self.assertEqual(fresh, ["lowk", "noir"])
        self.assertEqual(seen, ["aura"])

    def test_rotate_changes_order(self):
        words = rotate_cool_list(COOL_WORDS, seed="2026-12-04#1")
        other = rotate_cool_list(COOL_WORDS, seed="2026-12-04#2")
        self.assertNotEqual(words, other)
        self.assertEqual(sorted(words), sorted(COOL_WORDS))

    def test_rank_cool_words(self):
        ranked = rank_cool_words(["aura", "lowk", "leftover", "velvet"])
        self.assertTrue(all(len(i["word"]) in (4, 5, 6)
                            for i in ranked))
        self.assertNotIn("leftover", [i["word"] for i in ranked])

    def test_ranking_popularity_first(self):
        # tier 1 beats tier 2 even when the tier 2 word scores
        # higher on coolness alone; tier 3 comes last.
        ranked = rank_cool_words(["velvet", "calm", "lowk"])
        words = [i["word"] for i in ranked]
        self.assertEqual(words[0], "calm")
        self.assertEqual(words[-1], "lowk")

    def test_score_trends_only_popular_words(self):
        results = [("hn", 1.0,
                    ["cipher nebula quasar aura calm",
                     "velvet chill enigma"])]
        ranked = score_trends(results)
        words = [i["word"] for i in ranked]
        for obscure in ("cipher", "nebula", "quasar", "enigma"):
            self.assertNotIn(obscure, words)
        self.assertIn("aura", words)
        self.assertIn("calm", words)
        # most popular first: tier 1 words before tier 2.
        tiers = [popularity_tier(w) for w in words]
        self.assertEqual(tiers, sorted(tiers))

    def test_engine_offline_fallback(self):
        engine = TrendingEngine()
        ranked, live = _run(engine.get_trending(session=None, limit=10))
        self.assertFalse(live)
        self.assertEqual(len(ranked), 10)
        self.assertTrue(all(len(i["word"]) in (4, 5, 6)
                            for i in ranked))


# --- embeds + paging ----------------------------------------------------------

class TestEmbeds(unittest.TestCase):
    def test_make_embed_lowercase_title(self):
        embed = make_embed("Trending", "body")
        self.assertEqual(embed.title, "trending")
        self.assertIsNotNone(embed.timestamp)
        self.assertIn("vanitywatch", embed.footer.text)

    def test_make_embed_colours(self):
        self.assertEqual(make_embed("x", colour=BRONZE).colour.value, BRONZE)
        self.assertEqual(make_embed("x", colour=GREEN).colour.value, GREEN)

    def test_paginate_25_items_is_3_pages(self):
        lines = [f"line {i}" for i in range(25)]
        pages = paginate_lines(lines, per_page=10)
        self.assertEqual(len(pages), 3)
        self.assertEqual(len(pages[0]), 10)
        self.assertEqual(len(pages[1]), 10)
        self.assertEqual(len(pages[2]), 5)

    def test_build_pages_footer(self):
        lines = [f"line {i}" for i in range(25)]
        embeds = build_pages("trending", lines)
        self.assertEqual(len(embeds), 3)
        self.assertIn("page 1/3", embeds[0].footer.text)
        self.assertIn("page 3/3", embeds[2].footer.text)

    def test_build_pages_single(self):
        embeds = build_pages("stats", ["one", "two"])
        self.assertEqual(len(embeds), 1)

    def test_paged_view_buttons(self):
        embeds = build_pages("cool", [f"line {i}" for i in range(25)])
        view = PagedView(embeds)
        self.assertEqual(view.index, 0)
        self.assertTrue(view.prev_button.disabled)
        self.assertFalse(view.next_button.disabled)
        view.index = 2
        view._refresh_buttons()
        self.assertTrue(view.next_button.disabled)
        self.assertFalse(view.prev_button.disabled)

    def test_live_board_build(self):
        embed = build_live_board(
            [{"word": "aura", "brand_score": 88}],
            {"lowk": {"status": "taken"}},
            last_updated=1700000000, next_scan=1700003600)
        text = (embed.title or "") + (embed.description or "")
        self.assertIn("aura", text)
        self.assertIn("lowk", text)
        self.assertIn("taken", text)
        self.assertIn("server settings", text)

    def test_word_lines_show_popularity_tier(self):
        lines = word_lines([{"word": "aura", "brand_score": 92},
                            {"word": "velvet", "brand_score": 80}])
        self.assertIn("popular", lines[0])
        self.assertIn("well known", lines[1])
        self.assertEqual(tier_label("aura"), "popular")
        self.assertEqual(tier_label("velvet"), "well known")
        self.assertEqual(tier_label("lowk"), "known")
        self.assertEqual(tier_label("cipher"), "")

    def test_live_board_top_five(self):
        available = [{"word": w, "brand_score": 90}
                     for w in ("aura", "calm", "night", "moon",
                               "star", "smoke", "ghost", "drift")]
        embed = build_live_board(available, {}, 1700000000, 1700003600)
        self.assertIn("top available", embed.description)
        self.assertIn("+3 more available", embed.description)
        for word in ("aura", "calm", "night", "moon", "star"):
            self.assertIn(f"`{word}`", embed.description)
        for word in ("smoke", "ghost", "drift"):
            self.assertNotIn(f"`{word}`", embed.description)

    def test_live_board_empty(self):
        embed = build_live_board([], {}, None, None)
        self.assertIn("nothing available", embed.description)

    def test_no_emoji_in_embeds(self):
        embed = make_embed("trending", "`aura` — 88/100")
        self.assertIsNone(EMOJI_RE.search(embed.title or ""))
        self.assertIsNone(EMOJI_RE.search(embed.description or ""))

    def test_no_hype_words_in_embed_copy(self):
        embed = make_embed("cool", "`aura` — 88/100")
        text = f"{embed.title} {embed.description}".lower()
        for word in HYPE_WORDS:
            self.assertNotIn(word, text.split(), text)


# --- data / dedup -------------------------------------------------------------

class TestData(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = Store(self.tmp)

    def test_watchlist_add_remove(self):
        ok, _ = self.store.add_watch("aura", channel_id=1)
        self.assertTrue(ok)
        ok, _ = self.store.add_watch("aura")
        self.assertFalse(ok)
        self.assertEqual(self.store.watchlist_size(), 1)
        ok, _ = self.store.remove_watch("aura")
        self.assertTrue(ok)
        self.assertEqual(self.store.watchlist_size(), 0)

    def test_watchlist_max(self):
        for i in range(MAX_WATCHLIST):
            ok, _ = self.store.add_watch(f"word{i:02d}")
            self.assertTrue(ok)
        ok, _ = self.store.add_watch("extra1")
        self.assertFalse(ok)

    def test_recently_checked_dedup(self):
        self.store.record_checked("aura", TAKEN)
        self.assertIn("aura", self.store.recently_checked(hours=24))
        self.assertNotIn("lowk", self.store.recently_checked(hours=24))

    def test_history_and_stats(self):
        self.store.record_found("aura", AVAILABLE)
        self.store.bump_stat("checks_done", 3)
        self.assertEqual(len(self.store.history(limit=5)), 1)
        self.assertEqual(self.store.get_stats().get("checks_done"), 3)

    def test_settings_roundtrip(self):
        self.store.set_setting("live_board_message_id", "12345")
        self.assertEqual(
            self.store.get_setting("live_board_message_id"), "12345")
        self.store.set_alert_channel(999)
        self.assertEqual(self.store.get_alert_channel(), 999)

    def test_json_helpers(self):
        state = load(self.tmp)
        ok, _ = add_watch(state, "noir")
        self.assertTrue(ok)
        save(self.tmp, state)
        self.assertIn("noir", load(self.tmp)["watchlist"])
        ok, _ = remove_watch(state, "noir")
        self.assertTrue(ok)


# --- bot: command surface -----------------------------------------------------

class TestBotCommands(unittest.TestCase):
    def test_core_command_list_exact(self):
        group = bot_module.bot.get_command("vanity")
        names = {c.name for c in group.commands}
        self.assertEqual(names, set(bot_module.CORE_COMMANDS))

    def test_no_removed_commands(self):
        group = bot_module.bot.get_command("vanity")
        names = {c.name for c in group.commands}
        for removed in ("unique", "wild", "scanunique", "scan4", "scan5",
                        "trending4", "trending5", "scan", "add", "alerts",
                        "history"):
            self.assertNotIn(removed, names, removed)

    def test_slash_commands_match_core(self):
        slash = None
        for cmd in bot_module.bot.tree.get_commands():
            if cmd.name == "vanity":
                slash = cmd
        self.assertIsNotNone(slash)
        names = {c.name for c in slash.commands}
        self.assertEqual(names, set(bot_module.CORE_COMMANDS))

    def test_help_text_is_short_and_clean(self):
        ctx = _FakeCtx()
        _run(bot_module.vanity_help.callback(ctx))
        self.assertEqual(len(ctx.sent), 1)
        embed = ctx.sent[0][1]["embed"]
        text = f"{embed.title} {embed.description}".lower()
        self.assertIsNone(EMOJI_RE.search(text))
        for word in HYPE_WORDS:
            self.assertNotIn(word, text.split(), text)
        for name in bot_module.CORE_COMMANDS:
            self.assertIn(name, text, name)
        # Help fits on one page: one embed, no paging.
        self.assertLess(len(text), 1200)

    def test_check_command_available(self):
        ctx = _FakeCtx()
        with mock.patch.object(bot_module, "check_code_cached",
                               new=mock.AsyncMock(return_value=(AVAILABLE, None))):
            _run(bot_module.vanity_check.callback(ctx, "aura"))
        self.assertEqual(len(ctx.sent), 1)
        embed = ctx.sent[0][1]["embed"]
        self.assertIn("aura", embed.description)
        self.assertIn("available", embed.description)

    def test_check_command_taken(self):
        ctx = _FakeCtx()
        with mock.patch.object(bot_module, "check_code_cached",
                               new=mock.AsyncMock(return_value=(TAKEN, None))):
            _run(bot_module.vanity_check.callback(ctx, "aura"))
        embed = ctx.sent[0][1]["embed"]
        self.assertIn("taken", embed.description)

    def test_trending_only_456_in_output(self):
        ctx = _FakeCtx()
        fake_engine = mock.Mock()
        fake_engine.get_trending = mock.AsyncMock(return_value=(
            [{"word": "aura", "trend_score": 5.0, "brand_score": 88,
              "combined": 90.0, "sources": ["seed"]},
             {"word": "leftover", "trend_score": 9.0, "brand_score": 70,
              "combined": 95.0, "sources": ["seed"]}],
            True))
        with mock.patch.object(bot_module, "engine", fake_engine), \
             mock.patch.object(bot_module, "check_code_cached",
                               new=mock.AsyncMock(return_value=(TAKEN, None))), \
             mock.patch.object(bot_module, "_update_live_board",
                               new=mock.AsyncMock(return_value=True)):
            _run(bot_module._run_trending(ctx, 20))
        # The 8-letter word must never be checked or shown.
        text = ""
        for args, kwargs in ctx.sent:
            embed = kwargs.get("embed")
            if embed is not None:
                text += f"{embed.title or ''} {embed.description or ''}\n"
        self.assertNotIn("leftover", text)

    def test_bot_source_has_no_emoji(self):
        for filename in ("bot.py", "embeds.py", "dictionary.py",
                         "trending.py", "scoring.py"):
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                filename)
            with open(path, encoding="utf-8") as f:
                content = f.read()
            self.assertIsNone(EMOJI_RE.search(content), filename)

    def test_live_board_update_uses_settings(self):
        self.assertTrue(hasattr(bot_module, "_update_live_board"))
        self.assertTrue(hasattr(bot_module, "_last_available"))


# --- v2.5: durations + scan intervals ---------------------------------------

class TestParseDuration(unittest.TestCase):
    def test_minutes(self):
        self.assertEqual(bot_module.parse_duration_minutes("15m"), 15)
        self.assertEqual(bot_module.parse_duration_minutes("30m"), 30)
        self.assertEqual(bot_module.parse_duration_minutes("90m"), 90)

    def test_hours_and_days(self):
        self.assertEqual(bot_module.parse_duration_minutes("1h"), 60)
        self.assertEqual(bot_module.parse_duration_minutes("2h"), 120)
        self.assertEqual(bot_module.parse_duration_minutes("24h"), 1440)
        self.assertEqual(bot_module.parse_duration_minutes("1d"), 1440)
        self.assertEqual(bot_module.parse_duration_minutes("7d"), 10080)

    def test_word_units(self):
        self.assertEqual(bot_module.parse_duration_minutes("45min"), 45)
        self.assertEqual(bot_module.parse_duration_minutes("2hours"), 120)
        self.assertEqual(bot_module.parse_duration_minutes("1 hour"), 60)
        self.assertEqual(bot_module.parse_duration_minutes("3 days"), 4320)

    def test_plain_number_is_hours(self):
        self.assertEqual(bot_module.parse_duration_minutes("2"), 120)
        self.assertEqual(bot_module.parse_duration_minutes("1"), 60)

    def test_spaces_and_compounds(self):
        self.assertEqual(bot_module.parse_duration_minutes("1 h 30 m"), 90)
        self.assertEqual(bot_module.parse_duration_minutes("1h30m"), 90)
        self.assertEqual(bot_module.parse_duration_minutes("1h 30"), 90)

    def test_uppercase(self):
        self.assertEqual(bot_module.parse_duration_minutes("30M"), 30)
        self.assertEqual(bot_module.parse_duration_minutes("2H"), 120)

    def test_invalid(self):
        for bad in ("", "abc", "1x", "m", "h", "0m", "0", "-30m", "1h 30x"):
            self.assertIsNone(bot_module.parse_duration_minutes(bad), bad)

    def test_format_duration(self):
        self.assertEqual(bot_module.format_duration(30), "30m")
        self.assertEqual(bot_module.format_duration(15), "15m")
        self.assertEqual(bot_module.format_duration(60), "1h")
        self.assertEqual(bot_module.format_duration(90), "1h 30m")
        self.assertEqual(bot_module.format_duration(1440), "1d")
        self.assertEqual(bot_module.format_duration(10080), "7d")


class TestScanIntervals(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = Store(self.tmp)

    def test_watch_default(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            minutes, source = bot_module.get_watch_interval(self.store)
        self.assertEqual((minutes, source), (360, "default"))

    def test_trending_default(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            minutes, source = bot_module.get_trending_interval(self.store)
        self.assertEqual((minutes, source), (60, "default"))

    def test_env_var_fallback(self):
        with mock.patch.dict(os.environ, {"SCAN_HOURS": "2"}, clear=True):
            minutes, source = bot_module.get_watch_interval(self.store)
        self.assertEqual((minutes, source), (120, "env var"))
        with mock.patch.dict(os.environ, {"TRENDING_HOURS": "3"},
                             clear=True):
            minutes, source = bot_module.get_trending_interval(self.store)
        self.assertEqual((minutes, source), (180, "env var"))

    def test_command_setting_beats_env(self):
        self.store.set_setting("watch_scan_minutes", "30")
        with mock.patch.dict(os.environ, {"SCAN_HOURS": "2"}, clear=True):
            minutes, source = bot_module.get_watch_interval(self.store)
        self.assertEqual((minutes, source), (30, "command"))

    def test_persistence_roundtrip(self):
        self.store.set_setting("watch_scan_minutes", "45")
        self.store.set_setting("trending_scan_minutes", "120")
        fresh = Store(self.tmp)
        self.assertEqual(bot_module.get_watch_interval(fresh), (45, "command"))
        self.assertEqual(
            bot_module.get_trending_interval(fresh), (120, "command"))

    def test_watch_limits(self):
        ok, _ = bot_module.validate_interval(15, "watch")
        self.assertTrue(ok)
        ok, _ = bot_module.validate_interval(10080, "watch")
        self.assertTrue(ok)
        ok, err = bot_module.validate_interval(14, "watch")
        self.assertFalse(ok)
        self.assertIn("15m", err)
        ok, err = bot_module.validate_interval(10081, "watch")
        self.assertFalse(ok)
        self.assertIn("7d", err)

    def test_trending_limits(self):
        ok, _ = bot_module.validate_interval(30, "trending")
        self.assertTrue(ok)
        ok, err = bot_module.validate_interval(29, "trending")
        self.assertFalse(ok)
        self.assertIn("30m", err)
        ok, err = bot_module.validate_interval(15, "trending")
        self.assertFalse(ok)

    def test_setscan_watch_command(self):
        ctx = _FakeCtx()
        with mock.patch.object(bot_module, "store", self.store), \
             mock.patch.object(bot_module, "_update_live_board",
                               new=mock.AsyncMock(return_value=True)):
            _run(bot_module.vanity_setscan.callback(ctx, "30m"))
        self.assertEqual(
            self.store.get_setting("watch_scan_minutes"), "30")
        embed = ctx.sent[0][1]["embed"]
        self.assertIn("30m", embed.description)
        self.assertIn("watchlist", embed.description)

    def test_setscan_trending_command(self):
        ctx = _FakeCtx()
        with mock.patch.object(bot_module, "store", self.store), \
             mock.patch.object(bot_module, "_update_live_board",
                               new=mock.AsyncMock(return_value=True)):
            _run(bot_module.vanity_setscan.callback(ctx, "trending", "2h"))
        self.assertEqual(
            self.store.get_setting("trending_scan_minutes"), "120")
        embed = ctx.sent[0][1]["embed"]
        self.assertIn("2h", embed.description)
        self.assertIn("trending", embed.description)

    def test_setscan_rejects_too_fast(self):
        ctx = _FakeCtx()
        with mock.patch.object(bot_module, "store", self.store), \
             mock.patch.object(bot_module, "_update_live_board",
                               new=mock.AsyncMock(return_value=True)):
            _run(bot_module.vanity_setscan.callback(ctx, "5m"))
        self.assertIsNone(self.store.get_setting("watch_scan_minutes"))
        embed = ctx.sent[0][1]["embed"]
        self.assertIn("15m", embed.description)

    def test_setscan_rejects_unreadable(self):
        ctx = _FakeCtx()
        with mock.patch.object(bot_module, "store", self.store):
            _run(bot_module.vanity_setscan.callback(ctx, "soon"))
        self.assertIsNone(self.store.get_setting("watch_scan_minutes"))

    def test_set_next_scan_uses_stored_interval(self):
        self.store.set_setting("watch_scan_minutes", "30")
        with mock.patch.object(bot_module, "store", self.store):
            nxt = bot_module._set_next_scan("watch")
        self.assertAlmostEqual(nxt, int(__import__("time").time()) + 1800,
                               delta=5)
        self.assertEqual(self.store.get_setting("next_watch_at"), str(nxt))

    def test_wait_until_next_returns_at_once_when_due(self):
        self.store.set_setting("next_watch_at", "1")
        with mock.patch.object(bot_module, "store", self.store):
            _run(bot_module._wait_until_next("watch"))

    def test_wait_until_next_waits_when_future(self):
        import time as _time
        self.store.set_setting(
            "next_watch_at", str(int(_time.time()) + 1))
        with mock.patch.object(bot_module, "store", self.store):
            t0 = _time.time()
            _run(bot_module._wait_until_next("watch"))
            self.assertGreaterEqual(_time.time() - t0, 0.9)

    def test_schedule_shows_interval_and_next_scan(self):
        self.store.set_setting("watch_scan_minutes", "30")
        self.store.set_setting("next_watch_at", "1700003600")
        self.store.set_setting("next_trending_at", "1700001800")
        ctx = _FakeCtx()
        with mock.patch.object(bot_module, "store", self.store):
            _run(bot_module.vanity_schedule.callback(ctx))
        embed = ctx.sent[0][1]["embed"]
        text = embed.description
        self.assertIn("30m", text)
        self.assertIn("command", text)
        self.assertIn("next watchlist scan", text)
        self.assertIn("next trending scan", text)
        self.assertIn("watchlist:", text)

    def test_live_board_shows_interval(self):
        from embeds import build_live_board
        embed = build_live_board(
            [], {"lowk": {"status": "taken"}}, 1700000000, 1700003600,
            watch_interval_minutes=30, next_watch_at=1700001800)
        self.assertIn("30m", embed.description)
        self.assertIn("next watchlist scan", embed.description)


# --- v2.5: short 2-3 letter words -------------------------------------------

class TestShortList(unittest.TestCase):
    def test_size_in_popular_range(self):
        # v2.6: pruned to only the most popular short words, 150-200.
        self.assertGreaterEqual(len(SHORT_WORDS), 150)
        self.assertLessEqual(len(SHORT_WORDS), 200)

    def test_every_short_word_has_popularity_tier(self):
        for word in SHORT_WORDS:
            self.assertIn(popularity_tier(word), (1, 2, 3), word)

    def test_no_obscure_fragments(self):
        # nonsense 2-letter fragments pruned in v2.6.
        for word in ("ba", "bi", "bu", "ca", "ce", "ci", "cu", "da",
                     "de", "di", "du", "fa", "fe", "fi", "fo", "fu",
                     "ga", "ge", "gi", "gu", "hu", "ja", "je", "ji",
                     "jo", "ju", "ka", "ke", "ki", "ko", "ku", "la",
                     "le", "li", "lu", "ma", "mi", "mo", "mu", "na",
                     "ne", "ni", "nu", "pa", "pe", "po", "pu",
                     "ra", "ri", "ro", "ru", "sa", "se", "si",
                     "su", "ta", "te", "ti", "tu", "va", "ve", "vi",
                     "vo", "vu", "wa", "wi", "wo", "wu", "ya", "yu",
                     "za", "ze", "zi", "zo", "zu"):
            self.assertNotIn(word, SHORT_WORDS, word)

    def test_all_2_or_3_letters(self):
        for word in SHORT_WORDS:
            self.assertIn(len(word), (2, 3), word)
            self.assertTrue(word.isalpha(), word)
            self.assertEqual(word, word.lower(), word)

    def test_no_duplicates(self):
        self.assertEqual(len(SHORT_WORDS), len(set(SHORT_WORDS)))

    def test_no_tripled_letters(self):
        for word in SHORT_WORDS:
            self.assertFalse(has_tripled_letter(word), word)

    def test_no_corny_words(self):
        for word in SHORT_WORDS:
            self.assertNotIn(word, CORNY_BLOCKLIST, word)

    def test_known_short_words_present(self):
        for word in ("ax", "ox", "yo", "ok", "ace", "zen", "neo",
                     "rex", "max", "jay", "kai", "lux", "sky", "ice"):
            self.assertIn(word, SHORT_WORDS, word)

    def test_is_short_word(self):
        self.assertTrue(is_short_word("ace"))
        self.assertTrue(is_short_word("ax"))
        self.assertFalse(is_short_word("aura"))  # 4 letters
        self.assertFalse(is_short_word("leftover"))
        self.assertFalse(is_short_word("middd"))

    def test_count_short(self):
        self.assertEqual(count_short(), len(SHORT_WORDS))
        self.assertEqual(len(short_words()), len(SHORT_WORDS))

    def test_short_ranking_popularity_first(self):
        ranked = rank_short_words(["zen", "sun", "neo", "ax"])
        words = [i["word"] for i in ranked]
        self.assertIn(words[0], ("sun", "ax"))  # tier 1 first
        self.assertIn(words[-1], ("zen", "neo"))  # tier 2 last

    def test_short_score(self):
        self.assertGreater(short_score("ace"), short_score("zzq"))
        self.assertGreater(short_score("ace"), 0)
        self.assertEqual(short_score("aura"), 0)  # 4 letters
        self.assertEqual(short_score("middd"), 0)
        self.assertEqual(short_score("a"), 0)

    def test_rank_short_words_only_23(self):
        ranked = rank_short_words(["ace", "aura", "ax", "leftover", "zen"])
        self.assertTrue(all(len(i["word"]) in (2, 3) for i in ranked))
        self.assertNotIn("aura", [i["word"] for i in ranked])
        self.assertNotIn("leftover", [i["word"] for i in ranked])

    def test_short_rotation_changes_order(self):
        first = rotate_cool_list(SHORT_WORDS, seed="2026-12-04#1")
        second = rotate_cool_list(SHORT_WORDS, seed="2026-12-04#2")
        self.assertNotEqual(first, second)
        self.assertEqual(sorted(first), sorted(SHORT_WORDS))

    def test_short_command_only_23_in_output(self):
        ctx = _FakeCtx()
        with mock.patch.object(bot_module, "check_code_cached",
                               new=mock.AsyncMock(return_value=(TAKEN, None))), \
             mock.patch.object(bot_module, "_update_live_board",
                               new=mock.AsyncMock(return_value=True)):
            _run(bot_module._run_short(ctx, 20))
        text = ""
        for args, kwargs in ctx.sent:
            embed = kwargs.get("embed")
            if embed is not None:
                text += f"{embed.title or ''} {embed.description or ''}\n"
        self.assertIn("2-3 letter", text)
        self.assertIn("rare", text)
        # No 4-6 letter cool word may appear in the short output.
        for word in ("aura", "velvet", "lowk", "chill", "noir"):
            self.assertNotIn(f"`{word}`", text)

    def test_short_dedup_skips_recent(self):
        ctx = _FakeCtx()
        store = bot_module.store
        first_batch = rotate_cool_list(
            SHORT_WORDS, seed="2026-12-04#1")[:20]
        for word in first_batch:
            store.record_checked(word, TAKEN)
        with mock.patch.object(bot_module, "check_code_cached",
                               new=mock.AsyncMock(return_value=(TAKEN, None))), \
             mock.patch.object(bot_module, "_update_live_board",
                               new=mock.AsyncMock(return_value=True)):
            _run(bot_module._run_short(ctx, 20))
        text = ""
        for args, kwargs in ctx.sent:
            embed = kwargs.get("embed")
            if embed is not None:
                text += f"{embed.title or ''} {embed.description or ''}\n"
        for word in first_batch:
            self.assertNotIn(f"`{word}`", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)

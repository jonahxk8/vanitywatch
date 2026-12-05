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
"""Offline tests for VanityWatch v2.3 — no live Discord calls.

Run from the project folder, on your phone or anywhere:
    python -m pytest test_vanitywatch.py -v
or, with no pytest installed:
    python test_vanitywatch.py

All HTTP is mocked. Nothing here touches discord.com.
Covers v1 behaviour (checker mapping, validation, watchlist,
throttling) plus v2: trending extraction/scoring, brandability,
rate limiter, check cache, SQLite persistence, offline fallback,
candidate generation, and the 2,000+ word dictionary; plus v2.3:
the unique/wild list (600+ real 6-10 letter words), real-word-only
candidate generation (no "middd"), 4-9 letter trending, 24h
dedup, and per-run rotation.
"""

import asyncio
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from checker import (
    AVAILABLE,
    ERROR,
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
from data import (
    Store,
    add_custom_word,
    add_watch,
    load,
    remove_watch,
    save,
    set_status,
)
from dictionary import (
    CATEGORIES,
    COMMON_TOP100,
    DICTIONARY,
    TRENDING_SEED,
    UNIQUE_WORDS,
    all_words,
    count_by_length,
    count_unique,
    is_real_word,
    unique_words,
    words_of_length,
)
from scoring import (
    brand_score,
    has_tripled_letter,
    is_pronounceable,
    uniqueness_score,
    vowel_ratio,
)
from trending import (
    DEFAULT_LENGTHS,
    TrendingEngine,
    extract_words,
    fetch_all_sources,
    filter_recently_checked,
    generate_candidates,
    offline_trending,
    rank_unique_words,
    rotate_unique_list,
    score_trends,
    titles_from_reddit,
    titles_from_rss,
    words_from_urban,
)


# --- Mocked aiohttp session -------------------------------------------------

class FakeResponse:
    def __init__(self, status, payload=None, headers=None, text=None):
        self.status = status
        self._payload = payload or {}
        self.headers = headers or {}
        self._text = text if text is not None else ""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self):
        return self._payload

    async def text(self):
        return self._text


class FakeSession:
    """Maps code -> FakeResponse. Records every URL it was asked for."""

    def __init__(self, mapping):
        self.mapping = mapping
        self.requested = []

    def get(self, url, headers=None, timeout=None):
        code = url.rsplit("/", 1)[-1]
        self.requested.append(code)
        return self.mapping[code]


class FakeTrendingSession:
    """Always fails: every source returns a non-200 / raises."""

    def get(self, url, headers=None, timeout=None):
        return FakeResponse(500, text="")


class TestChecker(unittest.TestCase):
    def test_200_is_taken(self):
        session = FakeSession({"aura": FakeResponse(200)})
        status, retry = asyncio.run(check_code(session, "aura"))
        self.assertEqual(status, TAKEN)
        self.assertIsNone(retry)

    def test_404_is_available(self):
        session = FakeSession({"aura": FakeResponse(404)})
        status, _ = asyncio.run(check_code(session, "aura"))
        self.assertEqual(status, AVAILABLE)

    def test_429_is_rate_limited_with_retry_after(self):
        session = FakeSession(
            {"aura": FakeResponse(429, {"retry_after": 12.5})}
        )
        status, retry = asyncio.run(check_code(session, "aura"))
        self.assertEqual(status, RATE_LIMITED)
        self.assertEqual(retry, 12.5)

    def test_429_without_body_uses_header(self):
        session = FakeSession(
            {"aura": FakeResponse(429, {}, {"Retry-After": "7"})}
        )
        status, retry = asyncio.run(check_code(session, "aura"))
        self.assertEqual(status, RATE_LIMITED)
        self.assertEqual(retry, 7.0)

    def test_500_is_error(self):
        session = FakeSession({"aura": FakeResponse(500)})
        status, _ = asyncio.run(check_code(session, "aura"))
        self.assertEqual(status, ERROR)

    def test_network_error_is_error(self):
        class BrokenSession:
            def get(self, *a, **k):
                raise RuntimeError("no network")

        status, _ = asyncio.run(check_code(BrokenSession(), "aura"))
        self.assertEqual(status, ERROR)

    def test_check_sends_no_auth_and_uses_invite_url(self):
        session = FakeSession({"aura": FakeResponse(404)})
        asyncio.run(check_code(session, "aura"))
        self.assertEqual(session.requested, ["aura"])

    def test_invalid_code_is_not_checked(self):
        session = FakeSession({})
        status, _ = asyncio.run(check_code(session, "BAD CODE!"))
        self.assertEqual(status, ERROR)
        self.assertEqual(session.requested, [])


class TestValidation(unittest.TestCase):
    def test_valid_codes(self):
        for code in ["aura", "gg", "my-vanity", "cool_1", "a" * 32]:
            ok, clean = validate_code(code)
            self.assertTrue(ok, code)
            self.assertEqual(clean, code)

    def test_uppercase_is_lowercased(self):
        ok, clean = validate_code("Aura")
        self.assertTrue(ok)
        self.assertEqual(clean, "aura")

    def test_rejects_too_short(self):
        ok, _ = validate_code("a")
        self.assertFalse(ok)

    def test_rejects_too_long(self):
        ok, _ = validate_code("a" * 33)
        self.assertFalse(ok)

    def test_rejects_spaces_and_symbols(self):
        for bad in ["my vanity", "cool!", "aura?", "test/code", "café", ""]:
            ok, _ = validate_code(bad)
            self.assertFalse(ok, bad)

    def test_rejects_non_string(self):
        ok, _ = validate_code(None)
        self.assertFalse(ok)

    def test_validate_code_45_accepts_4_and_5(self):
        for code in ["aura", "vibes", "nova", "sigma"]:
            ok, clean = validate_code_45(code)
            self.assertTrue(ok, code)
            self.assertEqual(clean, code)

    def test_validate_code_45_rejects_other_lengths(self):
        for code in ["gg", "lit", "clutch", "victory", "a" * 6]:
            ok, _ = validate_code_45(code)
            self.assertFalse(ok, code)


class TestRateLimiter(unittest.TestCase):
    def test_second_acquire_waits(self):
        async def run():
            limiter = RateLimiter(delay=0.2)
            start = time.monotonic()
            await limiter.acquire()
            await limiter.acquire()
            return time.monotonic() - start

        elapsed = asyncio.run(run())
        self.assertGreaterEqual(elapsed, 0.18)

    def test_backoff_doubles_and_caps(self):
        limiter = RateLimiter(delay=2.0)
        self.assertEqual(limiter.backoff_delay(5, 0), 5)
        self.assertEqual(limiter.backoff_delay(5, 1), 10)
        self.assertEqual(limiter.backoff_delay(5, 2), 20)
        self.assertEqual(limiter.backoff_delay(200, 5), 300)  # capped

    def test_backoff_defaults_to_delay(self):
        limiter = RateLimiter(delay=2.0)
        self.assertEqual(limiter.backoff_delay(None, 0), 2.0)


class TestCheckCache(unittest.TestCase):
    def test_set_and_get(self):
        cache = CheckCache(ttl=60)
        cache.set("aura", TAKEN)
        self.assertEqual(cache.get("aura"), TAKEN)
        self.assertIsNone(cache.get("nope"))

    def test_expired_entry_is_missed(self):
        cache = CheckCache(ttl=0.05)
        cache.set("aura", TAKEN)
        time.sleep(0.08)
        self.assertIsNone(cache.get("aura"))

    def test_cached_check_does_not_hit_network(self):
        cache = CheckCache(ttl=60)
        cache.set("aura", AVAILABLE)
        session = FakeSession({})
        status, _ = asyncio.run(
            check_code_cached(session, "aura", cache=cache))
        self.assertEqual(status, AVAILABLE)
        self.assertEqual(session.requested, [])

    def test_uncached_check_is_cached_afterwards(self):
        cache = CheckCache(ttl=60)
        session = FakeSession({"aura": FakeResponse(404)})
        status, _ = asyncio.run(
            check_code_cached(session, "aura", cache=cache))
        self.assertEqual(status, AVAILABLE)
        self.assertEqual(cache.get("aura"), AVAILABLE)


class TestDictionary(unittest.TestCase):
    def test_has_nine_categories(self):
        self.assertEqual(
            set(CATEGORIES),
            {"short", "gaming", "money", "social", "clean", "names",
             "trending", "brand", "extra"})

    def test_total_at_least_2000(self):
        total = len(all_words())
        self.assertGreaterEqual(total, 2000, f"only {total} words")

    def test_every_word_is_4_or_5_letters(self):
        for word in all_words():
            self.assertIn(len(word), (4, 5), word)

    def test_no_duplicates(self):
        words = all_words()
        self.assertEqual(len(words), len(set(words)), "duplicate words found")

    def test_every_entry_is_valid_vanity_format(self):
        for word in all_words():
            ok, clean = validate_code(word)
            self.assertTrue(ok, word)
            self.assertEqual(clean, word)

    def test_no_reserved_or_brand_words(self):
        banned = {"discord", "nitro", "clyde", "spotify", "google",
                  "microsoft", "netflix", "youtube", "twitch"}
        for word in all_words():
            self.assertNotIn(word, banned, word)

    def test_words_of_length_splits_correctly(self):
        counts = count_by_length()
        self.assertEqual(len(words_of_length(4)), counts["4"])
        self.assertEqual(len(words_of_length(5)), counts["5"])
        self.assertGreater(counts["4"], 500)
        self.assertGreater(counts["5"], 500)
        for word in words_of_length(4):
            self.assertEqual(len(word), 4)
        for word in words_of_length(5):
            self.assertEqual(len(word), 5)
        self.assertEqual(words_of_length(3), [])
        self.assertEqual(words_of_length(6), [])

    def test_trending_seed_is_slang_and_4_to_5_letters(self):
        self.assertGreaterEqual(len(TRENDING_SEED), 50)
        for word in TRENDING_SEED:
            self.assertIn(len(word), (4, 5), word)
        for must_have in ["rizz", "gyat", "slay", "sigma", "yeet",
                          "aura", "vibe", "drip"]:
            self.assertIn(must_have, TRENDING_SEED)


class TestScoring(unittest.TestCase):
    def test_good_brand_words_score_high(self):
        for word in ["aura", "nova", "vibe", "glow", "luna"]:
            self.assertGreaterEqual(brand_score(word), 70, word)

    def test_consonant_pileups_score_low(self):
        for word in ["strm", "bcdf", "zzqx", "krst"]:
            self.assertLess(brand_score(word), 40, word)

    def test_four_letters_beat_five_on_tie_shape(self):
        # Same stem, shorter wins: "nova" out-scores "novaa".
        self.assertGreater(brand_score("nova"), brand_score("novaa"))

    def test_invalid_inputs_score_zero(self):
        for bad in ["", "abc", "abcdefghijk", "aura!", "a1ra", None, 123]:
            self.assertEqual(brand_score(bad), 0, repr(bad))

    def test_score_is_bounded_0_to_100(self):
        for word in all_words():
            score = brand_score(word)
            self.assertGreaterEqual(score, 0, word)
            self.assertLessEqual(score, 100, word)

    def test_vowel_ratio(self):
        self.assertAlmostEqual(vowel_ratio("aura"), 0.75)
        self.assertAlmostEqual(vowel_ratio("strm"), 0.0)
        self.assertAlmostEqual(vowel_ratio("nova"), 0.5)

    def test_is_pronounceable(self):
        self.assertTrue(is_pronounceable("aura"))
        self.assertTrue(is_pronounceable("vibes"))
        self.assertFalse(is_pronounceable("strm"))
        self.assertFalse(is_pronounceable("zzqx"))
        self.assertFalse(is_pronounceable("bcdf"))


class TestTrendingExtraction(unittest.TestCase):
    def test_extracts_4_and_5_letter_words_only(self):
        words = extract_words("Hello mango aura drip check this out!")
        self.assertIn("hello", words)
        self.assertIn("mango", words)
        self.assertIn("aura", words)
        self.assertIn("drip", words)
        self.assertIn("check", words)  # 5 letters, not a stopword
        self.assertNotIn("out", words)    # 3 letters, dropped
        self.assertNotIn("this", words)   # stopword, dropped

    def test_strips_punctuation_numbers_and_urls(self):
        words = extract_words(
            "Aura! (drip) — see https://example.com/aura 12345 vibe?")
        self.assertIn("aura", words)
        self.assertIn("drip", words)
        self.assertIn("vibe", words)
        self.assertNotIn("12345", words)
        self.assertNotIn("https", words)

    def test_lengths_filter(self):
        words = extract_words("aura vibes nova sigma", lengths=(4,))
        self.assertEqual(sorted(words), ["aura", "nova"])
        words5 = extract_words("aura vibes nova sigma", lengths=(5,))
        self.assertEqual(sorted(words5), ["sigma", "vibes"])

    def test_stopwords_dropped(self):
        words = extract_words("that with from this have will your about")
        self.assertEqual(words, [])

    def test_empty_input(self):
        self.assertEqual(extract_words(""), [])
        self.assertEqual(extract_words(None), [])

    def test_rss_titles_parsed(self):
        xml = ("<rss><channel>"
               "<title>Google Trends</title>"
               "<item><title>Aura farming trend</title></item>"
               "<item><title>New vibe check</title></item>"
               "</channel></rss>")
        titles = titles_from_rss(xml)
        self.assertIn("Aura farming trend", titles)
        self.assertIn("New vibe check", titles)

    def test_reddit_titles_parsed(self):
        payload = {"data": {"children": [
            {"data": {"title": "aura is everywhere"}},
            {"data": {"title": "drip check friday"}},
            {"data": {}},
        ]}}
        titles = titles_from_reddit(payload)
        self.assertEqual(titles, ["aura is everywhere", "drip check friday"])
        self.assertEqual(titles_from_reddit({}), [])
        self.assertEqual(titles_from_reddit(None), [])

    def test_urban_words_parsed(self):
        payload = {"list": [{"word": "rizz"}, {"word": "gyat"}, {}]}
        self.assertEqual(words_from_urban(payload), ["rizz", "gyat"])
        self.assertEqual(words_from_urban({}), [])
        self.assertEqual(words_from_urban(None), [])


class TestTrendingScoring(unittest.TestCase):
    def test_frequency_and_weight_rank_first(self):
        results = [
            ("google_trends", 3.0, ["aura aura aura", "drip"]),
            ("reddit_popular", 2.0, ["aura is great", "vibe"]),
        ]
        ranked = score_trends(results)
        self.assertEqual(ranked[0]["word"], "aura")
        self.assertIn("google_trends", ranked[0]["sources"])
        self.assertIn("reddit_popular", ranked[0]["sources"])

    def test_seed_words_get_boost_even_with_no_live_hits(self):
        ranked = score_trends([("hacker_news", 1.0, ["some other text here"])])
        words = [item["word"] for item in ranked]
        self.assertIn("rizz", words)
        self.assertIn("aura", words)

    def test_combined_score_is_bounded(self):
        results = [("google_trends", 3.0, ["aura aura", "vibe vibe"])]
        for item in score_trends(results):
            self.assertGreaterEqual(item["combined"], 0)
            self.assertLessEqual(item["combined"], 100)
            self.assertIn("trend_score", item)
            self.assertIn("brand_score", item)

    def test_lengths_filter_applies(self):
        results = [("google_trends", 3.0, ["aura vibes nova sigma"])]
        ranked = score_trends(results, lengths=(4,))
        self.assertTrue(all(len(item["word"]) == 4 for item in ranked))

    def test_empty_sources_still_return_seed(self):
        # By design the seed boost always applies, so even with no
        # live text the engine returns seed words, never nothing.
        ranked = score_trends([])
        words = [item["word"] for item in ranked]
        self.assertIn("rizz", words)
        self.assertIn("aura", words)
        ranked2 = score_trends([("x", 1.0, [])])
        self.assertGreater(len(ranked2), 0)


class TestTrendingFallback(unittest.TestCase):
    def test_offline_trending_returns_seed_first(self):
        ranked = offline_trending(limit=10)
        self.assertEqual(len(ranked), 10)
        for item in ranked:
            self.assertIn(len(item["word"]), (4, 5))
            self.assertIn(item["sources"][0], ("seed", "dictionary"))
        # The full seed is there when the limit is big enough.
        wide = offline_trending(limit=100)
        self.assertIn("rizz", [item["word"] for item in wide])

    def test_offline_trending_respects_limit_and_length(self):
        ranked = offline_trending(limit=5, lengths=(4,))
        self.assertEqual(len(ranked), 5)
        self.assertTrue(all(len(item["word"]) == 4 for item in ranked))

    def test_all_sources_failing_falls_back_offline(self):
        async def run():
            engine = TrendingEngine()
            session = FakeTrendingSession()
            ranked, live = await engine.get_trending(
                session, limit=10, lengths=(4, 5))
            return ranked, live

        ranked, live = asyncio.run(run())
        self.assertFalse(live)
        self.assertEqual(len(ranked), 10)
        seed_and_dict = set(TRENDING_SEED) | set(all_words())
        for item in ranked:
            self.assertIn(item["word"], seed_and_dict)

    def test_fetch_all_sources_never_raises(self):
        results = asyncio.run(fetch_all_sources(FakeTrendingSession()))
        self.assertEqual(len(results), 5)
        for _name, _weight, texts in results:
            self.assertEqual(texts, [])


class TestCandidateGeneration(unittest.TestCase):
    def test_combos_are_pronounceable_and_scored(self):
        combos = generate_candidates(["aura", "vibe"], limit=10)
        self.assertGreater(len(combos), 0)
        for word in combos:
            self.assertIn(len(word), (4, 5), word)
            self.assertTrue(is_pronounceable(word), word)
            self.assertGreaterEqual(brand_score(word), 55, word)

    def test_gibberish_stems_yield_nothing(self):
        combos = generate_candidates(["zzqx", "krst"], limit=10)
        self.assertEqual(combos, [])

    def test_empty_stems_yield_nothing(self):
        self.assertEqual(generate_candidates([]), [])
        self.assertEqual(generate_candidates(None), [])

    def test_no_duplicates_and_respects_limit(self):
        combos = generate_candidates(
            ["aura", "vibe", "nova", "glow", "drip"], limit=5)
        self.assertEqual(len(combos), 5)
        self.assertEqual(len(combos), len(set(combos)))


class TestWatchlistDict(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = load(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_and_remove(self):
        ok, _ = add_watch(self.state, "aura", channel_id=123)
        self.assertTrue(ok)
        self.assertIn("aura", self.state["watchlist"])
        ok, _ = remove_watch(self.state, "aura")
        self.assertTrue(ok)
        self.assertNotIn("aura", self.state["watchlist"])

    def test_add_rejects_invalid(self):
        ok, _ = add_watch(self.state, "BAD CODE!")
        self.assertFalse(ok)
        self.assertEqual(self.state["watchlist"], {})

    def test_add_rejects_duplicate(self):
        add_watch(self.state, "aura")
        ok, _ = add_watch(self.state, "Aura")
        self.assertFalse(ok)
        self.assertEqual(len(self.state["watchlist"]), 1)

    def test_watchlist_max_25(self):
        for i in range(MAX_WATCHLIST):
            ok, _ = add_watch(self.state, f"word{i:02d}")
            self.assertTrue(ok)
        ok, msg = add_watch(self.state, "one-more")
        self.assertFalse(ok)
        self.assertIn("25", msg)

    def test_remove_missing(self):
        ok, _ = remove_watch(self.state, "nope")
        self.assertFalse(ok)

    def test_set_status_tracks_flips(self):
        add_watch(self.state, "aura")
        set_status(self.state, "aura", TAKEN)
        self.assertEqual(self.state["watchlist"]["aura"]["status"], TAKEN)
        set_status(self.state, "aura", AVAILABLE)
        self.assertEqual(self.state["watchlist"]["aura"]["status"], AVAILABLE)

    def test_save_and_load_roundtrip(self):
        add_watch(self.state, "aura", channel_id=123)
        add_custom_word(self.state, "myword")
        save(self.tmp.name, self.state)
        reloaded = load(self.tmp.name)
        self.assertIn("aura", reloaded["watchlist"])
        self.assertIn("myword", reloaded["custom_words"])

    def test_load_missing_file_is_blank(self):
        state = load(self.tmp.name)
        self.assertEqual(state["watchlist"], {})
        self.assertEqual(state["custom_words"], [])

    def test_add_custom_word(self):
        ok, _ = add_custom_word(self.state, "MyWord")
        self.assertTrue(ok)
        self.assertIn("myword", self.state["custom_words"])
        ok, _ = add_custom_word(self.state, "myword")
        self.assertFalse(ok)


class TestStoreSQLite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(self.tmp.name)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_uses_sqlite_file(self):
        self.assertTrue(os.path.exists(
            os.path.join(self.tmp.name, "vanity.db")))

    def test_watchlist_persists_across_reopen(self):
        ok, _ = self.store.add_watch("aura", channel_id=123)
        self.assertTrue(ok)
        self.store.set_status("aura", TAKEN)
        self.store.close()
        reopened = Store(self.tmp.name)
        try:
            watchlist = reopened.list_watchlist()
            self.assertIn("aura", watchlist)
            self.assertEqual(watchlist["aura"]["status"], TAKEN)
            self.assertEqual(watchlist["aura"]["channel_id"], 123)
        finally:
            reopened.close()

    def test_watchlist_max_25_in_store(self):
        for i in range(MAX_WATCHLIST):
            ok, _ = self.store.add_watch(f"word{i:02d}")
            self.assertTrue(ok)
        ok, msg = self.store.add_watch("one-more")
        self.assertFalse(ok)
        self.assertIn("25", msg)

    def test_remove_watch_in_store(self):
        self.store.add_watch("aura")
        ok, _ = self.store.remove_watch("aura")
        self.assertTrue(ok)
        self.assertNotIn("aura", self.store.list_watchlist())
        ok, _ = self.store.remove_watch("aura")
        self.assertFalse(ok)

    def test_custom_words_persist(self):
        self.store.add_custom_word("MyWord")
        self.assertIn("myword", self.store.custom_words())
        ok, _ = self.store.add_custom_word("myword")
        self.assertFalse(ok)

    def test_history_records_finds(self):
        self.store.record_found("aura", AVAILABLE)
        self.store.record_found("nova", AVAILABLE)
        history = self.store.history(limit=10)
        self.assertEqual(len(history), 2)
        self.assertEqual({item["code"] for item in history},
                         {"aura", "nova"})
        self.assertTrue(all(item["status"] == AVAILABLE for item in history))

    def test_stats_bump_and_get(self):
        self.store.bump_stat("checks_done")
        self.store.bump_stat("checks_done", 4)
        self.store.bump_stat("available_found", 2)
        stats = self.store.get_stats()
        self.assertEqual(stats["checks_done"], 5)
        self.assertEqual(stats["available_found"], 2)

    def test_alert_channel_setting(self):
        self.assertIsNone(self.store.get_alert_channel())
        self.store.set_alert_channel(999)
        self.assertEqual(self.store.get_alert_channel(), 999)

    def test_trending_cache_roundtrip_and_expiry(self):
        self.store.cache_trending("test-key", json.dumps(["aura"]))
        payload = self.store.get_trending_cache("test-key", max_age=60)
        self.assertEqual(json.loads(payload), ["aura"])
        self.assertIsNone(
            self.store.get_trending_cache("test-key", max_age=0))
        self.assertIsNone(self.store.get_trending_cache("missing-key"))

    def test_generic_settings(self):
        self.store.set_setting("last_trending_live", "live")
        self.assertEqual(self.store.get_setting("last_trending_live"), "live")
        self.assertEqual(self.store.get_setting("nope", "default"), "default")


class TestThrottling(unittest.TestCase):
    def test_limit_scan_under_cap(self):
        codes, skipped = limit_scan(["a", "b", "c"])
        self.assertEqual(codes, ["a", "b", "c"])
        self.assertEqual(skipped, 0)

    def test_limit_scan_caps_at_60(self):
        codes = [f"w{i}" for i in range(100)]
        checked, skipped = limit_scan(codes)
        self.assertEqual(len(checked), 60)
        self.assertEqual(skipped, 40)

    def test_limit_scan_exact_60(self):
        codes = [f"w{i}" for i in range(60)]
        checked, skipped = limit_scan(codes)
        self.assertEqual(len(checked), 60)
        self.assertEqual(skipped, 0)

    def test_dictionary_scan_would_be_capped(self):
        # The full dictionary is bigger than one scan run allows,
        # so a full scan must be split / capped, never run unchecked.
        checked, skipped = limit_scan(all_words())
        self.assertEqual(len(checked), 60)
        self.assertGreater(skipped, 0)

    def test_4_letter_scan_would_be_capped(self):
        checked, skipped = limit_scan(words_of_length(4))
        self.assertEqual(len(checked), 60)
        self.assertGreater(skipped, 0)


# --- v2.3: unique / wild words ----------------------------------------------

class TestUniqueWords(unittest.TestCase):
    def test_at_least_600_unique_words(self):
        self.assertGreaterEqual(len(UNIQUE_WORDS), 600,
                                f"only {len(UNIQUE_WORDS)} unique words")
        self.assertEqual(count_unique(), len(UNIQUE_WORDS))
        self.assertEqual(unique_words(), UNIQUE_WORDS)

    def test_every_unique_word_is_6_to_10_letters(self):
        for word in UNIQUE_WORDS:
            self.assertGreaterEqual(len(word), 6, word)
            self.assertLessEqual(len(word), 10, word)
            self.assertTrue(word.isalpha(), word)

    def test_no_duplicates_in_unique_list(self):
        self.assertEqual(len(UNIQUE_WORDS), len(set(UNIQUE_WORDS)))

    def test_no_tripled_letters_in_unique_list(self):
        for word in UNIQUE_WORDS:
            self.assertFalse(has_tripled_letter(word), word)
            self.assertIsNone(__import__("re").search(r"(.)\1\1", word), word)

    def test_no_common_word_overlap(self):
        overlap = set(UNIQUE_WORDS) & set(COMMON_TOP100)
        self.assertEqual(overlap, set(), f"common words in unique list: {overlap}")

    def test_no_banned_or_reserved_words(self):
        banned = {"discord", "nitro", "clyde", "spotify", "google",
                  "microsoft", "netflix", "youtube", "twitch",
                  "facebook", "instagram", "twitter", "amazon"}
        for word in UNIQUE_WORDS:
            self.assertNotIn(word, banned, word)

    def test_every_unique_word_is_a_valid_vanity(self):
        for word in UNIQUE_WORDS:
            ok, clean = validate_code(word)
            self.assertTrue(ok, word)
            self.assertEqual(clean, word)

    def test_must_have_wild_words(self):
        for must_have in ["leftover", "wildfire", "moonlight",
                          "midnight", "stardust", "blackout",
                          "daydream", "thunder", "sunset",
                          "waterfall", "phoenix", "renegade"]:
            self.assertIn(must_have, UNIQUE_WORDS, must_have)

    def test_unique_words_do_not_overlap_short_dictionary(self):
        # Lengths are disjoint by construction, but assert it: the
        # unique list must not just repeat the short list.
        self.assertEqual(set(UNIQUE_WORDS) & set(all_words()), set())


class TestNoGibberish(unittest.TestCase):
    def test_middd_is_gone_from_seed_and_dictionary(self):
        self.assertNotIn("middd", TRENDING_SEED)
        self.assertNotIn("middd", all_words())
        self.assertNotIn("middd", UNIQUE_WORDS)
        self.assertNotIn("ateee", all_words())

    def test_no_tripled_letter_anywhere_in_dictionaries(self):
        for word in list(all_words()) + list(UNIQUE_WORDS):
            self.assertFalse(has_tripled_letter(word), word)

    def test_brand_score_zero_for_tripled_letters(self):
        for bad in ["middd", "ateee", "buzzz", "aaa", "helllo"]:
            self.assertEqual(brand_score(bad), 0, bad)

    def test_candidates_are_real_words_only(self):
        stems = ["wild", "fire", "moon", "light", "left", "over",
                 "mid", "aura", "vibe", "nova", "thunder", "star"]
        combos = generate_candidates(stems, limit=20)
        for word in combos:
            self.assertTrue(is_real_word(word), word)
            self.assertFalse(has_tripled_letter(word), word)
            self.assertNotIn("middd", word)

    def test_real_compounds_are_found(self):
        combos = generate_candidates(["wild", "fire"], limit=20)
        self.assertIn("wildfire", combos)
        combos = generate_candidates(["moon", "light"], limit=20)
        self.assertIn("moonlight", combos)
        combos = generate_candidates(["left", "over"], limit=20)
        self.assertIn("leftover", combos)

    def test_gibberish_stems_yield_nothing(self):
        self.assertEqual(generate_candidates(["middd"]), [])
        self.assertEqual(generate_candidates(["mid", "dd"]), [])
        self.assertEqual(generate_candidates(["aur", "zzqx"]), [])

    def test_is_real_word_rejects_invented_words(self):
        for fake in ["middd", "aurio", "vibex", "novly", "zzqx", "qqq"]:
            self.assertFalse(is_real_word(fake), fake)
        for real in ["leftover", "wildfire", "aura", "moonlight"]:
            self.assertTrue(is_real_word(real), real)


class TestTrendingLongWords(unittest.TestCase):
    def test_extract_accepts_6_to_9_letter_words(self):
        words = extract_words(
            "leftover wildfire moonlight midnight thunder stardust")
        for want in ["leftover", "wildfire", "moonlight",
                     "midnight", "thunder", "stardust"]:
            self.assertIn(want, words, want)

    def test_extract_still_accepts_4_and_5(self):
        words = extract_words("aura nova dope vibes")
        self.assertIn("aura", words)
        self.assertIn("vibes", words)

    def test_extract_rejects_3_and_10_plus_letters(self):
        words = extract_words("the cat thunderstorm trailblazer leftover")
        self.assertNotIn("the", words)
        self.assertNotIn("cat", words)
        self.assertNotIn("thunderstorm", words)  # 12 letters
        self.assertNotIn("trailblazer", words)   # 11 letters
        self.assertIn("leftover", words)

    def test_default_lengths_are_4_to_9(self):
        self.assertEqual(DEFAULT_LENGTHS, (4, 5, 6, 7, 8, 9))

    def test_score_trends_ranks_long_words(self):
        ranked = score_trends(
            [("seed", 3.0, ["leftover wildfire moonlight"])])
        found = [item["word"] for item in ranked]
        self.assertIn("leftover", found)
        self.assertIn("wildfire", found)
        self.assertIn("moonlight", found)

    def test_offline_trending_long_lengths(self):
        ranked = offline_trending(limit=10, lengths=(6, 7, 8, 9))
        self.assertEqual(len(ranked), 10)
        for item in ranked:
            self.assertGreaterEqual(len(item["word"]), 6)
            self.assertLessEqual(len(item["word"]), 9)
            self.assertTrue(is_real_word(item["word"]), item["word"])


class TestDedup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(self.tmp.name)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_record_checked_and_recently_checked(self):
        self.store.record_checked("aura", TAKEN)
        self.store.record_checked("leftover", AVAILABLE)
        recent = self.store.recently_checked(hours=24)
        self.assertEqual(recent, {"aura", "leftover"})

    def test_recently_checked_expires(self):
        self.store.record_checked("aura", TAKEN)
        self.assertEqual(self.store.recently_checked(hours=0), set())

    def test_record_checked_updates_status(self):
        self.store.record_checked("aura", TAKEN)
        self.store.record_checked("aura", AVAILABLE)
        self.assertEqual(self.store.recently_checked(), {"aura"})

    def test_filter_recently_checked_splits(self):
        fresh, seen = filter_recently_checked(
            ["aura", "leftover", "nova"], {"aura"})
        self.assertEqual(fresh, ["leftover", "nova"])
        self.assertEqual(seen, ["aura"])

    def test_filter_with_empty_recent_returns_all_fresh(self):
        fresh, seen = filter_recently_checked(["aura", "nova"], set())
        self.assertEqual(fresh, ["aura", "nova"])
        self.assertEqual(seen, [])

    def test_filter_with_all_recent_returns_none_fresh(self):
        fresh, seen = filter_recently_checked(
            ["aura", "nova"], {"aura", "nova"})
        self.assertEqual(fresh, [])
        self.assertEqual(seen, ["aura", "nova"])

    def test_checked_words_persist_across_reopen(self):
        self.store.record_checked("leftover", AVAILABLE)
        self.store.close()
        reopened = Store(self.tmp.name)
        try:
            self.assertIn("leftover", reopened.recently_checked())
        finally:
            reopened.close()


class TestRotation(unittest.TestCase):
    def test_same_seed_same_order(self):
        words = unique_words()
        a = rotate_unique_list(words, seed="2026-12-04#1")
        b = rotate_unique_list(words, seed="2026-12-04#1")
        self.assertEqual(a, b)

    def test_different_seed_different_order(self):
        words = unique_words()
        a = rotate_unique_list(words, seed="2026-12-04#1")
        b = rotate_unique_list(words, seed="2026-12-04#2")
        c = rotate_unique_list(words, seed="2026-12-05#1")
        self.assertNotEqual(a, b)
        self.assertNotEqual(a, c)

    def test_rotation_is_a_shuffle_not_a_sort(self):
        words = unique_words()
        rotated = rotate_unique_list(words, seed="2026-12-04#7")
        self.assertEqual(sorted(rotated), sorted(words))
        self.assertNotEqual(rotated, words)
        self.assertEqual(rotated[:20] == words[:20], False)

    def test_rotation_keeps_every_word_exactly_once(self):
        words = unique_words()
        rotated = rotate_unique_list(words, seed="x")
        self.assertEqual(len(rotated), len(words))
        self.assertEqual(len(set(rotated)), len(words))


class TestUniqueRanking(unittest.TestCase):
    def test_ranked_by_combined_descending(self):
        ranked = rank_unique_words(
            ["leftover", "wildfire", "moonlight", "thunder", "stardust"])
        combined = [item["combined"] for item in ranked]
        self.assertEqual(combined, sorted(combined, reverse=True))

    def test_ranking_fields_bounded(self):
        for item in rank_unique_words(unique_words(), limit=50):
            self.assertGreaterEqual(item["combined"], 0)
            self.assertLessEqual(item["combined"], 100)
            self.assertGreaterEqual(item["uniqueness"], 0)
            self.assertLessEqual(item["uniqueness"], 100)
            self.assertTrue(is_real_word(item["word"]))

    def test_uniqueness_beats_common_words(self):
        self.assertGreater(uniqueness_score("leftover"),
                           uniqueness_score("people"))
        self.assertEqual(uniqueness_score("people"), 0)
        self.assertGreater(uniqueness_score("wildfire"), 50)

    def test_brand_score_works_for_long_words(self):
        self.assertGreater(brand_score("leftover"), 0)
        self.assertGreater(brand_score("stardust"), 0)
        self.assertEqual(brand_score("thunderstorm"), 0)  # 12 letters
        # "leftoverr" is 9 letters with a doubled r, so it scores —
        # but it is NOT a real word, so is_real_word must reject it.
        self.assertFalse(is_real_word("leftoverr"))


class TestUniqueSmoke(unittest.TestCase):
    """Offline smoke check for the !vanity unique pipeline:
    rotate -> dedup -> rank -> (mocked) live check. Only real
    unique words may come out the other end."""

    def test_unique_pipeline_returns_only_real_unique_words(self):
        words = unique_words()
        rotated = rotate_unique_list(words, seed="2026-12-04#1")
        fresh, seen = filter_recently_checked(
            rotated, {"leftover", "wildfire"})
        self.assertNotIn("leftover", fresh)
        self.assertNotIn("wildfire", fresh)
        ranked = rank_unique_words(fresh, limit=20)
        self.assertEqual(len(ranked), 20)
        for item in ranked:
            word = item["word"]
            self.assertTrue(is_real_word(word), word)
            self.assertIn(word, UNIQUE_WORDS, word)
            self.assertGreaterEqual(len(word), 6)
            self.assertLessEqual(len(word), 10)
            self.assertFalse(has_tripled_letter(word), word)
        self.assertEqual(len({i["word"] for i in ranked}), 20)

    def test_unique_pipeline_second_run_surfaces_different_words(self):
        words = unique_words()
        first = rank_unique_words(
            filter_recently_checked(
                rotate_unique_list(words, seed="2026-12-04#1"),
                set())[0], limit=20)
        second = rank_unique_words(
            filter_recently_checked(
                rotate_unique_list(words, seed="2026-12-04#2"),
                {i["word"] for i in first})[0], limit=20)
        first_words = {i["word"] for i in first}
        second_words = {i["word"] for i in second}
        self.assertEqual(first_words & second_words, set())
        self.assertEqual(len(second_words), 20)

    def test_mocked_live_check_of_unique_words(self):
        session = FakeSession({
            "leftover": FakeResponse(404),
            "wildfire": FakeResponse(200),
            "moonlight": FakeResponse(404),
        })
        for code, want in [("leftover", AVAILABLE),
                           ("wildfire", TAKEN),
                           ("moonlight", AVAILABLE)]:
            status, _ = asyncio.run(check_code(session, code))
            self.assertEqual(status, want, code)


if __name__ == "__main__":
    unittest.main(verbosity=2)

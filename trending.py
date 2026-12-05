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
"""Trending engine — finds trending 4-5 letter words, no paid keys.

Live sources (all public, no auth, no paid keys):
    Google Trends daily RSS ......... weight 3
    Reddit r/popular hot ............ weight 2
    Reddit r/all hot ................ weight 2
    Urban Dictionary word of the day  weight 2
    Hacker News front-page RSS ...... weight 1

Each source yields titles/text. `extract_words` pulls alphabetic
4-5 letter words out of that text, filler words are dropped, and a
word's trend score is its frequency across sources times the
source weight, plus a boost if it is in the Dec 2026 slang seed.

Offline fallback: if every source fails (no network, or all
requests time out), trending still works from the built-in
TRENDING_SEED + the top dictionary words, so `!vanity trending`
never returns nothing.

Scoring / ranking (see scoring.py for brandability):
    combined = 0.6 * normalised trend score
             + 0.4 * brandability score
    shorter (4) beats longer (5) on ties, available-first
    ordering happens in bot.py after the live availability check.

Candidate generation: `generate_candidates` builds brandable
4-5 letter combos from trending stems — a 3-letter stem plus a
common 2-letter ending, a 2-letter prefix plus a 3-letter stem,
or the first 3 letters of one trending word + the last 2 of
another. Only combos that pass `is_pronounceable` and score
55+ on brandability are kept. No random gibberish spam.
"""

import asyncio
import re
import time
from collections import Counter

import aiohttp

from dictionary import TRENDING_SEED, all_words, words_of_length
from scoring import brand_score, is_pronounceable

# Filler 4-5 letter words that would swamp real trends if counted.
STOPWORDS = {
    "that", "with", "from", "this", "have", "will", "your", "about",
    "more", "when", "what", "than", "then", "them", "they", "were",
    "been", "also", "into", "over", "just", "like", "good", "time",
    "year", "years", "people", "after", "first", "their", "there",
    "which", "other", "about", "would", "could", "should", "these",
    "those", "while", "where", "being", "under", "between", "through",
    "before", "never", "every", "today", "right", "still", "back",
    "much", "many", "some", "only", "even", "most", "very", "really",
    "says", "said", "says", "says", "news", "video", "watch", "read",
    "show", "shows", "part", "ways", "week", "month", "world",
    "state", "states", "united", "america", "american", "president",
    "house", "white", "court", "police", "woman", "women", "child",
    "children", "school", "work", "workers", "group", "company",
    "money", "price", "prices", "market", "stock", "stocks",
}

_WORD_RE = re.compile(r"[a-z]{4,5}")
TREND_CACHE_TTL = 3600  # 1 hour
SEED_BOOST = 3.0

SOURCES = [
    {
        "name": "google_trends",
        "kind": "rss",
        "url": "https://trends.google.com/trends/trendingsearches/daily/rss?geo=US",
        "weight": 3.0,
    },
    {
        "name": "reddit_popular",
        "kind": "reddit",
        "url": "https://www.reddit.com/r/popular/hot.json?limit=50",
        "weight": 2.0,
    },
    {
        "name": "reddit_all",
        "kind": "reddit",
        "url": "https://www.reddit.com/r/all/hot.json?limit=50",
        "weight": 2.0,
    },
    {
        "name": "urban_dictionary",
        "kind": "urban",
        "url": "https://api.urbandictionary.com/v0/words_of_the_day",
        "weight": 2.0,
    },
    {
        "name": "hacker_news",
        "kind": "rss",
        "url": "https://news.ycombinator.com/rss",
        "weight": 1.0,
    },
]

HEADERS = {"User-Agent": "VanityWatch/2.0 (trending tracker)"}


# --- Extraction -------------------------------------------------------------

def extract_words(text, lengths=(4, 5)):
    """Pull alphabetic words of the given lengths out of free text.

    Lowercases, strips punctuation / numbers / URLs, keeps only
    4-5 letter words (or the lengths asked for), drops filler.
    Returns a list (with repeats — frequency matters upstream).
    """
    if not text:
        return []
    text = str(text).lower()
    text = re.sub(r"https?://\S+", " ", text)
    found = _WORD_RE.findall(text)
    out = []
    for word in found:
        if len(word) not in lengths:
            continue
        if word in STOPWORDS:
            continue
        out.append(word)
    return out


def count_words(texts, lengths=(4, 5)):
    """Count extracted words across a list of texts. Returns Counter."""
    counts = Counter()
    for text in texts or []:
        counts.update(extract_words(text, lengths=lengths))
    return counts


# --- Source parsing (pure functions, easy to test offline) ------------------

def titles_from_rss(xml_text):
    """Pull <title> texts out of an RSS feed."""
    if not xml_text:
        return []
    titles = re.findall(r"<title>(.*?)</title>", xml_text, re.S | re.I)
    clean = []
    for title in titles:
        title = re.sub(r"<[^>]+>", " ", title)
        title = re.sub(r"&(amp|lt|gt|quot|#39);", " ", title)
        title = title.strip()
        if title and title.lower() not in ("hacker news",):
            clean.append(title)
    return clean


def titles_from_reddit(payload):
    """Pull post titles out of a Reddit /hot.json payload."""
    titles = []
    try:
        children = payload["data"]["children"]
    except (KeyError, TypeError):
        return titles
    for child in children:
        try:
            title = child["data"].get("title", "")
        except (KeyError, TypeError):
            continue
        if title:
            titles.append(title)
    return titles


def words_from_urban(payload):
    """Pull words out of an Urban Dictionary words-of-the-day payload."""
    words = []
    try:
        entries = payload.get("list", [])
    except AttributeError:
        return words
    for entry in entries:
        word = entry.get("word", "") if isinstance(entry, dict) else ""
        if word:
            words.append(str(word))
    return words


# --- Live fetching ----------------------------------------------------------

async def _fetch_text(session, url, timeout=10):
    try:
        async with session.get(url, headers=HEADERS,
                               timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status != 200:
                return None
            return await resp.text()
    except Exception:
        return None


async def _fetch_json(session, url, timeout=10):
    try:
        async with session.get(url, headers=HEADERS,
                               timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status != 200:
                return None
            return await resp.json()
    except Exception:
        return None


async def fetch_source(session, source):
    """Fetch one source. Returns (name, weight, [texts]) or ([], on fail)."""
    kind = source["kind"]
    if kind == "rss":
        xml = await _fetch_text(session, source["url"])
        return source["name"], source["weight"], titles_from_rss(xml)
    if kind == "reddit":
        payload = await _fetch_json(session, source["url"])
        return source["name"], source["weight"], titles_from_reddit(payload)
    if kind == "urban":
        payload = await _fetch_json(session, source["url"])
        return source["name"], source["weight"], words_from_urban(payload)
    return source["name"], source["weight"], []


async def fetch_all_sources(session):
    """Fetch every source concurrently. Failures yield empty lists —
    one dead source never kills the whole trending run."""
    results = await asyncio.gather(
        *(fetch_source(session, src) for src in SOURCES),
        return_exceptions=True,
    )
    out = []
    for result in results:
        if isinstance(result, Exception):
            continue
        out.append(result)
    return out


# --- Scoring ----------------------------------------------------------------

def score_trends(source_results, lengths=(4, 5), seed_boost=SEED_BOOST):
    """Rank words from [(name, weight, [texts]), ...].

    Returns a list of dicts, best first:
        {"word", "trend_score", "brand_score", "combined", "sources"}
    trend_score = sum(count * source weight) + seed boost.
    combined    = 0.6 * normalised trend + 0.4 * brandability.
    """
    counts = Counter()
    word_sources = {}
    for name, weight, texts in source_results:
        for word, count in count_words(texts, lengths=lengths).items():
            counts[word] += count * weight
            word_sources.setdefault(word, set()).add(name)

    # Seed words get a boost even if no live source mentioned them.
    seed = [w for w in TRENDING_SEED if len(w) in lengths]
    for word in seed:
        counts[word] += seed_boost
        word_sources.setdefault(word, set()).add("seed")

    if not counts:
        return []

    top = max(counts.values())
    ranked = []
    for word, trend in counts.items():
        brand = brand_score(word)
        combined = round(0.6 * (trend / top * 100) + 0.4 * brand, 1)
        ranked.append({
            "word": word,
            "trend_score": round(float(trend), 1),
            "brand_score": brand,
            "combined": combined,
            "sources": sorted(word_sources.get(word, set())),
        })
    # Shorter first on ties, then highest combined, then alphabetical.
    ranked.sort(key=lambda r: (len(r["word"]), -r["combined"], r["word"]))
    ranked.sort(key=lambda r: -r["combined"])
    return ranked


def offline_trending(limit=20, lengths=(4, 5)):
    """Trending with no network at all: seed words first, then the
    most brandable dictionary words. Always returns something."""
    seed = [w for w in TRENDING_SEED if len(w) in lengths]
    ranked = []
    for word in seed:
        brand = brand_score(word)
        ranked.append({
            "word": word, "trend_score": SEED_BOOST, "brand_score": brand,
            "combined": round(0.6 * 50 + 0.4 * brand, 1),
            "sources": ["seed"],
        })
    if len(ranked) < limit:
        pool = [w for w in all_words() if len(w) in lengths
                and w not in seed]
        pool.sort(key=lambda w: (-brand_score(w), w))
        for word in pool[: limit - len(ranked)]:
            brand = brand_score(word)
            ranked.append({
                "word": word, "trend_score": 0.0, "brand_score": brand,
                "combined": round(0.4 * brand, 1),
                "sources": ["dictionary"],
            })
    ranked.sort(key=lambda r: -r["combined"])
    return ranked[:limit]


# --- Candidate generation ---------------------------------------------------

_SUFFIXES = ("ly", "io", "ia", "ex", "on", "ar", "or", "us", "ix",
             "ax", "ox", "a", "o", "y", "x", "z")
_PREFIXES = ("re", "un", "de", "co", "be", "pre")


def generate_candidates(stems, limit=20, min_brand=55):
    """Brandable 4-5 letter combos built from trending stems.

    Only pronounceable combos scoring >= min_brand are kept —
    never random gibberish. Returns a list of words, best first.
    """
    stems = [str(s).strip().lower() for s in (stems or []) if s]
    stems = [s for s in stems
             if s.isalpha() and 3 <= len(s) <= 5
             and any(ch in "aeiou" for ch in s)]  # a stem needs a vowel
    found = {}

    def _consider(word):
        if len(word) not in (4, 5) or not word.isalpha():
            return
        if not is_pronounceable(word):
            return
        score = brand_score(word)
        if score < min_brand:
            return
        if word not in found or score > found[word]:
            found[word] = score

    for stem in stems:
        _consider(stem)
        # 3-letter stem + 2-letter ending, e.g. "aur" + "io" = "aurio".
        if len(stem) >= 3:
            for suffix in _SUFFIXES:
                _consider(stem[:3] + suffix)
                _consider(stem[:2] + suffix)
        # 2-letter prefix + 3-letter stem, e.g. "re" + "vibe"[:3].
        if len(stem) >= 3:
            for prefix in _PREFIXES:
                _consider(prefix + stem[:3])
        # First 3 of one stem + last 2 of another.
        for other in stems:
            if other is stem or len(other) < 3:
                continue
            _consider(stem[:3] + other[-2:])
            _consider(stem[:2] + other[-2:])

    ordered = sorted(found.items(), key=lambda kv: (-kv[1], kv[0]))
    return [word for word, _ in ordered[:limit]]


# --- Engine -----------------------------------------------------------------

class TrendingEngine:
    """Live trending with a 1-hour in-memory cache and offline fallback."""

    def __init__(self, cache_ttl=TREND_CACHE_TTL):
        self.cache_ttl = cache_ttl
        self._cache = {}  # (lengths, limit) -> (fetched_at, ranked)

    def _cache_key(self, lengths, limit):
        return (tuple(sorted(lengths)), limit)

    async def get_trending(self, session=None, limit=20, lengths=(4, 5),
                           use_live=True):
        """Ranked trending words. Live when possible, offline seed
        when the network fails. Returns (ranked, live_used_bool)."""
        key = self._cache_key(lengths, limit)
        now = time.time()
        cached = self._cache.get(key)
        if cached and now - cached[0] < self.cache_ttl:
            return list(cached[1][:limit]), cached[2]

        live_used = False
        ranked = []
        if use_live and session is not None:
            try:
                results = await fetch_all_sources(session)
                ranked = score_trends(results, lengths=lengths)
                live_used = any(texts for _, _, texts in results)
            except Exception:
                ranked = []
        if not ranked:
            ranked = offline_trending(limit=limit, lengths=lengths)
            live_used = False
        self._cache[key] = (now, ranked, live_used)
        return list(ranked[:limit]), live_used

    def clear_cache(self):
        self._cache.clear()

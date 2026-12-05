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
"""Trending engine — cool 4-6 letter words only (v2.4).

Live sources (all public, no auth, no paid keys):
    Google Trends daily RSS ......... weight 3
    Reddit r/popular hot ............ weight 2
    Reddit r/all hot ................ weight 2
    Urban Dictionary word of the day  weight 2
    Hacker News front-page RSS ...... weight 1

A dead source never kills a run — failures yield empty lists.
Offline fallback: the cool list, so trending never returns
nothing.

Extraction is 4-6 letters only. Ranking is 60% trend +
40% cool score. Candidate generation is real cool words
only — no suffixes, no prefixes, no letter padding.
"""

import asyncio
import random
import re
import time
from collections import Counter

import aiohttp

from dictionary import COOL_WORDS, TRENDING_SEED, all_words, is_real_word
from scoring import (
    cool_score, has_tripled_letter, is_pronounceable, popularity_score,
    popularity_tier,
)

STOPWORDS = {
    "that", "with", "from", "this", "have", "will", "your", "about",
    "more", "when", "what", "than", "then", "them", "they", "were",
    "been", "also", "into", "over", "just", "like", "good", "time",
    "year", "years", "people", "after", "first", "their", "there",
    "which", "other", "would", "could", "should", "these",
    "those", "while", "where", "being", "under", "between",
    "before", "never", "every", "today", "right", "still", "back",
    "much", "many", "some", "only", "even", "most", "very", "really",
    "says", "said", "news", "video", "watch", "read",
    "show", "shows", "part", "ways", "week", "month", "world",
    "state", "states", "united", "america", "american", "president",
    "house", "white", "court", "police", "woman", "women", "child",
    "children", "school", "work", "workers", "group", "company",
    "money", "price", "prices", "market", "stock", "stocks",
    "general", "government", "national", "public", "social",
    "media", "online", "internet", "breaking", "update", "updates",
    "latest", "report", "reports", "source", "sources", "according",
    "around", "during", "against", "without", "within", "because",
    "another", "however", "already", "through", "person", "things",
    "something", "anything", "everything",
}

_WORD_RE = re.compile(r"[a-z]{4,6}")
TREND_CACHE_TTL = 3600  # 1 hour
DEFAULT_LENGTHS = (4, 5, 6)
SEED_BOOST = 3.0

SOURCES = [
    {"name": "google_trends", "kind": "rss",
     "url": "https://trends.google.com/trends/trendingsearches/daily/rss?geo=US",
     "weight": 3.0},
    {"name": "reddit_popular", "kind": "reddit",
     "url": "https://www.reddit.com/r/popular/hot.json?limit=50",
     "weight": 2.0},
    {"name": "reddit_all", "kind": "reddit",
     "url": "https://www.reddit.com/r/all/hot.json?limit=50",
     "weight": 2.0},
    {"name": "urban_dictionary", "kind": "urban",
     "url": "https://api.urbandictionary.com/v0/words_of_the_day",
     "weight": 2.0},
    {"name": "hacker_news", "kind": "rss",
     "url": "https://news.ycombinator.com/rss",
     "weight": 1.0},
]

HEADERS = {"User-Agent": "VanityWatch/2.4 (trending tracker)"}


def extract_words(text, lengths=DEFAULT_LENGTHS):
    """Pull alphabetic words of the given lengths out of free text.

    Lowercases, strips URLs, keeps only 4-6 letter words, drops
    filler. Returns a list (with repeats — frequency matters).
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


def count_words(texts, lengths=DEFAULT_LENGTHS):
    """Count extracted words across a list of texts. Returns Counter."""
    counts = Counter()
    for text in texts or []:
        counts.update(extract_words(text, lengths=lengths))
    return counts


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
    """Fetch one source. Returns (name, weight, [texts])."""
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
    """Fetch every source concurrently. Failures yield empty lists."""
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


def score_trends(source_results, lengths=DEFAULT_LENGTHS, seed_boost=SEED_BOOST):
    """Rank words from [(name, weight, [texts]), ...].

    Returns [{word, trend_score, brand_score, combined, sources}],
    best first. brand_score is the cool score (kept name for
    backwards compat). Only 4-6 letter words are ever returned.
    """
    counts = Counter()
    word_sources = {}
    popular = set(COOL_WORDS)
    for name, weight, texts in source_results:
        for word, count in count_words(texts, lengths=lengths).items():
            # v2.6: only words in the popular list ever surface.
            if word not in popular:
                continue
            counts[word] += count * weight
            word_sources.setdefault(word, set()).add(name)

    seed = [w for w in TRENDING_SEED if len(w) in lengths]
    for word in seed:
        counts[word] += seed_boost
        word_sources.setdefault(word, set()).add("seed")

    if not counts:
        return []

    top = max(counts.values())
    ranked = []
    for word, trend in counts.items():
        if len(word) not in lengths:
            continue
        brand = cool_score(word)
        combined = round(0.6 * (trend / top * 100) + 0.4 * brand, 1)
        ranked.append({
            "word": word,
            "trend_score": round(float(trend), 1),
            "brand_score": brand,
            "combined": combined,
            "popularity": popularity_tier(word),
            "sources": sorted(word_sources.get(word, set())),
        })
    # v2.6: most popular first, then the combined score.
    ranked.sort(key=lambda r: (-popularity_score(r["word"]),
                               -r["combined"], r["word"]))
    return ranked


def offline_trending(limit=20, lengths=DEFAULT_LENGTHS):
    """Trending with no network: seed words first, then the most
    cool-scoring cool words. Always returns something, 4-6 only."""
    seed = [w for w in TRENDING_SEED if len(w) in lengths]
    ranked = []
    for word in seed:
        brand = cool_score(word)
        ranked.append({
            "word": word, "trend_score": SEED_BOOST, "brand_score": brand,
            "combined": round(0.6 * 50 + 0.4 * brand, 1),
            "sources": ["seed"],
        })
    if len(ranked) < limit:
        pool = [w for w in all_words()
                if len(w) in lengths and w not in seed]
        pool.sort(key=lambda w: (-popularity_score(w), -cool_score(w), w))
        for word in pool[: limit - len(ranked)]:
            brand = cool_score(word)
            ranked.append({
                "word": word, "trend_score": 0.0, "brand_score": brand,
                "combined": round(0.4 * brand, 1),
                "sources": ["dictionary"],
            })
    ranked.sort(key=lambda r: (-popularity_score(r["word"]),
                               -r["combined"]))
    return ranked[:limit]


def generate_candidates(stems, limit=20, min_brand=55):
    """Real cool words only.

    A candidate is suggested ONLY if it is already a real cool
    word: the stem itself, if it is in the cool list. No suffixes,
    no prefixes, no letter padding, no doubled/tripled letters.
    """
    stems = [str(x).strip().lower() for x in (stems or []) if x]
    stems = [x for x in stems if x.isalpha() and is_real_word(x)]
    found = {}
    for stem in stems:
        if has_tripled_letter(stem):
            continue
        score = cool_score(stem)
        if score < min_brand and stem not in COOL_WORDS:
            continue
        if stem not in found or score > found[stem]:
            found[stem] = score
    ordered = sorted(found.items(), key=lambda kv: (-kv[1], kv[0]))
    return [word for word, _ in ordered[:limit]]


def filter_recently_checked(codes, recently_checked):
    """Split `codes` into (fresh, already_seen)."""
    recent = set(recently_checked or [])
    fresh = [c for c in codes if c not in recent]
    seen = [c for c in codes if c in recent]
    return fresh, seen


def rotate_cool_list(words, seed):
    """Shuffle a word list deterministically for one run."""
    words = list(words)
    random.Random(str(seed)).shuffle(words)
    return words


# Backwards-compat alias.
def rotate_unique_list(words, seed):
    return rotate_cool_list(words, seed)


def rank_cool_words(words, limit=20):
    """Rank cool words by popularity first, then cool score. Returns
    [{word, uniqueness, brand_score, combined, popularity}, ...]."""
    from scoring import uniqueness_score
    ranked = []
    for word in words:
        if len(word) not in (4, 5, 6):
            continue
        unique = uniqueness_score(word)
        brand = cool_score(word)
        ranked.append({
            "word": word,
            "uniqueness": unique,
            "brand_score": brand,
            "popularity": popularity_tier(word),
            "combined": round(0.6 * popularity_score(word)
                              + 0.4 * brand, 1),
        })
    ranked.sort(key=lambda r: (-popularity_score(r["word"]),
                               -r["brand_score"], r["word"]))
    return ranked[:limit]


def rank_short_words(words, limit=20):
    """Rank 2-3 letter words by short score. Returns
    [{word, brand_score, combined}, ...] — same shape as
    rank_cool_words so the bot can reuse its output code."""
    from scoring import short_score
    ranked = []
    for word in words:
        if len(word) not in (2, 3):
            continue
        score = short_score(word)
        ranked.append({
            "word": word,
            "brand_score": score,
            "popularity": popularity_tier(word),
            "combined": float(score),
        })
    ranked.sort(key=lambda r: (-popularity_score(r["word"]),
                               -r["combined"], r["word"]))
    return ranked[:limit]


# Backwards-compat alias.
def rank_unique_words(words, limit=20):
    return rank_cool_words(words, limit=limit)


class TrendingEngine:
    """Live trending with a 1-hour in-memory cache and offline fallback."""

    def __init__(self, cache_ttl=TREND_CACHE_TTL):
        self.cache_ttl = cache_ttl
        self._cache = {}

    def _cache_key(self, lengths, limit):
        return (tuple(sorted(lengths)), limit)

    async def get_trending(self, session=None, limit=20, lengths=DEFAULT_LENGTHS,
                           use_live=True):
        """Ranked trending words. Live when possible, offline cool
        list when the network fails. Returns (ranked, live_used)."""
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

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
"""Cool scoring for VanityWatch v2.4 — 4, 5 and 6 letter words only.

`cool_score(word)` returns 0-100 from cheap, explainable rules:
- vowel ratio near 0.4 is easiest to say
- no 3+ consonant cluster, no q without u, no doubled rare letters
- no tripled letters, ever
- shorter is a little better (4 beats 5 beats 6)
- words in the cool list score higher than words outside it

No hype boost, no slang boost. A word is cool because it is
calm, short and sayable — not because it is trending.
"""

import re

VOWELS = set("aeiou")
_CONSONANT_RUN = re.compile(r"[^aeiou]{3,}")
_DOUBLE_RARE = re.compile(r"(qq|xx|jj|vv|ww)")
_LOOKALIKES = ("rn", "cl", "vv", "ii", "li")
_GOOD_ENDINGS = ("a", "o", "y", "ex", "io", "ia", "ly", "er", "on",
                 "ar", "or", "us", "ix", "ax", "ox")
_GOOD_STARTS = ("bl", "br", "ch", "cl", "cr", "dr", "fl", "fr", "gl",
                "gr", "pl", "pr", "qu", "sh", "sl", "sm", "sn", "sp",
                "st", "sw", "th", "tr", "tw", "wh", "wr")


def vowel_ratio(word):
    """Fraction of letters that are vowels, 0.0-1.0."""
    word = (word or "").lower()
    if not word:
        return 0.0
    return sum(1 for ch in word if ch in VOWELS) / len(word)


def has_consonant_cluster(word):
    """True if the word has 3+ consonants in a row."""
    return bool(_CONSONANT_RUN.search((word or "").lower()))


def is_pronounceable(word):
    """Cheap pronounceability check: no 3+ consonant run, no
    q-without-u, no doubled rare letters, at least one vowel."""
    word = (word or "").lower()
    if not word or not any(ch in VOWELS for ch in word):
        return False
    if has_consonant_cluster(word):
        return False
    if "q" in word and "qu" not in word:
        return False
    if _DOUBLE_RARE.search(word):
        return False
    return True


def popularity_tier(word):
    """1, 2 or 3 for a known popular word, 0 for anything else."""
    try:
        from dictionary import POPULARITY
        return POPULARITY.get((word or "").strip().lower(), 0)
    except Exception:
        return 0


def popularity_score(word):
    """0-100 from the popularity tier: 1=100, 2=70, 3=40, unknown=0."""
    return {1: 100, 2: 70, 3: 40}.get(popularity_tier(word), 0)


def has_tripled_letter(word):
    """True if any letter appears 3+ times in a row."""
    return bool(re.search(r"(.)\1\1", (word or "").lower()))


def cool_score(word):
    """0-100 cool score for a 4-6 letter word."""
    if not isinstance(word, str):
        return 0
    word = word.strip().lower()
    if len(word) not in (4, 5, 6):
        return 0
    if not word.isalpha():
        return 0
    if has_tripled_letter(word):
        return 0

    score = 50.0
    score += {4: 8, 5: 4, 6: 0}[len(word)]

    ratio = vowel_ratio(word)
    if 0.35 <= ratio <= 0.55:
        score += 14
    elif 0.25 <= ratio < 0.35 or 0.55 < ratio <= 0.65:
        score += 6
    elif ratio < 0.2 or ratio > 0.75:
        score -= 14
    else:
        score -= 4

    if is_pronounceable(word):
        score += 12
    else:
        score -= 22

    for bad in _LOOKALIKES:
        if bad in word:
            score -= 8
    if word.endswith(_GOOD_ENDINGS):
        score += 8
    if word[:2] in _GOOD_STARTS:
        score += 4
    if word[0] in VOWELS:
        score += 3
    if word[-1] in VOWELS:
        score += 3

    # In the cool list: a real, curated cool word beats a random
    # 4-6 letter string with the same letters.
    try:
        from dictionary import COOL_WORDS
        if word in COOL_WORDS:
            score += 10
    except Exception:
        pass

    return max(0, min(100, int(round(score))))


# Backwards-compat alias — v2.3 code called this brand_score.
def brand_score(word):
    return cool_score(word)


def short_score(word):
    """0-100 score for a 2-3 letter word (v2.5 `!vanity short`).

    A short word is good when it is sayable: has a vowel, no
    consonant pile-up, no q without u, no tripled letters, and
    3 letters beats 2 (a little more room to be a real word).
    Known short-list words score higher than random strings.
    """
    if not isinstance(word, str):
        return 0
    word = word.strip().lower()
    if len(word) not in (2, 3):
        return 0
    if not word.isalpha():
        return 0
    if has_tripled_letter(word):
        return 0
    score = 50.0
    score += {2: 0, 3: 8}[len(word)]
    if any(ch in VOWELS for ch in word):
        score += 14
    else:
        score -= 22
    if is_pronounceable(word):
        score += 12
    else:
        score -= 22
    if word.endswith(_GOOD_ENDINGS):
        score += 6
    try:
        from dictionary import SHORT_WORDS
        if word in SHORT_WORDS:
            score += 10
    except Exception:
        pass
    return max(0, min(100, int(round(score))))


def uniqueness_score(word):
    """0-100: how uncommon a cool word is. Cool-list words score
    higher; 7+ letter words and non-cool words score 0 — v2.4
    only ranks 4-6 letter cool words."""
    if not isinstance(word, str):
        return 0
    word = word.strip().lower()
    if not word.isalpha() or len(word) not in (4, 5, 6):
        return 0
    if has_tripled_letter(word):
        return 0
    try:
        from dictionary import COOL_WORDS
    except Exception:
        COOL_WORDS = []
    if word not in COOL_WORDS:
        return 0
    return max(0, min(100, 55 + (len(word) - 4) * 10))

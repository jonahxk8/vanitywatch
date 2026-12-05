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
"""Brandability scoring for vanity words (v2.3: 4-10 letters).

v2.3: brand_score now works for 4-10 letter words, not just 4-5,
so the unique/wild words (6-10 letters) can be ranked too. The
4-5 letter scoring is unchanged. Longer words score a little
lower on length (a 10-letter vanity is harder to remember than
a 4-letter one), but a great 8-letter word still beats a
mediocre 4-letter one.


A vanity is only worth chasing if a human can say it, spell it
after hearing it once, and remember it. `brand_score(word)` returns
0-100 from cheap, explainable rules — no ML, no network:

- vowel ratio near 0.4 is easiest to say (too few vowels = a
  consonant pile-up, too many = mush)
- no 3+ consonant cluster (e.g. "str", "mpl" in the middle)
- no confusing lookalikes ("rn" reads as "m", "cl" as "d", "vv")
- no "q" without "u", no doubled rare letters
- 4 letters score a little higher than 5 (shorter = better)
- starts with a consonant + vowel, ends in a vowel or a common
  brand ending ("a", "o", "y", "ex", "io", "ly", "er", "on")
"""

import re

VOWELS = set("aeiou")
_CONSONANT_RUN = re.compile(r"[^aeiou]{3,}")
_DOUBLE_RARE = re.compile(r"(qq|xx|jj|vv|ww)")
_LOOKALIKES = ("rn", "cl", "vv", "ii", "li", "1l")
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


def has_tripled_letter(word):
    """True if any letter appears 3+ times in a row ("middd").

    v2.3: tripled letters are never acceptable in a suggestion.
    """
    return bool(re.search(r"(.)\1\1", (word or "").lower()))


def brand_score(word):
    """0-100 brandability score for a 4-10 letter word.

    100 is a perfect short brand word (e.g. "aura", "nova").
    Below ~40 is hard to say or spell — the trending engine
    only suggests real words scoring 55+.
    """
    if not isinstance(word, str):
        return 0
    word = word.strip().lower()
    if len(word) not in (4, 5, 6, 7, 8, 9, 10):
        return 0
    if not word.isalpha():
        return 0
    if has_tripled_letter(word):
        return 0

    score = 50.0

    # Length: shorter is better (4-5 scoring unchanged from v2).
    _LENGTH_BONUS = {4: 8, 5: 4, 6: 2, 7: 0, 8: -2, 9: -4, 10: -6}
    score += _LENGTH_BONUS[len(word)]

    # Vowel ratio: sweet spot 0.35-0.55.
    ratio = vowel_ratio(word)
    if 0.35 <= ratio <= 0.55:
        score += 14
    elif 0.25 <= ratio < 0.35 or 0.55 < ratio <= 0.65:
        score += 6
    elif ratio < 0.2 or ratio > 0.75:
        score -= 14
    else:
        score -= 4

    # Pronounceability is the big one.
    if is_pronounceable(word):
        score += 12
    else:
        score -= 22

    # Confusing lookalikes hurt memorability.
    for bad in _LOOKALIKES:
        if bad in word:
            score -= 8

    # Good endings read like a brand.
    if word.endswith(_GOOD_ENDINGS):
        score += 8
    # Good two-letter starts read cleanly.
    if word[:2] in _GOOD_STARTS:
        score += 4

    # Starts with a vowel is friendly; ends with a hard stop is fine.
    if word[0] in VOWELS:
        score += 3
    if word[-1] in VOWELS:
        score += 3

    # Doubled letters are usually fine ("ll", "ss") but three of
    # anything is a typo magnet — already rejected above (score 0).
    return max(0, min(100, int(round(score))))


def uniqueness_score(word):
    """0-100 uniqueness score: how uncommon / wild a word is.

    Longer real words score higher, words from the unique list
    score higher, and top-100 common words score near zero.
    Used to rank `!vanity unique` alongside brandability.
    """
    if not isinstance(word, str):
        return 0
    word = word.strip().lower()
    if not word.isalpha() or len(word) < 6:
        return 0
    try:
        from dictionary import COMMON_TOP100, UNIQUE_WORDS
    except Exception:
        COMMON_TOP100, UNIQUE_WORDS = set(), []
    if word in COMMON_TOP100:
        return 0
    score = 40.0 + (len(word) - 5) * 8.0
    if word in UNIQUE_WORDS:
        score += 20
    if has_tripled_letter(word):
        return 0
    return max(0, min(100, int(round(score))))

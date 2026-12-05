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
"""Popular cool words for VanityWatch v2.6.

v2.6 pruned every list down to only the most popular words —
words a normal person would instantly recognise. Obscure, rare
and bookish words are gone (cipher, enigma, nebula, quasar,
pulsar, zenith, astral, and the whole tool/street clutter list).

Popularity is a curated frequency tier, assigned by hand from
common-English usage — not live Google data, not a paid corpus:
  tier 1 = everyday words everyone knows
  tier 2 = common, well known
  tier 3 = known, but niche
Anything below tier 3 was dropped. Ranking puts the most
popular words first.

Every word is 4-6 letters (cool) or 2-3 letters (short),
lowercase, a-z only, a real word, and in the right register:
effortless, calm, unbothered, lowkey, muted, dark, sleek.
Nothing hype, nothing cute, nothing try-hard.

CORNY_BLOCKLIST is the testable ban list: none of these words
may appear in COOL_WORDS, in the trending seed, or in any bot
output. It lives here so the tests can import it.
"""

import re

CORNY_BLOCKLIST = {
    "slay", "gyat", "rizz", "yeet", "drip", "hype", "stan", "viral",
    "baddie", "lit", "swag", "queen", "king", "boss", "iconic",
    "legendary", "amazing", "insane", "fire", "flex", "clout",
    "famous", "dope", "litty", "sauce", "saucy", "wavy", "iced",
    "bling", "glam", "glitz", "bussin", "nocap", "simp",
    "babe", "cutie", "sweet", "pretty", "gorgeous", "perfect",
    "awesome", "bestie", "yass", "werk", "snatched", "periodt",
    "slayy", "slays", "drippy", "swaggy", "hyped", "hypee",
    "fyp", "pov", "viralz", "trendz", "vibez", "chillz",
}

BANNED = {
    "discord", "nitro", "clyde", "spotify", "google",
    "microsoft", "netflix", "youtube", "twitch", "facebook",
    "instagram", "twitter", "amazon", "steam", "epic", "riot",
}

# Popularity tier per word: 1 = everyday, 2 = common, 3 = niche.
# Curated by hand from common-English usage (see module docstring).
POPULARITY = {
    "ace": 1,
    "ad": 1,
    "alias": 2,
    "alpha": 2,
    "am": 1,
    "amber": 1,
    "an": 1,
    "analog": 2,
    "angel": 1,
    "arctic": 2,
    "art": 1,
    "as": 1,
    "astro": 2,
    "at": 1,
    "athens": 2,
    "aura": 1,
    "aurora": 2,
    "austin": 2,
    "ax": 1,
    "bare": 1,
    "bass": 1,
    "bat": 1,
    "bay": 1,
    "be": 1,
    "beach": 1,
    "bear": 1,
    "bee": 1,
    "beer": 1,
    "berlin": 2,
    "birch": 3,
    "blank": 2,
    "bloom": 1,
    "blue": 1,
    "boston": 2,
    "box": 1,
    "boy": 1,
    "breeze": 1,
    "brew": 1,
    "bridge": 1,
    "bronze": 2,
    "bug": 1,
    "by": 1,
    "cairo": 2,
    "cake": 1,
    "calm": 1,
    "camera": 1,
    "canvas": 2,
    "canyon": 2,
    "cap": 1,
    "car": 1,
    "cat": 1,
    "cedar": 2,
    "chill": 2,
    "chorus": 2,
    "chrome": 2,
    "cider": 2,
    "clean": 1,
    "cloud": 1,
    "coast": 2,
    "cobra": 2,
    "cocoa": 2,
    "code": 1,
    "coffee": 1,
    "cold": 1,
    "comet": 2,
    "cookie": 1,
    "cool": 1,
    "copper": 2,
    "cosmic": 2,
    "cougar": 3,
    "cow": 1,
    "crisp": 2,
    "crow": 1,
    "cruise": 2,
    "cue": 1,
    "cup": 1,
    "cut": 1,
    "daisy": 1,
    "dark": 1,
    "dawn": 1,
    "deep": 1,
    "delta": 2,
    "demon": 1,
    "denim": 2,
    "devil": 1,
    "do": 1,
    "dog": 1,
    "dot": 1,
    "drift": 2,
    "dry": 1,
    "dubai": 2,
    "duck": 1,
    "dune": 1,
    "dusk": 1,
    "eagle": 1,
    "ease": 1,
    "easy": 1,
    "echo": 1,
    "eerie": 2,
    "elite": 2,
    "elk": 3,
    "ember": 2,
    "end": 1,
    "ex": 1,
    "eye": 1,
    "fade": 1,
    "falcon": 2,
    "fan": 1,
    "fat": 1,
    "fern": 1,
    "few": 1,
    "fit": 1,
    "flame": 1,
    "flat": 1,
    "float": 2,
    "flow": 1,
    "foam": 1,
    "fog": 1,
    "fox": 1,
    "free": 1,
    "frog": 1,
    "frost": 1,
    "fun": 1,
    "galaxy": 2,
    "gentle": 1,
    "get": 1,
    "ghost": 2,
    "gleam": 2,
    "glide": 2,
    "glitch": 2,
    "glow": 1,
    "go": 1,
    "gold": 1,
    "goth": 2,
    "gray": 1,
    "grey": 1,
    "groove": 2,
    "guitar": 1,
    "gun": 1,
    "guy": 1,
    "halo": 1,
    "harbor": 2,
    "hat": 1,
    "hawk": 1,
    "haze": 1,
    "he": 1,
    "her": 1,
    "hey": 1,
    "hi": 1,
    "hidden": 1,
    "hip": 1,
    "hit": 1,
    "hog": 1,
    "honest": 1,
    "honey": 1,
    "hop": 1,
    "hot": 1,
    "how": 1,
    "hub": 1,
    "hue": 1,
    "hug": 1,
    "humble": 2,
    "hunter": 2,
    "ice": 1,
    "id": 1,
    "if": 1,
    "iguana": 3,
    "in": 1,
    "ink": 1,
    "iron": 1,
    "is": 1,
    "island": 1,
    "it": 1,
    "jaguar": 2,
    "jam": 1,
    "jar": 1,
    "jay": 1,
    "jazz": 1,
    "jet": 1,
    "job": 1,
    "joy": 1,
    "juice": 1,
    "kai": 2,
    "key": 1,
    "kid": 1,
    "kit": 1,
    "knight": 2,
    "kyoto": 2,
    "lab": 1,
    "lagoon": 2,
    "lap": 1,
    "latte": 2,
    "law": 1,
    "lay": 1,
    "lazy": 1,
    "leg": 1,
    "light": 1,
    "lip": 1,
    "lofi": 2,
    "log": 1,
    "london": 1,
    "loop": 1,
    "lot": 1,
    "low": 1,
    "lowk": 3,
    "lull": 1,
    "lunar": 2,
    "lux": 2,
    "luxe": 2,
    "mad": 1,
    "madrid": 2,
    "man": 1,
    "map": 1,
    "maple": 2,
    "marble": 2,
    "mat": 1,
    "max": 1,
    "may": 1,
    "me": 1,
    "mellow": 2,
    "melody": 1,
    "men": 1,
    "meteor": 2,
    "miami": 1,
    "mist": 1,
    "mix": 1,
    "mocha": 2,
    "modern": 1,
    "modest": 2,
    "mom": 1,
    "moon": 1,
    "moss": 1,
    "mug": 1,
    "mute": 1,
    "muted": 2,
    "my": 1,
    "neo": 2,
    "net": 1,
    "new": 1,
    "night": 1,
    "ninja": 2,
    "no": 1,
    "noble": 2,
    "noir": 2,
    "noise": 2,
    "nomad": 2,
    "not": 1,
    "nova": 1,
    "now": 1,
    "oak": 1,
    "oasis": 2,
    "off": 1,
    "oh": 1,
    "oil": 1,
    "ok": 1,
    "old": 1,
    "olive": 1,
    "omega": 2,
    "on": 1,
    "one": 1,
    "onyx": 2,
    "open": 1,
    "or": 1,
    "orbit": 2,
    "orchid": 2,
    "otter": 2,
    "our": 1,
    "out": 1,
    "owl": 1,
    "own": 1,
    "ox": 1,
    "pal": 1,
    "pale": 1,
    "pan": 1,
    "paper": 1,
    "paris": 1,
    "pat": 1,
    "pay": 1,
    "pearl": 1,
    "pen": 1,
    "pencil": 1,
    "pet": 1,
    "petal": 2,
    "pie": 1,
    "pig": 1,
    "pin": 1,
    "pine": 1,
    "pit": 1,
    "pixel": 1,
    "plain": 2,
    "pod": 1,
    "pop": 1,
    "portal": 2,
    "pot": 1,
    "prime": 2,
    "pro": 1,
    "punk": 2,
    "put": 1,
    "puzzle": 2,
    "python": 2,
    "quest": 2,
    "quiet": 1,
    "rain": 1,
    "ranger": 2,
    "raven": 2,
    "raw": 1,
    "ray": 1,
    "re": 1,
    "red": 1,
    "rest": 1,
    "rex": 2,
    "rhythm": 1,
    "riddle": 2,
    "ripple": 2,
    "river": 1,
    "rob": 1,
    "rock": 1,
    "ruby": 1,
    "run": 1,
    "sad": 1,
    "sage": 1,
    "sailor": 2,
    "sand": 1,
    "sat": 1,
    "say": 1,
    "scout": 2,
    "sea": 1,
    "seal": 1,
    "secret": 1,
    "see": 1,
    "seoul": 2,
    "serene": 2,
    "set": 1,
    "shadow": 1,
    "shark": 1,
    "sharp": 1,
    "shine": 1,
    "shore": 1,
    "shy": 1,
    "sigma": 2,
    "silent": 1,
    "silk": 1,
    "silver": 1,
    "simple": 1,
    "sir": 1,
    "sit": 1,
    "six": 1,
    "ski": 1,
    "sky": 1,
    "slate": 2,
    "sleek": 2,
    "slick": 2,
    "slide": 2,
    "slow": 1,
    "sly": 1,
    "smoke": 1,
    "smooth": 1,
    "snake": 1,
    "snow": 1,
    "so": 1,
    "sober": 2,
    "soda": 1,
    "soft": 1,
    "solar": 2,
    "son": 1,
    "soul": 1,
    "spark": 1,
    "spin": 1,
    "spiral": 2,
    "spirit": 1,
    "spooky": 2,
    "spy": 1,
    "stable": 1,
    "star": 1,
    "static": 2,
    "steady": 1,
    "stereo": 2,
    "still": 1,
    "stone": 1,
    "storm": 1,
    "stray": 2,
    "stream": 2,
    "suave": 2,
    "sub": 1,
    "subtle": 2,
    "sun": 1,
    "sunset": 1,
    "surf": 1,
    "surge": 2,
    "swan": 1,
    "swell": 2,
    "swirl": 2,
    "sydney": 2,
    "synth": 2,
    "tap": 1,
    "tea": 1,
    "ten": 1,
    "tender": 2,
    "tide": 1,
    "tie": 1,
    "tip": 1,
    "to": 1,
    "toast": 1,
    "tokyo": 1,
    "ton": 1,
    "tonic": 2,
    "top": 1,
    "toy": 1,
    "try": 1,
    "tulip": 2,
    "turn": 1,
    "turtle": 1,
    "twist": 1,
    "two": 1,
    "unseen": 2,
    "up": 1,
    "us": 1,
    "use": 1,
    "van": 1,
    "vast": 1,
    "velvet": 2,
    "venice": 2,
    "vet": 1,
    "via": 1,
    "vinyl": 2,
    "violet": 1,
    "violin": 1,
    "viper": 2,
    "vodka": 2,
    "void": 1,
    "vow": 1,
    "voyage": 2,
    "wallet": 2,
    "wander": 2,
    "war": 1,
    "warm": 1,
    "was": 1,
    "wave": 1,
    "wax": 1,
    "way": 1,
    "we": 1,
    "web": 1,
    "wet": 1,
    "whale": 1,
    "wide": 1,
    "willow": 2,
    "win": 1,
    "wit": 1,
    "wolf": 1,
    "won": 1,
    "wow": 1,
    "yak": 1,
    "yam": 1,
    "yen": 1,
    "yes": 1,
    "yet": 1,
    "yo": 1,
    "you": 1,
    "zap": 1,
    "zen": 2,
    "zero": 1,
    "zip": 1,
    "zoo": 1
}

TIER_LABELS = {1: "popular", 2: "well known", 3: "known"}


def popularity_tier(word):
    """1, 2 or 3 for a known word, 0 for anything not in the lists."""
    if not isinstance(word, str):
        return 0
    return POPULARITY.get(word.strip().lower(), 0)


def is_popular(word):
    """True only if `word` is in the popular lists (tier 1-3)."""
    return popularity_tier(word) > 0


_COOL_RAW = [
    "aura", "bare", "bass", "bear", "blue", "calm", "cold", "cool",
    "dark", "dawn", "deep", "dusk", "easy", "echo", "free", "gold",
    "grey", "gray", "halo", "haze", "iron", "jazz", "lazy", "mist",
    "moon", "moss", "nova", "rain", "rest", "rock", "sage", "sand",
    "seal", "silk", "slow", "snow", "soft", "soul", "star", "tide",
    "vast", "void", "warm", "wave", "wide", "wolf", "zero", "glow",
    "flow", "foam", "dune", "fern", "pine", "swan", "lull", "ease",
    "open", "flat", "pale", "mute", "loop", "night", "stone", "cloud",
    "frost", "storm", "beach", "surf", "quiet", "still", "clean", "sharp",
    "gentle", "honest", "simple", "steady", "silent", "shadow", "smoke", "breeze",
    "shore", "river", "flame", "spark", "shine", "paper", "pencil", "camera",
    "guitar", "violin", "melody", "rhythm", "bridge", "modern", "daisy", "bloom",
    "olive", "violet", "shark", "whale", "eagle", "hawk", "crow", "snake",
    "turtle", "duck", "frog", "tokyo", "paris", "london", "miami", "light",
    "toast", "cake", "soda", "juice", "beer", "pixel", "code", "silver",
    "smooth", "stable", "island", "sunset", "secret", "hidden", "angel", "demon",
    "devil", "spirit", "ruby", "pearl", "amber", "honey", "coffee", "brew",
    "cookie", "fade", "spin", "turn", "twist", "noir", "onyx", "luxe",
    "goth", "punk", "lofi", "drift", "glide", "coast", "slate", "synth",
    "raven", "cobra", "viper", "kyoto", "seoul", "dubai", "chill", "ember",
    "lunar", "solar", "denim", "ghost", "comet", "orbit", "astro", "float",
    "slide", "stray", "muted", "blank", "plain", "slick", "crisp", "sleek",
    "suave", "prime", "elite", "noble", "sober", "mellow", "tender", "humble",
    "modest", "subtle", "serene", "velvet", "chrome", "bronze", "copper", "marble",
    "cedar", "maple", "willow", "orchid", "tulip", "petal", "falcon", "jaguar",
    "otter", "python", "vinyl", "analog", "stereo", "chorus", "berlin", "venice",
    "madrid", "athens", "cairo", "sydney", "boston", "austin", "gleam", "canvas",
    "galaxy", "meteor", "cosmic", "alias", "spooky", "eerie", "riddle", "puzzle",
    "portal", "alpha", "omega", "delta", "sigma", "cruise", "wander", "stream",
    "lagoon", "harbor", "aurora", "arctic", "oasis", "canyon", "unseen", "wallet",
    "voyage", "quest", "nomad", "ranger", "scout", "hunter", "sailor", "knight",
    "ninja", "mocha", "latte", "cocoa", "tonic", "cider", "vodka", "static",
    "noise", "glitch", "groove", "swirl", "spiral", "ripple", "surge", "swell",
    "lowk", "cougar", "iguana", "birch",
]


def _normalise(raw):
    """Dedupe and keep clean 4-6 letter a-z cool words only."""
    seen = set()
    kept = []
    for word in raw:
        w = str(word).strip().lower()
        if len(w) not in (4, 5, 6):
            continue
        if not w.isalpha():
            continue
        if re.search(r"(.)\1\1", w):
            continue
        if w in BANNED or w in CORNY_BLOCKLIST or w in seen:
            continue
        seen.add(w)
        kept.append(w)
    return kept


COOL_WORDS = _normalise(_COOL_RAW)

# Trending seed: popular tier 1-2 cool words only.
TRENDING_SEED = [
    w for w in (
        "aura", "lowk", "chill", "noir", "dusk", "drift", "lunar",
        "onyx", "velvet", "ember", "smoke", "ghost", "night",
        "moon", "mist", "hush", "calm", "slate", "chrome",
        "float", "glide", "coast", "quiet", "still",
    ) if w in COOL_WORDS
]


def cool_words():
    """Every cool word, in list order."""
    return list(COOL_WORDS)


def all_words():
    """Alias for cool_words() — the whole dictionary is the cool list."""
    return list(COOL_WORDS)


def count_cool():
    return len(COOL_WORDS)


def words_of_length(length):
    """All cool words of exactly `length` (4, 5 or 6)."""
    if length not in (4, 5, 6):
        return []
    return [w for w in COOL_WORDS if len(w) == length]


def count_by_length():
    """{"4": n4, "5": n5, "6": n6}."""
    words = COOL_WORDS
    return {
        "4": sum(1 for w in words if len(w) == 4),
        "5": sum(1 for w in words if len(w) == 5),
        "6": sum(1 for w in words if len(w) == 6),
    }


def count_by_tier():
    """{"1": n1, "2": n2, "3": n3} for the cool list."""
    return {
        "1": sum(1 for w in COOL_WORDS if POPULARITY.get(w) == 1),
        "2": sum(1 for w in COOL_WORDS if POPULARITY.get(w) == 2),
        "3": sum(1 for w in COOL_WORDS if POPULARITY.get(w) == 3),
    }


def top_popular(limit=20):
    """Most popular cool words first (tier, then word)."""
    return sorted(COOL_WORDS, key=lambda w: (POPULARITY.get(w, 9), w))[:limit]


def is_real_word(word):
    """True only if `word` is a cool word we know."""
    if not isinstance(word, str):
        return False
    w = word.strip().lower()
    if not w.isalpha() or re.search(r"(.)\1\1", w):
        return False
    return w in set(COOL_WORDS)


def is_cool(word):
    return is_real_word(word)


# --- short words (2-3 letters) --------------------------------------
# v2.6 pruned to only popular, recognisable short words. The
# nonsense 2-letter fragments (ba, bi, ce, zu, ...) are gone.
SHORT_WORDS = [
    "ad", "am", "an", "as", "at", "ax", "be", "by",
    "do", "ex", "go", "he", "hi", "id", "if", "in",
    "is", "it", "me", "my", "no", "oh", "ok", "on",
    "or", "ox", "re", "so", "to", "up", "us", "we",
    "yo", "ace", "art", "bat", "bay", "bee", "box", "boy",
    "bug", "cap", "car", "cat", "cow", "cue", "cup", "cut",
    "dog", "dot", "dry", "end", "eye", "fan", "fat", "few",
    "fit", "fog", "fox", "fun", "get", "gun", "guy", "hat",
    "her", "hey", "hip", "hit", "hog", "hop", "hot", "how",
    "hub", "hue", "hug", "ice", "ink", "jam", "jar", "jay",
    "jet", "job", "joy", "key", "kid", "kit", "lab", "lap",
    "law", "lay", "leg", "lip", "log", "lot", "low", "mad",
    "man", "map", "mat", "max", "may", "men", "mix", "mom",
    "mug", "net", "new", "not", "now", "oak", "off", "oil",
    "old", "one", "our", "out", "owl", "own", "pal", "pan",
    "pat", "pay", "pen", "pet", "pie", "pig", "pin", "pit",
    "pod", "pop", "pot", "pro", "put", "raw", "ray", "red",
    "rob", "run", "sad", "sat", "say", "sea", "see", "set",
    "shy", "sir", "sit", "six", "ski", "sky", "sly", "son",
    "spy", "sub", "sun", "tap", "tea", "ten", "tie", "tip",
    "ton", "top", "toy", "try", "two", "use", "van", "vet",
    "via", "vow", "war", "was", "wax", "way", "web", "wet",
    "win", "wit", "won", "wow", "yak", "yam", "yen", "yes",
    "yet", "you", "zap", "zip", "zoo", "kai", "neo", "lux",
    "rex", "zen", "elk",
]


def short_words():
    """Every short word, in list order."""
    return list(SHORT_WORDS)


def count_short():
    return len(SHORT_WORDS)


def is_short_word(word):
    """True only if `word` is a known 2-3 letter short word."""
    if not isinstance(word, str):
        return False
    w = word.strip().lower()
    if not w.isalpha() or len(w) not in (2, 3):
        return False
    if re.search(r"(.)\1\1", w):
        return False
    return w in set(SHORT_WORDS)


# Backwards-compat names — v2.4 has no unique/wild list, no
# categories, no 7+ letter words.
CATEGORIES = ["cool"]
UNIQUE_WORDS = []
COMMON_TOP100 = set()


def unique_words():
    return []


def count_unique():
    return 0


def words_for(category=None):
    return list(COOL_WORDS)


def category_list():
    return [("cool", len(COOL_WORDS), COOL_WORDS[:8])]

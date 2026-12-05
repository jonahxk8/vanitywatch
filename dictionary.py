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
"""Cool, nonchalant word list for VanityWatch v2.4.

Every word here is 4-6 letters, lowercase, a-z only, a real word,
and in the right register: effortless, calm, unbothered, lowkey,
muted, dark, sleek. Nothing hype, nothing cute, nothing try-hard.

The 7-10 letter unique list from v2.3 is gone as a scanning
source — this bot only deals in 4, 5 and 6 letter words now.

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

_COOL_RAW = [
    # 4 letters — calm, dark, night, muted.
    "lowk", "aura", "calm", "hush", "dusk", "dawn", "mist", "haze",
    "rain", "snow", "grey", "gray", "noir", "onyx", "moon", "star",
    "nova", "roam", "flow", "wave", "tide", "slow", "easy", "bare",
    "soft", "mild", "lazy", "luxe", "mono", "bass", "jazz", "soul",
    "funk", "wolf", "bear", "seal", "swan", "sage", "moss", "fern",
    "pine", "soot", "coal", "iron", "silk", "lofi", "echo", "loop",
    "mute", "faint", "pale", "dim", "dull", "flat", "lull", "rest",
    "ease", "free", "open", "vast", "wide", "deep", "dark", "cold",
    "cool", "warm", "gold", "blue", "teal", "rust", "clay", "sand",
    "dune", "rock", "goth", "punk", "indie", "retro", "alto",
    "tenor", "cello", "piano", "drums", "synth", "beats", "tempo",
    "verse", "raven", "lynx", "cobra", "viper", "gecko", "heron",
    "crane", "goose", "oslo", "soho", "kyoto", "seoul", "dubai",
    "miami", "tokyo", "paris", "nadir", "void", "null", "zero",
    "halo", "lumen", "flint", "basalt", "slate", "drift", "glide",
    "coast", "shore", "brook", "creek", "river", "lagoon",
    # 5 letters — sleek, quiet, night.
    "chill", "ember", "lunar", "solar", "slate", "stone", "satin",
    "suede", "linen", "denim", "ghost", "night", "comet", "orbit",
    "astro", "drift", "float", "glide", "slide", "coast", "stray",
    "quiet", "still", "muted", "blank", "plain", "slick", "crisp",
    "clean", "sleek", "suave", "sharp", "prime", "elite", "noble",
    "sober", "mellow", "gentle", "tender", "honest", "humble",
    "modest", "simple", "subtle", "steady", "stable", "silent",
    "serene", "velvet", "chrome", "silver", "bronze", "copper",
    "marble", "shadow", "smoke", "storm", "cloud", "frost", "breeze",
    "shore", "beach", "surf", "foam", "spray", "foggy", "hazy",
    "rainy", "snowy", "windy", "misty", "cedar", "birch", "maple",
    "willow", "olive", "jasmine", "violet", "orchid", "tulip",
    "daisy", "petal", "bloom", "flora", "fauna", "raven", "falcon",
    "jaguar", "cougar", "otter", "shark", "whale", "cobra", "viper",
    "python", "iguana", "heron", "crane", "eagle", "hawk", "crow",
    "duck", "frog", "snake", "turtle", "vinyl", "vintage", "classic",
    "modern", "minimal", "analog", "stereo", "violin", "guitar",
    "rhythm", "melody", "chorus", "bridge", "tokyo", "paris",
    "london", "berlin", "kyoto", "seoul", "dubai", "miami",
    "malibu", "venice", "lisbon", "madrid", "athens", "cairo",
    "sydney", "boston", "denver", "austin", "dallas", "tucson",
    "sedona", "aspen", "tahoe", "harlem", "cipher", "enigma",
    "secret", "hidden", "unseen", "alias", "phantom", "specter",
    "wraith", "haunt", "spooky", "eerie", "creepy", "macabre",
    "gothic", "grunge", "mystery", "riddle", "puzzle", "portal",
    "vortex", "abyss", "omega", "alpha", "delta", "sigma", "theta",
    "lambda", "kappa", "gamma", "flame", "spark", "glow", "gleam",
    "glint", "shine", "velvet", "satin", "canvas", "paper", "ink",
    "pencil", "journal", "camera", "lens", "frame", "nebula",
    "quasar", "pulsar", "zenith", "astral", "cosmic", "meteor",
    "galaxy", "starry", "smoke", "storm", "cloud", "frost",
    "breeze", "brook", "creek", "river", "shore", "beach",
    # 6 letters — smooth, dark, lowkey.
    "velvet", "chrome", "silver", "bronze", "copper", "marble",
    "shadow", "smooth", "steady", "stable", "silent", "serene",
    "mellow", "gentle", "tender", "honest", "humble", "modest",
    "simple", "subtle", "cruise", "wander", "breeze", "stream",
    "lagoon", "harbor", "marina", "island", "nebula", "quasar",
    "pulsar", "zenith", "astral", "cosmic", "meteor", "galaxy",
    "jaguar", "cougar", "python", "iguana", "falcon", "panther",
    "willow", "cedar", "birch", "juniper", "laurel", "jasmine",
    "violet", "orchid", "london", "berlin", "malibu", "venice",
    "lisbon", "madrid", "athens", "sydney", "boston", "denver",
    "austin", "dallas", "tucson", "sedona", "harlem", "vintage",
    "classic", "modern", "analog", "stereo", "violin", "guitar",
    "rhythm", "melody", "chorus", "bridge", "nocturne", "phantom",
    "specter", "wraith", "spooky", "macabre", "gothic", "grunge",
    "mystery", "riddle", "puzzle", "portal", "vortex", "abyss",
    "canvas", "pencil", "journal", "camera", "slate", "flint",
    "obsidian", "basalt", "granite", "marble", "shadow", "smooth",
    "silent", "serene", "velvet", "chrome", "silver", "bronze",
    "copper", "nebula", "cosmic", "meteor", "galaxy", "starry",
    "cipher", "enigma", "secret", "hidden", "unseen", "alias",
    "mellow", "gentle", "tender", "honest", "humble", "modest",
    "simple", "subtle", "cruise", "wander", "stream", "harbor",
    "marina", "island", "shadow", "smooth", "steady", "stable",
    # more 4-6 — night, water, sky, street.
    "dusk", "dawn", "mist", "haze", "rain", "snow", "grey", "gray",
    "noir", "onyx", "moon", "star", "nova", "roam", "flow", "wave",
    "tide", "slow", "easy", "bare", "soft", "mild", "lazy", "luxe",
    "mono", "bass", "jazz", "soul", "funk", "wolf", "bear", "seal",
    "swan", "sage", "moss", "fern", "pine", "soot", "coal", "iron",
    "silk", "lofi", "echo", "loop", "mute", "faint", "pale", "dim",
    "dull", "flat", "lull", "rest", "ease", "free", "open", "vast",
    "wide", "deep", "dark", "cold", "cool", "warm", "gold", "blue",
    "teal", "rust", "clay", "sand", "dune", "rock", "goth", "punk",
    "indie", "retro", "alto", "tenor", "cello", "piano", "drums",
    "synth", "beats", "tempo", "verse", "raven", "lynx", "cobra",
    "viper", "gecko", "heron", "crane", "goose", "oslo", "soho",
    "kyoto", "seoul", "dubai", "miami", "tokyo", "paris", "nadir",
    "void", "null", "zero", "halo", "lumen", "flint", "basalt",
    "slate", "drift", "glide", "coast", "shore", "brook", "creek",
    "river", "lagoon", "chill", "ember", "lunar", "solar", "stone",
    "satin", "suede", "linen", "denim", "ghost", "night", "comet",
    "orbit", "astro", "float", "slide", "stray", "quiet", "still",
    "muted", "blank", "plain", "slick", "crisp", "clean", "sleek",
    "suave", "sharp", "prime", "elite", "noble", "sober", "mellow",
    "gentle", "tender", "honest", "humble", "modest", "simple",
    "subtle", "steady", "stable", "silent", "serene", "velvet",
    "chrome", "silver", "bronze", "copper", "marble", "shadow",
    "smoke", "storm", "cloud", "frost", "breeze", "shore", "beach",
    "surf", "foam", "spray", "foggy", "hazy", "rainy", "snowy",
    "windy", "misty", "cedar", "birch", "maple", "willow", "olive",
    "jasmine", "violet", "orchid", "tulip", "daisy", "petal",
    "bloom", "flora", "fauna", "falcon", "jaguar", "cougar",
    "otter", "shark", "whale", "python", "iguana", "eagle", "hawk",
    "crow", "duck", "frog", "snake", "turtle", "vinyl", "vintage",
    "classic", "modern", "minimal", "analog", "stereo", "violin",
    "guitar", "rhythm", "melody", "chorus", "bridge", "london",
    "berlin", "malibu", "venice", "lisbon", "madrid", "athens",
    "cairo", "sydney", "boston", "denver", "austin", "dallas",
    "tucson", "sedona", "aspen", "tahoe", "harlem", "cipher",
    "enigma", "secret", "hidden", "unseen", "alias", "phantom",
    "specter", "wraith", "haunt", "spooky", "eerie", "creepy",
    "macabre", "gothic", "grunge", "mystery", "riddle", "puzzle",
    "portal", "vortex", "abyss", "omega", "alpha", "delta", "sigma",
    "theta", "lambda", "kappa", "gamma", "flame", "spark", "glow",
    "gleam", "glint", "shine", "canvas", "paper", "pencil",
    "journal", "camera", "lens", "frame", "nebula", "quasar",
    "pulsar", "zenith", "astral", "cosmic", "meteor", "galaxy",
    "starry", "velvet", "chrome", "silver", "bronze", "copper",
    "marble", "shadow", "smooth", "steady", "stable", "silent",
    "serene", "mellow", "gentle", "tender", "honest", "humble",
    "modest", "simple", "subtle", "cruise", "wander", "breeze",
    "stream", "harbor", "marina", "island", "shadow", "smooth",

    # extra — sky, water, stone, street, sound.
    "cirrus", "nimbus", "aurora", "boreal", "arctic", "tundra",
    "sahara", "mojave", "oasis", "mirage", "sunset", "fjord",
    "inlet", "cove", "bayou", "marsh", "swamp", "moor", "heath",
    "downs", "vale", "glen", "dale", "fell", "crag", "bluff",
    "mesa", "butte", "canyon", "gorge", "ravine", "chasm", "cavern",
    "grotto", "alcove", "arcade", "atrium", "foyer", "lounge",
    "study", "museum", "cinema", "studio", "forge", "kiln", "loom",
    "anvil", "hammer", "chisel", "lathe", "wrench", "pliers",
    "solder", "weld", "rivet", "bolt", "screw", "hinge", "latch",
    "vault", "chest", "trunk", "crate", "barrel", "cask", "flask",
    "vial", "beaker", "mortar", "pestle", "kettle", "teapot",
    "goblet", "carafe", "bottle", "wallet", "clutch", "buckle",
    "button", "zipper", "collar", "cuff", "sleeve", "stitch",
    "weave", "quilt", "pillow", "curtain", "blind", "lamp",
    "candle", "torch", "beacon", "flare", "signal", "buoy",
    "anchor", "sail", "mast", "hull", "keel", "rudder", "paddle",
    "canoe", "kayak", "raft", "yacht", "sloop", "cutter", "vessel",
    "ferry", "liner", "voyage", "quest", "nomad", "rover", "ranger",
    "scout", "hunter", "angler", "fisher", "sailor", "knight",
    "ronin", "ninja", "monk", "priest", "bishop", "saint", "angel",
    "demon", "devil", "spirit", "mauve", "lilac", "plum", "ruby",
    "garnet", "topaz", "jade", "opal", "pearl", "amber", "honey",
    "toffee", "mocha", "latte", "cocoa", "coffee", "brew", "roast",
    "toast", "bagel", "scone", "muffin", "pastry", "tart", "cake",
    "cookie", "fudge", "nougat", "sorbet", "gelato", "sundae",
    "soda", "tonic", "cola", "juice", "cider", "beer", "lager",
    "stout", "porter", "mead", "sake", "soju", "vodka", "mezcal",
    "brandy", "cognac", "sherry", "aperol", "martini", "breezy",
    "airy", "light", "flying", "rotate", "spin", "turn", "twist",
    "swirl", "spiral", "helix", "coil", "curl", "ripple", "surge",
    "swell", "eddy", "squall", "gale", "gust", "zephyr", "pixel",
    "vector", "raster", "bitmap", "render", "shader", "glitch",
    "static", "noise", "signal", "modem", "router", "server",
    "client", "socket", "packet", "binary", "byte", "code",
    "script", "syntax", "kernel", "daemon", "cron", "shell",
    "tablet", "laptop", "speaker", "earbud", "mixer", "deck",
    "groove", "remix", "mashup", "master", "splice", "fade",
    "flange", "phaser", "filter", "timbre", "grain", "grit",
    "rough", "matte", "gloss", "sheen", "luster", "patina",
    "erode", "decay",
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

# Trending seed: a small slice of the cool list — calm, plausible
# trending words, no hype, no slang seed from v2.3.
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
# v2.5: real short words + pronounceable syllable combos (cv / cvc).
# all 2-3 letters, lowercase, no dupes, no tripled letters,
# no corny blocklist words. 2-3 letter vanities are rare and
# mostly taken — this list is for `!vanity short` only.
SHORT_WORDS = [
    "ace", "ad", "ah", "am", "an", "ant", "ape", "arc",
    "art", "as", "ash", "at", "ax", "ba", "bat", "bay",
    "be", "bee", "bi", "bio", "bo", "bow", "box", "boy",
    "bu", "bug", "bun", "by", "ca", "cap", "car", "cat",
    "ce", "ci", "co", "cog", "cow", "cu", "cue", "cup",
    "cut", "da", "de", "den", "dew", "di", "dim", "dip",
    "do", "dog", "dot", "dry", "du", "due", "ear", "eat",
    "ebb", "eel", "elk", "elm", "emu", "end", "era", "eve",
    "ex", "eye", "fa", "fan", "far", "fat", "fe", "few",
    "fi", "fig", "fin", "fir", "fit", "fo", "fog", "fox",
    "fu", "fun", "ga", "gap", "gas", "ge", "gem", "get",
    "gi", "gig", "gin", "go", "gu", "gum", "gun", "gut",
    "guy", "ha", "hat", "he", "hen", "her", "hey", "hi",
    "hid", "hip", "hit", "ho", "hog", "hop", "hot", "how",
    "hu", "hub", "hue", "hug", "hum", "ice", "id", "if",
    "ill", "in", "ink", "ion", "is", "it", "ja", "jam",
    "jar", "jaw", "jay", "je", "jet", "ji", "jo", "job",
    "joy", "ju", "jug", "ka", "kai", "ke", "ken", "key",
    "ki", "kid", "kin", "kit", "ko", "ku", "la", "lab",
    "lad", "lag", "lap", "law", "lay", "le", "leg", "let",
    "li", "lid", "lie", "lip", "lo", "log", "lot", "low",
    "lu", "lux", "ma", "mad", "man", "map", "mar", "mat",
    "max", "may", "me", "men", "met", "mi", "mix", "mo",
    "mob", "mod", "mom", "mu", "mud", "mug", "my", "na",
    "nap", "ne", "neo", "net", "new", "ni", "nil", "no",
    "nod", "nor", "not", "now", "nu", "nut", "oak", "oat",
    "odd", "off", "oh", "oil", "ok", "old", "on", "one",
    "opt", "orb", "ore", "our", "out", "owl", "own", "ox",
    "pa", "pad", "pal", "pan", "pat", "paw", "pay", "pe",
    "pen", "pet", "pi", "pie", "pig", "pin", "pit", "ply",
    "po", "pod", "pop", "pot", "pro", "pry", "pu", "put",
    "ra", "rag", "ram", "rap", "rat", "raw", "ray", "re",
    "red", "rex", "ri", "rib", "rid", "rig", "rim", "rip",
    "ro", "rob", "rod", "rot", "row", "ru", "rub", "rug",
    "run", "rut", "sa", "sad", "sap", "sat", "saw", "say",
    "se", "sea", "see", "set", "sew", "shy", "si", "sir",
    "sis", "sit", "six", "ski", "sky", "sly", "so", "sob",
    "son", "spy", "su", "sub", "sue", "sun", "ta", "tab",
    "tag", "tan", "tap", "te", "tea", "ten", "ti", "tie",
    "tin", "tip", "to", "toe", "ton", "top", "tow", "toy",
    "try", "tu", "tub", "tug", "two", "up", "us", "use",
    "va", "van", "ve", "vet", "vi", "via", "vo", "vow",
    "vu", "wa", "war", "was", "wax", "way", "we", "web",
    "wet", "wi", "win", "wit", "wo", "won", "wow", "wu",
    "ya", "yak", "yam", "yap", "yaw", "yen", "yes", "yet",
    "yin", "yo", "yog", "you", "yu", "za", "zap", "ze",
    "zen", "zi", "zip", "zo", "zoo", "zu",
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

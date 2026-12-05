# VanityWatch v2.3 — Discord vanity tracker with unique wild words

VanityWatch checks if a server vanity looks **taken or available**,
finds **trending 4-5 letter words** and checks if *they* are
available, and pings you when a code you are watching frees up.

**Tracker only. It never claims anything.**

- No auto-claim, no auto-sniping, no setting a vanity URL.
- No user token / selfbot — only a normal **BOT token** (`DISCORD_TOKEN`).
- If a code shows **Available**, you claim it yourself in Discord:
  **Server Settings > Vanity URL** (your server needs to be Level 3
  boosted for a vanity URL — that is Discord's rule, not the bot's).

How it checks: the public invite lookup,
`GET https://discord.com/api/v10/invites/<code>` — 200 = taken,
404 = available, 429 = rate-limited (it backs off). One check per
~2 seconds, max 60 checks per scan, so it does not hammer Discord.

**License:** Apache License 2.0 — see `LICENSE`. Every source file
carries the Apache header (`Copyright 2026 jonahxk8`).

---

## What is new in v2.3

- **Unique / wild words** — 704 real, uncommon 6-10 letter words
  (leftover, wildfire, moonlight, midnight, stardust, blackout,
  daydream, thunder, sunset, waterfall, phoenix, renegade...).
  New commands: `!vanity unique`, `!vanity wild`, `!vanity scanunique`.
- **Gibberish combos REMOVED.** v2 suggested padded stems like
  "middd" (it was even in the seed list). v2.3 suggestions are
  REAL WORDS ONLY — a word in the dictionary / unique list, or a
  real compound of two real words (wild + fire = wildfire).
  Anything else is never suggested.
- **Trending pulls 4-9 letter words now** (was 4-5), so longer
  real words can trend too.
- **No more same words every time.** Trending, scan and unique
  runs skip words already checked in the last 24h, and the unique
  list rotates per run — repeat runs surface NEW words.
  Each run reports how many words were new vs already seen.

## What was new in v2

- **Trending engine** (`trending.py`) — pulls live trending words
  from Google Trends (daily RSS), Reddit r/popular + r/all,
  Urban Dictionary word of the day, and Hacker News front page.
  No paid keys, no auth. Extracts 4-5 letter words, scores them by
  frequency across sources, and ranks them by trend + brandability.
- **Offline fallback** — if the network is down, trending still
  works from the built-in Dec 2026 slang seed (rizz, gyat, slay,
  sigma, yeet, aura, drip…) plus the dictionary.
- **Brandability scoring** (`scoring.py`) — every word gets a
  0-100 score for how sayable / spellable / memorable it is
  (vowel ratio, no consonant pile-ups, no confusing lookalikes,
  shorter is better). Generated combos must score 55+.
- **Candidate generation** — brandable 4-5 letter combos built
  from trending stems (stem + ending, prefix + stem, stem + stem).
  Only pronounceable combos are suggested. No random gibberish.
- **2,027-word dictionary** (`dictionary.py`) — 929 four-letter
  and 1,098 five-letter words in 9 categories: short, gaming,
  money, social, clean, names, trending, brand, extra.
- **SQLite storage** (`data.py`) — watchlist, available-find
  history, stats, settings and trending cache live in
  `data/vanity.db` (JSON fallback if SQLite cannot open).
- **Rate limiting done properly** — token-bucket limiter
  (1 check / 2s), exponential backoff on 429 using Retry-After,
  a 5-minute check cache, per-guild cooldowns on scan/trending,
  max 60 checks per scan, embeds paginated at 10 per page.
- **Background auto-trending scan** — every 6 hours (change with
  `TRENDING_HOURS`) it pulls trending words, checks the top 20,
  and alerts your channel about newly available ones.
- **Slash commands** — `/vanity check`, `/vanity trending`,
  `/vanity stats`, `/vanity help` alongside all the `!` commands.
- **New commands** — `trending`, `trending4`, `trending5`,
  `scan4`, `scan5`, `alerts`, `stats`, `history`.

---

## Commands (prefix `!`)

| Command | What it does |
|---|---|
| `!vanity help` | Full list, and how claiming works |
| `!vanity unique [limit]` | **Main new command (v2.3)** — unique 6-10 letter words, checked live, ranked by uniqueness + brand |
| `!vanity wild [limit]` | Same as unique, shuffled differently every run |
| `!vanity scanunique` | Scan the unique list in batches (max 60 per run) |
| `!vanity trending [4\|5\|long\|both] [limit]` | Trending words (4-9 letters), checked live, ranked by trend + brand score |
| `!vanity trending4` / `!vanity trending5` | Trending 4-letter / 5-letter words only |
| `!vanity scan4` / `!vanity scan5` | Scan the full 4- or 5-letter dictionary in batches (max 60 per run) |
| `!vanity check <code>` | Check one code right now — Taken / Available / Rate-limited |
| `!vanity watch <code>` | Watch a code (max 25) |
| `!vanity unwatch <code>` | Stop watching a code |
| `!vanity list` | Your watchlist + last known status |
| `!vanity add <word>` | Add your own word to check later |
| `!vanity scan [category]` | Scan a dictionary category, reports only the AVAILABLE ones |
| `!vanity trending <category>` | Words in a dictionary category |
| `!vanity alerts` | Where alerts go + scan schedules |
| `!vanity setup #channel` | Set the alert channel |
| `!vanity stats` | Checks done, finds, rate-limit status, last trending run |
| `!vanity history` | Last available finds with timestamps |

Slash equivalents: `/vanity check`, `/vanity trending`,
`/vanity unique`, `/vanity stats`, `/vanity help`.

Examples:

```
!vanity unique
!vanity wild
!vanity scanunique
!vanity trending
!vanity trending 5 30
!vanity trending4
!vanity trending5 10
!vanity scan4
!vanity scan5
!vanity check aura
!vanity watch aura
!vanity stats
!vanity history
```

`!vanity trending` output looks like:

```
Trending 4-5 letter words (live sources, top 20 checked):

AVAILABLE — claim by hand if you want one:
- `noor` — trend 3.0, brand 92/100
- `flex` — trend 3.0, brand 88/100

Claim it yourself: Server Settings > Vanity URL
(needs a Level 3 boosted server).

Taken (for reference):
- `aura` — trend 9.0, brand 80/100
...

Brandable combos from these trends
(check with `!vanity check <code>`):
`aurio`, `vibex`, `novly`, ...
```

Codes must be lowercase, 2–32 characters, letters / numbers / `-` / `_`
only. Trending and scan commands only check 4–5 letter codes.

## The trending engine, in short

1. Fetch Google Trends RSS, Reddit hot titles, Urban Dictionary
   word of the day, Hacker News titles — all public, no keys.
   One dead source never kills the run; if all fail, the offline
   seed takes over and the result is labelled "offline seed".
2. Extract 4–5 letter words, drop filler words (that, with, from…).
3. Trend score = mentions × source weight (Google 3, Reddit 2,
   Urban Dictionary 2, Hacker News 1) + a boost for Dec 2026
   slang-seed words.
4. Combined rank = 60% trend + 40% brandability. Shorter wins ties.
5. Availability is checked live, 1 per ~2s, max 60 per run.
   Available first, taken listed for reference. Words checked
   in the last 24h are skipped, so a repeat run shows new words.
6. Results are cached for 1 hour, so running `!vanity trending`
   twice in a row does not re-fetch everything.

## The dictionary

2,027 built-in words in `dictionary.py`, in 9 categories:

- **short** (219) — everyday common words
- **gaming** (842) — arena, clutch, loot, raid, squad, stealth…
- **money** (156) — asset, bull, cash, crypto, profit, vault…
- **social** (169) — viral, clout, famous, hype, meme, stan…
- **clean** (74) — nature / calm / brandable nouns
- **names** (300) — first names and nicknames, 4–5 letters
- **trending** (79) — Dec 2026 slang seed: rizz, gyat, slay…
- **brand** (56) — pronounceable brand-style words
- **extra** (132) — sports, music, tech, adjectives

No slurs, no trademarked brand names, no Discord reserved words.
Add your own with `!vanity add <word>` — those are stored in
`data/vanity.db` and are yours, not shared.

## How the background checks work

Every 6 hours (change with the `SCAN_HOURS` variable) the bot
re-checks **your watchlist only** — never the whole dictionary,
because that would get rate-limited. If a watched code flips from
Taken to Available, it posts in your alert channel (set with
`!vanity setup #channel`, or the channel where you ran
`!vanity watch`):

> **`aura` is AVAILABLE now.**
> Claim it yourself in Discord: Server Settings > Vanity URL
> (needs a Level 3 boosted server).

Every 6 hours (change with `TRENDING_HOURS`) it also runs an
automatic trending scan — top 20 trending words, checked live —
and alerts about newly available ones it has not already told
you about in the last 24 hours.

Then go claim it fast, by hand, in the Discord app. The bot will
not do it for you — that is the whole point.

## Files

| File | What it is |
|---|---|
| `bot.py` | The bot: prefix + slash commands, background tasks |
| `checker.py` | Invite lookup, 200 / 404 / 429 handling, validation, RateLimiter, CheckCache |
| `trending.py` | Trending engine: live sources, extraction, scoring, candidate generation, cache |
| `scoring.py` | Brandability scoring (0–100) + pronounceability |
| `dictionary.py` | The 2,027-word built-in dictionary, by category |
| `data.py` | SQLite Store + v1 JSON helpers (watchlist, history, stats, settings) |
| `data/vanity.db` | Created on first run — your watchlist + history live here |
| `test_vanitywatch.py` | Offline tests (mocked HTTP, no live Discord calls) |
| `LICENSE` | Apache License 2.0 |
| `requirements.txt` | discord.py 2.7.1, aiohttp 3.14.5 — pinned, tested |
| `runtime.txt` | Python 3.12 for Railway / Nixpacks |
| `.gitignore` | Keeps `.env`, `data/*.json` and `data/*.db` out of GitHub |
| `Procfile` / `railway.json` | Railway worker setup — `python bot.py`, no port needed |
| `.env.example` | The variables you need — copy the names, not the values |

## Tests

83 offline tests, all passing:

```
python test_vanitywatch.py
```

They cover: checker maps 200 → Taken, 404 → Available,
429 → Rate-limited (with Retry-After from the body or the header),
validation rejects bad codes (including the 4–5 letter rule),
rate limiter pacing + exponential backoff, check-cache hits and
expiry, trending extraction (4–5 letters only, strips punctuation
and numbers, drops stopwords), trend scoring and seed boost,
offline fallback when every source fails, brandability scoring,
candidate generation (pronounceable only, no gibberish stems),
the dictionary (2,027 words, no duplicates, all 4–5 letters,
no reserved words), watchlist add / remove / max-25 /
save-and-load (both the v1 dict helpers and the SQLite Store),
history, stats, settings, trending cache, and scan throttling
(capped at 60 per run).

---

## Deploy — phone-first, no computer needed

You only need your iPhone. No terminal, no git commands.
Do it in this order: Discord first, then GitHub, then Railway.

### Step 1 — Make the bot on Discord (5 minutes)

1. On your phone, open Safari and go to **discord.com/developers**
   (tap "Desktop Site" in Safari if the page looks broken — tap the
   `aA` button in the address bar, then **Request Desktop Website**).
2. **New Application** → name it `VanityWatch` → **Create**.
3. Left menu → **Bot** → **Reset Token** → copy the token.
   This is the ONLY secret. Never paste it in a chat or a file.
4. On the same Bot page, turn on **Message Content Intent**
   (needed for `!` commands). Slash commands work without it,
   but the prefix commands need it.
5. Left menu → **OAuth2 → URL Generator** → scope `bot` →
   permissions: Send Messages, Embed Links, Read Message History.
   Copy the link, open it, pick your server, authorize.
   (Or use Administrator if it is your own private server.)

### Step 2 — Put the code on GitHub (5 minutes)

1. In the GitHub app, make a new **private** repo called
   `vanitywatch` (or any name).
2. Upload all the files from this zip into it (GitHub app →
   repo → **Add file → Upload files**). Do NOT upload a real
   token — there is no token in these files.
3. Make sure `LICENSE` is in the repo root — that is what makes
   the Apache 2.0 license apply to the project.

### Step 3 — Deploy on Railway (5 minutes)

1. Open **railway.app** in Safari → **New Project** →
   **Deploy from GitHub repo** → pick your `vanitywatch` repo.
2. Railway will detect Python and use `Procfile` / `railway.json`
   (`worker: python bot.py`). No port needed.
3. Tap the service → **Variables** → add:
   - `DISCORD_TOKEN` = the token from Step 1
   - `SCAN_HOURS` = `6` (optional)
   - `TRENDING_HOURS` = `6` (optional)
   - `DATA_DIR` = `data` (optional; set to `/data` if you add a
     Railway volume so `vanity.db` survives redeploys)
4. **Deploy.** Check the logs: you should see
   `VanityWatch v2 is online as VanityWatch#...`.
5. In your server, try `!vanity trending` and `/vanity stats`.

### Step 4 — Claim a code (by hand, when one shows Available)

1. When the bot says a code is **AVAILABLE**, open the Discord
   app → your server → **Server Settings → Vanity URL**.
2. Type the code and save. Your server must be **Level 3
   boosted** or Discord will not let you set a vanity URL.
3. The bot never does this step. If anyone offers you a bot
   that claims vanities for you, it is a selfbot — Discord
   bans accounts for it. VanityWatch is a tracker, not a sniper.

### Railway notes

- Railway's disk is ephemeral unless you add a volume: add one
  mounted at `/data` and set `DATA_DIR=/data` so your watchlist
  and history survive redeploys.
- The bot only needs the worker — no web port, no domain.
- If logs show rate-limit messages, that is normal: the bot
  backs off on its own. Do not run `!vanity scan4` ten times
  in a row — the per-guild cooldown (2 minutes) is there to
  protect the bot from Discord rate limits.

# vanitywatch v2.4 — discord vanity tracker

vanitywatch checks if a server vanity looks taken or available,
finds cool 4-6 letter words, and tells you when a code you are
watching frees up.

tracker only. it never claims anything.

- no auto-claim, no auto-sniping, no setting a vanity url.
- no user token / selfbot — only a normal bot token (`DISCORD_TOKEN`).
- if a code shows available, you claim it yourself in discord:
  server settings > vanity url (your server needs to be level 3
  boosted for a vanity url — that is discord's rule, not the bot's).

how it checks: the public invite lookup,
`GET https://discord.com/api/v10/invites/<code>` — 200 = taken,
404 = available, 429 = rate-limited (it backs off). one check per
~2 seconds, max 60 checks per scan.

**license:** apache license 2.0 — see `LICENSE`. every source file
carries the apache header (`Copyright 2026 jonahxk8`).

---

## what is new in v2.4

- **cool only.** the whole bot deals in 4, 5 and 6 letter words.
  547 cool, nonchalant words: lowk, aura, chill, noir, dusk,
  velvet, ember, ghost, drift, lunar, slate, chrome, quiet,
  still, smoke, night. the 7-10 letter unique list is gone.
- **no corny stuff.** no hype words, no cute words, no emojis
  anywhere in the bot output. copy is clean, minimal, lowercase.
- **simpler.** ten commands, one help page. nothing else.
- **live board.** one message in your alert channel, edited in
  place on every scan. it shows available cool words, your
  watchlist, last updated, next scan. no spam.
- **live alerts.** when a watched code flips to available, you
  get a short alert in the alert channel right away.
- **paged embeds.** every list has prev / next buttons, 10 items
  per page, footer shows page 1/3. style is sable's: black,
  bronze `#B08D57` accent, white headings, soft grey text,
  lowercase, no gradients, no emojis.
- **trending is 4-6 letters now**, and repeat runs skip words
  checked in the last 24h, so you see new words instead of the
  same list every time.

---

## commands (prefix `!`)

| command | what it does |
|---|---|
| `!vanity check <code>` | check one code right now |
| `!vanity trending [limit]` | trending cool words, checked live |
| `!vanity cool [limit]` | cool 4-6 letter words, checked live |
| `!vanity watch <code>` | watch a code (max 25) |
| `!vanity unwatch <code>` | stop watching a code |
| `!vanity list` | your watchlist |
| `!vanity setup #channel` | alert channel + live board |
| `!vanity live` | post the live board here |
| `!vanity stats` | checks, finds, last scan |
| `!vanity help` | this list, one page |

slash equivalents: `/vanity check`, `/vanity trending`,
`/vanity cool`, `/vanity watch`, `/vanity unwatch`, `/vanity list`,
`/vanity setup`, `/vanity live`, `/vanity stats`, `/vanity help`.

examples:

```
!vanity cool
!vanity cool 30
!vanity trending
!vanity trending 10
!vanity check aura
!vanity watch aura
!vanity setup #alerts
!vanity live
```

codes are lowercase, 2-32 chars, letters / numbers / `-` / `_`
only. trending and cool only ever return 4-6 letter words.

## the live board

run `!vanity setup #channel` once. the bot posts one live board
message in that channel and edits it in place on every scan:

- available cool words right now
- your watchlist and each code's last known status
- last updated, next scan

it also posts a short alert in the same channel the moment a
watched code flips to available. the board updates with it.

scans run on a schedule: trending every 1 hour
(`TRENDING_HOURS`), watchlist every 6 hours (`SCAN_HOURS`).
both are variables you can change. the trending scan also
re-checks your watchlist, so a flip is caught within the hour.

## the cool list

547 words, 4-6 letters, in one list. no duplicates, no tripled
letters, no hype words, no trademarks, no discord reserved words.
every word is real, calm and lowkey — night, water, sky, stone,
street, sound. ranked by cool score (sayable, spellable,
short) — no hype boost.

## how the background checks work

every 6 hours (`SCAN_HOURS`) the bot re-checks your watchlist
only. if a watched code flips from taken to available, it posts
in your alert channel:

> `aura` is available now.
> server settings > vanity url

every 1 hour (`TRENDING_HOURS`) it runs a trending scan — top 20
trending cool words, checked live — and updates the live board
with anything newly available.

then go claim it fast, by hand, in the discord app. the bot will
not do it for you — that is the whole point.

## files

| file | what it is |
|---|---|
| `bot.py` | the bot: prefix + slash commands, views, live board |
| `embeds.py` | embed style + paged view + live board builder |
| `checker.py` | invite lookup, 200 / 404 / 429 handling, rate limiter |
| `trending.py` | trending engine, 4-6 letters only |
| `scoring.py` | cool score, 0-100 |
| `dictionary.py` | the 547-word cool list |
| `data.py` | sqlite store + 24h dedup |
| `data/vanity.db` | created on first run — watchlist + history live here |
| `test_vanitywatch.py` | offline tests (mocked http, no live discord calls) |
| `LICENSE` | apache license 2.0 |
| `requirements.txt` | discord.py 2.7.1, aiohttp 3.14.5 — pinned |
| `runtime.txt` | python 3.12 for railway / nixpacks |
| `.gitignore` | keeps `.env`, `data/*.json` and `data/*.db` out of github |
| `procfile` / `railway.json` | railway worker setup — `python bot.py`, no port needed |
| `.env.example` | the variables you need — copy the names, not the values |

## tests

58 offline tests, all passing:

```
python test_vanitywatch.py
```

they cover: cool list (400+ words, 4-6 letters, no dupes, no
tripled letters, no corny words), trending extraction (4-6 only),
cool scoring, checker mapping (200 = taken, 404 = available,
429 = rate-limited), rate limiter + cache, paged view
(25 items = 3 pages of 10/10/5), live board build, dedup
(skip words checked in the last 24h), rotation, and the exact
core command list (10 commands, no removed ones).

---

## deploy — phone-first, no computer needed

you only need your iphone. no terminal, no git commands.
do it in this order: discord first, then github, then railway.

### step 1 — make the bot on discord (5 minutes)

1. on your phone, open safari and go to **discord.com/developers**
   (tap "desktop site" in safari if the page looks broken — tap the
   `aA` button in the address bar, then **request desktop website**).
2. **new application** → name it `vanitywatch` → **create**.
3. left menu → **bot** → **reset token** → copy the token.
   this is the only secret. never paste it in a chat or a file.
4. on the same bot page, turn on **message content intent**
   (needed for `!` commands). slash commands work without it,
   but the prefix commands need it. if this is off, the bot
   crashes on startup with `privilegedintentsrequired`.
5. left menu → **oauth2 → url generator** → scope `bot` →
   permissions: send messages, embed links, read message history.
   copy the link, open it, pick your server, authorize.
   (or use administrator if it is your own private server.)

### step 2 — put the code on github (5 minutes)

1. in the github app, open your `vanitywatch` repo.
2. upload all the files from this zip into it (github app →
   repo → **add file → upload files**). do not upload a real
   token — there is no token in these files.
3. make sure `LICENSE` is in the repo root — that is what makes
   the apache 2.0 license apply to the project.

### step 3 — deploy on railway (5 minutes)

1. open **railway.app** in safari → **new project** →
   **deploy from github repo** → pick your `vanitywatch` repo.
2. railway will detect python and use `procfile` / `railway.json`
   (`worker: python bot.py`). no port needed.
3. tap the service → **variables** → add:
   - `DISCORD_TOKEN` = the token from step 1
   - `SCAN_HOURS` = `6` (optional)
   - `TRENDING_HOURS` = `1` (optional)
   - `DATA_DIR` = `data` (optional; set to `/data` if you add a
     railway volume so `vanity.db` survives redeploys)
4. **deploy.** check the logs: you should see
   `vanitywatch v2.4 is online as vanitywatch#...`.
5. in your server, try `!vanity cool` and `/vanity stats`.
6. run `!vanity setup #alerts` to get the live board.

### step 4 — claim a code (by hand, when one shows available)

1. when the bot says a code is **available**, open the discord
   app → your server → **server settings → vanity url**.
2. type the code and save. your server must be **level 3
   boosted** or discord will not let you set a vanity url.
3. the bot never does this step. if anyone offers you a bot
   that claims vanities for you, it is a selfbot — discord
   bans accounts for it. vanitywatch is a tracker, not a sniper.

### railway notes

- railway's disk is ephemeral unless you add a volume: add one
  mounted at `/data` and set `DATA_DIR=/data` so your watchlist
  and history survive redeploys.
- the bot only needs the worker — no web port, no domain.
- if logs show rate-limit messages, that is normal: the bot
  backs off on its own. do not run `!vanity cool` ten times
  in a row — the per-guild cooldown (1 minute) is there to
  protect the bot from discord rate limits.

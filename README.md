# 🎟️ District Ticket Tracker (ticketwatch)

**A movie ticket alert bot for [District](https://www.district.in): get notified on Telegram the moment bookings open, or held-back seats are released.**
Any movie, any theatre, any city. Free and open source.

[![CI](https://github.com/itsmessk/district-ticket-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/itsmessk/district-ticket-tracker/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

Waiting for advance booking of a big release (Avengers, Dune, a Rajinikanth or Vijay film...)? Tired of refreshing the app?
This is a **movie ticket notification** tool for District: it checks for you and pings your phone (Telegram, ntfy or Discord) when:

- 🆕 **booking opens** for a show at a theatre you care about, in any language or format (IMAX, 3D, Infinity...)
- 🔓 **held-back seats are released**: theatres often block the premium rows and release them later once the cheap ones sell out
- ⚠️ **the site breaks** (blocked, or layout changed), so silence never means "nothing happened"

You can run it on your PC or on a cloud host, and **edit everything from Telegram** without touching a server.

```
Tickets open: Dune Part Three

PVR Palazzo, The Nexus Vijaya Mall, Chennai [district]
Lang: English | IMAX 3D
  Thu 17 Dec
    06:30 PM  120 seats
       PLATINUM 0  GOLD 45  SILVER 75
Lang: Tamil | Infinity 3D
  Thu 17 Dec
    11:35 PM  1 seats
```

## Features

- Any movie, any city; filters for theatre, date, language, format and minimum seats left
- **All languages and formats** (Tamil, English, Hindi... IMAX, 3D, Infinity...) are scanned and shown separately
- **Showtime filter**: only alert for shows in a window, e.g. evenings `18:00-23:30`
- **Email alerts** through [Resend](https://resend.com) (free tier), as well as Telegram, ntfy and Discord
- Per-price-tier seat counts, and `PLATINUM 0 -> 12` style **seat-release alerts**
- Each show is announced once; if it sells out and returns, you are told again
- **Telegram control panel**: `/shows`, `/theatres`, `/theatre add`, `/set`, `/add`, `/pause`, `/interval`...
- First run records what is already on sale instead of flooding you
- Small, readable code with a plugin layout (`providers/`, `notifiers/`) and tests

## Quick start

```bash
git clone https://github.com/itsmessk/district-ticket-tracker && cd district-ticket-tracker
pip install .                                  # Python 3.10+
cp config.example.yaml config.yaml             # edit: movie, city, theatres...
cp .env.example .env                           # add your Telegram token + chat id

ticketwatch find --movie "Dune Part Three" --city chennai   # lists exact theatre names
ticketwatch test-notify                        # check Telegram works
ticketwatch once --dry-run                     # print what would be sent
ticketwatch run                                # check every few minutes, forever
```

### Email instead of (or as well as) Telegram
1. Create a free account at [resend.com](https://resend.com) and make an API key.
2. In `.env`: `RESEND_API_KEY=re_...` and `EMAIL_TO=you@example.com` (comma-separate several).
3. In `config.yaml` add `- type: email` under `notifiers`.

Without a verified domain, Resend's test sender only delivers to your own Resend account email, which is fine for personal use.
Add the sender to your primary inbox so it does not land in spam.

### Telegram setup
1. Message **@BotFather**, send `/newbot`, copy the token.
2. Send any message to your new bot, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id`.
3. Put both in `.env` (never in `config.yaml`, never in git).

Only the chat id you configure is obeyed; messages from anyone else are ignored.

## Control it from Telegram

| Command | What it does |
|---|---|
| `/list` | what is being watched, and its filters |
| `/shows [n]` | everything on sale now, with your filters applied |
| `/theatres [n]` | theatres currently showing the movie |
| `/theatre add 1 PVR` | only alert for theatres matching that name (repeat to add more) |
| `/theatre remove 1 PVR` / `/theatre clear 1` | remove one / back to all theatres |
| `/set 1 seatalert 5` / `off` | alert when seats are released on a show (or a price tier) |
| `/set 1 times 18:00-23:30` / `clear` | only shows starting in that window (24h clock) |
| `/set 1 languages Tamil` · `formats IMAX` · `dates 2026-12-19` · `seats 2` | filters (`clear` removes one) |
| `/add Dune Part Three @ chennai` / `/remove 2` | watch another movie / stop |
| `/pause` · `/resume` · `/check` · `/interval 180` | control the loop |

`config.yaml` only seeds the first start. After that, changes made in Telegram are saved (in `runtime.json`
next to the state file) and survive restarts. Delete `runtime.json` to start from `config.yaml` again.

## Config

```yaml
watches:
  - movie: "Any Movie Name"
    city: mumbai
    theatres: ["INOX Insignia", "PVR Phoenix"]   # partial, case-insensitive; empty = any theatre
    dates: ["2026-12-19"]                        # empty = any
    languages: [Hindi]
    formats: [IMAX]
    times: "18:00-23:30"                         # only evening shows, empty = any time
    min_seats: 2
    seat_alert: 5                                # seat-release alert threshold, 0 = off
```
Multiple `watches` are supported. See `config.example.yaml`.

## Deploy

| Where | How |
|---|---|
| Your PC | `ticketwatch run` (PC must stay on) |
| **Railway** (tested, runs 24/7) | Deploy the `Dockerfile`, add a volume at `/data`, put `config.yaml` in it (set `state_file: /data/state.json`), set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` as variables. |
| Any VPS / Raspberry Pi | `docker build -t ticketwatch .`, mount a folder at `/data` with `config.yaml`, pass the env vars. |
| GitHub Actions | `.github/workflows/watch.yml` is provided, but District currently returns 403 to GitHub's runners (see below). |

## Limitations (please read)

- **Supported site: District.** It is the one that works. **BookMyShow** blocks Python HTTP clients (HTTP 403, it
  fingerprints the TLS handshake). The provider can parse their page data (tested), but ticketwatch
  deliberately does **not** impersonate a browser or use proxies to get around that. Use BookMyShow's own
  "Notify Me" button for it, or contribute a legitimate way in.
- Some hosts' IP ranges are blocked by the sites (GitHub Actions is, for District). You get a "keeps failing" alert instead of silence.
- These sites have no public API. Scrapers break when layouts change; failure alerts and parser tests exist for that reason.
- Be polite: the default is one check every 3 minutes, and `/interval` refuses anything under 30 s. Respect each site's terms of use.
- This is a **personal notification tool**. It never logs in, never books, and is not for scalping or reselling.
- Not affiliated with, endorsed by, or connected to District, Zomato, BookMyShow, Telegram or any theatre. Names are used only to describe compatibility.

## Adding a site or notifier

Implement `Provider.fetch()` in `src/ticketwatch/providers/yoursite.py` returning `Show` objects and register it in
`providers/__init__.py`, with a parser test on a tiny fixture. Notifiers work the same way under `notifiers/`.
See [CONTRIBUTING.md](CONTRIBUTING.md).

## Development

```bash
pip install -e ".[dev]" && pytest
```

MIT licensed. Issues and pull requests welcome.

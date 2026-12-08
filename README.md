# ticketwatch

Get a Telegram message the moment tickets open for **any movie**, at **any theatre**, in **any city**.
You say what you are waiting for; it checks on a schedule and tells you once per new show.

- Works for any movie and city, with optional filters for theatre, date, language, format and minimum seats left
- Sites: **District** (working), **BookMyShow** (see [Limitations](#limitations))
- Notifiers: **Telegram**, ntfy, Discord, console
- Run it on your PC, in Docker/Railway, or free on GitHub Actions
- Each show is announced once; if it sells out and comes back, you are told again
- You get a warning if a site keeps failing (blocked, or layout changed)

## Quick start

```bash
pip install .                                  # Python 3.10+
cp config.example.yaml config.yaml             # edit: movie, city, theatres...
cp .env.example .env                           # add your Telegram token + chat id

ticketwatch find --movie "Avengers: Doomsday" --city chennai   # lists exact theatre names
ticketwatch test-notify                        # check Telegram works
ticketwatch once --dry-run                     # print what would be sent
ticketwatch run                                # check every few minutes, forever
```

### Telegram setup
1. Message **@BotFather**, send `/newbot`, copy the token.
2. Send any message to your new bot, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id`.
3. Put both in `.env` (never in `config.yaml`, never in git).

## Config

```yaml
watches:
  - movie: "Any Movie Name"
    city: mumbai
    theatres: ["INOX Insignia", "PVR Phoenix"]   # partial, case-insensitive; empty = any theatre
    dates: ["2026-12-19"]                        # empty = any
    languages: [Hindi]
    formats: [IMAX]
    min_seats: 2
```
Multiple `watches` are supported. See `config.example.yaml`.

## Deploy

| Where | How |
|---|---|
| Your PC | `ticketwatch run` (PC must stay on) |
| GitHub Actions | `.github/workflows/watch.yml`: add secrets `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TICKETWATCH_CONFIG` (your YAML). Runs every 10 min. |
| Railway / any VPS | `docker build -t ticketwatch .`, mount `config.yaml`, set the env vars. |

Sites may block datacenter IPs (GitHub, Railway). If so you will get a "keeps failing" alert; run it from a home PC or a Raspberry Pi instead.

## Limitations

- **BookMyShow blocks Python HTTP clients** (HTTP 403, it fingerprints the TLS handshake). The provider parses their page data correctly (tested), but it can only fetch when run from an environment BookMyShow lets through. ticketwatch deliberately does not impersonate a browser to evade this. If you run it, you will get a failure alert instead of silent nothing.
- These sites have no public API. Scrapers break when layouts change; the failure alert and the parser tests exist for that reason.
- Please keep the interval at 5 minutes or more and respect each site's terms of use. This is a personal-notification tool, not a ticket-buying or scalping bot, and it never books anything.

## Adding a site

Implement `Provider.fetch()` in `src/ticketwatch/providers/yoursite.py` returning `Show` objects, register it in `providers/__init__.py`, and add a parser test with a small fixture. Notifiers work the same way under `notifiers/`.

## Development

```bash
pip install -e ".[dev]" && pytest
```

MIT licensed.

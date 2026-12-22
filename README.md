# Fyscmacro (FYSC)

YouTube live chat macro on a timer you choose, via **GitHub Actions** + **InnerTube**.

> YouTube blocked phone/TV **device OAuth** for live-chat send (and blocks that token from the public Data API). Sending now requires a logged-in **Cookie** header. You can get that from a phone — no desktop required.

## Setup (phone-friendly)

1. On Android, install **[Kiwi Browser](https://kiwibrowser.com/)** (has DevTools).
2. Open an **incognito** tab → sign into **YouTube**.
3. Kiwi menu → **Developer tools** → **Network**.
4. Load any `youtube.com` page → tap a request → **Request Headers** → copy **Cookie**.
5. Close the incognito tab.
6. GitHub repo → **Settings → Secrets and variables → Actions** → add:

| Secret | Value |
| --- | --- |
| `YOUTUBE_COOKIES` | Full Cookie string (must include `SAPISID` or `__Secure-3PAPISID`) |

The Google account behind those cookies is the account that posts in chat.

Cookies expire — if sends fail, copy a fresh Cookie string.

On API errors the bot **keeps retrying until `duration_minutes` wall-clock is used up** (retry waits count toward that duration).

## Run

**Actions → YouTube Live Chat Macro → Run workflow**

| Input | Example | Meaning |
| --- | --- | --- |
| `video` | live URL or `ImeRw_CxUio` | Preferred target |
| `channel` | `@SomeCreator` | Used if `video` empty |
| `command` | `!join, !raid` | Chat text or a comma-separated list sent in order |
| `interval_seconds` | `60` | Wait between sends |
| `duration_minutes` | `30` | Run length (max 360) |
| `send_count` | `0` | Optional cap |
| `dry_run` | `false` | Skip sends |

## Local

```bash
export YOUTUBE_COOKIES='SID=...; HSID=...; SSID=...; APISID=...; SAPISID=...'

python3 bot/youtube_macro.py \
  --video 'https://www.youtube.com/watch?v=VIDEO_ID' \
  --command '!join, !raid' \
  --interval-seconds 60 \
  --duration-minutes 30
```

Dry run:

```bash
python3 bot/youtube_macro.py --video dQw4w9WgXcQ --command '!join, !raid' --count 3 --dry-run
```

## Tests

```bash
python3 -m unittest tests/test_youtube_macro.py -v
```

## Why not phone OAuth alone?

YouTube returns **403** on Data API and **400** on InnerTube `live_chat/send_message` for TV device-OAuth tokens. Cookie + `SAPISIDHASH` is what the web client uses to post chat.

## Scheduled personal runner (12 hours/day)

The workflow now supports two scheduled runs daily: **00:00 and 12:00 Brazil time** (03:00 and 15:00 UTC). Each run is capped at 359 minutes to leave room for GitHub Actions shutdown and state persistence. GitHub scheduled runs can start late, so these are target start times, not guaranteed exact times.

### Repository configuration

Add these under **Settings → Secrets and variables → Actions**:

**Secrets**

| Name | Value |
| --- | --- |
| `YOUTUBE_COOKIES` | Your own logged-in YouTube session cookie header |
| `DISCORD_WEBHOOK_URL` | Discord channel webhook URL |

**Variables**

| Name | Example | Purpose |
| --- | --- | --- |
| `YOUTUBE_VIDEO` | `https://www.youtube.com/live/VIDEO_ID` | Your live URL |
| `YOUTUBE_CHANNEL` | `@YourChannel` | Optional channel fallback |
| `YOUTUBE_ACCOUNT_LABEL` | `@YourChannel` | Label shown in Discord reports |
| `FYSC_API_BASE` | *(blank for default)* | Optional FYSC API override |
| `STRICT_API` | `false` | Require live API instead of fallback |

### What the scheduled runner does

- Uses Auto-best for the primary command and appends a persistent sequence number.
- Maintains a separate persistent number for `!boost`, sent every 4m20s.
- Requests `!subcount` every 30 minutes, watches live chat for a Nightbot response, extracts the count, and posts a report to Discord.
- Persists counters and subcount history in `state/fysc_state.json` between the two daily runs.
- Runs 359 minutes per scheduled cycle. GitHub cron uses UTC; the schedule is 03:00 and 15:00 UTC for Brazil UTC−3.

The first subcount report is sent after the first `!subcount` response is detected. The 30-minute and 1-hour comparisons become available after enough history has accumulated. Protect the repository because the state file and workflow are part of your personal setup. Never paste cookies or webhook URLs into commits or chat.

To enable scheduled runs, fork the repository, add the two secrets and variables above, and ensure **Settings → Actions → General → Workflow permissions** allows read and write permissions. The workflow also requests `contents: write` so it can commit the counter state.

# Stock Market Down Detector

A tiny, free service that sends a **push notification to your phone when the stock
market drops sharply**. It watches the S&P 500, Nasdaq, and Dow, and runs itself on
GitHub Actions — no server, no cost.

Alerts are **informational only** — never financial advice.

## What triggers an alert

| Trigger | Fires when |
|---|---|
| Daily drop | An index is down **3%** or **5%** from the previous close |
| Circuit breaker | Down **7%**, **13%**, or **20%** from the previous close |
| Correction | **10%+** below its 52-week high (once per episode) |
| Bear market | **20%+** below its 52-week high (once per episode) |

Noise limits: market hours only, at most **3 alerts per day**, and each trigger fires
at most once per day (or once per episode for corrections/bear markets). All of this is
configurable in [`config.yaml`](config.yaml).

Each daily-drop alert includes a short **context line** — e.g. *"down 3.4% today — 2nd
3%+ drop in 2026 (last: Mar 10)"* — so the number comes with some sense of how unusual it is.

## Reliability

- **Backup data source.** If the primary data provider (yfinance) fails, the detector
  automatically falls back to [Stooq](https://stooq.com). If both fail, you get a
  one-per-day *"couldn't fetch data"* notification rather than silence.
- **Weekly heartbeat.** Every Monday a separate workflow runs a health check and sends a
  *"healthy"* ping (or a *"PROBLEM"* alert if the data sources are down). This means a quiet
  week can be trusted as a calm market, not a broken scraper.

## How to subscribe (for friends & family)

1. Install the free **ntfy** app ([iPhone](https://apps.apple.com/app/ntfy/id1625396347) /
   [Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy)).
2. Tap **＋ Subscribe to topic**.
3. Enter the topic name you were given and tap **Subscribe**.

That's it — alerts arrive as normal phone notifications.

## How it works

```
.github/workflows/
  check-market.yml   # GitHub Actions cron (every 10 min, weekdays)
  heartbeat.yml      # weekly health check
src/
  data.py     # fetch prices (yfinance, with Stooq fallback)
  rules.py    # trigger logic + context line — pure functions, unit-tested
  notify.py   # send the push via ntfy
  main.py     # market open? -> fetch -> evaluate -> dedupe -> send
config.yaml   # indices, thresholds, limits
state.json    # remembers what already fired (committed back by the workflow)
tests/        # unit tests for the trigger logic
```

## Setup

The ntfy topic name is a **secret** (anyone who knows it can post to it). It is stored as
a GitHub Actions secret named `NTFY_TOPIC`, not in this repo.

```
gh secret set NTFY_TOPIC --body "<your-topic-name>"
```

## Running it yourself

```bash
pip install -r requirements.txt

python src/main.py --dry-run   # print what it would send, never sends
python src/main.py --test      # send one test notification (needs NTFY_TOPIC set)
python src/main.py --heartbeat # health check: confirm the data sources work
python src/main.py --force     # run the real check even outside market hours
pytest                         # run the unit tests
```

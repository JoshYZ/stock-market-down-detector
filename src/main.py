"""Orchestrator: market open? -> fetch -> evaluate -> dedupe -> send.

Run locally:
    python src/main.py --dry-run     # print, never send
    python src/main.py --test        # send one clearly-labeled test notification
    python src/main.py --heartbeat   # health check: confirm data sources work
    python src/main.py --force       # ignore the market-hours check

In GitHub Actions the market check runs with no flags on a schedule, and a separate
weekly workflow runs --heartbeat so that silence can be trusted (no news = calm
market, not a broken scraper).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

import notify
from data import DataError, IndexQuote, fetch_quote
from rules import Trigger, evaluate

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.yaml"
STATE_PATH = ROOT / "state.json"
NY = ZoneInfo("America/New_York")


def load_config() -> dict:
    with open(CONFIG_PATH, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_state() -> dict:
    default = {
        "last_date": None,
        "fired_today": [],
        "episodes_active": [],
        "alert_count_today": 0,
        "error_notified_date": None,
    }
    if STATE_PATH.exists():
        try:
            default.update(json.loads(STATE_PATH.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            pass
    return default


def save_state(state: dict) -> None:
    STATE_PATH.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def is_market_open(now_ny: dt.datetime, limits: dict) -> bool:
    """True only on an NYSE trading day inside the configured hours."""
    if now_ny.weekday() >= 5:  # Sat/Sun
        return False

    # NYSE holidays (and early closes) via pandas_market_calendars, if available.
    try:
        import pandas_market_calendars as mcal

        nyse = mcal.get_calendar("NYSE")
        sched = nyse.schedule(start_date=now_ny.date(), end_date=now_ny.date())
        if sched.empty:
            return False
    except Exception:  # noqa: BLE001 - never let a calendar hiccup crash the run
        pass  # fall back to the weekday + hours window check below

    open_h, open_m = (int(x) for x in limits["market_open"].split(":"))
    close_h, close_m = (int(x) for x in limits["market_close"].split(":"))
    open_t = now_ny.replace(hour=open_h, minute=open_m, second=0, microsecond=0)
    close_t = now_ny.replace(hour=close_h, minute=close_m, second=0, microsecond=0)
    return open_t <= now_ny <= close_t


def roll_day(state: dict, today: str) -> None:
    """Reset per-day counters when the calendar day changes. Episodes persist."""
    if state.get("last_date") != today:
        state["last_date"] = today
        state["fired_today"] = []
        state["alert_count_today"] = 0


def fetch_all(config: dict) -> tuple[list[IndexQuote], list[str]]:
    """Fetch every configured index. Returns (quotes, names-that-failed)."""
    quotes: list[IndexQuote] = []
    failed: list[str] = []
    for idx in config["indices"]:
        try:
            quotes.append(fetch_quote(idx["name"], idx["symbol"]))
        except DataError as exc:
            print(f"WARN: {exc}", file=sys.stderr)
            failed.append(idx["name"])
    return quotes, failed


def run_heartbeat(config: dict, dry_run: bool) -> int:
    """Confirm the data pipeline works, so a quiet week means a calm market."""
    quotes, failed = fetch_all(config)
    watched = ", ".join(idx["name"] for idx in config["indices"])
    if failed:
        notify.send(
            f"Couldn't fetch: {', '.join(failed)}. The detector may be missing alerts.",
            title="Market Down Detector — PROBLEM",
            dry_run=dry_run,
        )
        print(f"Heartbeat: PROBLEM — failed: {failed}")
        return 1
    sources = ", ".join(sorted({q.source for q in quotes}))
    notify.send(
        f"Healthy — watching {watched} (data via {sources}).",
        title="Market Down Detector — healthy",
        dry_run=dry_run,
    )
    print("Heartbeat: healthy")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Market down detector")
    parser.add_argument("--dry-run", action="store_true", help="print instead of sending")
    parser.add_argument("--test", action="store_true", help="send one test notification and exit")
    parser.add_argument("--heartbeat", action="store_true", help="health check and exit")
    parser.add_argument("--force", action="store_true", help="skip the market-hours check")
    args = parser.parse_args()

    if args.test:
        notify.send(
            "Test notification — your Market Down Detector is wired up correctly.",
            title="Market Down Detector (test)",
            dry_run=args.dry_run,
        )
        print("Sent test notification.")
        return 0

    config = load_config()

    if args.heartbeat:
        return run_heartbeat(config, args.dry_run)

    limits = config["limits"]
    now_ny = dt.datetime.now(NY)

    if not args.force and not is_market_open(now_ny, limits):
        print(f"Market closed at {now_ny:%Y-%m-%d %H:%M %Z} — nothing to do.")
        return 0

    state = load_state()
    today = now_ny.strftime("%Y-%m-%d")
    roll_day(state, today)

    quotes, failed = fetch_all(config)

    # Trustworthy silence: if we couldn't get data, say so — at most once per day —
    # so "no alerts" never silently means "the scraper broke".
    if failed and state.get("error_notified_date") != today:
        notify.send(
            f"Couldn't fetch market data for: {', '.join(failed)}. "
            f"Alerts for those may be delayed.",
            title="Market Down Detector — data problem",
            dry_run=args.dry_run,
        )
        if not args.dry_run:
            state["error_notified_date"] = today

    # Evaluate every index we did get, collecting all currently-true triggers.
    currently_true: list[Trigger] = []
    for quote in quotes:
        currently_true.extend(
            evaluate(quote, config["triggers"], config.get("footer", ""), today=now_ny.date())
        )

    true_ids = {t.id for t in currently_true}

    # Re-arm episode triggers that are no longer true (price recovered).
    state["episodes_active"] = [eid for eid in state.get("episodes_active", []) if eid in true_ids]

    # Decide what to actually send (market alerts only — operational ones above don't count).
    max_per_day = int(limits.get("max_alerts_per_day", 3))
    to_send: list[Trigger] = []
    for t in currently_true:
        if state["alert_count_today"] + len(to_send) >= max_per_day:
            break
        if t.kind == "daily":
            if t.id in state["fired_today"]:
                continue
        elif t.kind == "episode":
            if t.id in state["episodes_active"]:
                continue
        to_send.append(t)

    # Send and record.
    for t in to_send:
        notify.send(t.message, dry_run=args.dry_run)
        print(f"ALERT: {t.message}")
        if not args.dry_run:
            if t.kind == "daily":
                state["fired_today"].append(t.id)
            elif t.kind == "episode":
                state["episodes_active"].append(t.id)
            state["alert_count_today"] += 1

    if not to_send:
        print("No new triggers.")

    if not args.dry_run:
        save_state(state)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

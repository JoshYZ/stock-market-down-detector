"""Trigger logic — pure functions, no network, no state, easy to unit-test.

`evaluate` takes one index snapshot plus the configured thresholds and returns
every trigger that is currently true, each with a short context line so an alert
reads like "down 3.4% today — 2nd 3%+ drop in 2026 (last: Mar 10)" instead of a
bare number. It does NOT decide whether to actually send — deduping and daily
limits live in main.py, which owns the state file.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from data import IndexQuote


# kind "daily"   -> fire at most once per calendar day
# kind "episode" -> fire once when we enter the zone, re-arm only after we leave it
@dataclass
class Trigger:
    id: str
    kind: str  # "daily" or "episode"
    message: str


def _clean_symbol(symbol: str) -> str:
    """'^GSPC' -> 'GSPC' so trigger ids are tidy."""
    return symbol.lstrip("^")


def _ordinal(n: int) -> str:
    """1 -> '1st', 2 -> '2nd', 3 -> '3rd', 11 -> '11th', ..."""
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _drop_context(quote: IndexQuote, threshold: float, today: dt.date) -> str:
    """Frequency context for a daily drop of at least `threshold` percent.

    Counts completed trading days THIS CALENDAR YEAR (before today) whose
    close-to-close drop met the threshold, then frames today as the next one.
    """
    year = today.year
    prior = [
        d
        for (d, pct) in quote.daily_changes
        if d.year == year and d < today and pct <= -threshold
    ]
    ordinal = _ordinal(len(prior) + 1)
    thr = f"{threshold:g}%+"
    if prior:
        last = max(prior)
        # Build the date by hand: strftime("%-d") is not portable to Windows.
        return f"{ordinal} {thr} drop in {year} (last: {last:%b} {last.day})."
    return f"first {thr} drop in {year}."


def evaluate(
    quote: IndexQuote,
    triggers_cfg: dict,
    footer: str,
    today: dt.date | None = None,
) -> list[Trigger]:
    """Return every trigger currently true for this index."""
    if today is None:
        today = dt.date.today()

    out: list[Trigger] = []
    sym = _clean_symbol(quote.symbol)
    daily = quote.daily_pct          # negative = down on the day
    drawdown = quote.drawdown_pct     # negative = below the 52-week high
    drop = -daily                     # positive number = how far down today
    below_high = -drawdown            # positive number = how far below the high

    def foot() -> str:
        return f" {footer}" if footer else ""

    # --- Daily drops from the previous close ---
    for threshold in sorted(triggers_cfg.get("daily_drops", []), reverse=True):
        if drop >= threshold:
            ctx = _drop_context(quote, threshold, today)
            out.append(
                Trigger(
                    id=f"{sym}:daily:{threshold}",
                    kind="daily",
                    message=f"{quote.name} down {drop:.1f}% today — {ctx}{foot()}",
                )
            )
            break  # only the largest daily-drop line that fired

    # --- Circuit-breaker levels (same shape as daily drops, kept separate) ---
    for threshold in sorted(triggers_cfg.get("circuit_breakers", []), reverse=True):
        if drop >= threshold:
            out.append(
                Trigger(
                    id=f"{sym}:cb:{threshold}",
                    kind="daily",
                    message=(
                        f"{quote.name} down {drop:.1f}% today — "
                        f"{threshold}% circuit-breaker level.{foot()}"
                    ),
                )
            )
            break

    # --- Drawdown from the 52-week high (episode-based) ---
    bear = triggers_cfg.get("bear")
    correction = triggers_cfg.get("correction")
    if bear is not None and below_high >= bear:
        out.append(
            Trigger(
                id=f"{sym}:bear",
                kind="episode",
                message=(
                    f"{quote.name} is {below_high:.1f}% below its 52-week high — "
                    f"bear-market territory ({bear}%+).{foot()}"
                ),
            )
        )
    elif correction is not None and below_high >= correction:
        out.append(
            Trigger(
                id=f"{sym}:correction",
                kind="episode",
                message=(
                    f"{quote.name} is {below_high:.1f}% below its 52-week high — "
                    f"a correction ({correction}%+).{foot()}"
                ),
            )
        )

    return out

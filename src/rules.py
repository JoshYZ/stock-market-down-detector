"""Trigger logic — pure functions, no network, no state, easy to unit-test.

`evaluate` takes one index snapshot plus the configured thresholds and returns
every trigger that is currently true. It does NOT decide whether to actually send
an alert — deduping and daily limits live in main.py, which owns the state file.
"""

from __future__ import annotations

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


def evaluate(quote: IndexQuote, triggers_cfg: dict, footer: str) -> list[Trigger]:
    """Return every trigger currently true for this index."""
    out: list[Trigger] = []
    sym = _clean_symbol(quote.symbol)
    daily = quote.daily_pct          # negative = down on the day
    drawdown = quote.drawdown_pct     # negative = below the 52-week high
    drop = -daily                     # positive number = how far down today
    below_high = -drawdown            # positive number = how far below the high

    def ctx() -> str:
        return f" {footer}" if footer else ""

    # --- Daily drops from the previous close ---
    for threshold in sorted(triggers_cfg.get("daily_drops", []), reverse=True):
        if drop >= threshold:
            out.append(
                Trigger(
                    id=f"{sym}:daily:{threshold}",
                    kind="daily",
                    message=(
                        f"{quote.name} down {drop:.1f}% today "
                        f"(crossed the {threshold}% drop line).{ctx()}"
                    ),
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
                        f"{threshold}% circuit-breaker level.{ctx()}"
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
                    f"bear-market territory ({bear}%+).{ctx()}"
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
                    f"a correction ({correction}%+).{ctx()}"
                ),
            )
        )

    return out

"""Unit tests for the trigger logic, using made-up price data (no network)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from data import IndexQuote  # noqa: E402
from rules import evaluate  # noqa: E402

TRIGGERS = {
    "daily_drops": [3, 5],
    "circuit_breakers": [7, 13, 20],
    "correction": 10,
    "bear": 20,
}


def quote(current, prev_close, high_52w, name="S&P 500", symbol="^GSPC"):
    return IndexQuote(name, symbol, current, prev_close, high_52w)


def ids(current, prev_close, high_52w):
    return {t.id for t in evaluate(quote(current, prev_close, high_52w), TRIGGERS, "")}


def test_quiet_day_fires_nothing():
    # Down 1% on the day, 2% off the high -> no triggers.
    assert ids(99.0, 100.0, 101.0) == set()


def test_three_percent_daily_drop():
    assert "GSPC:daily:3" in ids(96.5, 100.0, 100.0)


def test_only_largest_daily_line_fires():
    # Down 6%: the 5% line fires, the 3% line does not (we keep only the largest).
    got = ids(94.0, 100.0, 100.0)
    assert "GSPC:daily:5" in got
    assert "GSPC:daily:3" not in got


def test_circuit_breaker_level():
    # Down 8% -> 7% circuit breaker fires (and the 5% daily line).
    got = ids(92.0, 100.0, 100.0)
    assert "GSPC:cb:7" in got
    assert "GSPC:daily:5" in got


def test_correction_from_high():
    # Flat on the day but 12% below the 52-week high -> correction, not bear.
    got = ids(88.0, 88.0, 100.0)
    assert "GSPC:correction" in got
    assert "GSPC:bear" not in got


def test_bear_supersedes_correction():
    # 25% below the high -> bear fires, correction does not (bear wins).
    got = ids(75.0, 75.0, 100.0)
    assert "GSPC:bear" in got
    assert "GSPC:correction" not in got


def test_daily_pct_sign():
    q = quote(97.0, 100.0, 100.0)
    assert round(q.daily_pct, 1) == -3.0
    assert round(q.drawdown_pct, 1) == -3.0

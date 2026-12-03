"""Unit tests for the trigger logic, using made-up price data (no network)."""

import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from data import IndexQuote  # noqa: E402
from rules import _ordinal, evaluate  # noqa: E402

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


def test_ordinal():
    assert _ordinal(1) == "1st"
    assert _ordinal(2) == "2nd"
    assert _ordinal(3) == "3rd"
    assert _ordinal(4) == "4th"
    assert _ordinal(11) == "11th"
    assert _ordinal(21) == "21st"


def _msg(current, prev_close, high_52w, changes, today):
    q = IndexQuote("S&P 500", "^GSPC", current, prev_close, high_52w, daily_changes=changes)
    triggers = evaluate(q, TRIGGERS, "Info only.", today=today)
    return next(t.message for t in triggers if t.id == "GSPC:daily:3")


def test_context_first_drop_of_year():
    # No prior drops this year -> "first 3%+ drop".
    msg = _msg(96.5, 100.0, 100.0, changes=[], today=dt.date(2026, 2, 1))
    assert "first 3%+ drop in 2026" in msg
    assert msg.endswith("Info only.")


def test_context_counts_prior_drops_and_dates_last():
    today = dt.date(2026, 6, 10)
    changes = [
        (dt.date(2025, 12, 15), -4.0),  # last year — ignored
        (dt.date(2026, 1, 20), -3.5),   # counts
        (dt.date(2026, 3, 10), -5.0),   # counts, most recent prior
        (dt.date(2026, 6, 10), -3.2),   # today itself — not counted as prior
    ]
    msg = _msg(96.8, 100.0, 100.0, changes=changes, today=today)
    # Two prior drops this year -> today is the 3rd, last one was Mar 10.
    assert "3rd 3%+ drop in 2026" in msg
    assert "last: Mar 10" in msg

"""Fetch market data.

yfinance is unofficial and occasionally breaks, so every network call is wrapped
in error handling and the public surface is a single small dataclass. If we ever
need to swap data providers (Stooq, Alpha Vantage), only this file changes.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class IndexQuote:
    """A single index snapshot. All prices are plain floats."""

    name: str
    symbol: str
    current: float
    prev_close: float
    high_52w: float

    @property
    def daily_pct(self) -> float:
        """Percent change from the previous close. Negative means down."""
        return (self.current - self.prev_close) / self.prev_close * 100.0

    @property
    def drawdown_pct(self) -> float:
        """Percent below the 52-week high. Negative means below the high."""
        return (self.current - self.high_52w) / self.high_52w * 100.0


class DataError(Exception):
    """Raised when we could not get usable data for a symbol."""


def fetch_quote(name: str, symbol: str) -> IndexQuote:
    """Fetch one index. Raises DataError if the data looks unusable."""
    import yfinance as yf  # imported here so trigger tests don't need the library

    try:
        ticker = yf.Ticker(symbol)
        # 1y of daily closes gives us both the recent prices and the 52-week high.
        hist = ticker.history(period="1y", interval="1d")
    except Exception as exc:  # noqa: BLE001 - yfinance raises many kinds
        raise DataError(f"{symbol}: fetch failed: {exc}") from exc

    if hist is None or hist.empty or "Close" not in hist:
        raise DataError(f"{symbol}: no price history returned")

    closes = hist["Close"].dropna()
    if len(closes) < 2:
        raise DataError(f"{symbol}: not enough price history ({len(closes)} rows)")

    current = float(closes.iloc[-1])
    prev_close = float(closes.iloc[-2])
    high_52w = float(closes.max())

    if current <= 0 or prev_close <= 0 or high_52w <= 0:
        raise DataError(f"{symbol}: got a non-positive price")

    return IndexQuote(
        name=name,
        symbol=symbol,
        current=current,
        prev_close=prev_close,
        high_52w=high_52w,
    )

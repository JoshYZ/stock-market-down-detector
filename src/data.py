"""Fetch market data, with a fallback provider.

Primary source is yfinance (unofficial, occasionally breaks). If it fails, we fall
back to Stooq (a simple CSV endpoint). Both are reduced to the same IndexQuote, so
nothing downstream cares which one answered.

IndexQuote also carries `daily_changes` — the close-to-close percent move for each
completed trading day in the past year — so rules.py can add context like
"2nd 3%+ drop this year".
"""

from __future__ import annotations

import csv
import datetime as dt
import io
from dataclasses import dataclass, field

# yfinance symbol -> Stooq symbol. Stooq uses different tickers for indices.
STOOQ_SYMBOLS = {
    "^GSPC": "^spx",   # S&P 500
    "^IXIC": "^ndq",   # Nasdaq Composite
    "^DJI": "^dji",    # Dow Jones
}

_TRADING_DAYS_52W = 252  # ~52 weeks of trading days, for the 52-week high
_HTTP_TIMEOUT = 20


@dataclass
class IndexQuote:
    """A single index snapshot. All prices are plain floats."""

    name: str
    symbol: str
    current: float
    prev_close: float
    high_52w: float
    # (date, percent) for each completed trading day in the past year, oldest first.
    daily_changes: list[tuple[dt.date, float]] = field(default_factory=list)
    source: str = "unknown"  # which provider answered ("yfinance" or "stooq")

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


def _build_quote(
    name: str,
    symbol: str,
    dates: list[dt.date],
    closes: list[float],
    source: str,
) -> IndexQuote:
    """Turn a (dates, closes) series into a validated IndexQuote."""
    if len(closes) < 2:
        raise DataError(f"{symbol}: not enough price history ({len(closes)} rows)")

    current = float(closes[-1])
    prev_close = float(closes[-2])
    high_52w = float(max(closes[-_TRADING_DAYS_52W:]))

    if current <= 0 or prev_close <= 0 or high_52w <= 0:
        raise DataError(f"{symbol}: got a non-positive price")

    daily_changes: list[tuple[dt.date, float]] = []
    for i in range(1, len(closes)):
        prev = closes[i - 1]
        if prev <= 0:
            continue
        pct = (closes[i] - prev) / prev * 100.0
        daily_changes.append((dates[i], pct))

    return IndexQuote(
        name=name,
        symbol=symbol,
        current=current,
        prev_close=prev_close,
        high_52w=high_52w,
        daily_changes=daily_changes,
        source=source,
    )


def _fetch_yfinance(name: str, symbol: str) -> IndexQuote:
    import yfinance as yf  # imported here so trigger tests don't need the library

    try:
        hist = yf.Ticker(symbol).history(period="1y", interval="1d")
    except Exception as exc:  # noqa: BLE001 - yfinance raises many kinds
        raise DataError(f"{symbol}: yfinance fetch failed: {exc}") from exc

    if hist is None or hist.empty or "Close" not in hist:
        raise DataError(f"{symbol}: yfinance returned no price history")

    closes_series = hist["Close"].dropna()
    dates = [ts.date() for ts in closes_series.index]
    closes = [float(v) for v in closes_series.tolist()]
    return _build_quote(name, symbol, dates, closes, source="yfinance")


def _fetch_stooq(name: str, symbol: str) -> IndexQuote:
    import requests  # imported here so trigger tests don't need the library

    stooq_sym = STOOQ_SYMBOLS.get(symbol)
    if not stooq_sym:
        raise DataError(f"{symbol}: no Stooq symbol mapping")

    today = dt.date.today()
    start = today - dt.timedelta(days=400)
    url = (
        "https://stooq.com/q/d/l/"
        f"?s={stooq_sym}&d1={start:%Y%m%d}&d2={today:%Y%m%d}&i=d"
    )
    try:
        resp = requests.get(url, headers={"User-Agent": "market-down-detector"}, timeout=_HTTP_TIMEOUT)
        resp.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        raise DataError(f"{symbol}: Stooq fetch failed: {exc}") from exc

    dates: list[dt.date] = []
    closes: list[float] = []
    reader = csv.DictReader(io.StringIO(resp.text))
    for row in reader:
        raw_date, raw_close = row.get("Date"), row.get("Close")
        if not raw_date or not raw_close or raw_close == "N/D":
            continue
        try:
            dates.append(dt.date.fromisoformat(raw_date))
            closes.append(float(raw_close))
        except ValueError:
            continue

    if len(closes) < 2:
        raise DataError(f"{symbol}: Stooq returned no usable rows")
    return _build_quote(name, symbol, dates, closes, source="stooq")


def fetch_quote(name: str, symbol: str) -> IndexQuote:
    """Fetch one index, trying yfinance then Stooq. Raises DataError if both fail."""
    try:
        return _fetch_yfinance(name, symbol)
    except DataError as primary_err:
        try:
            quote = _fetch_stooq(name, symbol)
            print(f"NOTE: {symbol} fell back to Stooq ({primary_err})")
            return quote
        except DataError as backup_err:
            raise DataError(f"{symbol}: both sources failed — {primary_err}; {backup_err}") from backup_err

"""BTC market data from CoinGecko, or Kraken when CoinGecko fails. Cached in memory."""
import logging
import os
import threading
import time
from collections import defaultdict
from decimal import Decimal

import requests
from django.core.cache import cache

logger = logging.getLogger(__name__)

API = "https://api.coingecko.com/api/v3"
KRAKEN = "https://api.kraken.com/0/public/OHLC"
KRAKEN_MINUTES = {1: 15, 7: 60, 30: 240, 90: 1440, 365: 1440}  # candle size per range
RANGES = (1, 7, 30, 90, 365)
FRESH_SECONDS = 60
TRADABLE_SECONDS = 5 * 60  # trading pauses once the price is older than this
HISTORY_SECONDS = 15 * 60
RETRY_SECONDS = 30
KEEP_SECONDS = 24 * 60 * 60
SKIP_SECONDS = 60  # leave a source alone for this long after it fails
TIMEOUT = (3, 6)  # seconds to connect, seconds to answer

FETCH_ERRORS = (
    requests.RequestException, ValueError, KeyError, IndexError, TypeError,
    AttributeError, ArithmeticError, StopIteration,
)

_refresh_locks = defaultdict(threading.Lock)


def _fetch(path, params):
    key = os.environ.get("COINGECKO_API_KEY")
    headers = {"x-cg-demo-api-key": key} if key else {}
    response = requests.get(f"{API}{path}", params=params, headers=headers, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def _cached(key, fresh_for, load):
    """Return (value, age_in_seconds), or (None, None) if nothing ever loaded.

    Falls back to the last good value when every source fails or rate-limits us.
    """

    def read():
        value, loaded_at = cache.get(key) or (None, None)
        return value, None if loaded_at is None else time.time() - loaded_at

    value, age = read()
    if age is not None and age < fresh_for:
        return value, age
    lock = _refresh_locks[key]
    if value is not None and lock.locked():
        return value, age  # someone is already refreshing; don't make this visitor wait
    with lock:  # one refresh per key, so a busy moment is one request
        value, age = read()
        if (age is not None and age < fresh_for) or cache.get(f"{key}:failed"):
            return value, age
        try:
            loaded = load()
        except FETCH_ERRORS as exc:
            logger.warning("No price source worked for %s: %s", key, exc)
            cache.set(f"{key}:failed", True, RETRY_SECONDS)
            return value, age
        cache.set(key, (loaded, time.time()), KEEP_SECONDS)
        return loaded, 0


def _first_working(*sources):
    """Try each source in turn, skipping any that failed in the last minute."""
    error = ValueError("every price source failed recently")
    for source in sources:
        skip = f"source-failed:{source.__name__}"
        if cache.get(skip):
            continue
        try:
            return source()
        except FETCH_ERRORS as exc:
            logger.warning("%s failed, trying the next source: %s", source.__name__, exc)
            cache.set(skip, True, SKIP_SECONDS)
            error = exc
    raise error


def _kraken_closes(days):
    """[[timestamp_ms, close], ...] from Kraken's public candles, oldest first."""
    response = requests.get(
        KRAKEN,
        params={
            "pair": "XBTUSD",
            "interval": KRAKEN_MINUTES[days],
            "since": int(time.time() - days * 86400),
        },
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    data = response.json()
    if data["error"]:
        raise ValueError(f"Kraken: {data['error']}")
    candles = next(rows for pair, rows in data["result"].items() if pair != "last")
    return [[int(row[0]) * 1000, float(row[4])] for row in candles]


def _make_quote(price, change):
    price = Decimal(str(price)).quantize(Decimal("0.01"))
    if not price > 0:
        raise ValueError("price is not positive")
    return {"price": price, "change": float(change or 0)}


def _thin(points):
    if len(points) < 2:
        raise ValueError("not enough points")
    step = max(1, len(points) // 200)
    # Count back from the end so the latest point is always kept.
    return [[int(t), round(float(p), 2)] for t, p in points[::-1][::step][::-1]]


def get_quote():
    """{'price', 'change', 'fresh'}, or None when no price has ever loaded."""

    def coingecko():
        data = _fetch(
            "/simple/price",
            {"ids": "bitcoin", "vs_currencies": "usd", "include_24hr_change": "true"},
        )["bitcoin"]
        return _make_quote(data["usd"], data.get("usd_24h_change"))

    def kraken():
        closes = _thin(_kraken_closes(1))
        first, last = closes[0][1], closes[-1][1]
        return _make_quote(last, (last - first) / first * 100)

    quote, age = _cached("btc-quote", FRESH_SECONDS, lambda: _first_working(coingecko, kraken))
    return {**quote, "fresh": age < TRADABLE_SECONDS} if quote else None


def get_history(days):
    """A list of [timestamp_ms, price], or None when unavailable."""

    def coingecko():
        params = {"vs_currency": "usd", "days": days}
        return _thin(_fetch("/coins/bitcoin/market_chart", params)["prices"])

    def kraken():
        return _thin(_kraken_closes(days))

    return _cached(
        f"btc-history-{days}", HISTORY_SECONDS, lambda: _first_working(coingecko, kraken)
    )[0]

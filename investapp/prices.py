"""BTC market data from CoinGecko, cached so page loads rarely wait on it."""
import logging
import os
import threading
import time
from decimal import Decimal

import requests
from django.core.cache import cache

logger = logging.getLogger(__name__)

API = "https://api.coingecko.com/api/v3"
RANGES = (1, 7, 30, 90, 365)
FRESH_SECONDS = 60
TRADABLE_SECONDS = 5 * 60  # trading pauses once the price is older than this
HISTORY_SECONDS = 15 * 60
RETRY_SECONDS = 30
KEEP_SECONDS = 24 * 60 * 60

_refresh_lock = threading.Lock()


def _fetch(path, params):
    key = os.environ.get("COINGECKO_API_KEY")
    headers = {"x-cg-demo-api-key": key} if key else {}
    response = requests.get(f"{API}{path}", params=params, headers=headers, timeout=6)
    response.raise_for_status()
    return response.json()


def _cached(key, fresh_for, load):
    """Return (value, age_in_seconds), or (None, None) if nothing ever loaded.

    Falls back to the last good value when CoinGecko fails or rate-limits us.
    """

    def read():
        value, loaded_at = cache.get(key) or (None, None)
        return value, None if loaded_at is None else time.time() - loaded_at

    value, age = read()
    if age is not None and age < fresh_for:
        return value, age
    with _refresh_lock:  # one refresh at a time, so a busy moment is one request
        value, age = read()
        if (age is not None and age < fresh_for) or cache.get(f"{key}:failed"):
            return value, age
        try:
            loaded = load()
        except (requests.RequestException, ValueError, KeyError, TypeError, ArithmeticError) as exc:
            logger.warning("CoinGecko request failed for %s: %s", key, exc)
            cache.set(f"{key}:failed", True, RETRY_SECONDS)
            return value, age
        cache.set(key, (loaded, time.time()), KEEP_SECONDS)
        return loaded, 0


def get_quote():
    """{'price', 'change', 'fresh'}, or None when no price has ever loaded."""

    def load():
        data = _fetch(
            "/simple/price",
            {"ids": "bitcoin", "vs_currencies": "usd", "include_24hr_change": "true"},
        )["bitcoin"]
        price = Decimal(str(data["usd"])).quantize(Decimal("0.01"))
        if price <= 0:
            raise ValueError("price is not positive")
        return {"price": price, "change": float(data.get("usd_24h_change") or 0)}

    quote, age = _cached("btc-quote", FRESH_SECONDS, load)
    return {**quote, "fresh": age < TRADABLE_SECONDS} if quote else None


def get_history(days):
    """A list of [timestamp_ms, price], or None when unavailable."""

    def load():
        points = _fetch(
            "/coins/bitcoin/market_chart", {"vs_currency": "usd", "days": days}
        )["prices"]
        if len(points) < 2:
            raise ValueError("not enough points")
        step = max(1, len(points) // 200)
        # Count back from the end so the latest point is always kept.
        return [[int(t), round(float(p), 2)] for t, p in points[::-1][::step][::-1]]

    return _cached(f"btc-history-{days}", HISTORY_SECONDS, load)[0]

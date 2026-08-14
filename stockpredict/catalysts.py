"""Earnings-date catalysts — the next scheduled earnings per ticker.

Earnings are the day trader's biggest scheduled volatility event (trade into them,
or avoid holding through). This fetches the next earnings date via yfinance's
`Ticker.calendar` (JSON API — no lxml/scraping needed), caches it (dates change
rarely), and publishes `days_to_earnings` to Redis so it becomes an alertable /
scannable field merged into the intraday snapshot.
"""
from __future__ import annotations

import json
import pickle
import time
from datetime import date, datetime

from .config import CACHE_DIR, REDIS_URL

_CACHE = CACHE_DIR / "catalysts.pkl"
_LATEST_KEY = "catalysts:latest"
TTL_SECONDS = 12 * 60 * 60
CHUNK = 20

_client = None
_tried = False
_mem: dict[str, dict] = {}


def _redis():
    global _client, _tried
    if _client is not None:
        return _client
    if _tried:
        return None
    _tried = True
    try:
        import redis
        c = redis.Redis.from_url(REDIS_URL, decode_responses=True, socket_connect_timeout=1)
        c.ping()
        _client = c
        return c
    except Exception:
        return None


def _next_earnings_date(ticker: str):
    import yfinance as yf
    try:
        cal = yf.Ticker(ticker).calendar
    except Exception:
        return None
    if not cal:
        return None
    ed = cal.get("Earnings Date")
    if not ed:
        return None
    d = ed[0] if isinstance(ed, (list, tuple)) and ed else ed
    if isinstance(d, datetime):
        d = d.date()
    return d if isinstance(d, date) else None


def _load_cache() -> dict:
    if _CACHE.exists():
        try:
            with open(_CACHE, "rb") as fh:
                return pickle.load(fh)
        except Exception:
            pass
    return {}


def _save_cache(cache: dict):
    try:
        with open(_CACHE, "wb") as fh:
            pickle.dump(cache, fh)
    except Exception:
        pass


def refresh(tickers: list[str], ttl: float = TTL_SECONDS, chunk: int = CHUNK, progress=None) -> dict[str, dict]:
    """Refresh stale earnings dates (chunked), publish, return {ticker: {...}}."""
    cache = _load_cache()
    now = time.time()
    stale = [t for t in tickers if t not in cache or (now - cache[t].get("fetched_at", 0)) > ttl]
    for i, t in enumerate(stale[:chunk], 1):
        if progress:
            progress(f"Earnings date {t} ({i}/{min(len(stale), chunk)})")
        d = _next_earnings_date(t)
        cache[t] = {"date": d.isoformat() if d else None, "fetched_at": now}
    if stale[:chunk]:
        _save_cache(cache)

    today = date.today()
    out: dict[str, dict] = {}
    for t in tickers:
        rec = cache.get(t)
        if not rec or not rec.get("date"):
            continue
        try:
            d = date.fromisoformat(rec["date"])
        except Exception:
            continue
        out[t] = {"next_earnings": rec["date"], "days_to_earnings": (d - today).days}
    _publish(out)
    return out


def _publish(agg: dict[str, dict]):
    global _mem
    _mem = agg
    c = _redis()
    if not c or not agg:
        return
    try:
        c.hset(_LATEST_KEY, mapping={t: json.dumps(v) for t, v in agg.items()})
    except Exception:
        pass


def load_latest() -> dict[str, dict]:
    c = _redis()
    if not c:
        return dict(_mem)
    try:
        raw = c.hgetall(_LATEST_KEY)
        return {t: json.loads(v) for t, v in raw.items()} or dict(_mem)
    except Exception:
        return dict(_mem)

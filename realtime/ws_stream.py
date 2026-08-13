"""Live price streaming via yfinance's WebSocket (best-effort, unofficial).

Runs Yahoo's WebSocket in a background thread, keeps the latest quote per symbol,
and (best-effort) publishes to Redis. This is the free path to a *live* Intraday
tab — no paid provider — but it's an unofficial feed: it can lag, drop, or break
when Yahoo changes things. The desktop app degrades to polled 5-minute bars if the
stream is unavailable.

    python -m realtime.ws_stream            # print live quotes for the watchlist
"""
from __future__ import annotations

import threading
import time

from stockpredict.config import DEFAULT_WATCHLIST


def normalize(msg: dict) -> dict | None:
    """Yahoo WS message -> {ticker, price, change_pct, day_volume, ts, market_hours}."""
    if not isinstance(msg, dict):
        return None
    tkr = msg.get("id")
    price = msg.get("price")
    if not tkr or price is None:
        return None
    try:
        ts = int(msg.get("time") or 0) // 1000
    except (TypeError, ValueError):
        ts = 0
    return {
        "ticker": tkr,
        "price": float(price),
        "change_pct": _f(msg.get("change_percent")),
        "day_volume": _i(msg.get("day_volume")),
        "market_hours": _i(msg.get("market_hours")),
        "ts": ts,
    }


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _i(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


class LiveStreamer:
    """Background yfinance WebSocket consumer with a thread-safe latest-quote map."""

    def __init__(self, tickers=None, on_quote=None, publish_redis: bool = True):
        self.tickers = list(tickers or DEFAULT_WATCHLIST)
        self.on_quote = on_quote
        self.publish_redis = publish_redis
        self.latest: dict[str, dict] = {}
        self.connected = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ws = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="ws-stream", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self.connected = False
        try:
            if self._ws:
                self._ws.close()
        except Exception:
            pass

    def _handle(self, msg):
        q = normalize(msg)
        if not q:
            return
        self.latest[q["ticker"]] = q
        if self.publish_redis:
            self._publish(q)
        if self.on_quote:
            try:
                self.on_quote(q)
            except Exception:
                pass

    def _publish(self, q):
        try:
            from realtime.store import _redis  # reuse the shared client
            c = _redis()
            if c:
                import json
                c.hset("live:latest", q["ticker"], json.dumps(q))
        except Exception:
            pass

    def _run(self):
        import yfinance as yf
        while not self._stop.is_set():
            try:
                self._ws = yf.WebSocket()
                self._ws.subscribe(self.tickers)
                self.connected = True
                self._ws.listen(self._handle)   # blocks until closed/error
            except Exception:
                pass
            finally:
                self.connected = False
            if self._stop.is_set():
                break
            time.sleep(3)  # brief backoff, then reconnect


if __name__ == "__main__":
    s = LiveStreamer(["AAPL", "MSFT", "NVDA", "TSLA", "SPY"], publish_redis=False)
    s.start()
    print("Streaming live quotes (Ctrl-C to stop)…")
    try:
        for _ in range(20):
            time.sleep(3)
            snap = sorted(s.latest.values(), key=lambda q: q["ticker"])
            line = "  ".join(f"{q['ticker']}={q['price']:.2f}({q['change_pct']:+.2f}%)"
                             for q in snap if q.get("change_pct") is not None)
            print(f"[{'LIVE' if s.connected else '...'}] {line}", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        s.stop()

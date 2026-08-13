"""Tests for the live-stream message normalizer (pure, no network)."""
from __future__ import annotations

from realtime.ws_stream import normalize


def test_normalize_full():
    msg = {"id": "AAPL", "price": 304.48, "time": "1786630833000", "exchange": "NMS",
           "change_percent": 0.7378, "day_volume": "10501017", "market_hours": 1}
    q = normalize(msg)
    assert q["ticker"] == "AAPL"
    assert q["price"] == 304.48
    assert q["change_pct"] == 0.7378
    assert q["day_volume"] == 10501017
    assert q["market_hours"] == 1
    assert q["ts"] == 1786630833          # ms -> s


def test_normalize_rejects_bad():
    assert normalize(None) is None
    assert normalize({"id": "AAPL"}) is None          # no price
    assert normalize({"price": 10.0}) is None          # no ticker
    assert normalize("not a dict") is None


def test_normalize_tolerates_missing_optionals():
    q = normalize({"id": "MSFT", "price": 500.0})
    assert q["ticker"] == "MSFT" and q["price"] == 500.0
    assert q["change_pct"] is None and q["day_volume"] is None and q["ts"] == 0

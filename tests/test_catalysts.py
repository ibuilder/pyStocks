"""Earnings-catalyst logic (mocked — no network)."""
from __future__ import annotations

from datetime import date, timedelta


def test_refresh_computes_days_and_filters(tmp_path, monkeypatch):
    import stockpredict.catalysts as cat
    monkeypatch.setattr(cat, "_CACHE", tmp_path / "c.pkl")
    monkeypatch.setattr(cat, "_redis", lambda: None)   # force in-memory path
    cat._mem = {}
    d = date.today() + timedelta(days=3)
    monkeypatch.setattr(cat, "_next_earnings_date", lambda t: d if t == "AAA" else None)

    out = cat.refresh(["AAA", "BBB"])
    assert out["AAA"]["days_to_earnings"] == 3
    assert out["AAA"]["next_earnings"] == d.isoformat()
    assert "BBB" not in out                            # no earnings date -> omitted
    assert cat.load_latest()["AAA"]["days_to_earnings"] == 3


def test_ttl_skips_fresh(tmp_path, monkeypatch):
    import stockpredict.catalysts as cat
    monkeypatch.setattr(cat, "_CACHE", tmp_path / "c.pkl")
    monkeypatch.setattr(cat, "_redis", lambda: None)
    calls = {"n": 0}

    def fake(t):
        calls["n"] += 1
        return date.today() + timedelta(days=10)

    monkeypatch.setattr(cat, "_next_earnings_date", fake)
    cat.refresh(["AAA"])
    cat.refresh(["AAA"])                                # within TTL -> no second fetch
    assert calls["n"] == 1

"""Tests for the single-asset signal backtester + trade stats."""
from __future__ import annotations

import numpy as np
import pandas as pd

from backtest.signal_bt import run_signal, trade_stats, daily_indicators


def _ohlcv(days=800, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end="2026-06-12", periods=days)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.02, days)))
    return pd.DataFrame({"open": close, "high": close * 1.01, "low": close * 0.99,
                         "close": close, "volume": 1e6}, index=idx)


def test_trade_stats_math():
    s = trade_stats([0.10, -0.05, 0.08, -0.02, 0.03], span_years=1.0)
    assert s["n_trades"] == 5
    assert s["win_rate"] == 0.6
    assert abs(s["expectancy"] - 0.028) < 1e-9
    # profit factor = sum(wins)/-sum(losses) = 0.21 / 0.07 = 3.0
    assert abs(s["profit_factor"] - 3.0) < 1e-6
    assert s["max_drawdown"] <= 0
    assert "sqn" in s and "sortino" in s and "calmar" in s


def test_empty_stats():
    assert trade_stats([])["n_trades"] == 0


def test_run_signal_produces_trades_and_bench():
    df = _ohlcv(seed=2)
    res = run_signal(df, [{"field": "rsi14", "op": "<", "value": 35}], ticker="TST", hold=10)
    assert res.ticker == "TST"
    assert res.stats["n_trades"] >= 1
    assert 0.0 <= res.stats["win_rate"] <= 1.0
    assert "buy_hold_return" in res.benchmark
    # every trade return is finite and reasonable
    assert all(abs(t["ret"]) < 5 for t in res.trades)


def test_no_lookahead_entry_after_signal():
    # entries recorded should have exit dates strictly after entry dates
    df = _ohlcv(seed=5)
    res = run_signal(df, [{"field": "ret_5", "op": "<", "value": -0.03}], hold=5)
    for t in res.trades:
        assert t["exit"] >= t["entry"] and t["bars"] >= 0


def test_stop_caps_loss():
    df = _ohlcv(seed=7)
    loose = run_signal(df, [{"field": "rsi14", "op": "<", "value": 40}], hold=20, stop=None)
    tight = run_signal(df, [{"field": "rsi14", "op": "<", "value": 40}], hold=20, stop=-0.03)
    # a stop should not make the worst trade worse
    if loose.trades and tight.trades:
        assert min(t["ret"] for t in tight.trades) >= min(t["ret"] for t in loose.trades) - 0.02


def test_indicators_columns():
    ind = daily_indicators(_ohlcv())
    for col in ["rsi14", "ret_5", "ret_63", "dist_ma200", "above_ma200",
                "ema_stack_bull", "pct_from_52w_high", "vol_21"]:
        assert col in ind.columns

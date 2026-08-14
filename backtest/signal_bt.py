"""Single-asset signal P&L backtester — "would trading this alert make money?"

Fills the gap the ranking backtester can't: the app's alert rules and scanner
setups are single-instrument entry/exit signals, and this simulates trading one,
reporting trade-quality stats (win rate, expectancy, profit factor, SQN, Sortino,
Calmar, max drawdown) plus a benchmark.

Design notes (inspired by backtesting.py, but our own MIT code — no AGPL):
  * Entry conditions reuse the ALERT ENGINE operators (`alerts.engine._check`), so a
    rule and its backtest can never diverge; `crosses_above/below` work via the
    previous bar.
  * No lookahead: the signal at bar t uses data up to t; the trade enters at bar t+1.
  * Exit: after `hold` bars, or a fractional stop / target on close, whichever first.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from alerts.engine import _check

TRADING_DAYS = 252


# ---------------------------------------------------- per-bar daily indicators ---
def daily_indicators(ohlcv: pd.DataFrame) -> pd.DataFrame:
    """Standard alert-style fields per daily bar (vectorized, point-in-time)."""
    c = ohlcv["close"].astype(float)
    out = pd.DataFrame(index=c.index)
    out["close"] = c
    out["ret_5"] = c.pct_change(5)
    out["ret_21"] = c.pct_change(21)
    out["ret_63"] = c.pct_change(63)
    # RSI(14)
    d = c.diff()
    up = d.clip(lower=0).rolling(14).mean()
    dn = (-d.clip(upper=0)).rolling(14).mean()
    out["rsi14"] = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    ma50, ma200 = c.rolling(50).mean(), c.rolling(200).mean()
    out["dist_ma50"] = c / ma50 - 1.0
    out["dist_ma200"] = c / ma200 - 1.0
    out["above_ma200"] = c > ma200
    ema9 = c.ewm(span=9, adjust=False).mean()
    ema20 = c.ewm(span=20, adjust=False).mean()
    out["ema_stack_bull"] = ema9 > ema20
    out["pct_from_52w_high"] = c / c.rolling(252).max() - 1.0
    out["vol_21"] = c.pct_change().rolling(21).std() * np.sqrt(TRADING_DAYS)
    return out


@dataclass
class SignalResult:
    ticker: str
    trades: list = field(default_factory=list)   # list of dicts
    stats: dict = field(default_factory=dict)
    benchmark: dict = field(default_factory=dict)


def run_signal(ohlcv: pd.DataFrame, conditions: list[dict], ticker: str = "?",
               hold: int = 10, stop: float | None = None, target: float | None = None,
               cost_bps: float = 5.0) -> SignalResult:
    """Backtest one entry rule on one instrument. `conditions` = alert-style list."""
    ind = daily_indicators(ohlcv).dropna(subset=["close"])
    rows = ind.to_dict("records")
    idx = list(ind.index)
    n = len(rows)
    trades = []
    i = 1
    in_pos_until = -1
    while i < n - 1:
        if i <= in_pos_until:
            i += 1
            continue
        cur, prev = rows[i], rows[i - 1]
        if all(_check(c, cur, prev) for c in conditions):
            entry_i = i + 1                      # enter next bar (no lookahead)
            if entry_i >= n:
                break
            entry_px = rows[entry_i]["close"]
            exit_i, reason = min(entry_i + hold, n - 1), "time"
            for j in range(entry_i + 1, min(entry_i + hold + 1, n)):
                r = rows[j]["close"] / entry_px - 1.0
                if stop is not None and r <= stop:
                    exit_i, reason = j, "stop"; break
                if target is not None and r >= target:
                    exit_i, reason = j, "target"; break
            exit_px = rows[exit_i]["close"]
            ret = exit_px / entry_px - 1.0 - cost_bps / 1e4
            trades.append({"entry": str(idx[entry_i].date()), "exit": str(idx[exit_i].date()),
                           "bars": exit_i - entry_i, "ret": ret, "reason": reason})
            in_pos_until = exit_i
        i += 1

    span_years = max((idx[-1] - idx[0]).days / 365.25, 1e-9)
    bars_in_mkt = sum(t["bars"] for t in trades)
    res = SignalResult(ticker=ticker, trades=trades)
    res.stats = trade_stats([t["ret"] for t in trades], span_years, exposure=bars_in_mkt / max(n, 1))
    bh = float(rows[-1]["close"] / rows[0]["close"] - 1.0)
    res.benchmark = {"buy_hold_return": bh,
                     "buy_hold_cagr": (1 + bh) ** (1 / span_years) - 1 if bh > -1 else float("nan")}
    return res


# ------------------------------------------------------- trade-quality stats ---
def trade_stats(returns: list[float], span_years: float = 1.0, exposure: float = float("nan")) -> dict:
    """Win rate, expectancy, profit factor, SQN, Sharpe, Sortino, Calmar, max DD."""
    r = np.asarray([x for x in returns if x == x], dtype=float)
    if len(r) == 0:
        return {"n_trades": 0}
    wins, losses = r[r > 0], r[r < 0]
    eq = np.cumprod(1 + r)
    peak = np.maximum.accumulate(eq)
    max_dd = float((eq / peak - 1).min())
    total = float(eq[-1] - 1)
    cagr = (1 + total) ** (1 / span_years) - 1 if total > -1 and span_years > 0 else float("nan")
    per_year = len(r) / span_years if span_years > 0 else float("nan")
    sd = r.std(ddof=1) if len(r) > 1 else 0.0
    downside = r[r < 0].std(ddof=1) if (r < 0).sum() > 1 else 0.0
    sharpe = (r.mean() / sd * np.sqrt(per_year)) if sd else float("nan")
    sortino = (r.mean() / downside * np.sqrt(per_year)) if downside else float("nan")
    calmar = (cagr / abs(max_dd)) if max_dd < 0 else float("nan")
    sqn = (np.sqrt(len(r)) * r.mean() / sd) if sd else float("nan")   # System Quality Number
    return {
        "n_trades": int(len(r)),
        "win_rate": float((r > 0).mean()),
        "avg_trade": float(r.mean()),
        "expectancy": float(r.mean()),                       # per-trade expected return
        "avg_win": float(wins.mean()) if len(wins) else 0.0,
        "avg_loss": float(losses.mean()) if len(losses) else 0.0,
        "profit_factor": float(wins.sum() / -losses.sum()) if losses.sum() < 0 else float("inf"),
        "total_return": total, "cagr": cagr,
        "sharpe": float(sharpe), "sortino": float(sortino), "calmar": float(calmar),
        "max_drawdown": max_dd, "sqn": float(sqn),
        "trades_per_year": float(per_year), "exposure": float(exposure),
    }


# ------------------------------------------------------------- example rules ---
RULES = {
    "oversold":  {"conditions": [{"field": "rsi14", "op": "<", "value": 30}], "hold": 10},
    "overbought": {"conditions": [{"field": "rsi14", "op": ">", "value": 75}], "hold": 10},
    "momentum":  {"conditions": [{"field": "ret_63", "op": ">", "value": 0.10},
                                 {"field": "above_ma200", "op": "is_true", "value": True}], "hold": 21},
    "meanrevert": {"conditions": [{"field": "ret_5", "op": "<", "value": -0.06}], "hold": 5},
    "trend": {"conditions": [{"field": "ema_stack_bull", "op": "is_true", "value": True},
                             {"field": "dist_ma200", "op": ">", "value": 0}], "hold": 21},
}


if __name__ == "__main__":
    import argparse
    from backtest.datalake import load_ohlcv

    ap = argparse.ArgumentParser(description="single-asset signal P&L backtest")
    ap.add_argument("--ticker", default="AAPL")
    ap.add_argument("--rule", default="oversold", choices=list(RULES))
    ap.add_argument("--hold", type=int, default=None)
    ap.add_argument("--stop", type=float, default=None)
    ap.add_argument("--target", type=float, default=None)
    ap.add_argument("--period", default="8y")
    a = ap.parse_args()

    ohlcv = load_ohlcv([a.ticker], period=a.period).get(a.ticker)
    if ohlcv is None or ohlcv.empty:
        raise SystemExit(f"no data for {a.ticker}")
    rule = RULES[a.rule]
    res = run_signal(ohlcv, rule["conditions"], ticker=a.ticker,
                     hold=a.hold or rule.get("hold", 10), stop=a.stop, target=a.target)
    s, b = res.stats, res.benchmark
    print(f"\n{a.ticker}  rule='{a.rule}'  ({a.period})")
    if not s.get("n_trades"):
        print("  no trades triggered"); raise SystemExit
    print(f"  trades={s['n_trades']}  win={s['win_rate']*100:.0f}%  "
          f"expectancy={s['expectancy']*100:+.2f}%/trade  profit_factor={s['profit_factor']:.2f}")
    print(f"  SQN={s['sqn']:.2f}  Sharpe={s['sharpe']:.2f}  Sortino={s['sortino']:.2f}  "
          f"Calmar={s['calmar']:.2f}  maxDD={s['max_drawdown']*100:.1f}%")
    print(f"  total={s['total_return']*100:+.1f}%  CAGR={s['cagr']*100:+.1f}%  "
          f"exposure={s['exposure']*100:.0f}%   vs buy&hold CAGR={b['buy_hold_cagr']*100:+.1f}%")

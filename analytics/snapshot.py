"""analytics/snapshot.py - one-row-per-asset summary of recent performance and risk."""

import numpy as np
import pandas as pd

from analytics import metrics
from analytics.returns import get_returns
from analytics.risk import drawdown, ewma_vol


def snapshot_table(prices):
    """One row per asset: trailing returns, risk, and current trend."""
    rets = get_returns(prices)
    last = prices.ffill().iloc[-1]
    rows = {}
    for t in prices.columns:
        p = prices[t].dropna()
        r = rets[t].dropna()

        def trail(n):
            return p.iloc[-1] / p.iloc[-n - 1] - 1 if len(p) > n else np.nan

        sma200 = p.rolling(200).mean().iloc[-1] if len(p) >= 200 else np.nan
        rows[t] = {
            "Last": last[t],
            "1M": trail(21), "3M": trail(63), "6M": trail(126), "12M": trail(252),
            "Vol (EWMA)": ewma_vol(r).iloc[-1] if len(r) > 60 else np.nan,
            "Sharpe (full)": metrics.sharpe(r),
            "Max DD": drawdown(p).min(),
            "Below peak": p.iloc[-1] / p.max() - 1,
            "Trend": "▲ Up" if p.iloc[-1] > sma200 else ("▼ Down" if sma200 == sma200 else "–"),
        }
    return pd.DataFrame(rows).T

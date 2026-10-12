"""
backtest/robustness.py - check results aren't a lucky parameter choice.

Judges trust a strategy that works across a range of reasonable settings
far more than one with a single, suspiciously perfect setting.
"""

import copy

import pandas as pd

from analytics import metrics
from backtest.engine import run_backtest


def parameter_sweep(prices, signal_fn, base_params, grid_rows, grid_cols, apply_fn,
                    metric="Sharpe", start=None, progress=None):
    """
    Run the backtest for every combination of two parameters.

    grid_rows / grid_cols : dict label -> value
    apply_fn(params, row_value, col_value) : sets the two values on a params copy
    Returns a DataFrame of the chosen metric (rows x cols).
    """
    table = pd.DataFrame(index=list(grid_rows), columns=list(grid_cols), dtype=float)
    total = len(grid_rows) * len(grid_cols)
    done = 0
    for rl, rv in grid_rows.items():
        for cl, cv in grid_cols.items():
            p = copy.deepcopy(base_params)
            apply_fn(p, rv, cv)
            try:
                res = run_backtest(prices, signal_fn, p, start=start)
                table.loc[rl, cl] = metrics.summary(res.returns)[metric]
            except ValueError:
                table.loc[rl, cl] = float("nan")
            done += 1
            if progress:
                progress(done / total)
    return table


def in_out_sample(result, split_date):
    """Split a backtest's returns at split_date and score each half."""
    split = pd.Timestamp(split_date)
    r = result.returns
    return {
        "In-sample": r[r.index < split],
        "Out-of-sample": r[r.index >= split],
    }


def rolling_sharpe(returns, window=252):
    return returns.rolling(window).mean() / returns.rolling(window).std() * (252 ** 0.5)

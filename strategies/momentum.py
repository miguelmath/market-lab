"""
strategies/momentum.py - signal generators.

Every function here takes a price table and returns a SIGNAL table of the
same shape: for each date and asset, a number between -1 and +1 saying
which direction to hold and how confidently. Signals answer "which way?",
never "how much?" - that is portfolio/sizing.py's job.

A signal on date t only uses prices up to and including t. The backtest
engine then trades it from t+1, so there is no look-ahead.
"""

import numpy as np
import pandas as pd


def tsmom(prices, lookbacks=(21, 63, 252), skip=0):
    """
    Time-series momentum: compare each asset with ITS OWN past.

    For each lookback, +1 if the asset is up over that window, -1 if down.
    The signal is the average across lookbacks, so it takes values like
    -1, -1/3, +1/3, +1 for three lookbacks.
    """
    lagged = prices.shift(skip)
    votes = [np.sign(lagged / prices.shift(skip + lb) - 1) for lb in lookbacks]
    signal = sum(votes) / len(votes)
    return signal.where(prices.notna())


def xsmom(prices, lookback=252, skip=21, top_frac=1 / 3):
    """
    Cross-sectional momentum: rank assets AGAINST EACH OTHER.

    Long the best third by past return, short the worst third. Always
    market-neutral in count of positions.
    """
    past = prices.shift(skip) / prices.shift(skip + lookback) - 1
    ranks = past.rank(axis=1, pct=True)
    signal = pd.DataFrame(0.0, index=prices.index, columns=prices.columns)
    signal[ranks >= 1 - top_frac] = 1.0
    signal[ranks <= top_frac] = -1.0
    return signal.where(past.notna())


def sma_trend(prices, fast=50, slow=200):
    """Moving-average crossover: +1 when the fast average is above the slow, else -1."""
    f = prices.rolling(fast).mean()
    s = prices.rolling(slow).mean()
    return np.sign(f - s).where(s.notna())


def always_long(prices):
    """Constant +1 for every available asset (used for buy-and-hold style benchmarks)."""
    return pd.DataFrame(1.0, index=prices.index, columns=prices.columns).where(prices.notna())

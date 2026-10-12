"""analytics/returns.py - turn prices into returns."""

import numpy as np


def get_returns(prices, kind="simple"):
    """Daily returns from a price table. kind = "simple" or "log"."""
    ratio = prices / prices.shift(1)
    if kind == "simple":
        rets = ratio - 1
    elif kind == "log":
        rets = np.log(ratio)
    else:
        raise ValueError('kind must be "simple" or "log"')
    return rets.iloc[1:]


def cumulative(returns, start_value=1.0):
    """Growth of start_value invested, from simple returns."""
    return start_value * (1 + returns.fillna(0)).cumprod()


def normalise(prices, base=100.0):
    """Rebase each column to start at `base` (for comparing performance)."""
    first = prices.bfill().iloc[0]
    return prices / first * base

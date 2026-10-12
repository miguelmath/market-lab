"""
analytics/montecarlo.py - simulate many possible futures from past returns.

Two methods:
  * Block bootstrap: resample chunks of REAL historical daily returns.
    Keeps fat tails and short-term clustering without assuming a distribution.
  * Normal (GBM-style): draw from a normal distribution with the same mean
    and volatility. Simpler, but understates extreme days.
"""

import numpy as np
import pandas as pd


def block_bootstrap(returns, horizon=21, n_sims=5000, block=5, seed=0):
    """Return an array (horizon x n_sims) of simulated daily returns."""
    r = np.asarray(pd.Series(returns).dropna(), dtype=float)
    if len(r) < block + 1:
        raise ValueError("Not enough returns to bootstrap.")
    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(horizon / block))
    starts = rng.integers(0, len(r) - block + 1, size=(n_blocks, n_sims))
    offsets = np.arange(block)[:, None, None]
    sims = r[starts[None, :, :] + offsets]            # block x n_blocks x n_sims
    sims = sims.transpose(1, 0, 2).reshape(n_blocks * block, n_sims)
    return sims[:horizon]


def normal_sims(returns, horizon=21, n_sims=5000, seed=0):
    r = pd.Series(returns).dropna()
    rng = np.random.default_rng(seed)
    return rng.normal(r.mean(), r.std(), size=(horizon, n_sims))


def paths(sim_returns, start_value=1.0):
    """Cumulative value paths (horizon+1 x n_sims), starting at start_value."""
    growth = np.cumprod(1 + sim_returns, axis=0)
    return start_value * np.vstack([np.ones((1, growth.shape[1])), growth])


def outcome_stats(final_returns, confidence=0.95):
    """Headline statistics of the distribution of total returns over the horizon."""
    x = np.asarray(final_returns)
    q = np.quantile(x, 1 - confidence)
    return {
        "Mean return": x.mean(),
        "Median return": np.median(x),
        "Probability of loss": (x < 0).mean(),
        f"VaR {confidence:.0%}": -q,
        f"CVaR {confidence:.0%}": -x[x <= q].mean(),
        "5th percentile": np.quantile(x, 0.05),
        "95th percentile": np.quantile(x, 0.95),
        "Best case": x.max(),
        "Worst case": x.min(),
    }

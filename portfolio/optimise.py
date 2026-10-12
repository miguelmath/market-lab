"""
portfolio/optimise.py - find the best weights for a chosen set of assets.

Four methods:
  signals      Our competition approach. Every signal we have (time-series
               momentum, cross-sectional momentum, 50/200-day trend) is
               averaged into one score per asset, then sized by volatility so
               the whole portfolio hits the target risk. Because of the risk
               target, it may NOT invest all the money - holding cash when
               markets are calm-but-trendless or risky is part of the answer.
  risk_parity  Every asset contributes the same risk; fully invested, long only.
  min_var      The mix with the lowest historical volatility; fully invested.
  max_sharpe   The mix with the best historical return per unit of risk.
               Historical averages are noisy - treat as a reference point.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import minimize

import config
from analytics.returns import get_returns
from analytics.risk import ewma_vol, risk_contributions
from portfolio.sizing import SizingParams, target_weights_array
from strategies import momentum

METHODS = {
    "signals": "Signals: momentum + trend, risk-targeted (recommended)",
    "risk_parity": "Risk parity: equal risk from each asset",
    "min_var": "Minimum volatility",
    "max_sharpe": "Maximum Sharpe ratio (historical)",
}

METHOD_HELP = {
    "signals": "Uses every signal in the app. Assets trending up get more, assets trending down get less "
               "(or are shorted/held as cash). Sized so the portfolio's risk matches your target, so part "
               "of the money may stay in cash.",
    "risk_parity": "Ignores trends. Splits risk equally, so calmer assets (bonds) get more money than "
                   "volatile ones (oil). Always fully invested.",
    "min_var": "Ignores trends. Finds the combination that moved around least over the last few years.",
    "max_sharpe": "Ignores trends. Finds the combination with the best past return per unit of risk. "
                  "Past averages are unreliable, so use this as a comparison, not the answer.",
}


@dataclass
class OptimiseResult:
    method: str
    weights: pd.Series                 # fraction of capital per asset (negative = short)
    signals: pd.DataFrame              # per-asset signal breakdown (signals method)
    vol: pd.Series                     # annualised volatility per asset
    cov: pd.DataFrame                  # annualised covariance
    notes: list = field(default_factory=list)

    @property
    def gross(self):
        return float(self.weights.abs().sum())

    @property
    def cash_weight(self):
        return float(1 - self.weights.sum())

    @property
    def forecast_vol(self):
        w = self.weights.values
        return float(np.sqrt(max(w @ self.cov.values @ w, 0)))

    @property
    def risk_share(self):
        return risk_contributions(self.weights, self.cov)


def signal_table(prices, lookbacks=tuple(config.LOOKBACKS)):
    """Latest value of every signal for each asset, plus the combined score."""
    tbl = pd.DataFrame(index=prices.columns)
    tbl["Momentum (own trend)"] = momentum.tsmom(prices, lookbacks).iloc[-1]
    tbl["Trend (50 vs 200 day)"] = momentum.sma_trend(prices).iloc[-1]
    if prices.shape[1] >= 3:
        tbl["Relative strength"] = momentum.xsmom(prices).iloc[-1]
    tbl["Combined"] = momentum.combined(prices, lookbacks).iloc[-1]
    return tbl


def _bounded(n, cap):
    cap = max(cap, 1.0 / n + 1e-9)            # caps must allow a fully-invested answer
    return [(0.0, cap)] * n


def _solve(objective, n, cap):
    x0 = np.full(n, 1.0 / n)
    res = minimize(objective, x0, method="SLSQP", bounds=_bounded(n, cap),
                   constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1}],
                   options={"maxiter": 500, "ftol": 1e-12})
    w = res.x if res.success else x0
    w = np.clip(w, 0, None)
    return w / w.sum()


def optimise(prices, method="signals", sizing=None, lookbacks=tuple(config.LOOKBACKS),
             vol_halflife=config.VOL_HALFLIFE, cov_window=config.COV_WINDOW, hist_years=3):
    """Optimal weights for the latest date, using only data up to the last close."""
    sizing = sizing or SizingParams()
    prices = prices.sort_index().ffill().dropna(axis=1, how="all")
    assets = list(prices.columns)
    n = len(assets)
    if n == 0:
        raise ValueError("No price data for the chosen assets.")
    rets = get_returns(prices).fillna(0.0)
    vol = ewma_vol(rets, vol_halflife).iloc[-1].reindex(assets)
    cov = rets.tail(cov_window).cov() * config.TRADING_DAYS
    notes = []

    young = [a for a in assets if prices[a].notna().sum() < 260]
    if young:
        notes.append(f"Less than a year of history for {', '.join(young)}: their signals are less reliable.")

    sig = signal_table(prices, lookbacks)

    if method == "signals":
        w = target_weights_array(sig["Combined"].values, vol.values, cov.values, sizing)
        if np.abs(w).sum() < 1e-9:
            notes.append("No asset currently has a usable signal, so the recommendation is to hold cash.")
    elif method == "risk_parity":
        inv = (1 / vol.replace(0, np.nan)).fillna(0).values
        w = inv / inv.sum() if inv.sum() > 0 else np.full(n, 1 / n)
        for _ in range(50):                          # respect the cap, redistribute the excess
            capped = np.minimum(w, max(sizing.max_weight, 1 / n))
            if np.allclose(capped, w):
                break
            free = capped < max(sizing.max_weight, 1 / n) - 1e-12
            excess = 1 - capped.sum()
            capped[free] += excess * capped[free] / capped[free].sum()
            w = capped
    else:
        hist = rets.tail(int(hist_years * config.TRADING_DAYS))
        c = hist.cov().values * config.TRADING_DAYS
        if method == "min_var":
            w = _solve(lambda x: x @ c @ x, n, sizing.max_weight)
        elif method == "max_sharpe":
            mu = hist.mean().values * config.TRADING_DAYS
            w = _solve(lambda x: -(x @ mu) / np.sqrt(max(x @ c @ x, 1e-12)), n, sizing.max_weight)
            notes.append("Based on average returns over the last "
                         f"{hist_years} years, which are a weak guide to the future.")
        else:
            raise ValueError(f"Unknown method {method}")

    if method != "signals" and sizing.max_weight * n < 1:
        notes.append(f"The {sizing.max_weight:.0%} per-asset cap is too tight for {n} assets to be fully "
                     f"invested, so it was relaxed to {1 / n:.0%}.")

    weights = pd.Series(np.asarray(w, dtype=float), index=assets)
    return OptimiseResult(method, weights, sig, vol, cov, notes)


def fixed_weight_signal(weights):
    """Signal function for the backtest engine that always holds the same weights."""
    def fn(prices):
        w = pd.Series(weights).reindex(prices.columns).fillna(0.0)
        frame = pd.DataFrame(np.tile(w.values, (len(prices), 1)), index=prices.index, columns=prices.columns)
        return frame.where(prices.notna())
    fn.__name__ = "fixed_weights"
    return fn

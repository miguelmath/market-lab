"""analytics/risk.py - risk measures used while making decisions."""

import numpy as np

from config import TRADING_DAYS


def rolling_vol(returns, window=60):
    """Annualised rolling standard deviation."""
    return returns.rolling(window).std() * np.sqrt(TRADING_DAYS)


def ewma_vol(returns, halflife=30):
    """Annualised exponentially weighted volatility (reacts faster to turbulence)."""
    return returns.ewm(halflife=halflife, min_periods=halflife).std() * np.sqrt(TRADING_DAYS)


def covariance(returns, window=252):
    """Annualised covariance matrix from the last `window` days."""
    return returns.tail(window).cov() * TRADING_DAYS


def drawdown(equity):
    """Percentage below the running peak (0 = at a new high)."""
    return equity / equity.cummax() - 1


def portfolio_vol(weights, cov):
    """Annualised volatility of a portfolio given weights and covariance."""
    w = weights.reindex(cov.index).fillna(0).values
    return float(np.sqrt(max(w @ cov.values @ w, 0)))


def risk_contributions(weights, cov):
    """Share of total portfolio risk coming from each asset (sums to 1)."""
    w = weights.reindex(cov.index).fillna(0)
    total_var = float(w.values @ cov.values @ w.values)
    if total_var <= 0:
        return w * 0
    marginal = cov.values @ w.values
    return w * marginal / total_var

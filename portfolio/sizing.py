"""
portfolio/sizing.py - turn signals (direction) into weights (size), then
apply the risk rules.

Weight = fraction of capital. +0.20 means 20% of capital long; -0.10 means
10% short. Whatever isn't invested sits in cash.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

import config


@dataclass
class SizingParams:
    method: str = "vol_target"          # "vol_target" or "equal"
    target_vol: float = config.TARGET_VOL
    max_weight: float = config.MAX_WEIGHT
    max_gross: float = config.MAX_GROSS
    allow_short: bool = config.ALLOW_SHORT


def apply_caps(weights, p):
    """Long-only clip, per-asset cap, then scale down to the gross exposure cap."""
    w = np.asarray(weights, dtype=float).copy()
    if not p.allow_short:
        w = np.clip(w, 0, None)
    w = np.clip(w, -p.max_weight, p.max_weight)
    gross = np.abs(w).sum()
    if gross > p.max_gross > 0:
        w *= p.max_gross / gross
    return w


def target_weights_array(signal, vol, cov, p):
    """
    Weights for ONE rebalance date, using plain numpy arrays (fast - the
    backtest calls this ~1,000 times).

    signal : array, -1..+1 per asset (NaN = no data, not tradeable)
    vol    : array, annualised volatility estimate per asset
    cov    : 2-D array, annualised covariance matrix (unused for "equal")
    """
    s = np.nan_to_num(np.asarray(signal, dtype=float))
    if not p.allow_short:
        s = np.clip(s, 0, None)        # long/flat: negative signal -> cash

    if p.method == "fixed":              # signal already holds the weights
        return np.nan_to_num(np.asarray(signal, dtype=float))

    if p.method == "equal":
        n = np.isfinite(np.asarray(signal, dtype=float)).sum()
        return apply_caps(s / n if n else s * 0, p)

    # Volatility targeting: each asset sized inversely to its volatility...
    v = np.asarray(vol, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        raw = np.where((v > 0) & np.isfinite(v), s / v, 0.0)
    if not np.abs(raw).sum():
        return raw

    # ...then the whole book is scaled so PORTFOLIO volatility hits the target.
    # This accounts for correlations, which per-asset sizing ignores.
    c = np.nan_to_num(np.asarray(cov, dtype=float))
    port_vol = float(np.sqrt(max(raw @ c @ raw, 0)))
    if port_vol <= 0:
        return raw * 0
    return apply_caps(raw * (p.target_vol / port_vol), p)


def target_weights(signal, vol, cov, p):
    """Same as target_weights_array, but takes and returns labelled pandas Series."""
    assets = signal.index
    c = cov.reindex(index=assets, columns=assets).values if cov is not None else None
    w = target_weights_array(signal.values, vol.reindex(assets).values, c, p)
    return pd.Series(w, index=assets)


def shares_to_trade(target_w, prices_now, capital, current_shares=None):
    """
    Convert target weights into whole-share orders for a real account.

    Returns a table with target value, target shares, and the order needed
    versus what you currently hold.
    """
    px = prices_now.reindex(target_w.index)
    target_value = target_w * capital
    target_shares = (target_value / px).round().fillna(0).astype(int)
    held = (current_shares.reindex(target_w.index).fillna(0).astype(int)
            if current_shares is not None else target_shares * 0)
    order = target_shares - held
    return pd.DataFrame({
        "Weight": target_w,
        "Price": px,
        "Target value": target_value,
        "Target shares": target_shares,
        "Currently held": held,
        "Order (shares)": order,
        "Action": np.where(order > 0, "BUY", np.where(order < 0, "SELL", "—")),
    })

"""
ui/portfolio_tools.py - calculations shared by the portfolio pages
(Make my portfolio, Saved portfolios, Groups), cached so clicks stay fast.
"""

import copy

import numpy as np
import pandas as pd
import streamlit as st

from analytics import metrics
from backtest.engine import BacktestParams, run_backtest
from portfolio.optimise import METHODS, fixed_weight_signal, optimise
from portfolio.sizing import SizingParams
from strategies import momentum
from ui.common import money, params_to_dict


def _lookbacks(s):
    return tuple(s.params.signal_kwargs.get("lookbacks", (21, 63, 252)))


@st.cache_data(show_spinner="Finding the optimal mix…", max_entries=64)
def cached_optimise(prices, method, sizing_dict, lookbacks, halflife):
    return optimise(prices, method, SizingParams(**sizing_dict), lookbacks, halflife)


def run_optimiser(s, prices, method):
    sizing = copy.deepcopy(s.params.sizing)
    sizing.method = "vol_target"
    return cached_optimise(prices, method, params_to_dict(sizing), _lookbacks(s), s.params.vol_halflife)


@st.cache_data(show_spinner="Backtesting…", max_entries=64)
def _fixed_backtest(prices, weights_items, cost_bps):
    params = BacktestParams(sizing=SizingParams(method="fixed"), rebalance="ME", cost_bps=cost_bps,
                            trade_buffer=0.0, dd_trigger=None)
    return run_backtest(prices, fixed_weight_signal(dict(weights_items)), params).returns


@st.cache_data(show_spinner="Backtesting the signal strategy…", max_entries=32)
def _signal_backtest(prices, params_dict):
    d = dict(params_dict)
    d["sizing"] = SizingParams(**d["sizing"])
    return run_backtest(prices, momentum.combined, BacktestParams(**d)).returns


def fixed_returns(prices, weights, cost_bps=5):
    """Daily returns of holding these weights, rebalanced monthly."""
    items = tuple(sorted((k, float(v)) for k, v in weights.items() if abs(v) > 1e-9))
    if not items:
        return pd.Series(0.0, index=prices.index[1:])
    return _fixed_backtest(prices, items, cost_bps)


def signal_returns(s, prices):
    """Daily returns of running the combined-signal strategy on these assets."""
    p = copy.deepcopy(s.params)
    p.sizing.method = "vol_target"
    p.signal_kwargs = {"lookbacks": _lookbacks(s)}
    return _signal_backtest(prices, params_to_dict(p))


def optimal_returns(s, prices, result):
    if result.method == "signals":
        return signal_returns(s, prices)
    return fixed_returns(prices, result.weights.to_dict(), s.params.cost_bps)


def stats(r):
    if r is None or len(r.dropna()) < 60:
        return {}
    return metrics.summary(r.dropna())


def trades_table(current_amounts, result, capital, prices_now):
    """Per-asset comparison of what you hold now and what the optimiser suggests."""
    assets = list(dict.fromkeys(list(current_amounts) + list(result.weights.index)))
    cur = pd.Series(current_amounts, dtype=float).reindex(assets).fillna(0.0)
    opt_w = result.weights.reindex(assets).fillna(0.0)
    opt_amt = opt_w * capital
    px = prices_now.reindex(assets)
    change = opt_amt - cur
    shares = (change / px).replace([np.inf, -np.inf], np.nan)
    combined = result.signals["Combined"].reindex(assets) if "Combined" in result.signals else np.nan
    table = pd.DataFrame({
        "Signal": combined,
        "Now": cur,
        "Now %": cur / capital if capital else 0.0,
        "Optimal %": opt_w,
        "Optimal": opt_amt,
        "Change": change,
        "Shares to trade": shares,
        "Price": px,
    }, index=pd.Index(assets, name="Asset"))
    table["Action"] = np.where(change > 0.5, "Buy", np.where(change < -0.5, "Sell", "Hold"))
    return table


def style_trades(table, ccy=None):
    def colour(v):
        return "color:#16a34a;font-weight:600" if v == "Buy" else (
            "color:#dc2626;font-weight:600" if v == "Sell" else "color:#6b7280")

    def sig(v):
        if v != v:
            return ""
        return "color:#16a34a" if v > 0.05 else ("color:#dc2626" if v < -0.05 else "color:#6b7280")

    return (table.style
            .format({"Signal": "{:+.2f}", "Now": lambda v: money(v, ccy=ccy), "Now %": "{:.1%}",
                     "Optimal %": "{:.1%}", "Optimal": lambda v: money(v, ccy=ccy),
                     "Change": lambda v: money(v, signed=True, ccy=ccy), "Shares to trade": "{:+,.2f}",
                     "Price": "{:,.2f}"}, na_rep="–")
            .map(colour, subset=["Action"]).map(sig, subset=["Signal"]))


def signal_word(v):
    if v != v:
        return "No data"
    if v >= 0.5:
        return "Strong up"
    if v > 0.05:
        return "Up"
    if v <= -0.5:
        return "Strong down"
    if v < -0.05:
        return "Down"
    return "Neutral"


__all__ = ["METHODS", "run_optimiser", "fixed_returns", "optimal_returns", "stats", "trades_table",
           "style_trades", "signal_word"]

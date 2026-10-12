"""
backtest/engine.py - the simulator.

Walks forward through history one day at a time:
  1. Apply today's returns to yesterday's holdings (positions drift).
  2. If today is a rebalance date, compute new target weights using ONLY
     data up to today's close, trade towards them, and pay costs.
Trades placed at today's close earn tomorrow's return - no look-ahead.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

import config
from analytics.returns import get_returns
from analytics.risk import ewma_vol
from portfolio.sizing import SizingParams, target_weights, target_weights_array


@dataclass
class BacktestParams:
    signal_kwargs: dict = field(default_factory=dict)
    sizing: SizingParams = field(default_factory=SizingParams)
    rebalance: str = config.REBALANCE
    cost_bps: float = config.COST_BPS
    trade_buffer: float = config.TRADE_BUFFER
    vol_halflife: int = config.VOL_HALFLIFE
    cov_window: int = config.COV_WINDOW
    dd_trigger: float | None = config.DD_TRIGGER     # None disables the rule
    dd_scale: float = config.DD_SCALE
    risk_free: float = config.RISK_FREE


@dataclass
class BacktestResult:
    returns: pd.Series          # daily portfolio returns
    equity: pd.Series           # growth of 1
    weights: pd.DataFrame       # end-of-day weights (after drift and trades)
    targets: pd.DataFrame       # target weights on each rebalance date
    trades: pd.DataFrame        # weight change per asset on each rebalance date
    turnover: pd.Series         # sum |trades| per day
    costs: pd.Series            # cost paid per day (as a return)
    gross: pd.Series            # sum |weights| per day
    signals: pd.DataFrame       # full signal table
    asset_pnl: pd.DataFrame     # each asset's daily contribution to return


def rebalance_dates(index, freq):
    """Last trading day of each period (e.g. each week or month)."""
    if freq == "D":
        return pd.DatetimeIndex(index)
    s = pd.Series(index, index=index)
    return pd.DatetimeIndex(s.resample(freq).last().dropna().values)


def run_backtest(prices, signal_fn, params=None, start=None):
    """
    Simulate a strategy.

    prices    : DataFrame of prices (dates x assets)
    signal_fn : function(prices, **kwargs) -> signal DataFrame
    start     : optional first date to begin trading (data before it is
                still used as history for signals and volatility)
    """
    p = params or BacktestParams()
    prices = prices.sort_index().ffill()          # carry last price over gaps
    rets = get_returns(prices).fillna(0.0)
    signals = signal_fn(prices, **p.signal_kwargs).reindex(rets.index)
    vols = ewma_vol(rets, p.vol_halflife)

    # first tradeable day: every signal input available for at least one asset
    first_ok = signals.dropna(how="all").index.min()
    if pd.isna(first_ok):
        raise ValueError("Not enough history to compute any signal. Use an earlier start date.")
    vol_ok = vols.dropna(how="all").index.min()
    first_ok = max(first_ok, vol_ok)
    if start is not None:
        first_ok = max(first_ok, pd.Timestamp(start))

    dates = rets.index
    is_rb = dates.isin(rebalance_dates(dates[dates >= first_ok], p.rebalance))
    is_rb[dates.get_loc(dates[dates >= first_ok][0])] = True   # trade on day one too

    assets = list(prices.columns)
    k = len(assets)
    R = rets.values
    S = signals.values
    V = vols.values
    rf_d = p.risk_free / config.TRADING_DAYS

    h = np.zeros(k)        # weights at previous close
    cash = 1.0
    equity, peak = 1.0, 1.0

    out_ret, out_w, out_turn, out_cost, out_pnl = [], [], [], [], []
    tgt_rows, trade_rows = {}, {}
    i0 = dates.get_loc(dates[dates >= first_ok][0])

    for i in range(i0, len(dates)):
        # 1) drift positions with today's returns
        pnl = h * R[i]
        port_r = pnl.sum() + cash * rf_d
        grow = 1 + port_r
        h = h * (1 + R[i]) / grow if grow != 0 else h * 0
        cash = cash * (1 + rf_d) / grow if grow != 0 else 0
        turnover, cost = 0.0, 0.0

        # 2) rebalance at today's close
        if is_rb[i]:
            d = dates[i]
            cov = None
            if p.sizing.method == "vol_target":
                window = R[max(0, i - p.cov_window + 1): i + 1]
                cov = np.cov(window, rowvar=False).reshape(k, k) * config.TRADING_DAYS
            tgt = target_weights_array(S[i], V[i], cov, p.sizing)

            dd = equity * grow / peak - 1
            if p.dd_trigger and dd <= -p.dd_trigger:
                tgt *= p.dd_scale

            delta = tgt - h
            delta[np.abs(delta) < p.trade_buffer] = 0.0    # skip tiny trades
            turnover = np.abs(delta).sum()
            cost = turnover * p.cost_bps / 1e4
            h = h + delta
            cash = 1.0 - h.sum()
            tgt_rows[d] = pd.Series(tgt, index=assets)
            trade_rows[d] = pd.Series(delta, index=assets)

        r_net = port_r - cost
        equity *= 1 + r_net
        peak = max(peak, equity)
        out_ret.append(r_net)
        out_w.append(h.copy())
        out_turn.append(turnover)
        out_cost.append(cost)
        out_pnl.append(pnl)

    idx = dates[i0:]
    returns = pd.Series(out_ret, index=idx, name="Strategy")
    weights = pd.DataFrame(out_w, index=idx, columns=assets)
    # first day has no return earned (we only just traded) - fine, it's 0
    return BacktestResult(
        returns=returns,
        equity=(1 + returns).cumprod(),
        weights=weights,
        targets=pd.DataFrame(tgt_rows).T,
        trades=pd.DataFrame(trade_rows).T,
        turnover=pd.Series(out_turn, index=idx),
        costs=pd.Series(out_cost, index=idx),
        gross=weights.abs().sum(axis=1),
        signals=signals,
        asset_pnl=pd.DataFrame(out_pnl, index=idx, columns=assets),
    )


def current_targets(prices, signal_fn, params=None):
    """
    Target weights if you rebalanced at the latest close - the 'live' signal
    for the competition. Returns (signal, volatility, weights) Series.
    """
    p = params or BacktestParams()
    prices = prices.sort_index().ffill()
    rets = get_returns(prices).fillna(0.0)
    sig = signal_fn(prices, **p.signal_kwargs).iloc[-1]
    vol = ewma_vol(rets, p.vol_halflife).iloc[-1]
    cov = rets.tail(p.cov_window).cov() * config.TRADING_DAYS
    w = target_weights(sig, vol, cov, p.sizing)
    return sig, vol, w, cov

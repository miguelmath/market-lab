"""
Tests for the core maths. Run from the market_lab folder with:  pytest -q

Each test checks one thing you could verify by hand.
"""

import numpy as np
import pandas as pd
import pytest

from analytics import metrics, montecarlo as mc
from analytics.returns import get_returns
from backtest.engine import BacktestParams, run_backtest
from data.fetch import synthetic_prices
from portfolio.sizing import SizingParams, apply_caps, target_weights_array, shares_to_trade
from strategies import momentum


def toy():
    return pd.DataFrame({"A": [100, 102, 101, 105], "B": [50, 50, 55, 54]},
                        index=pd.bdate_range("2024-01-01", periods=4), dtype=float)


def test_simple_and_log_returns():
    r = get_returns(toy())
    assert r["A"].iloc[0] == pytest.approx(0.02)
    lr = get_returns(toy(), "log")
    assert lr["A"].iloc[0] == pytest.approx(np.log(1.02))
    with pytest.raises(ValueError):
        get_returns(toy(), "weird")


def test_tsmom_signal_has_no_lookahead():
    px = synthetic_prices(["X", "Y"], "2015-01-01", "2020-01-01")
    full = momentum.tsmom(px, (21, 63))
    cut = momentum.tsmom(px.iloc[:800], (21, 63))
    # changing the FUTURE must not change today's signal
    pd.testing.assert_frame_equal(full.iloc[:800], cut)


def test_caps_and_long_only():
    p = SizingParams(max_weight=0.25, max_gross=1.0, allow_short=False)
    w = apply_caps(np.array([0.6, -0.4, 0.3, 0.3, 0.3]), p)
    assert w.min() >= 0 and w.max() <= 0.25 + 1e-12
    assert np.abs(w).sum() <= 1.0 + 1e-12


def test_vol_target_hits_target_when_uncapped():
    p = SizingParams(target_vol=0.10, max_weight=10, max_gross=10, allow_short=True)
    vol = np.array([0.15, 0.30])
    cov = np.diag(vol ** 2)
    w = target_weights_array(np.array([1.0, -1.0]), vol, cov, p)
    assert np.sqrt(w @ cov @ w) == pytest.approx(0.10)
    # equal risk: weight x vol is the same size for both assets
    assert abs(w[0] * vol[0]) == pytest.approx(abs(w[1] * vol[1]))


def test_engine_matches_hand_calculation():
    """100% long one asset, no costs: strategy return must equal the asset's return."""
    px = synthetic_prices(["A"], "2018-01-01", "2020-01-01")
    params = BacktestParams(sizing=SizingParams(method="equal", max_weight=1, max_gross=1),
                            cost_bps=0, trade_buffer=0, dd_trigger=None, rebalance="ME")
    res = run_backtest(px, momentum.always_long, params)
    asset = get_returns(px)["A"].reindex(res.returns.index)
    # first day: we only bought at the close, so no return yet
    np.testing.assert_allclose(res.returns.iloc[1:], asset.iloc[1:], atol=1e-12)


def test_costs_reduce_returns():
    px = synthetic_prices(["A", "B", "C"], "2012-01-01", "2020-01-01")
    base = dict(signal_kwargs={"lookbacks": (21, 63)}, dd_trigger=None)
    free = run_backtest(px, momentum.tsmom, BacktestParams(cost_bps=0, **base))
    paid = run_backtest(px, momentum.tsmom, BacktestParams(cost_bps=20, **base))
    assert paid.equity.iloc[-1] < free.equity.iloc[-1]
    assert paid.costs.sum() > 0


def test_metrics_on_known_series():
    r = pd.Series([0.01] * 252, index=pd.bdate_range("2020-01-01", periods=252))
    assert metrics.ann_return(r) == pytest.approx(1.01 ** 252 - 1)
    assert metrics.max_drawdown(r) == 0


def test_monte_carlo_shapes():
    r = pd.Series(np.random.default_rng(0).normal(0, 0.01, 1000))
    sims = mc.block_bootstrap(r, horizon=21, n_sims=300, block=5)
    assert sims.shape == (21, 300)
    assert mc.paths(sims).shape == (22, 300)
    stats = mc.outcome_stats(mc.paths(sims)[-1] - 1)
    assert 0 <= stats["Probability of loss"] <= 1


def test_orders():
    w = pd.Series({"A": 0.5, "B": -0.25})
    px = pd.Series({"A": 100.0, "B": 50.0})
    o = shares_to_trade(w, px, 10_000, pd.Series({"A": 20, "B": 0}))
    assert o.loc["A", "Order (shares)"] == 30
    assert o.loc["B", "Order (shares)"] == -50


def test_portfolio_report_contains_every_section():
    import datetime as dt
    from reports.portfolio_report import METRIC_HELP, build_report, render_html
    px = synthetic_prices(["SPY", "TLT", "GLD"], "2012-01-01", "2020-01-01")
    last = px.iloc[-1]
    holdings = [{"ticker": t, "amount": a, "shares": a / last[t], "price": last[t]}
                for t, a in {"SPY": 5000, "TLT": 3000, "GLD": -1000}.items()]
    p = {"name": "Mix", "note": "", "holdings": holdings, "cash": 3000, "start_value": 10000,
         "created_at": dt.datetime(2020, 1, 1), "updated_at": dt.datetime(2020, 1, 1)}
    rep = build_report(p, px, px["SPY"], "SPY", BacktestParams(), "Synthetic")
    assert abs(rep["value"] - 10000) < 1e-6          # valued at the prices it was saved at
    page = render_html(rep, embed_plotly=False)
    for section in ["Summary", "Holdings", "Risk today", "Signals", "Optimal weights", "Historical performance",
                    "Robustness", "Monte Carlo", "Glossary"]:
        assert section in page
    for metric in ["Sharpe", "Max drawdown", "VaR 95%"]:
        assert METRIC_HELP[metric][:30] in page


def test_currency_conversion_handles_pence_and_fx():
    from data import fx
    idx = pd.bdate_range("2024-01-01", periods=3)
    prices = pd.DataFrame({"VUSA.L": [8000.0, 8100.0, 8200.0],     # pence
                           "SPY": [400.0, 404.0, 408.0],             # dollars
                           "EXS1.DE": [150.0, 150.0, 150.0]}, index=idx)
    ccys = {"VUSA.L": "GBp", "SPY": "USD", "EXS1.DE": "EUR"}
    rates = pd.DataFrame({"USD": [0.80, 0.80, 0.75], "EUR": [0.86, 0.86, 0.86]}, index=idx)  # into GBP
    out = fx.convert(prices, ccys, "GBP", rates)
    assert out["VUSA.L"].iloc[0] == pytest.approx(80.0)            # 8000p = £80
    assert out["SPY"].iloc[2] == pytest.approx(408 * 0.75)         # dollar moves change the £ value
    assert out["EXS1.DE"].iloc[0] == pytest.approx(150 * 0.86)
    assert fx.guess_currency("7203.T") == "JPY" and fx.guess_currency("AAPL") == "USD"
    assert fx.guess_currency("VWRL.L") == "GBp" and fx.major("GBp") == ("GBP", 100)


# ---------------------------------------------------------------- price freshness
def test_yahoo_end_includes_today_and_past_end_day():
    from data.fetch import yahoo_end
    today = pd.Timestamp.today().normalize()
    assert yahoo_end(None) is None
    assert yahoo_end(today) is None                       # today -> up to the latest trade
    assert yahoo_end(today + pd.Timedelta(days=3)) is None
    assert yahoo_end("2024-03-01") == "2024-03-02"         # Yahoo's end is exclusive


def test_get_prices_asks_yahoo_for_latest_and_cache_expires(monkeypatch, tmp_path):
    import yfinance as yf
    from data import cache, fetch
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)
    calls = []

    def fake(tickers, start=None, end=None, **kw):
        calls.append(end)
        idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=30)
        cols = pd.MultiIndex.from_product([["Close"], tickers])
        return pd.DataFrame(np.tile(np.linspace(100, 110, 30)[:, None], (1, len(tickers))), index=idx, columns=cols)

    monkeypatch.setattr(yf, "download", fake)
    px = fetch.get_prices(["SPY", "GLD"], "2024-01-01", pd.Timestamp.today().date())
    assert calls == [None]
    assert px.index[-1] == pd.Timestamp.today().normalize()
    fetch.get_prices(["SPY", "GLD"], "2024-01-01", None)    # served from the 15-minute cache
    assert len(calls) == 1
    # an old cache file is ignored
    import os, time
    for f in tmp_path.glob("*.csv"):
        os.utime(f, (time.time() - 3600, time.time() - 3600))
    fetch.get_prices(["SPY", "GLD"], "2024-01-01", None)
    assert len(calls) == 2


def test_fix_unit_glitches_repairs_pence_pound_spikes():
    from data.fetch import fix_unit_glitches
    idx = pd.bdate_range("2024-01-01", periods=40)
    s = pd.Series(np.linspace(7500, 7700, 40), index=idx)   # pence
    bad = s.copy()
    bad.iloc[20] = bad.iloc[20] / 100                       # one day reported in pounds
    bad.iloc[30] = bad.iloc[30] * 100
    fixed = fix_unit_glitches(bad.to_frame("VUSA.L"))["VUSA.L"]
    assert np.allclose(fixed, s)
    # genuine moves are left alone
    real = pd.Series(np.r_[np.full(20, 100.0), np.full(20, 140.0)], index=idx).to_frame("X")
    assert fix_unit_glitches(real).equals(real)


def test_currency_lookup_falls_back_to_second_endpoint(monkeypatch):
    import yfinance as yf
    from data import fx

    class T:
        def __init__(self, t):
            self.t = t

        @property
        def fast_info(self):
            raise RuntimeError("rate limited")

        def get_history_metadata(self):
            return {"currency": "USD"}

    monkeypatch.setattr(yf, "Ticker", T)
    # CSPX.L trades in dollars in London; the suffix guess (pence) would be 100x wrong
    assert fx.lookup_currencies(["CSPX.L"]) == {"CSPX.L": "USD"}

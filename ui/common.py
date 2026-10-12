"""
ui/common.py - the sidebar (data + strategy settings) and cached helpers
shared by every page.
"""

import io
from dataclasses import asdict, dataclass

import pandas as pd
import streamlit as st

import config
from backtest.engine import BacktestParams, run_backtest
from data import fetch
from portfolio.sizing import SizingParams
from strategies.registry import STRATEGIES

REBAL_OPTIONS = {"Weekly (Friday)": "W-FRI", "Monthly": "ME", "Daily": "D"}


@dataclass
class Settings:
    source: str
    tickers: list
    start: str
    end: str | None
    benchmark: str
    prices: pd.DataFrame          # strategy universe only
    bench: pd.Series | None       # benchmark price series
    strategy: str
    params: BacktestParams
    trade_start: str | None       # first date to begin trading in backtests


# ---------------------------------------------------------------------------
# Cached data loading / backtesting (Streamlit re-runs the script on every
# click, so caching stops us re-downloading or re-simulating each time)
# ---------------------------------------------------------------------------

@st.cache_data(show_spinner="Downloading prices…", ttl=3600)
def load_prices(source, tickers, start, end, csv_bytes=None):
    if source == "Yahoo Finance":
        return fetch.get_prices(list(tickers), start, end)
    if source == "Upload CSV":
        df = fetch.load_csv(io.BytesIO(csv_bytes))
        return df.loc[start:end] if end else df.loc[start:]
    return fetch.synthetic_prices(list(tickers), start, end)


def params_to_dict(p):
    return asdict(p)


def params_from_dict(d):
    d = dict(d)
    d["sizing"] = SizingParams(**d["sizing"])
    return BacktestParams(**d)


@st.cache_data(show_spinner="Running backtest…", max_entries=64)
def cached_backtest(prices, strategy, params_dict, start=None):
    signal_fn = STRATEGIES[strategy]["signal"]
    return run_backtest(prices, signal_fn, params_from_dict(params_dict), start=start)


def run(s, strategy=None, params=None, prices=None):
    """Convenience wrapper used by the pages."""
    return cached_backtest(prices if prices is not None else s.prices,
                           strategy or s.strategy,
                           params_to_dict(params or s.params),
                           s.trade_start)


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

def sidebar():
    sb = st.sidebar
    sb.header("Data")
    source = sb.selectbox("Source", ["Yahoo Finance", "Synthetic demo (offline)", "Upload CSV"],
                          help="Synthetic data is randomly generated - use it only to try the app offline.")
    csv_bytes = None
    if source == "Upload CSV":
        up = sb.file_uploader("CSV: first column dates, one column per ticker", type="csv")
        if up is None:
            st.info("Upload a CSV of prices in the sidebar to continue.")
            st.stop()
        csv_bytes = up.getvalue()

    preset = sb.selectbox("Universe", list(config.PRESETS) + ["Custom"])
    default = ", ".join(config.PRESETS.get(preset, config.TICKERS))
    raw = sb.text_area("Tickers (comma separated)", default, height=80,
                       disabled=(preset != "Custom" and source != "Upload CSV"))
    tickers = [t.strip().upper() for t in raw.split(",") if t.strip()]
    benchmark = sb.text_input("Benchmark", config.BENCHMARK).strip().upper()

    c1, c2 = sb.columns(2)
    start = c1.date_input("Start", pd.Timestamp(config.START_DATE), min_value=pd.Timestamp("1990-01-01"))
    end = c2.date_input("End", pd.Timestamp.today())
    start, end = str(start), str(end)

    to_load = tuple(dict.fromkeys(tickers + ([benchmark] if benchmark else [])))
    if source == "Upload CSV":
        to_load = ()
    try:
        allpx = load_prices(source, to_load, start, end, csv_bytes)
    except Exception as e:  # show the problem instead of a stack trace
        st.error(f"Could not load data: {e}\n\nYahoo Finance sometimes limits requests. Wait a minute and refresh the page, or pick 'Synthetic demo' as the source to explore the app meanwhile.")
        st.stop()

    if source == "Upload CSV":
        tickers = [c for c in allpx.columns if c != benchmark]
    missing = [t for t in tickers if t not in allpx.columns]
    if missing:
        sb.warning(f"No data for: {', '.join(missing)}")
    tickers = [t for t in tickers if t in allpx.columns]
    if not tickers:
        st.error("None of the tickers returned data.")
        st.stop()
    prices = allpx[tickers]
    bench = allpx[benchmark] if benchmark in allpx.columns else None

    # ---------------- strategy ----------------
    sb.header("Strategy")
    strategy = sb.selectbox("Strategy", list(STRATEGIES))
    spec = STRATEGIES[strategy]
    sig_kwargs = {}

    with sb.expander("Signal", expanded=False):
        name = spec["signal"].__name__
        if name == "tsmom":
            lbs = st.multiselect("Lookbacks (trading days)", [5, 10, 21, 42, 63, 126, 189, 252],
                                 default=config.LOOKBACKS)
            sig_kwargs = {"lookbacks": tuple(sorted(lbs)) or (252,),
                          "skip": st.number_input("Skip most recent days", 0, 63, config.SKIP_DAYS)}
        elif name == "xsmom":
            sig_kwargs = {"lookback": st.number_input("Lookback (days)", 21, 504, 252),
                          "skip": st.number_input("Skip most recent days", 0, 63, 21),
                          "top_frac": st.slider("Fraction long / short", 0.1, 0.5, 1 / 3)}
        elif name == "sma_trend":
            sig_kwargs = {"fast": st.number_input("Fast average (days)", 5, 200, 50),
                          "slow": st.number_input("Slow average (days)", 20, 400, 200)}
        else:
            st.caption("This strategy has no signal parameters.")

    with sb.expander("Sizing & risk", expanded=False):
        target_vol = st.slider("Target portfolio volatility", 0.02, 0.30, config.TARGET_VOL, 0.01,
                               format="%.2f", disabled=spec["sizing"] != "vol_target")
        max_w = st.slider("Max weight per asset", 0.05, 1.0, config.MAX_WEIGHT, 0.05)
        max_g = st.slider("Max gross exposure (1.0 = no leverage)", 0.5, 3.0, config.MAX_GROSS, 0.1)
        allow_short = st.toggle("Allow shorting", config.ALLOW_SHORT,
                                help="Off = long/flat: a negative signal means cash.")
        dd_on = st.toggle("Drawdown rule", True)
        dd_trig = st.slider("Halve positions when drawdown exceeds", 0.02, 0.30, config.DD_TRIGGER, 0.01,
                            disabled=not dd_on)
        vol_hl = st.number_input("Volatility half-life (days)", 5, 120, config.VOL_HALFLIFE)

    with sb.expander("Execution", expanded=False):
        rebal = st.selectbox("Rebalance", list(REBAL_OPTIONS))
        cost = st.number_input("Cost per trade (bps)", 0.0, 100.0, float(config.COST_BPS), 1.0)
        buffer = st.slider("No-trade buffer", 0.0, 0.10, config.TRADE_BUFFER, 0.005, format="%.3f")
        rf = st.number_input("Cash rate (annual)", 0.0, 0.10, config.RISK_FREE, 0.005, format="%.3f")
        trade_start = st.date_input("Begin trading on (optional)", value=None,
                                    help="Earlier data is still used as history for signals.")

    params = BacktestParams(
        signal_kwargs=sig_kwargs,
        sizing=SizingParams(method=spec["sizing"], target_vol=target_vol, max_weight=max_w,
                            max_gross=max_g, allow_short=allow_short),
        rebalance=REBAL_OPTIONS[rebal], cost_bps=cost, trade_buffer=buffer,
        vol_halflife=int(vol_hl), dd_trigger=dd_trig if dd_on else None, risk_free=rf,
    )
    if source.startswith("Synthetic"):
        sb.caption("⚠️ Synthetic demo data - results are meaningless for real decisions.")

    return Settings(source, tickers, start, end, benchmark, prices, bench, strategy, params,
                    str(trade_start) if trade_start else None)


def rulebook_text(s):
    """Plain-English summary of the current rules - paste into your pitch."""
    p = s.params
    sz = p.sizing
    rb = {v: k for k, v in REBAL_OPTIONS.items()}[p.rebalance]
    lines = [
        f"**Strategy:** {s.strategy}",
        f"**Universe:** {', '.join(s.tickers)}",
        f"**Signal:** {STRATEGIES[s.strategy]['description']}",
    ]
    if p.signal_kwargs:
        lines.append("**Signal parameters:** " + ", ".join(f"{k} = {v}" for k, v in p.signal_kwargs.items()))
    if sz.method == "vol_target":
        lines.append(f"**Sizing:** inverse-volatility weights (EWMA half-life {p.vol_halflife} days), "
                     f"scaled so forecast portfolio volatility = {sz.target_vol:.0%} using a "
                     f"{p.cov_window}-day covariance matrix.")
    else:
        lines.append("**Sizing:** equal capital per asset.")
    lines += [
        f"**Limits:** max {sz.max_weight:.0%} per asset; max gross exposure {sz.max_gross:.0%}; "
        f"shorting {'allowed' if sz.allow_short else 'not allowed (negative signal = cash)'}.",
        f"**Drawdown rule:** " + (f"halve all positions while the portfolio is more than "
                                  f"{p.dd_trigger:.0%} below its peak." if p.dd_trigger else "none."),
        f"**Rebalancing:** {rb.lower()}, at the close, using only data up to that close; "
        f"trades smaller than {p.trade_buffer:.1%} of capital are skipped.",
        f"**Costs assumed:** {p.cost_bps:g} bps per unit of turnover.",
    ]
    return "\n\n".join(lines)

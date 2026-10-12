"""
ui/common.py - shared pieces used by every page: the sidebar settings,
cached data loading and backtesting, the database connection, the signed-in
user, and small layout helpers so every page looks consistent.
"""

import io
import os
from dataclasses import asdict

import pandas as pd
import streamlit as st

import config
from backtest.engine import BacktestParams, run_backtest
from data import fetch
from portfolio.sizing import SizingParams
from store.db import Store, database_url
from strategies.registry import STRATEGIES

REBAL_OPTIONS = {"Weekly (Friday)": "W-FRI", "Monthly": "ME", "Daily": "D"}
CUR = "$"   # US-listed ETFs are priced in dollars

DATA_ERROR = ("Yahoo Finance sometimes limits requests. Wait a minute and refresh the page, "
              "or choose **Synthetic demo** under Settings → Data to explore the app meanwhile.")


# ---------------------------------------------------------------------------
# Cached data loading / backtesting. Streamlit re-runs the script on every
# click, so caching stops us re-downloading or re-simulating each time.
# ---------------------------------------------------------------------------

@st.cache_data(show_spinner="Downloading prices…", ttl=3600)
def load_prices(source, tickers, start, end, csv_bytes=None):
    if source == "Yahoo Finance":
        return fetch.get_prices(list(tickers), start, end)
    if source == "Upload CSV":
        df = fetch.load_csv(io.BytesIO(csv_bytes))
        df = df.loc[start:end] if end else df.loc[start:]
        return df[[t for t in tickers if t in df.columns]] if tickers else df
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
    """Backtest helper used by the research pages."""
    return cached_backtest(prices if prices is not None else s.prices,
                           strategy or s.strategy,
                           params_to_dict(params or s.params),
                           s.trade_start)


# ---------------------------------------------------------------------------
# Database and accounts
# ---------------------------------------------------------------------------

@st.cache_resource(show_spinner=False)
def get_store():
    url = database_url()
    try:
        return Store(url)
    except Exception as e:
        if url:
            st.error(f"Could not connect to the database: {e}")
        return Store(None)


def current_user():
    return st.session_state.get("user")


def require_user(action="do this"):
    """Show a sign-in prompt and stop the page if nobody is signed in."""
    user = current_user()
    if user is None:
        with st.container(border=True):
            st.markdown(f"**Sign in to {action}.**")
            st.caption("Accounts keep your saved portfolios and groups, even after the app restarts.")
            st.page_link("views/account.py", label="Sign in or create an account", icon=":material/login:")
        st.stop()
    return user


# ---------------------------------------------------------------------------
# Layout helpers
# ---------------------------------------------------------------------------

def page_header(title, subtitle=None):
    st.title(title)
    if subtitle:
        st.caption(subtitle)


def money(x, signed=False):
    if x is None or x != x:
        return "–"
    sign = "+" if signed and x > 0 else ("-" if x < 0 else "")
    return f"{sign}{CUR}{abs(x):,.0f}"


def section(title, caption=None):
    st.subheader(title)
    if caption:
        st.caption(caption)


# ---------------------------------------------------------------------------
# Settings (sidebar). Prices are only downloaded when a page actually needs them.
# ---------------------------------------------------------------------------

class Settings:
    def __init__(self, source, requested, start, end, benchmark, strategy, params, trade_start, csv_bytes):
        self.source, self.requested, self.start, self.end = source, requested, start, end
        self.benchmark, self.strategy, self.params = benchmark, strategy, params
        self.trade_start, self.csv_bytes = trade_start, csv_bytes
        self._loaded = None

    def _load(self):
        if self._loaded is not None:
            return self._loaded
        if self.source == "Upload CSV" and self.csv_bytes is None:
            st.info("Upload a CSV of prices under **Settings → Data** in the sidebar to continue.")
            st.stop()
        to_load = tuple(dict.fromkeys(self.requested + ([self.benchmark] if self.benchmark else [])))
        if self.source == "Upload CSV":
            to_load = ()
        try:
            allpx = load_prices(self.source, to_load, self.start, self.end, self.csv_bytes)
        except Exception as e:
            st.error(f"Could not load data: {e}\n\n{DATA_ERROR}")
            st.stop()
        tickers = ([c for c in allpx.columns if c != self.benchmark] if self.source == "Upload CSV"
                   else [t for t in self.requested if t in allpx.columns])
        missing = [t for t in self.requested if t not in allpx.columns]
        if missing and self.source != "Upload CSV":
            st.warning(f"No data for: {', '.join(missing)}")
        if not tickers:
            st.error("None of the tickers returned data.")
            st.stop()
        bench = allpx[self.benchmark] if self.benchmark in allpx.columns else None
        self._loaded = (allpx[tickers], bench, tickers)
        return self._loaded

    @property
    def prices(self):
        return self._load()[0]

    @property
    def bench(self):
        return self._load()[1]

    @property
    def tickers(self):
        return self._load()[2]

    def prices_for(self, tickers):
        """Prices for any list of tickers (used by the portfolio pages)."""
        tickers = tuple(dict.fromkeys(t.strip().upper() for t in tickers if t and t.strip()))
        if not tickers:
            return pd.DataFrame()
        if self.source == "Upload CSV" and self.csv_bytes is None:
            st.info("Upload a CSV of prices under **Settings → Data** in the sidebar to continue.")
            st.stop()
        try:
            px = load_prices(self.source, tickers, self.start, self.end, self.csv_bytes)
        except Exception as e:
            st.error(f"Could not load prices: {e}\n\n{DATA_ERROR}")
            st.stop()
        return px[[t for t in tickers if t in px.columns]]


def all_known_tickers():
    seen = dict.fromkeys(config.TICKERS)
    for lst in config.PRESETS.values():
        seen.update(dict.fromkeys(lst))
    return list(seen)


def sidebar():
    sb = st.sidebar

    # ---- account status -------------------------------------------------
    user = current_user()
    with sb.container(border=True):
        if user:
            st.markdown(f":material/account_circle: Signed in as **{user['username']}**")
            if st.button("Sign out", key="sb_signout", width="stretch"):
                st.session_state.pop("user", None)
                st.rerun()
        else:
            st.markdown(":material/account_circle: Not signed in")
            st.page_link("views/account.py", label="Sign in / create account", icon=":material/login:")

    sb.markdown("#### Settings")
    sb.caption("Used by every page. Defaults come from your rulebook in config.py.")

    # ---- data -----------------------------------------------------------
    csv_bytes = None
    with sb.expander("Data", icon=":material/database:"):
        source = st.selectbox("Price source", ["Yahoo Finance", "Synthetic demo (offline)", "Upload CSV"], key="src",
                              index=1 if os.environ.get("MARKET_LAB_OFFLINE") else 0,
                              help="Synthetic data is randomly generated: use it only to try the app offline.")
        if source == "Upload CSV":
            up = st.file_uploader("CSV: first column dates, one column per ticker", type="csv")
            csv_bytes = up.getvalue() if up is not None else None
        preset = st.selectbox("Research universe", list(config.PRESETS) + ["Custom"],
                              help="The instruments used on the Research and Live signals pages.")
        default = ", ".join(config.PRESETS.get(preset, config.TICKERS))
        raw = st.text_area("Tickers (comma separated)", default, height=80,
                           disabled=(preset != "Custom" and source != "Upload CSV"))
        benchmark = st.text_input("Benchmark", config.BENCHMARK).strip().upper()
        c1, c2 = st.columns(2)
        start = c1.date_input("History from", pd.Timestamp(config.START_DATE), min_value=pd.Timestamp("1990-01-01"))
        end = c2.date_input("To", pd.Timestamp.today())
    requested = [t.strip().upper() for t in raw.split(",") if t.strip()]

    # ---- strategy -------------------------------------------------------
    with sb.expander("Strategy & signals", icon=":material/insights:"):
        strategy = st.selectbox("Strategy", list(STRATEGIES), key="strategy")
        spec = STRATEGIES[strategy]
        name = spec["signal"].__name__
        sig_kwargs = {}
        if name in ("tsmom", "combined"):
            lbs = st.multiselect("Momentum lookbacks (trading days)", [5, 10, 21, 42, 63, 126, 189, 252],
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
            st.caption("This strategy has no signal settings.")

    with sb.expander("Risk & sizing", icon=":material/shield:"):
        target_vol = st.slider("Target portfolio volatility", 0.02, 0.30, config.TARGET_VOL, 0.01, format="%.2f")
        max_w = st.slider("Max weight per asset", 0.05, 1.0, config.MAX_WEIGHT, 0.05)
        max_g = st.slider("Max total exposure (1.0 = no leverage)", 0.5, 3.0, config.MAX_GROSS, 0.1)
        allow_short = st.toggle("Allow shorting", config.ALLOW_SHORT,
                                help="Off = long/flat: a negative signal means cash.")
        dd_on = st.toggle("Drawdown rule", True)
        dd_trig = st.slider("Halve positions when drawdown exceeds", 0.02, 0.30, config.DD_TRIGGER, 0.01,
                            disabled=not dd_on)
        vol_hl = st.number_input("Volatility half-life (days)", 5, 120, config.VOL_HALFLIFE)

    with sb.expander("Execution", icon=":material/swap_horiz:"):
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
        sb.warning("Synthetic demo data: results are meaningless for real decisions.", icon=":material/science:")

    return Settings(source, requested, str(start), str(end), benchmark, strategy, params,
                    str(trade_start) if trade_start else None, csv_bytes)


def settings():
    """The current sidebar settings (set by app.py before each page runs)."""
    return st.session_state["_settings"]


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
        "**Drawdown rule:** " + (f"halve all positions while the portfolio is more than "
                                 f"{p.dd_trigger:.0%} below its peak." if p.dd_trigger else "none."),
        f"**Rebalancing:** {rb.lower()}, at the close, using only data up to that close; "
        f"trades smaller than {p.trade_buffer:.1%} of capital are skipped.",
        f"**Costs assumed:** {p.cost_bps:g} bps per unit of turnover.",
    ]
    return "\n\n".join(lines)

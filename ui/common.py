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
from data import fetch, fx
from portfolio.optimise import fixed_weight_signal
from portfolio.sizing import SizingParams
from store.db import Store, database_url
from strategies.registry import STRATEGIES

REBAL_OPTIONS = {"Weekly (Friday)": "W-FRI", "Monthly": "ME", "Daily": "D"}


def base_currency():
    """The currency everything is shown in (sidebar → Currency)."""
    return st.session_state.get("base_ccy", config.BASE_CURRENCY)


def cur_symbol(ccy=None):
    return fx.symbol(ccy or base_currency())

# Extra "strategy" offered when a portfolio is the research subject: just hold its weights.
HELD = "My portfolio, as held"
HELD_SPEC = {"signal": None, "sizing": "fixed",
             "description": "Hold the portfolio's own weights, rebalanced back to them on schedule. "
                            "No signals: this tests the portfolio exactly as you built it."}

DATA_ERROR = ("Yahoo Finance sometimes limits requests. Wait a minute and refresh the page, "
              "or choose **Synthetic demo** under Settings → Data to explore the app meanwhile.")


# ---------------------------------------------------------------------------
# Cached data loading / backtesting. Streamlit re-runs the script on every
# click, so caching stops us re-downloading or re-simulating each time.
# ---------------------------------------------------------------------------

@st.cache_data(show_spinner=False, ttl=24 * 3600)
def ticker_currencies(tickers):
    """Trading currency of each ticker, e.g. {'VUSA.L': 'GBp', 'SPY': 'USD'}."""
    return fx.lookup_currencies(list(tickers))


PRICE_TTL = 15 * 60          # prices are re-downloaded at least every 15 minutes


@st.cache_data(show_spinner="Downloading prices…", ttl=PRICE_TTL)
def load_prices(source, tickers, start, end, csv_bytes=None, base="USD"):
    """Prices converted into the base currency (Yahoo source); other sources are used as given."""
    if source == "Yahoo Finance":
        px = fetch.get_prices(list(tickers), start, end)
        ccys = ticker_currencies(tuple(px.columns))
        converted, _ = fx.to_base(px, base, start, end, currencies=ccys)
        # different exchanges have different holidays: carry each asset's last price over its own
        # market's closed days (never before its first price, never more than a week)
        converted = converted.dropna(how="all").ffill(limit=5)
        converted.attrs["loaded_at"] = pd.Timestamp.now(tz="Europe/London")
        return converted
    if source == "Upload CSV":
        df = fetch.load_csv(io.BytesIO(csv_bytes))
        df = df.loc[start:end] if end else df.loc[start:]
        return df[[t for t in tickers if t in df.columns]] if tickers else df
    return fetch.synthetic_prices(list(tickers), start, end)


@st.cache_data(show_spinner=False, ttl=PRICE_TTL)
def local_quotes(tickers):
    """Latest price of each ticker in its own currency (pence shown as pounds), with its date."""
    q = fetch.latest_quotes(list(tickers))
    if not len(q):
        return q
    ccys = ticker_currencies(tuple(q.index))
    out = []
    for tk, row in q.iterrows():
        major_ccy, div = fx.major(ccys.get(tk, "USD"))
        out.append({"Asset": tk, "Local price": row["Price"] / div, "Currency": major_ccy, "As of": row["As of"]})
    return pd.DataFrame(out).set_index("Asset")


def local_price_text(quotes, ticker):
    if quotes is None or ticker not in getattr(quotes, "index", []):
        return "–"
    r = quotes.loc[ticker]
    return f"{fx.symbol(r['Currency'])}{r['Local price']:,.2f}"


def refresh_prices():
    """Throw away every cached price and exchange rate so the next load is fresh from Yahoo."""
    from data import cache
    for fn in (load_prices, latest_rate, local_quotes):
        fn.clear()
    cache.clear()


def params_to_dict(p):
    return asdict(p)


def params_from_dict(d):
    d = dict(d)
    d["sizing"] = SizingParams(**d["sizing"])
    return BacktestParams(**d)


def signal_for(strategy, weights_items=None):
    """The signal function behind a strategy name (HELD = fixed portfolio weights)."""
    if strategy == HELD:
        return fixed_weight_signal(dict(weights_items or ()))
    return STRATEGIES[strategy]["signal"]


def spec_for(strategy):
    return HELD_SPEC if strategy == HELD else STRATEGIES[strategy]


@st.cache_data(show_spinner="Running backtest…", max_entries=64)
def cached_backtest(prices, strategy, params_dict, start=None, weights_items=None):
    signal_fn = signal_for(strategy, weights_items)
    return run_backtest(prices, signal_fn, params_from_dict(params_dict), start=start)


def run(s, strategy=None, params=None, prices=None):
    """Backtest helper used by the research pages."""
    strategy = strategy or s.strategy
    return cached_backtest(prices if prices is not None else s.prices,
                           strategy,
                           params_to_dict(params or s.params),
                           s.trade_start,
                           s.weights_items if strategy == HELD else None)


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


def money(x, signed=False, ccy=None):
    if x is None or x != x:
        return "–"
    if abs(x) < 0.5:                 # avoid "-$0" from rounding noise
        x = 0.0
    sign = "+" if signed and x > 0 else ("-" if x < 0 else "")
    return f"{sign}{cur_symbol(ccy)}{abs(x):,.0f}"


@st.cache_data(show_spinner=False, ttl=PRICE_TTL)
def latest_rate(ccy, base, source):
    """How many units of `base` one unit of `ccy` buys today (1.0 offline)."""
    if ccy == base or source != "Yahoo Finance":
        return 1.0
    try:
        start = str((pd.Timestamp.today() - pd.Timedelta(days=14)).date())
        return float(fx.download_rates({ccy}, base, start)[ccy].dropna().iloc[-1])
    except Exception:
        return float("nan")


def section(title, caption=None):
    st.subheader(title)
    if caption:
        st.caption(caption)


# ---------------------------------------------------------------------------
# Settings (sidebar). Prices are only downloaded when a page actually needs them.
# ---------------------------------------------------------------------------

class Settings:
    def __init__(self, source, requested, start, end, benchmark, strategy, params, trade_start, csv_bytes,
                 subject_label="Research universe", weights=None, base="USD"):
        self.source, self.requested, self.start, self.end = source, requested, start, end
        self.benchmark, self.strategy, self.params = benchmark, strategy, params
        self.trade_start, self.csv_bytes = trade_start, csv_bytes
        self.subject_label = subject_label
        self.weights = weights            # dict ticker -> weight when a portfolio is the subject
        self.base = base                  # currency all prices are converted into
        self._loaded = None

    @property
    def weights_items(self):
        if not self.weights:
            return None
        return tuple(sorted((t, float(w)) for t, w in self.weights.items() if t in self.tickers))

    @property
    def signal_fn(self):
        return signal_for(self.strategy, self.weights_items)

    @property
    def description(self):
        return spec_for(self.strategy)["description"]

    @property
    def label(self):
        """Short name for the thing being tested, used in chart legends."""
        return "Your portfolio" if self.strategy == HELD else "Strategy"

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
            allpx = load_prices(self.source, to_load, self.start, self.end, self.csv_bytes, self.base)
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

    def prices_for(self, tickers, base=None):
        """Prices for any list of tickers in `base` currency (default: the sidebar's)."""
        tickers = tuple(dict.fromkeys(t.strip().upper() for t in tickers if t and t.strip()))
        if not tickers:
            return pd.DataFrame()
        if self.source == "Upload CSV" and self.csv_bytes is None:
            st.info("Upload a CSV of prices under **Settings → Data** in the sidebar to continue.")
            st.stop()
        try:
            px = load_prices(self.source, tickers, self.start, self.end, self.csv_bytes, base or self.base)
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

    # ---- research subject ---------------------------------------------
    subject_label, weights = "Research universe", None
    options = {"universe": "Research universe"}
    builder = st.session_state.get("builder")
    if builder and builder.get("tickers"):
        options["builder"] = (f"Draft · {builder['name']}" if builder.get("name") else "Draft (Make my portfolio)")
    saved = {}
    if user:
        try:
            saved = {f"saved:{p['id']}": p for p in get_store().list_portfolios(user["id"])}
        except Exception:
            saved = {}
        options.update({k: p["name"] for k, p in saved.items()})
    if "subject_next" in st.session_state:          # set by "Analyse in Research" buttons
        st.session_state["subject"] = st.session_state.pop("subject_next")
    if st.session_state.get("subject") not in options:
        st.session_state["subject"] = "universe"
    with sb.container(border=True):
        subject = st.selectbox("Research subject", list(options), format_func=options.get, key="subject",
                               help="What the Research and Live signals pages analyse: the research "
                                    "universe, or the assets and weights of one of your portfolios.")
        if subject == "builder":
            amounts = {t: float(builder["amounts"].get(t, 0.0)) for t in builder["tickers"]}
            total = sum(amounts.values()) + float(builder.get("cash", 0.0))
            weights = {t: a / total for t, a in amounts.items() if total and a}
            subject_label = options["builder"]
        elif subject in saved:
            p = saved[subject]
            total = sum(h["amount"] for h in p["holdings"]) + p["cash"]
            weights = {h["ticker"]: h["amount"] / total for h in p["holdings"] if total and h["amount"]}
            subject_label = p["name"]
        if subject != "universe" and not weights:
            st.caption("This portfolio has no amounts yet, so the research universe is used instead.")
            weights = None
        elif weights:
            st.caption(", ".join(f"{t} {w:.0%}" for t, w in weights.items()))

    sb.markdown("#### Settings")
    sb.caption("Used by every page. Defaults come from your rulebook in config.py.")

    # ---- currency -------------------------------------------------------
    if "base_ccy_next" in st.session_state:             # set when opening a saved portfolio
        st.session_state["base_ccy"] = st.session_state.pop("base_ccy_next")
    st.session_state.setdefault("base_ccy", config.BASE_CURRENCY)
    base = sb.selectbox("Currency", list(fx.CURRENCIES), key="base_ccy",
                        format_func=lambda c: f"{c} ({fx.symbol(c).strip()})",
                        help="Every price, amount and return is converted into this currency, so foreign "
                             "assets include the effect of exchange-rate moves.")
    rc1, rc2 = sb.columns([1, 1], vertical_alignment="center")
    if rc1.button("Refresh prices", icon=":material/refresh:", key="refresh_prices", width="stretch",
                  help="Prices update by themselves every 15 minutes. Click to fetch the latest right now."):
        refresh_prices()
        st.toast("Prices refreshed from Yahoo Finance.", icon=":material/check_circle:")
    rc2.caption("Auto-updates every 15 min")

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
                              help="The instruments used on the Research and Live signals pages "
                                   "when the Research subject is the research universe.")
        default = ", ".join(config.PRESETS.get(preset, config.TICKERS))
        raw = st.text_area("Tickers (comma separated)", default, height=80,
                           disabled=(preset != "Custom" and source != "Upload CSV"))
        benchmark = st.text_input("Benchmark", config.BENCHMARK).strip().upper()
        c1, c2 = st.columns(2)
        start = c1.date_input("History from", pd.Timestamp(config.START_DATE), min_value=pd.Timestamp("1990-01-01"))
        today = pd.Timestamp.today().date()
        st.session_state.setdefault("_end_default", today)
        end = c2.date_input("To", today, help="Leave as today to always use the latest prices.")
        # left at its default (even if the tab was opened yesterday) -> always the latest prices
        if end == st.session_state["_end_default"] or end >= today:
            end = None
    requested = [t.strip().upper() for t in raw.split(",") if t.strip()]
    if weights:
        requested = list(weights)

    # ---- strategy -------------------------------------------------------
    with sb.expander("Strategy & signals", icon=":material/insights:"):
        choices = ([HELD] if weights else []) + list(STRATEGIES)
        if st.session_state.get("strategy") not in choices:
            st.session_state["strategy"] = choices[0]
        strategy = st.selectbox("Strategy", choices, key="strategy",
                                help="With a portfolio as the subject, choose 'My portfolio, as held' to test "
                                     "your own weights, or a strategy to run it on the same assets.")
        spec = spec_for(strategy)
        name = spec["signal"].__name__ if spec["signal"] else "fixed_weights"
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
        elif name == "fixed_weights":
            st.caption("Holds your portfolio's weights. Rebalancing and costs come from Execution.")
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
        vol_halflife=int(vol_hl), dd_trigger=dd_trig if (dd_on and strategy != HELD) else None, risk_free=rf,
    )
    if source.startswith("Synthetic"):
        sb.warning("Synthetic demo data: results are meaningless for real decisions.", icon=":material/science:")

    return Settings(source, requested, str(start), (str(end) if end else None), benchmark, strategy, params,
                    str(trade_start) if trade_start else None, csv_bytes, subject_label, weights, base)


def subject_note(s):
    """One line under each research page title saying what is being analysed."""
    if s.weights:
        mix = ", ".join(f"{t} {w:.0%}" for t, w in s.weights.items())
        st.caption(f":material/pie_chart: Analysing **{s.subject_label}** ({mix}) with "
                   f"**{s.strategy}**. Change this under Research subject in the sidebar.")
    else:
        st.caption(f":material/public: Analysing the research universe with **{s.strategy}**. "
                   "To test one of your portfolios, pick it under Research subject in the sidebar.")


def analyse_button(subject_key, label="Test in Research tools", key=None):
    """Button that makes a portfolio the research subject and opens the Backtest page."""
    if st.button(label, icon=":material/science:", key=key or f"analyse_{subject_key}"):
        st.session_state["subject_next"] = subject_key
        st.session_state.pop("strategy", None)
        st.switch_page("views/backtest.py")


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
        f"**Signal:** {s.description}",
    ]
    if p.signal_kwargs:
        lines.append("**Signal parameters:** " + ", ".join(f"{k} = {v}" for k, v in p.signal_kwargs.items()))
    if s.strategy == HELD:
        lines.append("**Weights:** " + ", ".join(f"{t} {w:.1%}" for t, w in s.weights.items()))
    elif sz.method == "vol_target":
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

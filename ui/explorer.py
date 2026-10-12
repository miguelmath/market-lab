"""ui/explorer.py - research any instrument: prices, trends, risk, correlations, profile."""

import numpy as np
import pandas as pd
import streamlit as st

from analytics import metrics
from analytics.returns import get_returns, normalise
from analytics.risk import drawdown, ewma_vol
from data import fetch
from reports import plots
from ui.common import subject_note


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def _info(ticker):
    return fetch.get_info(ticker)


def snapshot_table(prices):
    """One row per asset: trailing returns, risk, and current trend."""
    rets = get_returns(prices)
    last = prices.ffill().iloc[-1]
    rows = {}
    for t in prices.columns:
        p = prices[t].dropna()
        r = rets[t].dropna()

        def trail(n):
            return p.iloc[-1] / p.iloc[-n - 1] - 1 if len(p) > n else np.nan

        sma200 = p.rolling(200).mean().iloc[-1] if len(p) >= 200 else np.nan
        rows[t] = {
            "Last": last[t],
            "1M": trail(21), "3M": trail(63), "6M": trail(126), "12M": trail(252),
            "Vol (EWMA)": ewma_vol(r).iloc[-1] if len(r) > 60 else np.nan,
            "Sharpe (full)": metrics.sharpe(r),
            "Max DD": drawdown(p).min(),
            "Below peak": p.iloc[-1] / p.max() - 1,
            "Trend": "▲ Up" if p.iloc[-1] > sma200 else ("▼ Down" if sma200 == sma200 else "–"),
        }
    return pd.DataFrame(rows).T


def page(s):
    st.title("Market explorer")
    st.caption("Recent performance, trend and risk for every instrument being analysed.")
    subject_note(s)
    prices = s.prices.copy()
    if s.bench is not None and s.benchmark not in prices:
        prices[s.benchmark] = s.bench

    st.subheader("Snapshot")
    snap = snapshot_table(prices)
    if s.weights:
        snap.insert(0, "Weight", pd.Series(s.weights).reindex(snap.index))
    pct = ["1M", "3M", "6M", "12M", "Vol (EWMA)", "Max DD", "Below peak"] + (["Weight"] if s.weights else [])
    st.dataframe(
        snap.style.format({**{c: "{:.1%}" for c in pct}, "Last": "{:,.2f}", "Sharpe (full)": "{:.2f}"})
        .map(lambda v: "color:#16a34a" if isinstance(v, float) and v > 0 else
             ("color:#dc2626" if isinstance(v, float) and v < 0 else ""), subset=["1M", "3M", "6M", "12M"]),
        width="stretch")

    tab1, tab2, tab3, tab4 = st.tabs(["Single instrument", "Compare", "Correlation", "Risk"])

    with tab1:
        c1, c2 = st.columns([1, 3])
        ticker = c1.selectbox("Instrument", list(prices.columns))
        window = c1.radio("Window", ["1Y", "3Y", "5Y", "10Y", "All"], index=2, horizontal=True)
        days = {"1Y": 252, "3Y": 756, "5Y": 1260, "10Y": 2520, "All": None}[window]
        p = prices[ticker].dropna()
        shown = p.iloc[-days:] if days else p
        c2.plotly_chart(plots.price_chart(shown, ticker), width="stretch")

        r = get_returns(shown.to_frame())[ticker]
        m = metrics.summary(r)
        k = st.columns(5)
        k[0].metric("Return (window, ann.)", f"{m['CAGR']:.1%}")
        k[1].metric("Volatility", f"{m['Volatility']:.1%}")
        k[2].metric("Sharpe", f"{m['Sharpe']:.2f}")
        k[3].metric("Max drawdown", f"{m['Max drawdown']:.1%}")
        k[4].metric("% up months", f"{m['% positive months']:.0%}")

        if s.source == "Yahoo Finance":
            with st.expander("Profile & fundamentals", expanded=True):
                info = _info(ticker)
                summary = info.pop("_summary", "")
                if info:
                    def fmt(k, v):
                        if isinstance(v, (int, float)):
                            if k in ("Market cap", "Total assets"):
                                return f"{v / 1e9:,.1f} bn"
                            if k in ("Dividend yield", "Expense ratio"):
                                return f"{v:.2f}%" if v > 1 else f"{v:.2%}"
                            return f"{v:,.2f}"
                        return str(v)
                    cols = st.columns(3)
                    for i, (k_, v) in enumerate(info.items()):
                        cols[i % 3].markdown(f"**{k_}:** {fmt(k_, v)}")
                else:
                    st.caption("No profile data returned by Yahoo for this instrument.")
                if summary:
                    st.caption(summary)

        st.markdown("**Monthly returns**")
        st.plotly_chart(plots.monthly_heatmap(metrics.monthly_table(get_returns(p.to_frame())[ticker]).tail(15)),
                        width="stretch")

    with tab2:
        pick = st.multiselect("Instruments", list(prices.columns), default=list(prices.columns)[:5])
        since = st.date_input("Since", prices.index[-252 * 3] if len(prices) > 756 else prices.index[0])
        if pick:
            sub = prices.loc[str(since):, pick].dropna(how="all")
            st.plotly_chart(plots.line_chart(normalise(sub), "Rebased to 100"), width="stretch")

    with tab3:
        lb = st.radio("Window", ["3M", "1Y", "3Y", "All"], index=1, horizontal=True, key="corr_w")
        n = {"3M": 63, "1Y": 252, "3Y": 756, "All": None}[lb]
        rets = get_returns(prices)
        rets = rets.iloc[-n:] if n else rets
        st.plotly_chart(plots.heatmap(rets.corr(), "Correlation of daily returns"), width="stretch")
        st.caption("Low or negative correlations between assets are where diversification - "
                   "and most of a cross-asset strategy's quality - comes from.")

    with tab4:
        rets = get_returns(prices)
        st.plotly_chart(plots.line_chart(ewma_vol(rets).iloc[-252 * 5:], "EWMA volatility (annualised)",
                                         pct_y=True), width="stretch")
        dd = drawdown(prices.ffill()).iloc[-252 * 5:]
        st.plotly_chart(plots.line_chart(dd, "Drawdown from peak", pct_y=True), width="stretch")

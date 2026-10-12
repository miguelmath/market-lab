"""ui/montecarlo_page.py - what range of outcomes should we expect over the competition?"""

import pandas as pd
import streamlit as st

from analytics import montecarlo as mc
from analytics.returns import get_returns
from reports import plots
from ui.common import run, subject_note


def page(s):
    st.title("Monte Carlo")
    st.caption("Simulates thousands of possible futures from the strategy's historical daily returns. "
               "Use it to set expectations - and to show judges you know one month is mostly noise.")
    subject_note(s)

    c1, c2, c3, c4 = st.columns(4)
    source = c1.selectbox("Returns to simulate", [f"{s.label} (backtest)"] +
                          [f"Buy & hold {t}" for t in s.prices.columns])
    horizon = c2.number_input("Horizon (trading days)", 5, 756, 21,
                              help="21 trading days ≈ one month (the competition).")
    n_sims = c3.select_slider("Simulations", [1000, 2000, 5000, 10000, 20000], 5000)
    method = c4.selectbox("Method", ["Block bootstrap", "Normal"])
    c5, c6, c7 = st.columns(3)
    block = c5.number_input("Block length (days)", 1, 63, 5, disabled=method != "Block bootstrap")
    capital = c6.number_input(f"Starting capital ({s.base})", 1_000.0, 1e9, 100_000.0, 1_000.0)
    hist = c7.selectbox("History used", ["All", "Last 10 years", "Last 5 years", "Last 2 years"])

    if source.endswith("(backtest)"):
        r = run(s).returns
    else:
        t = source.replace("Buy & hold ", "")
        r = get_returns(s.prices[[t]]).iloc[:, 0].dropna()
    years = {"All": None, "Last 10 years": 10, "Last 5 years": 5, "Last 2 years": 2}[hist]
    if years:
        r = r[r.index >= r.index[-1] - pd.DateOffset(years=years)]

    if method == "Block bootstrap":
        sims = mc.block_bootstrap(r, horizon, n_sims, block, seed=1)
    else:
        sims = mc.normal_sims(r, horizon, n_sims, seed=1)
    p = mc.paths(sims, capital)
    final = p[-1] / capital - 1
    stats = mc.outcome_stats(final)

    k = st.columns(3)
    k2 = st.columns(3)
    k[0].metric("Median outcome", f"{stats['Median return']:+.2%}")
    k[1].metric("Probability of loss", f"{stats['Probability of loss']:.0%}")
    k[2].metric("VaR 95%", f"{stats['VaR 95%']:.2%}", help="Loss exceeded in only 5% of simulations.")
    k2[0].metric("CVaR 95%", f"{stats['CVaR 95%']:.2%}", help="Average loss in the worst 5% of simulations.")
    k2[1].metric("Bad case (5th percentile)", f"{stats['5th percentile']:+.1%}")
    k2[2].metric("Good case (95th percentile)", f"{stats['95th percentile']:+.1%}")

    st.plotly_chart(plots.fan_chart(p, f"{n_sims:,} simulated paths of {capital:,.0f}"), width="stretch")
    st.plotly_chart(plots.histogram(final, f"Distribution of total return after {horizon} days", marker=0),
                    width="stretch")

    st.dataframe(pd.Series(stats, name="Value").to_frame().style.format("{:+.2%}"), width="stretch")
    st.info(f"Interpretation: even if the future resembles the past, there is a "
            f"{stats['Probability of loss']:.0%} chance of losing money over {horizon} trading days. "
            "Judge the competition result against this range, not against zero.")

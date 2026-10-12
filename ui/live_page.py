"""
ui/live_page.py - the competition cockpit: today's signals, target weights,
the exact orders to place, and a decision journal.
"""

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

from analytics.risk import risk_contributions
from backtest.engine import current_targets
from portfolio.sizing import shares_to_trade
from reports import plots
from strategies.registry import STRATEGIES

JOURNAL = Path(__file__).resolve().parent.parent / "journal.csv"
JOURNAL_COLS = ["Date", "Type", "Decision", "Reasoning", "Expectation", "Outcome / review"]


def load_journal():
    if JOURNAL.exists():
        return pd.read_csv(JOURNAL, dtype=str).fillna("")
    return pd.DataFrame(columns=JOURNAL_COLS)


def page(s):
    st.title("Live signals")
    last_date = s.prices.dropna(how="all").index[-1]
    st.caption(f"Based on closing prices up to **{last_date:%A %d %B %Y}**. "
               "Rebalance on your fixed day only - consistency is what the judges assess.")

    signal_fn = STRATEGIES[s.strategy]["signal"]
    sig, vol, w, cov = current_targets(s.prices, signal_fn, s.params)

    prices = s.prices.ffill()
    table = pd.DataFrame({"Signal": sig, "Volatility": vol, "Target weight": w})
    if signal_fn.__name__ == "tsmom":
        for lb in s.params.signal_kwargs.get("lookbacks", ()):
            table[f"{lb}d return"] = prices.iloc[-1] / prices.iloc[-1 - lb] - 1
    table["Risk share"] = risk_contributions(w, cov)

    gross, net = w.abs().sum(), w.sum()
    port_vol = float(np.sqrt(max(w.values @ cov.reindex(index=w.index, columns=w.index).values @ w.values, 0)))
    k = st.columns(4)
    k[0].metric("Gross exposure", f"{gross:.0%}")
    k[1].metric("Net exposure", f"{net:+.0%}")
    k[2].metric("Forecast volatility", f"{port_vol:.1%}")
    k[3].metric("Positions", f"{(w.abs() > 1e-4).sum()} of {len(w)}")
    if port_vol < s.params.sizing.target_vol * 0.9:
        st.caption(f"Forecast volatility is below the {s.params.sizing.target_vol:.0%} target because a "
                   "weight or gross-exposure cap is binding.")

    c1, c2 = st.columns([3, 2])
    pct = [c for c in table.columns if c != "Signal"]
    c1.dataframe(table.style.format({**{c: "{:.1%}" for c in pct}, "Signal": "{:+.2f}"}),
                 width="stretch", height=38 * len(table) + 40)
    c2.plotly_chart(plots.bar_weights(w), width="stretch")

    st.subheader("Orders")
    c1, c2 = st.columns([1, 3])
    capital = c1.number_input("Account value", 1_000.0, 1e9, 100_000.0, 1_000.0)
    c1.caption("Enter what you currently hold; the orders column shows what to trade.")
    if "holdings" not in st.session_state or set(st.session_state["holdings"].index) != set(w.index):
        st.session_state["holdings"] = pd.DataFrame({"Shares held": 0}, index=w.index)
    held = c1.data_editor(st.session_state["holdings"], key="holdings_editor", width="stretch")
    orders = shares_to_trade(w, prices.iloc[-1], capital, held["Shares held"])
    c2.dataframe(orders.style.format({"Weight": "{:+.1%}", "Price": "{:,.2f}",
                                      "Target value": "{:,.0f}"}), width="stretch")
    c2.download_button("Download orders (CSV)", orders.to_csv().encode(),
                       f"orders_{last_date:%Y-%m-%d}.csv", "text/csv")

    st.subheader("Decision journal")
    st.caption("Log every rebalance and override: what you did, why, and what you expect.")
    st.warning("On the web version, the journal can reset when the app restarts after a few days "
               "unused. **Click 'Download journal' after every entry** to keep your own copy, and use "
               "'Restore journal' to load it back.", icon="💾")
    with st.expander("Restore journal from a downloaded CSV"):
        up = st.file_uploader("journal.csv", type="csv", key="journal_upload")
        if up is not None and st.button("Replace current journal with this file"):
            restored = pd.read_csv(up, dtype=str).fillna("")
            missing_cols = [c for c in JOURNAL_COLS if c not in restored.columns]
            if missing_cols:
                st.error(f"That file is missing columns: {', '.join(missing_cols)}")
            else:
                restored[JOURNAL_COLS].to_csv(JOURNAL, index=False)
                st.success(f"Restored {len(restored)} entries.")
    with st.form("journal_form", clear_on_submit=True):
        c1, c2 = st.columns([1, 1])
        d = c1.date_input("Date", date.today())
        kind = c2.selectbox("Type", ["Rebalance", "Override", "Observation", "Review"])
        decision = st.text_input("Decision", "Rebalanced to model weights")
        reasoning = st.text_area("Reasoning", height=80)
        expectation = st.text_input("Expectation (what would prove this wrong?)")
        if st.form_submit_button("Add entry"):
            j = load_journal()
            row = pd.DataFrame([[str(d), kind, decision, reasoning, expectation, ""]], columns=JOURNAL_COLS)
            pd.concat([j, row], ignore_index=True).to_csv(JOURNAL, index=False)
            st.success("Saved.")
    j = load_journal()
    if len(j):
        edited = st.data_editor(j.iloc[::-1], width="stretch", hide_index=True, key="journal_editor")
        if st.button("Save journal edits"):
            edited.iloc[::-1].to_csv(JOURNAL, index=False)
            st.success("Journal updated.")
        st.download_button("Download journal (CSV)", j.to_csv(index=False).encode(), "journal.csv", "text/csv")

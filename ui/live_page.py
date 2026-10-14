"""
ui/live_page.py - the competition cockpit: today's signals, target weights,
the exact orders to place, and a decision journal.
"""

from datetime import date

import numpy as np
import pandas as pd
import streamlit as st

from analytics.risk import risk_contributions
from backtest.engine import current_targets
from portfolio.sizing import shares_to_trade
from reports import plots
from ui.common import HELD, current_user, get_store, subject_note

# database field -> column title shown in the app
JOURNAL_COLS = {"entry_date": "Date", "kind": "Type", "decision": "Decision", "reasoning": "Reasoning",
                "expectation": "Expectation", "review": "Outcome / review"}


def page(s):
    st.title("Live signals")
    last_date = s.prices.dropna(how="all").index[-1]
    st.caption(f"Based on closing prices up to **{last_date:%A %d %B %Y}**. "
               "Rebalance on your fixed day only - consistency is what the judges assess.")
    subject_note(s)
    if s.strategy == HELD:
        st.caption("With 'My portfolio, as held' the targets are simply your portfolio's weights, so the "
                   "orders below rebalance your account back to them.")

    signal_fn = s.signal_fn
    sig, vol, w, cov = current_targets(s.prices, signal_fn, s.params)

    prices = s.prices.ffill()
    table = pd.DataFrame({"Signal": sig, "Volatility": vol, "Target weight": w})
    if s.strategy == HELD:
        table = table.drop(columns="Signal")      # the "signal" is just your weight
    if signal_fn.__name__ in ("tsmom", "combined"):
        for lb in s.params.signal_kwargs.get("lookbacks", ()):
            table[f"{lb}d return"] = prices.ffill().iloc[-1] / prices.ffill().iloc[-1 - lb] - 1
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
    fmt = {c: "{:.1%}" for c in pct}
    if "Signal" in table:
        fmt["Signal"] = "{:+.2f}"
    c1.dataframe(table.style.format(fmt),
                 width="stretch", height=38 * len(table) + 40)
    c2.plotly_chart(plots.bar_weights(w), width="stretch")

    st.subheader("Orders")
    c1, c2 = st.columns([1, 3])
    capital = c1.number_input(f"Account value ({s.base})", 1_000.0, 1e9, 100_000.0, 1_000.0)
    c1.caption("Enter what you currently hold; the orders column shows what to trade.")
    if "holdings" not in st.session_state or set(st.session_state["holdings"].index) != set(w.index):
        st.session_state["holdings"] = pd.DataFrame({"Shares held": 0}, index=w.index)
    held = c1.data_editor(st.session_state["holdings"], key="holdings_editor", width="stretch")
    orders = shares_to_trade(w, prices.ffill().iloc[-1], capital, held["Shares held"])
    if s.source == "Yahoo Finance":
        try:
            from ui.common import local_price_text, local_quotes
            q = local_quotes(tuple(orders.index))
            orders.insert(orders.columns.get_loc("Price") + 1, "Own-currency price",
                          [local_price_text(q, t) for t in orders.index])
        except Exception:
            pass
    orders = orders.rename(columns={"Price": f"Price ({s.base})"})
    c2.dataframe(orders.style.format({"Weight": "{:+.1%}", f"Price ({s.base})": "{:,.2f}",
                                      "Target value": "{:,.0f}"}), width="stretch")
    c2.download_button("Download orders (CSV)", orders.to_csv().encode(),
                       f"orders_{last_date:%Y-%m-%d}.csv", "text/csv")

    st.subheader("Decision journal")
    st.caption("Log every rebalance and override: what you did, why, and what you expect. "
               "Saved to your account, so it's kept between sessions.")
    user = current_user()
    if not user:
        st.page_link("views/account.py", label="Sign in to keep a decision journal", icon=":material/login:")
        return
    store = get_store()
    with st.form("journal_form", clear_on_submit=True):
        c1, c2 = st.columns([1, 1])
        d = c1.date_input("Date", date.today())
        kind = c2.selectbox("Type", ["Rebalance", "Override", "Observation", "Review"])
        decision = st.text_input("Decision", "Rebalanced to model weights")
        reasoning = st.text_area("Reasoning", height=80)
        expectation = st.text_input("Expectation (what would prove this wrong?)")
        if st.form_submit_button("Add entry", type="primary"):
            store.add_journal(user["id"], entry_date=str(d), kind=kind, decision=decision,
                              reasoning=reasoning, expectation=expectation)
            st.success("Saved.")
    entries = store.list_journal(user["id"])
    if entries:
        j = pd.DataFrame(entries)[list(JOURNAL_COLS)].rename(columns=JOURNAL_COLS)
        edited = st.data_editor(j, width="stretch", hide_index=True, num_rows="dynamic", key="journal_editor")
        c1, c2 = st.columns([1, 1])
        if c1.button("Save journal edits"):
            back = edited.rename(columns={v: k for k, v in JOURNAL_COLS.items()}).fillna("")
            store.replace_journal(user["id"], back.to_dict("records"))
            st.success("Journal updated.")
            st.rerun()
        c2.download_button("Download journal (CSV)", j.to_csv(index=False).encode(), "journal.csv", "text/csv")

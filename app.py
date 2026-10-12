"""
app.py - the interface. Run it from the market_lab folder with:

    streamlit run app.py

It opens in your browser. The sidebar holds the data and strategy settings;
every page uses them.
"""

import streamlit as st

st.set_page_config(page_title="Market Lab", page_icon="📈", layout="wide")

from ui import backtest_page, explorer, live_page, montecarlo_page, robustness_page  # noqa: E402
from ui.common import sidebar  # noqa: E402

PAGES = {
    "📊 Market explorer": explorer.page,
    "🧪 Backtest": backtest_page.page,
    "🛡️ Robustness": robustness_page.page,
    "🎲 Monte Carlo": montecarlo_page.page,
    "🎯 Live signals": live_page.page,
}

choice = st.sidebar.radio("Page", list(PAGES), label_visibility="collapsed")
st.sidebar.divider()
settings = sidebar()
PAGES[choice](settings)

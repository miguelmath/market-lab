"""
app.py - the interface. Run it from the market_lab folder with:

    streamlit run app.py

Pages live in views/. The sidebar (ui/common.py) holds the account box and
the settings every page uses.
"""

import streamlit as st

st.set_page_config(page_title="Market Lab", page_icon=":material/monitoring:", layout="wide")

from ui.common import sidebar  # noqa: E402

st.markdown("""
<style>
.block-container {padding-top: 4.75rem; padding-bottom: 3rem; max-width: 1280px;}
h1, h2, h3 {overflow-wrap: anywhere; line-height: 1.2 !important;}
[data-testid="stMetricValue"] > div {overflow: hidden; text-overflow: ellipsis;}
h1 {font-weight: 700 !important; letter-spacing: -0.015em;}
h3 {font-weight: 650 !important;}
[data-testid="stMetric"] {background: var(--secondary-background-color); border-radius: 10px;
                          padding: 12px 16px;}
[data-testid="stMetricLabel"] p {font-size: 0.82rem; opacity: 0.8;}
[data-testid="stSidebarNav"] {padding-top: 0.5rem;}
[data-testid="stCaptionContainer"] {max-width: 80ch;}
</style>
""", unsafe_allow_html=True)

pages = {
    "": [
        st.Page("views/home.py", title="Home", icon=":material/home:", default=True),
    ],
    "Portfolios": [
        st.Page("views/make_portfolio.py", title="Make my portfolio", icon=":material/add_chart:"),
        st.Page("views/saved_portfolios.py", title="Saved portfolios", icon=":material/folder_open:"),
        st.Page("views/groups.py", title="Groups", icon=":material/groups:"),
    ],
    "Research": [
        st.Page("views/explorer.py", title="Market explorer", icon=":material/travel_explore:"),
        st.Page("views/backtest.py", title="Backtest", icon=":material/history:"),
        st.Page("views/robustness.py", title="Robustness", icon=":material/verified:"),
        st.Page("views/montecarlo.py", title="Monte Carlo", icon=":material/casino:"),
    ],
    "Trading": [
        st.Page("views/live.py", title="Live signals", icon=":material/bolt:"),
    ],
    "Account": [
        st.Page("views/account.py", title="Account", icon=":material/account_circle:"),
    ],
}

nav = st.navigation(pages)
st.session_state["_settings"] = sidebar()
nav.run()

"""Home: what the app does and where to start."""

import streamlit as st

from ui.common import current_user, get_store, page_header

user = current_user()
page_header("Market Lab",
            "Research markets, build portfolios with the cross-asset momentum strategy, and track them "
            "with your team.")

if user:
    store = get_store()
    ports = store.list_portfolios(user["id"])
    groups = store.list_groups(user["id"])
    k = st.columns(3)
    k[0].metric("Signed in as", user["username"])
    k[1].metric("Saved portfolios", len(ports))
    k[2].metric("Groups", len(groups))

st.markdown("#### Portfolios")
c = st.columns(3)
cards = [
    ("views/make_portfolio.py", "Make my portfolio", ":material/add_chart:",
     "Choose assets and amounts. The app analyses the mix and finds the optimal weights from all its signals."),
    ("views/saved_portfolios.py", "Saved portfolios", ":material/folder_open:",
     "Track your portfolios at live prices and apply the adjustments the app suggests each week."),
    ("views/groups.py", "Groups", ":material/groups:",
     "Share portfolios with your team using a join code and compare returns on a leaderboard."),
]
for col, (path, label, icon, text) in zip(c, cards):
    with col.container(border=True, height="stretch"):
        st.page_link(path, label=f"**{label}**", icon=icon)
        st.caption(text)

st.markdown("#### Research and trading")
c = st.columns(4)
cards = [
    ("views/explorer.py", "Market explorer", ":material/travel_explore:", "Prices, trends, risk and correlations."),
    ("views/backtest.py", "Backtest", ":material/history:", "How the strategy did historically, with costs."),
    ("views/robustness.py", "Robustness", ":material/verified:", "Check the results aren't luck."),
    ("views/live.py", "Live signals", ":material/bolt:", "This week's signals, orders and decision journal."),
]
for col, (path, label, icon, text) in zip(c, cards):
    with col.container(border=True, height="stretch"):
        st.page_link(path, label=f"**{label}**", icon=icon)
        st.caption(text)

with st.expander("How the strategy works, in one minute"):
    st.markdown(
        "- **Signals.** For each asset the app asks: is it trending up or down? It combines three views: "
        "its own 1, 3 and 12-month returns (momentum), whether its 50-day average is above its 200-day "
        "average (trend), and how it ranks against the other assets (relative strength).\n"
        "- **Sizing.** Calmer assets get more money and volatile ones less, so each carries similar risk. "
        "The whole portfolio is then scaled to a target volatility (10% a year by default), which is why "
        "the app sometimes recommends keeping cash.\n"
        "- **Limits.** No asset above 25% of the portfolio by default, and no leverage. Change these in "
        "the sidebar under **Settings → Risk & sizing**.\n"
        "- **Rebalancing.** Check the signals weekly and trade only meaningful changes."
    )

if not user:
    st.page_link("views/account.py", label="Create a free account to save portfolios and join groups",
                 icon=":material/person_add:")

"""Saved portfolios: live value, performance and the app's suggested adjustments."""

import re

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from portfolio.optimise import METHOD_HELP, METHODS
from portfolio.valuation import make_holdings, value_holdings
from reports import plots
from reports.portfolio_report import build_report, render_html
from ui.common import (analyse_button, get_store, money, page_header, params_from_dict, params_to_dict,
                       require_user, settings)
from ui.portfolio_tools import run_optimiser, style_trades, trades_table

s = settings()
store = get_store()


@st.cache_data(show_spinner="Building the report…", max_entries=16)
def make_report(portfolio, prices, bench, bench_name, params_dict, source, owner):
    rep = build_report(portfolio, prices, bench, bench_name, params_from_dict(params_dict), source, owner)
    return render_html(rep, embed_plotly=True)

page_header("Saved portfolios",
            "Your portfolios valued at the latest prices, with the adjustments the app suggests today.")
user = require_user("see your saved portfolios")
ports = store.list_portfolios(user["id"])

if not ports:
    with st.container(border=True):
        st.markdown("**You haven't saved a portfolio yet.**")
        st.page_link("views/make_portfolio.py", label="Make my first portfolio", icon=":material/add_circle:")
    st.stop()

all_tickers = sorted({h["ticker"] for p in ports for h in p["holdings"]})
prices = s.prices_for(all_tickers) if all_tickers else pd.DataFrame()
latest = prices.ffill().iloc[-1] if len(prices) else pd.Series(dtype=float)

rows = []
for p in ports:
    table, value = value_holdings(p["holdings"], p["cash"], latest)
    p["_table"], p["_value"] = table, value
    rows.append({"Portfolio": p["name"], "Assets": len(p["holdings"]), "Started": p["created_at"].date(),
                 "Start value": p["start_value"], "Value now": value,
                 "Return": value / p["start_value"] - 1 if p["start_value"] else 0.0,
                 "Shared": "Yes" if p["shared"] else "No"})
overview = pd.DataFrame(rows)

total_now = overview["Value now"].sum()
total_start = overview["Start value"].sum()
k = st.columns(3)
k[0].metric("Portfolios", len(ports))
k[1].metric("Total value", money(total_now))
k[2].metric("Total gain", money(total_now - total_start, signed=True),
            f"{(total_now / total_start - 1):+.1%}" if total_start else None)

st.dataframe(overview.style.format({"Start value": money, "Value now": money,
                                    "Return": "{:+.1%}"}),
             hide_index=True, width="stretch")

st.divider()
names = {p["id"]: f"{p['name']}  ·  {money(p['_value'])}" for p in ports}
pid = st.selectbox("Open a portfolio", list(names), format_func=names.get, key="saved_pick")
p = next(x for x in ports if x["id"] == pid)
ret = p["_value"] / p["start_value"] - 1 if p["start_value"] else 0.0

with st.container(border=True):
    c1, c2 = st.columns([3, 1], vertical_alignment="center")
    c1.subheader(p["name"])
    c1.caption(f"Started {p['created_at']:%d %b %Y} · last updated {p['updated_at']:%d %b %Y}"
               + (f" · {p['note']}" if p["note"] else ""))
    with c1:
        analyse_button(f"saved:{pid}", key=f"analyse_saved_{pid}")
    c2.metric("Return since start", f"{ret:+.1%}", money(p["_value"] - p["start_value"], signed=True))

    tab_hold, tab_adj, tab_report, tab_manage = st.tabs(["Holdings", "Suggested adjustments", "Report", "Manage"])

    with tab_hold:
        table = p["_table"]
        if len(table):
            c1, c2 = st.columns([3, 2])
            c1.dataframe(table.style.format({
                "Shares": "{:,.3f}", "Price then": "{:,.2f}", "Price now": "{:,.2f}",
                "Invested": money, "Value now": money, "Gain": lambda v: money(v, signed=True),
                "Return": "{:+.1%}", "Weight": "{:.1%}"}), width="stretch")
            alloc = table["Value now"].copy()
            if p["cash"] > 0:
                alloc["Cash"] = p["cash"]
            c2.plotly_chart(plots.donut(alloc), width="stretch")
        st.caption(f"Cash: {money(p['cash'])}. Prices from {latest.name:%d %b %Y}." if len(latest) else "")

    with tab_adj:
        saved_method = p["settings"].get("method", "signals")
        method = st.radio("Method", list(METHODS), format_func=METHODS.get, horizontal=False,
                          index=list(METHODS).index(saved_method) if saved_method in METHODS else 0,
                          key=f"adj_method_{pid}")
        st.caption(METHOD_HELP[method])
        assets = [h["ticker"] for h in p["holdings"] if h["ticker"] in prices.columns]
        if not assets:
            st.info("This portfolio has no assets with price data.")
        else:
            res = run_optimiser(s, prices[assets], method)
            current = {t: float(p["_table"].loc[t, "Value now"]) for t in assets}
            tbl = trades_table(current, res, p["_value"], latest)
            long_amt = float((res.weights.clip(lower=0) * p["_value"]).sum())
            short_amt = float((-res.weights.clip(upper=0) * p["_value"]).sum())
            k = st.columns(4)
            k[0].metric("Invest (long)", money(long_amt))
            k[1].metric("Short positions", money(short_amt))
            k[2].metric("Keep in cash", money(p["_value"] - long_amt))
            k[3].metric("Trades needed", int((tbl["Action"] != "Hold").sum()))
            for n in res.notes:
                st.info(n, icon=":material/info:")
            st.dataframe(style_trades(tbl), width="stretch")
            st.caption("Applying updates this saved portfolio to the optimal amounts at today's prices. "
                       "It doesn't trade for you: place the same orders in your competition platform.")
            if st.button("Apply these adjustments", type="primary", icon=":material/sync:", key=f"apply_{pid}"):
                new_amounts = {t: float(tbl.loc[t, "Optimal"]) for t in tbl.index}
                holdings = make_holdings(new_amounts, latest)
                new_cash = p["_value"] - sum(h["amount"] for h in holdings)
                settings_json = dict(p["settings"], method=method)
                store.save_portfolio(user["id"], p["name"], holdings, new_cash, settings_json, p["note"],
                                     p["shared"], portfolio_id=pid)
                st.success("Portfolio updated to today's optimal weights.", icon=":material/check_circle:")
                st.rerun()

    with tab_report:
        st.caption("Every metric the app calculates for this portfolio on one scrollable page: holdings, risk, "
                   "signals, optimal weights, historical performance, robustness and Monte Carlo, each with a "
                   "plain-English explanation. The download opens in any browser and can be printed to PDF.")
        key = f"report_{pid}"
        if st.button("Build report", type="primary", icon=":material/description:", key=f"build_{pid}"):
            st.session_state[key] = True
        if st.session_state.get(key):
            rep_assets = [h["ticker"] for h in p["holdings"]]
            rep_px = s.prices_for(rep_assets + ([s.benchmark] if s.benchmark else []))
            bench = rep_px[s.benchmark] if s.benchmark in rep_px.columns else None
            portfolio = {k: v for k, v in p.items() if not k.startswith("_")}
            report_html = make_report(portfolio, rep_px[[t for t in rep_assets if t in rep_px.columns]], bench,
                                      s.benchmark, params_to_dict(s.params), s.source, user["username"])
            fname = re.sub(r"[^A-Za-z0-9_-]+", "_", p["name"]).strip("_") or "portfolio"
            c1, c2 = st.columns([1, 3], vertical_alignment="center")
            c1.download_button("Download report", report_html.encode("utf-8"),
                               f"{fname}_report_{pd.Timestamp.today():%Y-%m-%d}.html", "text/html",
                               icon=":material/download:", key=f"dl_{pid}", type="primary")
            c2.caption("Opens in your browser. To make a PDF, open it and use File → Print → Save as PDF.")
            components.html(report_html, height=1100, scrolling=True)

    with tab_manage:
        with st.form(f"edit_{pid}"):
            name = st.text_input("Name", p["name"], max_chars=80)
            note = st.text_input("Note", p["note"])
            shared = st.toggle("Share with my groups", p["shared"])
            if st.form_submit_button("Save changes"):
                store.save_portfolio(user["id"], name, p["holdings"], p["cash"], p["settings"], note, shared,
                                     portfolio_id=pid)
                st.rerun()
        c1, c2 = st.columns(2)
        if c1.button("Edit amounts in Make my portfolio", icon=":material/edit:", key=f"open_{pid}"):
            amounts = {t: float(p["_table"].loc[t, "Value now"]) for t in p["_table"].index}
            st.session_state["builder"] = {"id": pid, "name": p["name"], "note": p["note"], "shared": p["shared"],
                                           "method": p["settings"].get("method", "signals"),
                                           "tickers": list(amounts), "amounts": amounts, "cash": float(p["cash"])}
            for key in ("pf_tickers", "pf_cash", "opt", "pf_method"):
                st.session_state.pop(key, None)
            st.session_state["pf_version"] = st.session_state.get("pf_version", 0) + 1
            st.switch_page("views/make_portfolio.py")
        confirm = c2.checkbox("I want to delete this portfolio", key=f"delchk_{pid}")
        if c2.button("Delete", disabled=not confirm, icon=":material/delete:", key=f"del_{pid}"):
            store.delete_portfolio(pid, user["id"])
            st.rerun()

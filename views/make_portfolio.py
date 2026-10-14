"""Make my portfolio: choose assets and amounts, analyse, optimise, save."""

import pandas as pd
import streamlit as st

import config
from portfolio.optimise import METHOD_HELP, METHODS
from portfolio.valuation import make_holdings
from reports import plots
from ui.common import (all_known_tickers, cur_symbol, ticker_currencies, local_quotes, local_price_text, analyse_button, current_user, get_store, money,
                       page_header, section, settings)
from ui.portfolio_tools import (fixed_returns, optimal_returns, run_optimiser, stats, style_trades,
                                trades_table)

s = settings()
store = get_store()

DEFAULT = {"id": None, "name": "", "note": "", "shared": True, "method": "signals",
           "tickers": ["SPY", "TLT", "GLD", "DBC"],
           "amounts": {"SPY": 4000.0, "TLT": 3000.0, "GLD": 2000.0, "DBC": 1000.0}, "cash": 0.0}
b = st.session_state.setdefault("builder", dict(DEFAULT))

page_header("Make my portfolio",
            "Pick your assets and amounts, see how the mix behaves, let the app find the optimal "
            "weights from all its signals, then save it to your account.")

if b["id"]:
    c1, c2 = st.columns([4, 1], vertical_alignment="center")
    c1.info(f"Editing your saved portfolio **{b['name']}**. Saving will update it.", icon=":material/edit:")
    if c2.button("Start a new one", width="stretch"):
        st.session_state["builder"] = dict(DEFAULT)
        st.session_state.pop("opt", None)
        st.rerun()

if b["id"] and b.get("currency", s.base) != s.base:
    st.warning(f"**{b['name']}** is kept in {b['currency']}, but the app is showing {s.base}. "
               f"Switch to {b['currency']} to edit it, so its amounts and returns stay consistent.",
               icon=":material/currency_exchange:")
    if st.button(f"Switch currency to {b['currency']}", type="primary"):
        st.session_state["base_ccy_next"] = b["currency"]
        st.rerun()
    st.stop()

# ---------------------------------------------------------------- 1. assets
with st.container(border=True):
    section("1 · Choose assets",
            "Pick from the list or type any Yahoo Finance ticker and press Enter: US tickers as they are "
            "(AAPL), other exchanges with their suffix (VWRL.L London, SAP.DE Frankfurt, 7203.T Tokyo).")
    options = list(dict.fromkeys(all_known_tickers() + b["tickers"]))
    tickers = st.multiselect("Assets", options, default=b["tickers"], accept_new_options=True,
                             format_func=lambda t: f"{t} · {config.TICKER_NAMES[t]}" if t in config.TICKER_NAMES else t,
                             key="pf_tickers", label_visibility="collapsed")
    tickers = [t.strip().upper() for t in tickers if t.strip()]
    b["tickers"] = list(dict.fromkeys(tickers))

if not b["tickers"]:
    st.info("Choose at least one asset to continue.", icon=":material/arrow_upward:")
    st.stop()

prices = s.prices_for(b["tickers"])
missing = [t for t in b["tickers"] if t not in prices.columns]
if missing:
    st.warning(f"No price data found for {', '.join(missing)}. Check the ticker on finance.yahoo.com. "
               "They are left out below.", icon=":material/warning:")
assets = [t for t in b["tickers"] if t in prices.columns]
if not assets:
    st.stop()
latest = prices.ffill().iloc[-1]
CUR = cur_symbol()
trades_in = ticker_currencies(tuple(assets)) if s.source == "Yahoo Finance" else {t: s.base for t in assets}
quotes = None
if s.source == "Yahoo Finance":
    try:
        quotes = local_quotes(tuple(assets))
    except Exception:
        quotes = None

# --------------------------------------------------------------- 2. amounts
with st.container(border=True):
    section("2 · How much in each",
            f"Enter the amount in {s.base} for each asset. Prices of foreign assets are converted into {s.base}. "
            "A negative amount means a short position.")
    editor_df = pd.DataFrame({"Amount": [float(b["amounts"].get(t, 0.0)) for t in assets],
                              "Price": [latest[t] for t in assets],
                              "Own price": [local_price_text(quotes, t) for t in assets],
                              "Trades in": [trades_in.get(t, "") for t in assets]},
                             index=pd.Index(assets, name="Asset"))
    c1, c2 = st.columns([3, 2])
    with c1:
        edited = st.data_editor(
            editor_df, key=f"pf_amounts_{'_'.join(assets)}_{st.session_state.get('pf_version', 0)}",
            width="stretch", disabled=["Price", "Own price", "Trades in"],
            column_config={"Amount": st.column_config.NumberColumn(f"Amount ({CUR})", step=100.0, format="%.0f"),
                           "Price": st.column_config.NumberColumn(f"Latest price ({CUR})", format="%.2f"),
                           "Own price": st.column_config.TextColumn(
                               "Price in own currency", help="The latest price as quoted on its exchange (the "
                               "number you'd see at your broker or on finance.yahoo.com). London prices quoted in "
                               "pence are shown in pounds."),
                           "Trades in": st.column_config.TextColumn("Trades in", help="The asset's own currency. "
                                                                    "GBp = pence.")})
        if quotes is not None and len(quotes):
            asof = quotes["As of"].max()
            st.caption(f"Latest prices from Yahoo Finance, {asof:%a %d %b %Y}"
                       + (" (today: live during market hours, ~15 min delay)" if asof.date() == pd.Timestamp.today().date()
                          else " (last close: markets closed since)") + ". Refreshed every 15 minutes.")
        cash = st.number_input(f"Cash ({CUR})", value=float(b["cash"]), step=100.0, key="pf_cash")
    amounts = {t: float(edited.loc[t, "Amount"] or 0.0) for t in assets}
    b["amounts"].update(amounts)
    b["cash"] = cash
    total = sum(amounts.values()) + cash
    weights = pd.Series({t: (a / total if total else 0.0) for t, a in amounts.items()})
    with c2:
        st.metric("Portfolio value", money(total))
        if total > 0 and any(abs(a) > 0 for a in amounts.values()):
            st.plotly_chart(plots.donut(pd.Series(amounts | ({"Cash": cash} if cash > 0 else {}))),
                            width="stretch")

if total <= 0:
    st.info("Enter some amounts above to analyse the portfolio.", icon=":material/arrow_upward:")
    st.stop()

# ------------------------------------------------------------ 3. analysis
cur_r = fixed_returns(prices[assets], weights.to_dict(), s.params.cost_bps)
cur_stats = stats(cur_r)
opt0 = run_optimiser(s, prices[assets], "signals")      # for signals + risk numbers
cur_vol = float((weights.reindex(opt0.cov.index).fillna(0).values @ opt0.cov.values @
                 weights.reindex(opt0.cov.index).fillna(0).values) ** 0.5)

with st.container(border=True):
    section("3 · How this portfolio looks",
            "History assumes you held these weights, rebalanced monthly, over the period in Settings → Data.")
    k = st.columns(4)
    k[0].metric("Expected volatility", f"{cur_vol:.1%}", help="How much the value typically swings in a year.")
    k[1].metric("Return per year (history)", f"{cur_stats.get('CAGR', float('nan')):.1%}" if cur_stats else "–")
    k[2].metric("Sharpe ratio (history)", f"{cur_stats.get('Sharpe', float('nan')):.2f}" if cur_stats else "–")
    k[3].metric("Worst fall (history)", f"{cur_stats.get('Max drawdown', float('nan')):.1%}" if cur_stats else "–")

    sig = opt0.signals.reindex(assets)
    one_year = (prices[assets].ffill().iloc[-1] / prices[assets].ffill().iloc[-min(253, len(prices))] - 1)
    overview = pd.DataFrame({"Amount": pd.Series(amounts), "Weight": weights,
                             "1-year return": one_year, "Volatility": opt0.vol.reindex(assets),
                             "Signal": sig["Combined"]})
    st.dataframe(overview.style.format({"Amount": money, "Weight": "{:.1%}", "1-year return": "{:+.1%}",
                                        "Volatility": "{:.1%}", "Signal": "{:+.2f}"}, na_rep="–"),
                 width="stretch")
    st.caption("Signal runs from −1 (strong downtrend) to +1 (strong uptrend), averaging all the app's signals.")
    analyse_button("builder", "Test this portfolio in the Research tools", key="analyse_builder")

# ------------------------------------------------------------- 4. optimise
with st.container(border=True):
    section("4 · Find the optimal portfolio",
            "The optimiser re-weights the assets you chose. Your risk limits come from Settings → Risk & sizing.")
    c1, c2 = st.columns([3, 2])
    method = c1.radio("Method", list(METHODS), format_func=METHODS.get, key="pf_method",
                      index=list(METHODS).index(b.get("method", "signals")))
    c1.caption(METHOD_HELP[method])
    capital = c2.number_input(f"Money available ({CUR})", min_value=0.0, value=float(round(total, 2)),
                              step=500.0, key="pf_capital")
    b["method"] = method
    go = c2.button("Find the optimal portfolio", type="primary", icon=":material/auto_awesome:", width="stretch")

    if go:
        st.session_state["opt"] = {"key": (tuple(assets), method), "capital": capital}
    opt_state = st.session_state.get("opt")
    if opt_state and opt_state["key"] == (tuple(assets), method):
        res = run_optimiser(s, prices[assets], method)
        capital = opt_state["capital"] if not go else capital
        tbl = trades_table(amounts, res, capital, latest)
        long_amt = float((res.weights.clip(lower=0) * capital).sum())
        short_amt = float((-res.weights.clip(upper=0) * capital).sum())
        opt_r = optimal_returns(s, prices[assets], res)
        opt_stats = stats(opt_r)

        st.divider()
        k = st.columns(5 if short_amt > 0.5 else 4)
        k[0].metric("Optimal amount to invest", money(long_amt),
                    help="Money in long positions. With the Signals method, the risk target decides this.")
        i = 1
        if short_amt > 0.5:
            k[1].metric("Short positions", money(short_amt),
                        help="Assets in a downtrend are sold short. Turn off shorting in Settings → Risk & sizing.")
            i = 2
        k[i].metric("Keep in cash", money(capital - long_amt),
                    help="Not invested. Any short-sale proceeds are held on top of this as collateral.")
        k[i + 1].metric("Expected volatility", f"{res.forecast_vol:.1%}", f"{res.forecast_vol - cur_vol:+.1%} vs now",
                        delta_color="inverse")
        if opt_stats and cur_stats:
            k[i + 2].metric("Sharpe ratio (history)", f"{opt_stats['Sharpe']:.2f}",
                            f"{opt_stats['Sharpe'] - cur_stats['Sharpe']:+.2f} vs now")
        for n in res.notes:
            st.info(n, icon=":material/info:")

        st.dataframe(style_trades(tbl), width="stretch")
        st.caption("Shares to trade can be fractional; round them to whole shares if your platform requires it.")

        t1, t2 = st.tabs(["Weights", "History: now vs optimal"])
        with t1:
            st.plotly_chart(plots.compare_weights(weights, res.weights), width="stretch")
        with t2:
            curves = {"Optimal": (1 + opt_r).cumprod(), "Your current mix": (1 + cur_r.reindex(opt_r.index).fillna(0)).cumprod()}
            st.plotly_chart(plots.equity_curves(curves, log=True, title="Growth of 1"), width="stretch")
            if method == "signals":
                st.caption("For the Signals method the history re-runs the strategy weekly, so the weights "
                           "change over time exactly as the app would have told you to.")
            else:
                st.caption("Uses today's optimal weights for the whole history, which flatters it slightly: "
                           "those weights were chosen with hindsight.")

        if st.button("Use these amounts", icon=":material/check:"):
            for t in tbl.index:
                b["amounts"][t] = round(float(tbl.loc[t, "Optimal"]), 2)
            b["tickers"] = list(tbl.index)
            # cash = money not in long positions + proceeds of any short sales, so value stays = capital
            b["cash"] = round(capital - sum(b["amounts"][t] for t in tbl.index), 2)
            st.session_state["pf_version"] = st.session_state.get("pf_version", 0) + 1
            st.session_state.pop("pf_cash", None)
            st.rerun()

# ----------------------------------------------------------------- 5. save
with st.container(border=True):
    section("5 · Save", "Saved portfolios are tracked at live prices on the Saved portfolios page.")
    user = current_user()
    if not user:
        st.page_link("views/account.py", label="Sign in or create an account to save portfolios",
                     icon=":material/login:")
    else:
        with st.form("save_pf"):
            c1, c2 = st.columns([2, 3])
            name = c1.text_input("Name", b["name"] or "My portfolio", max_chars=80)
            note = c2.text_input("Note (optional)", b["note"], placeholder="e.g. Week 2 rebalance")
            shared = st.toggle("Share with my groups", b["shared"])
            label = "Update saved portfolio" if b["id"] else "Save portfolio"
            if st.form_submit_button(label, type="primary", icon=":material/save:"):
                holdings = make_holdings(amounts, latest)
                try:
                    pid = store.save_portfolio(user["id"], name, holdings, cash,
                                               {"method": method, "currency": s.base}, note,
                                               shared, portfolio_id=b["id"])
                    b.update(id=pid, name=name, note=note, shared=shared)
                    st.success(f"Saved **{name}**.", icon=":material/check_circle:")
                except ValueError as e:
                    st.error(str(e))
        st.page_link("views/saved_portfolios.py", label="Go to Saved portfolios", icon=":material/folder_open:")

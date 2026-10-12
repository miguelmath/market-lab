"""ui/backtest_page.py - run the strategy over history and analyse the result."""

import copy

import pandas as pd
import streamlit as st

from analytics import metrics
from analytics.returns import get_returns
from analytics.risk import drawdown
from reports import plots
from ui.common import HELD, cached_backtest, params_to_dict, rulebook_text, run, subject_note


def page(s):
    st.title("Backtest")
    st.caption("Signals use data up to each close and are traded from the next day. "
               "Costs, the no-trade buffer and the drawdown rule are all applied.")
    subject_note(s)

    res = run(s)
    strat = res.returns

    # comparison series
    name = s.label
    series = {name: strat}
    kw = {name: dict(turnover=res.turnover, gross=res.gross, rf=s.params.risk_free)}
    if s.bench is not None:
        b = get_returns(s.bench.to_frame()).iloc[:, 0].reindex(strat.index).fillna(0)
        series[f"Buy & hold {s.benchmark}"] = b
        kw[name]["benchmark"] = b
    if s.strategy != "Equal weight (rebalanced)":
        p_eq = copy.deepcopy(s.params)
        p_eq.sizing.method, p_eq.signal_kwargs, p_eq.dd_trigger = "equal", {}, None
        p_eq.sizing.allow_short = False
        eq = run(s, "Equal weight (rebalanced)", p_eq).returns.reindex(strat.index).fillna(0)
        series["Equal weight"] = eq
    if s.strategy == HELD:
        # the competition strategy on exactly the same assets, for comparison
        p_sig = copy.deepcopy(s.params)
        p_sig.sizing.method = "vol_target"
        p_sig.signal_kwargs = {"lookbacks": tuple(s.params.signal_kwargs.get("lookbacks", (21, 63, 252)))}
        sig = cached_backtest(s.prices, "Combined signals (momentum + trend)", params_to_dict(p_sig),
                              s.trade_start).returns.reindex(strat.index).fillna(0)
        series["Signals strategy, same assets"] = sig
    st.session_state["last_backtest"] = {"returns": strat, "label": s.strategy}

    m = metrics.summary(strat, **kw[name])
    k = st.columns(6)
    k[0].metric("CAGR", f"{m['CAGR']:.1%}")
    k[1].metric("Volatility", f"{m['Volatility']:.1%}")
    k[2].metric("Sharpe", f"{m['Sharpe']:.2f}")
    k[3].metric("Sortino", f"{m['Sortino']:.2f}")
    k[4].metric("Max drawdown", f"{m['Max drawdown']:.1%}")
    k[5].metric("Turnover / yr", f"{m['Turnover / yr']:.1f}×")

    log = st.toggle("Log scale", True)
    st.plotly_chart(plots.equity_curves({n: (1 + r).cumprod() for n, r in series.items()}, log=log),
                    width="stretch")
    st.plotly_chart(plots.drawdown_chart({n: drawdown((1 + r).cumprod()) for n, r in
                                          list(series.items())[:2]}), width="stretch")

    tabs = st.tabs(["Statistics", "Monthly returns", "Positions", "Attribution", "Trades", "Rulebook"])

    with tabs[0]:
        table = metrics.summary_table(series, **kw)
        st.dataframe(metrics.format_table(table), width="stretch")
        yearly = pd.DataFrame({n: (1 + r).groupby(r.index.year).prod() - 1 for n, r in series.items()})
        st.markdown("**Calendar-year returns**")
        st.dataframe(yearly.style.format("{:.1%}").background_gradient(cmap="RdYlGn", vmin=-0.3, vmax=0.3),
                     width="stretch")

    with tabs[1]:
        st.plotly_chart(plots.monthly_heatmap(metrics.monthly_table(strat)), width="stretch")

    with tabs[2]:
        st.plotly_chart(plots.weights_area(res.weights), width="stretch")
        c1, c2 = st.columns(2)
        c1.plotly_chart(plots.line_chart(res.gross.resample("W").last().to_frame("Gross exposure"),
                                         "Gross exposure", pct_y=True, height=300), width="stretch")
        net = res.weights.sum(axis=1).resample("W").last().to_frame("Net exposure")
        c2.plotly_chart(plots.line_chart(net, "Net exposure", pct_y=True, height=300), width="stretch")

    with tabs[3]:
        contrib = res.asset_pnl.sum()
        c1, c2 = st.columns(2)
        c1.plotly_chart(plots.contribution_bar(contrib, "Total contribution (sum of daily, arithmetic)"),
                        width="stretch")
        by_year = res.asset_pnl.groupby(res.asset_pnl.index.year).sum().T
        c2.plotly_chart(plots.heatmap(by_year, "Contribution by asset and year", fmt=".1%"), width="stretch")
        st.caption("Check that returns came from the trends you expected, not from one lucky asset.")

    with tabs[4]:
        trades = res.trades.loc[:, (res.trades != 0).any()]
        trades = trades[(trades != 0).any(axis=1)]
        st.write(f"{len(trades)} rebalances with trades · total costs paid "
                 f"{res.costs.sum():.2%} of capital over the backtest")
        st.dataframe(trades.iloc[::-1].style.format("{:+.1%}"), width="stretch", height=380)
        st.download_button("Download target weights (CSV)", res.targets.to_csv().encode(),
                           "target_weights.csv", "text/csv")
        st.download_button("Download daily returns (CSV)", strat.to_csv().encode(),
                           "strategy_returns.csv", "text/csv")

    with tabs[5]:
        st.markdown(rulebook_text(s))
        st.caption("Generated from the sidebar settings - this is your pre-committed rulebook.")

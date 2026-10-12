"""ui/robustness_page.py - does the strategy survive different settings and periods?"""

import pandas as pd
import streamlit as st

from analytics import metrics
from backtest.robustness import in_out_sample, rolling_sharpe
from reports import plots
from strategies.registry import STRATEGIES
from ui.common import REBAL_OPTIONS, params_to_dict, run

LOOKBACK_SETS = {
    "1M": (21,), "3M": (63,), "6M": (126,), "12M": (252,),
    "1+3+12M": (21, 63, 252), "3+6+12M": (63, 126, 252),
}


def _sweep(prices, strategy, base, rows, cols, row_kind, col_kind, start, metric):
    from backtest.engine import run_backtest
    from ui.common import params_from_dict

    out = pd.DataFrame(index=list(rows), columns=list(cols), dtype=float)
    bar = st.progress(0.0, "Running parameter grid…")
    total, done = len(rows) * len(cols), 0
    for rl, rv in rows.items():
        for cl, cv in cols.items():
            p = params_from_dict(base)
            for kind, val in ((row_kind, rv), (col_kind, cv)):
                if kind == "lookbacks":
                    p.signal_kwargs["lookbacks"] = val
                elif kind == "target_vol":
                    p.sizing.target_vol = val
                elif kind == "rebalance":
                    p.rebalance = val
                elif kind == "cost_bps":
                    p.cost_bps = val
            try:
                r = run_backtest(prices, STRATEGIES[strategy]["signal"], p, start=start).returns
                out.loc[rl, cl] = metrics.summary(r)[metric]
            except ValueError:
                pass
            done += 1
            bar.progress(done / total, f"Running parameter grid… {done}/{total}")
    bar.empty()
    return out


def page(s):
    st.title("Robustness")
    st.caption("A credible strategy works across a range of sensible settings and in data it "
               "was not tuned on. Show judges this page, not just your best backtest.")

    res = run(s)
    r = res.returns

    st.subheader("In-sample vs out-of-sample")
    dates = r.index
    default_split = dates[int(len(dates) * 0.7)]
    split = st.slider("Split date", dates[252].to_pydatetime(), dates[-252].to_pydatetime(),
                      default_split.to_pydatetime(), format="YYYY-MM-DD")
    halves = in_out_sample(res, split)
    halves = {k: v for k, v in halves.items() if len(v) > 20}
    st.dataframe(metrics.format_table(metrics.summary_table(halves)), width="stretch")
    st.caption("Develop your rules using only the in-sample period; the out-of-sample "
               "numbers are the honest estimate. A big drop suggests overfitting.")

    st.subheader("Rolling 1-year Sharpe")
    st.plotly_chart(plots.line_chart(rolling_sharpe(r).dropna().to_frame("Rolling Sharpe"),
                                     height=300), width="stretch")

    st.subheader("Parameter grid")
    sig_name = STRATEGIES[s.strategy]["signal"].__name__
    kinds = {"Target volatility": "target_vol", "Rebalance frequency": "rebalance",
             "Cost (bps)": "cost_bps"}
    if sig_name == "tsmom":
        kinds = {"Lookbacks": "lookbacks", **kinds}
    if s.params.sizing.method != "vol_target":
        kinds.pop("Target volatility")
    options = {
        "lookbacks": LOOKBACK_SETS,
        "target_vol": {f"{v:.0%}": v for v in (0.05, 0.08, 0.10, 0.12, 0.15)},
        "rebalance": REBAL_OPTIONS,
        "cost_bps": {f"{v} bps": float(v) for v in (0, 5, 10, 20, 40)},
    }
    c1, c2, c3 = st.columns(3)
    row_label = c1.selectbox("Rows", list(kinds))
    col_label = c2.selectbox("Columns", [k for k in kinds if k != row_label])
    metric = c3.selectbox("Metric", ["Sharpe", "CAGR", "Max drawdown", "Calmar", "Sortino"])
    n_runs = len(options[kinds[row_label]]) * len(options[kinds[col_label]])
    st.caption(f"{n_runs} backtests · roughly {n_runs * 1.5:.0f} seconds")

    if st.button("Run grid", type="primary"):
        st.session_state["grid"] = _sweep(
            s.prices, s.strategy, params_to_dict(s.params),
            options[kinds[row_label]], options[kinds[col_label]],
            kinds[row_label], kinds[col_label], s.trade_start, metric)
        st.session_state["grid_meta"] = (row_label, col_label, metric)

    if "grid" in st.session_state:
        rl, cl, mt = st.session_state["grid_meta"]
        g = st.session_state["grid"]
        fmt = ".1%" if mt in ("CAGR", "Max drawdown") else ".2f"
        mid = float(g.stack().median()) if mt not in ("CAGR",) else 0
        st.plotly_chart(plots.heatmap(g, f"{mt}: {rl} (rows) × {cl} (columns)", fmt=fmt, zmid=mid),
                        width="stretch")
        st.caption("Look for a broad region of good values (a 'plateau'), not one bright cell. "
                   "Pick settings in the middle of the plateau.")

"""
ui/compare.py - put several portfolios side by side and show which one
wins on each metric.

Used by the Groups page. Each portfolio is analysed in its own currency;
every metric is a percentage or a ratio, so they compare fairly.
"""

import numpy as np
import pandas as pd
import streamlit as st

from analytics import metrics
from analytics.risk import drawdown
from portfolio.optimise import signal_table
from reports import plots
from ui.common import money
from ui.portfolio_tools import fixed_returns

PERIODS = {"1 year": 1, "3 years": 3, "5 years": 5, "10 years": 10, "Longest shared history": None}

# direction: +1 higher is better, -1 lower is better, 0 = information only (no winner)
# kind: pct / ratio / int / text
METRICS = [
    # (section, name, direction, kind, description)
    ("Live performance", "Return since start", +1, "pct",
     "What the portfolio has actually made since it was saved, at today's prices."),
    ("Live performance", "Days since start", 0, "int",
     "How long it has been running. Short track records are mostly luck."),
    ("Historical (current mix)", "Annual return (CAGR)", +1, "pct",
     "Average yearly growth if today's mix had been held over the chosen period."),
    ("Historical (current mix)", "Volatility", -1, "pct",
     "How much the value swings in a typical year. Lower is calmer."),
    ("Historical (current mix)", "Sharpe ratio", +1, "ratio",
     "Return per unit of volatility. The standard way professionals compare portfolios."),
    ("Historical (current mix)", "Sortino ratio", +1, "ratio",
     "Like Sharpe, but only counts downside swings as risk."),
    ("Historical (current mix)", "Max drawdown", +1, "pct",
     "Worst fall from a peak. Closer to zero is better."),
    ("Historical (current mix)", "Calmar ratio", +1, "ratio",
     "Annual return divided by the worst drawdown: reward per unit of pain."),
    ("Historical (current mix)", "% positive months", +1, "pct",
     "Share of calendar months that made money."),
    ("Historical (current mix)", "Best month", +1, "pct", "Strongest single month."),
    ("Historical (current mix)", "Worst month", +1, "pct", "Weakest single month. Closer to zero is better."),
    ("Historical (current mix)", "1-day 95% VaR", +1, "pct",
     "On 1 day in 20, expect to lose at least this much. Closer to zero is better."),
    ("Recent returns (current mix)", "Last month", +1, "pct", "Return over the last 21 trading days."),
    ("Recent returns (current mix)", "Last 3 months", +1, "pct", "Return over the last 63 trading days."),
    ("Recent returns (current mix)", "Last 6 months", +1, "pct", "Return over the last 126 trading days."),
    ("Recent returns (current mix)", "Last 12 months", +1, "pct", "Return over the last 252 trading days."),
    ("Versus benchmark", "Beta to benchmark", 0, "ratio",
     "How much it moves when the benchmark moves 1%. 1 = same as the market."),
    ("Versus benchmark", "Correlation to benchmark", 0, "ratio",
     "How closely it tracks the benchmark (1 = in lockstep, 0 = unrelated)."),
    ("Versus benchmark", "Excess return vs benchmark", +1, "pct",
     "Annual return minus the benchmark's over the same period."),
    ("Construction today", "Number of assets", +1, "int", "Positions held. More usually means more diversified."),
    ("Construction today", "Largest position", -1, "pct",
     "Weight of the biggest single holding. Lower means less concentration risk."),
    ("Construction today", "Cash", 0, "pct", "Share of the portfolio held as cash."),
    ("Construction today", "Gross exposure", 0, "pct",
     "Longs plus shorts as a share of the portfolio. Above 100% means leverage."),
    ("Construction today", "Forecast volatility", 0, "pct",
     "Expected yearly swing from the last year of price moves and correlations."),
    ("Construction today", "Diversification ratio", +1, "ratio",
     "Average asset volatility divided by portfolio volatility. Higher = assets offset each other more."),
    ("Construction today", "Effective number of bets", +1, "ratio",
     "How many independent risks the portfolio really holds, after correlations."),
    ("Construction today", "Signal agreement", +1, "ratio",
     "How well the holdings line up with the app's momentum and trend signals today "
     "(+1 = every position agrees, −1 = every position fights the trend)."),
]
INFO = {m[1]: m for m in METRICS}


LOSS_METRICS = {"Max drawdown", "Worst month", "1-day 95% VaR"}


def better_if(name):
    d = INFO[name][2]
    if d == 0:
        return "–"
    if name in LOSS_METRICS:
        return "closer to 0"
    return "higher" if d > 0 else "lower"


def _fmt(kind, v):
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return "–"
    if kind == "pct":
        return f"{v:+.1%}" if v < 0 else f"{v:.1%}"
    if kind == "int":
        return f"{v:,.0f}"
    return f"{v:.2f}"


def _legend_px(df):
    """Extra chart height for the legend rows when many portfolios are drawn."""
    return 24 * max(0, -(-len(df.columns) // 3) - 1)


def _trailing(r, n):
    r = r.dropna()
    return float((1 + r.iloc[-n:]).prod() - 1) if len(r) >= n else np.nan


def _construction(p, px):
    """Metrics about how the portfolio is built today."""
    out = {}
    table, value = p["_table"], p["_value"]
    if not len(table) or not value:
        return out, pd.Series(dtype=float)
    w = (table["Value now"] / value).astype(float)
    out["Number of assets"] = int((w.abs() > 1e-9).sum())
    out["Largest position"] = float(w.abs().max())
    out["Cash"] = float(p["cash"] / value)
    out["Gross exposure"] = float(w.abs().sum())

    assets = [t for t in w.index if t in px.columns]
    rets = px[assets].ffill().pct_change().iloc[-252:].dropna(how="all")
    if len(assets) and len(rets) > 60:
        cov = rets.cov().fillna(0) * 252
        ww = w.reindex(assets).fillna(0).values
        port_var = float(ww @ cov.values @ ww)
        port_vol = np.sqrt(max(port_var, 0))
        vols = np.sqrt(np.diag(cov.values))
        out["Forecast volatility"] = port_vol
        if port_vol > 0:
            out["Diversification ratio"] = float(np.abs(ww) @ vols / port_vol)
            rc = ww * (cov.values @ ww) / port_var
            out["Effective number of bets"] = float(1 / np.sum(rc ** 2)) if np.sum(rc ** 2) > 0 else np.nan
        try:
            sig = signal_table(px[assets].dropna(how="all"))["Combined"].reindex(assets).fillna(0)
            gross = np.abs(ww).sum()
            out["Signal agreement"] = float((ww * sig.values).sum() / gross) if gross else np.nan
        except Exception:
            pass
    return out, w


def _history_start(px, assets):
    firsts = [px[t].first_valid_index() for t in assets if t in px.columns]
    firsts = [f for f in firsts if f is not None]
    return max(firsts) if firsts else None


def build_comparison(ports, px_by, bench_by, period_years, cost_bps):
    """
    Raw comparison table (metrics x portfolios), the daily return series used,
    and the common window. Returns (table, returns_dict, start, end).
    """
    labels, weights, hist, cons = [], {}, {}, {}
    for p in ports:
        lab = p["_label"]
        labels.append(lab)
        px = px_by[p["_ccy"]]
        c, w = _construction(p, px)
        cons[lab], weights[lab] = c, w
        assets = [t for t in w.index if t in px.columns and abs(w[t]) > 1e-9]
        if assets:
            sub = px[assets].ffill()
            start = _history_start(sub, assets)
            sub = sub.loc[start:] if start is not None else sub
            hist[lab] = fixed_returns(sub, w.reindex(assets).to_dict(), cost_bps)

    # one shared window so every portfolio is judged over exactly the same days
    starts = [r.index[0] for r in hist.values() if len(r)]
    ends = [r.index[-1] for r in hist.values() if len(r)]
    start = max(starts) if starts else None
    end = min(ends) if ends else None
    if start is not None and period_years:
        start = max(start, end - pd.DateOffset(years=period_years))
    rets = {lab: r.loc[start:end] for lab, r in hist.items()} if start is not None else {}

    rows = {}
    today = pd.Timestamp.today().normalize()
    for p in ports:
        lab = p["_label"]
        col = {"Return since start": p["_value"] / p["start_value"] - 1 if p["start_value"] else np.nan,
               "Days since start": (today - pd.Timestamp(p["created_at"]).tz_localize(None).normalize()).days}
        r = rets.get(lab)
        if r is not None and len(r.dropna()) >= 40:
            sm = metrics.summary(r)
            col.update({
                "Annual return (CAGR)": sm["CAGR"], "Volatility": sm["Volatility"],
                "Sharpe ratio": sm["Sharpe"], "Sortino ratio": sm["Sortino"],
                "Max drawdown": sm["Max drawdown"], "Calmar ratio": sm["Calmar"],
                "% positive months": sm["% positive months"], "Best month": sm["Best month"],
                "Worst month": sm["Worst month"], "1-day 95% VaR": float(r.quantile(0.05)),
            })
            full = hist[lab]
            for name, n in [("Last month", 21), ("Last 3 months", 63), ("Last 6 months", 126), ("Last 12 months", 252)]:
                col[name] = _trailing(full, n)
            b = bench_by.get(p["_ccy"])
            if b is not None and len(b):
                br = b.ffill().pct_change().reindex(r.index).fillna(0)
                if br.var() > 0:
                    col["Beta to benchmark"] = float(r.cov(br) / br.var())
                    col["Correlation to benchmark"] = float(r.corr(br))
                    col["Excess return vs benchmark"] = sm["CAGR"] - metrics.ann_return(br)
        col.update(cons[lab])
        rows[lab] = col
    table = pd.DataFrame(rows).reindex([m[1] for m in METRICS])
    return table, rets, start, end


def winners(table):
    """Labels of the best portfolio(s) for each metric; ties share the win. Empty = no winner."""
    best = {}
    for name in table.index:
        d = INFO[name][2]
        row = pd.to_numeric(table.loc[name], errors="coerce").dropna()
        if d == 0 or len(row) < 2 or row.round(10).nunique() < 2:
            best[name] = []
            continue
        top = row.max() if d > 0 else row.min()
        best[name] = list(row.index[np.isclose(row.values, top, rtol=1e-9, atol=1e-12)])
    return best


def render(s, ports, px_by, bench_by, key):
    """Draw the comparison section for a list of portfolios (each needs _label, _ccy, _table, _value)."""
    if len(ports) < 2:
        st.info("At least two shared portfolios are needed to compare.", icon=":material/compare_arrows:")
        return
    opts = {p["_label"]: p for p in ports}
    labels = list(opts)
    pick_key = f"cmp_pick_{key}"
    if pick_key not in st.session_state:
        st.session_state[pick_key] = labels          # start with every shared portfolio
    else:                                            # drop portfolios that are no longer shared
        st.session_state[pick_key] = [l for l in st.session_state[pick_key] if l in opts]

    def _set(value):
        st.session_state[pick_key] = value

    c1, c2 = st.columns([3, 1])
    picked = c1.multiselect("Portfolios to compare", labels, key=pick_key,
                            help="Pick as many as you like (at least 2). Each is analysed in its own currency.")
    period = c2.selectbox("History", list(PERIODS), index=1, key=f"cmp_period_{key}",
                          help="How far back to test each portfolio's current mix. All portfolios use "
                               "exactly the same dates.")
    b1, b2, _ = st.columns([1, 1, 4])
    b1.button(f"Select all ({len(labels)})", key=f"cmp_all_{key}", on_click=_set, args=(labels,),
              icon=":material/select_all:", width="stretch")
    b2.button("Clear", key=f"cmp_clear_{key}", on_click=_set, args=([],), icon=":material/deselect:",
              width="stretch")
    if len(picked) < 2:
        st.caption("Pick at least two portfolios.")
        return
    chosen = [opts[l] for l in picked]
    table, rets, start, end = build_comparison(chosen, px_by, bench_by, PERIODS[period], s.params.cost_bps)
    best = winners(table)

    # ---------- headline: who wins most metrics ----------
    scored = [n for n, b in best.items() if b]
    wins = pd.Series({l: sum(l in best[n] for n in scored) for l in picked}).sort_values(ascending=False)
    top = wins.index[0]
    tie = (wins == wins.iloc[0]).sum() > 1
    st.markdown("##### Scorecard")
    st.caption(f"Big number = metrics won out of {len(scored)}, best first. Hover the ⓘ for the full name.")
    picked = list(wins.index)                        # tables and charts follow the ranking
    per_row = 3                                      # cards wrap onto new rows, so any number fits
    cells = []
    for i in range(0, len(picked), per_row):
        cells += st.columns(per_row)
    for c, lab in zip(cells, wins.index):
        p = opts[lab]
        sharpe = table.loc["Sharpe ratio", lab]
        c.metric(lab, f"{wins[lab]} / {len(scored)}",
                 f"{table.loc['Return since start', lab]:+.1%} since start", border=True,
                 help=f"**{lab}**: rank {list(wins.index).index(lab) + 1} of {len(wins)}. Metrics where this portfolio is best. Sharpe {_fmt('ratio', sharpe)}; "
                      f"valued in {p['_ccy']} ({money(p['_value'], ccy=p['_ccy'])} now).")
    if tie:
        st.caption("Tied on number of wins. Look at Sharpe ratio and max drawdown first: that's what "
                   "professional judges usually weigh most.")
    else:
        st.success(f"**{top}** wins the most metrics ({wins[top]} of {len(scored)}).",
                   icon=":material/emoji_events:")
    if start is not None:
        st.caption(f"Historical figures test each portfolio's **current mix**, rebalanced monthly with costs, "
                   f"from {start:%d %b %Y} to {end:%d %b %Y}. Past results don't guarantee future ones.")
    ccys = sorted({p["_ccy"] for p in chosen})
    if len(ccys) > 1:
        st.caption(f"These portfolios use different currencies ({', '.join(ccys)}); each is measured in its "
                   "own, so currency moves are part of each result.")

    tab_t, tab_c, tab_m, tab_h = st.tabs(["Metrics table", "Charts", "Metric by metric", "Holdings side by side"])

    # ---------- the full table, best value highlighted ----------
    with tab_t:
        shown = pd.DataFrame(index=table.index, columns=picked, dtype=object)
        for n in table.index:
            for l in picked:
                shown.loc[n, l] = _fmt(INFO[n][3], table.loc[n, l])
        shown["Best"] = [(f"Tie ({len(best[n])}, see green)" if len(best[n]) > 1 else best[n][0]) if best[n] else "–"
                         for n in table.index]
        shown["Better if"] = [better_if(n) for n in table.index]
        shown = shown[["Best", "Better if"] + picked]
        shown.index.name = "Metric"

        def highlight(row):
            b = best.get(row.name)
            return ["background-color:#dcfce7;color:#166534;font-weight:600" if b and c in b else ""
                    for c in row.index]

        st.dataframe(shown.style.apply(highlight, axis=1), width="stretch", height=min(36 * len(shown) + 40, 1000),
                     column_config={"Metric": st.column_config.TextColumn(width="medium", pinned=True),
                                    "Best": st.column_config.TextColumn(width="medium"),
                                    "Better if": st.column_config.TextColumn(width="small")})
        st.caption("Green = best on that metric. Rows marked “–” under *Better if* are information only "
                   "(e.g. beta or cash: neither high nor low is automatically better).")
        with st.expander("What each metric means"):
            st.dataframe(pd.DataFrame({"Metric": [m[1] for m in METRICS], "Group": [m[0] for m in METRICS],
                                       "What it shows": [m[4] for m in METRICS]}),
                         hide_index=True, width="stretch")
        csv = table.T.to_csv().encode("utf-8")
        st.download_button("Download comparison (CSV)", csv, "portfolio_comparison.csv", "text/csv",
                           icon=":material/download:", key=f"cmp_dl_{key}")

    # ---------- charts ----------
    with tab_c:
        if not rets:
            st.info("Not enough price history to chart these portfolios.")
        else:
            growth = pd.DataFrame({l: 100 * (1 + r.fillna(0)).cumprod() for l, r in rets.items()})
            st.plotly_chart(plots.line_chart(growth, "Growth of 100 (current mixes, same dates)", height=420 + _legend_px(growth)), width="stretch")
            dd = pd.DataFrame({l: drawdown((1 + r.fillna(0)).cumprod()) for l, r in rets.items()})
            st.plotly_chart(plots.line_chart(dd, "Drawdown from peak", pct_y=True, height=320 + _legend_px(dd)), width="stretch")
            if len(growth) > 300:
                roll = pd.DataFrame({l: r.rolling(126).apply(lambda x: (1 + x).prod() - 1, raw=True)
                                     for l, r in rets.items()}).dropna(how="all")
                st.plotly_chart(plots.line_chart(roll, "Rolling 6-month return", pct_y=True, height=320 + _legend_px(roll)),
                                width="stretch")
            if len(rets) >= 2:
                corr = pd.DataFrame(rets).corr()
                st.plotly_chart(plots.heatmap(corr, "How similarly they move (correlation)"), width="stretch")
                st.caption("Close to 1 means two portfolios are really the same bet; low or negative means "
                           "they'd diversify each other.")

    # ---------- one metric at a time ----------
    with tab_m:
        scorable = [m[1] for m in METRICS if pd.to_numeric(table.loc[m[1]], errors="coerce").notna().sum() >= 2]
        name = st.selectbox("Metric", scorable, index=scorable.index("Sharpe ratio") if "Sharpe ratio" in scorable else 0,
                            key=f"cmp_metric_{key}")
        sec, _, d, kind, desc = INFO[name]
        vals = pd.to_numeric(table.loc[name], errors="coerce")
        st.plotly_chart(plots.metric_bars(list(vals.index), list(vals.values), kind, best[name], name),
                        width="stretch")
        st.caption(desc + ("" if d == 0 else f" **Better if {better_if(name)}.**"))

    # ---------- holdings ----------
    with tab_h:
        wt = pd.DataFrame({l: (opts[l]["_table"]["Value now"] / opts[l]["_value"]) if len(opts[l]["_table"])
                           and opts[l]["_value"] else pd.Series(dtype=float) for l in picked})
        cash = pd.Series({l: opts[l]["cash"] / opts[l]["_value"] if opts[l]["_value"] else 0.0 for l in picked},
                         name="Cash")
        wt = pd.concat([wt, cash.to_frame().T]).fillna(0.0)
        wt.index.name = "Asset"
        st.dataframe(wt.style.format(lambda v: "" if abs(v) < 1e-9 else f"{v:.1%}").background_gradient(cmap="Blues", axis=None, vmin=0, vmax=0.5),
                     width="stretch")
        st.caption("Share of each portfolio in each asset. Assets held by several portfolios show where the "
                   "team is making the same bet.")

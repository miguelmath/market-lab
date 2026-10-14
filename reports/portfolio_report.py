"""
reports/portfolio_report.py - one scrollable report with every metric the app
calculates for a saved portfolio, each with a plain-English explanation.

build_report(...)  -> dict of tables and charts (pure calculation, no Streamlit)
render_html(...)   -> a single self-contained HTML page (view in the app or download)
"""

import copy
import datetime as dt
import html

import numpy as np
import pandas as pd
from plotly.offline import get_plotlyjs, get_plotlyjs_version

from analytics import metrics
from analytics import montecarlo as mc
from analytics.returns import get_returns
from analytics.risk import drawdown, risk_contributions
from analytics.snapshot import snapshot_table
from data.fx import symbol as ccy_symbol
from backtest.engine import BacktestParams, run_backtest
from backtest.robustness import rolling_sharpe
from portfolio.optimise import METHODS, fixed_weight_signal, optimise
from portfolio.sizing import SizingParams
from portfolio.valuation import value_holdings
from reports import plots
from strategies import momentum


# --------------------------------------------------------------------------
# What every metric means (shown next to the numbers and in the glossary)
# --------------------------------------------------------------------------
METRIC_HELP = {
    "CAGR": "Compound annual growth rate: the steady yearly return that would turn the starting value into the final value.",
    "Volatility": "How much returns swing around, annualised. Roughly, in two years out of three the yearly return lands within ± this amount of its average.",
    "Sharpe": "Return per unit of volatility (annualised, cash rate taken off). Above 0.5 is decent, above 1 is very good for a diversified portfolio.",
    "Sortino": "Like Sharpe, but only counts downside swings as risk, so it doesn't penalise big up days.",
    "Max drawdown": "The worst fall from a previous peak to a later low. The pain an investor would actually have lived through.",
    "Calmar": "CAGR divided by the size of the maximum drawdown: how much yearly return you earned per unit of worst-case loss.",
    "% positive months": "Share of calendar months that ended with a gain.",
    "Best month": "The single best calendar month.",
    "Worst month": "The single worst calendar month.",
    "Skew (daily)": "Shape of daily returns. Negative means occasional large losses; positive means occasional large gains.",
    "Correlation to bench": "How closely daily returns move with the benchmark (+1 = in lockstep, 0 = unrelated, −1 = opposite).",
    "Beta to bench": "How much the portfolio typically moves for a 1% move in the benchmark.",
    "Turnover / yr": "How much of the portfolio is traded per year (2× = the whole portfolio bought and sold twice). Drives trading costs.",
    "Avg gross exposure": "Average total size of positions (long + short) as a share of capital. Below 100% means some cash was held.",
    "Mean return": "Average simulated return over the horizon.",
    "Median return": "The middle simulated outcome: half were better, half worse.",
    "Probability of loss": "Share of simulations that ended below the starting value.",
    "VaR 95%": "Value at Risk: the loss that was exceeded in only 5% of simulations.",
    "CVaR 95%": "Conditional VaR (expected shortfall): the average loss in the worst 5% of simulations.",
    "5th percentile": "Bad-case outcome: only 5% of simulations were worse.",
    "95th percentile": "Good-case outcome: only 5% of simulations were better.",
    "Best case": "The single best simulated outcome.",
    "Worst case": "The single worst simulated outcome.",
}

COLUMN_HELP = {
    "Shares": "Number of shares (fractional) the amount bought at the saved price.",
    "Price then": "Price when the portfolio was last saved or adjusted.",
    "Price now": "Latest closing price.",
    "Invested": "Money put into the position when saved (negative = short).",
    "Value now": "Shares × latest price.",
    "Gain": "Value now minus invested.",
    "Return": "Price change since saved (sign flipped for shorts).",
    "Weight": "Share of the portfolio's current total value.",
    "1M / 3M / 6M / 12M": "Price change over the last 1, 3, 6 and 12 months (21, 63, 126, 252 trading days).",
    "Vol (EWMA)": "Current annualised volatility, weighting recent days more (30-day half-life).",
    "Sharpe (full)": "Sharpe ratio of the asset over the whole history loaded.",
    "Max DD": "Worst peak-to-trough fall of the asset over the history loaded.",
    "Below peak": "How far the asset is below its highest price in the history loaded.",
    "Trend": "Up if the price is above its 200-day average, otherwise Down.",
    "Momentum (own trend)": "Average of +1/−1 votes for whether the asset is up over 1, 3 and 12 months.",
    "Trend (50 vs 200 day)": "+1 if the 50-day average is above the 200-day average, else −1.",
    "Relative strength": "+1 if in the top third of the assets by 12-month return (skipping the last month), −1 if in the bottom third.",
    "Combined": "Average of the signals above: the score the Signals optimiser uses (−1 strong down … +1 strong up).",
    "Risk share": "Share of the portfolio's total risk that comes from each asset (sums to 100%).",
}


# --------------------------------------------------------------------------
# Calculations
# --------------------------------------------------------------------------
def build_report(p, prices, bench, bench_name, params, source, owner=None, mc_horizon=21, mc_block=5,
                 currency="USD"):
    """
    p        : saved-portfolio dict from the database
    prices   : DataFrame of prices for the portfolio's assets
    bench    : Series of benchmark prices (or None)
    params   : BacktestParams from the sidebar (costs, risk limits, lookbacks)
    """
    rep = {"name": p["name"], "owner": owner, "note": p.get("note", ""), "source": source,
           "created": p["created_at"], "updated": p["updated_at"], "bench_name": bench_name,
           "generated": dt.datetime.now().strftime("%d %b %Y %H:%M"), "notes": [],
           "currency": currency, "sym": ccy_symbol(currency)}
    assets = [h["ticker"] for h in p["holdings"] if h["ticker"] in prices.columns]
    missing = [h["ticker"] for h in p["holdings"] if h["ticker"] not in prices.columns]
    if missing:
        rep["notes"].append(f"No price data for {', '.join(missing)}; they are valued at their saved price.")
    px = prices[assets].sort_index().ffill() if assets else prices
    latest = px.ffill().iloc[-1] if len(px) else pd.Series(dtype=float)
    rep["price_date"] = px.index[-1].strftime("%d %b %Y") if len(px) else "–"

    # ---- 1. summary and holdings
    table, value = value_holdings(p["holdings"], p["cash"], latest)
    rep["holdings"] = table
    rep["value"], rep["start_value"], rep["cash"] = value, p["start_value"], p["cash"]
    rep["gain"] = value - p["start_value"]
    rep["ret"] = value / p["start_value"] - 1 if p["start_value"] else 0.0
    alloc = table["Value now"].copy() if len(table) else pd.Series(dtype=float)
    if p["cash"] > 0:
        alloc["Cash"] = p["cash"]
    rep["fig_alloc"] = plots.donut(alloc, "Allocation by current value") if len(alloc) else None
    if not assets:
        return rep

    total = sum(h["amount"] for h in p["holdings"]) + p["cash"]
    weights = {h["ticker"]: h["amount"] / total for h in p["holdings"] if h["ticker"] in assets and total}
    rep["weights"] = pd.Series(weights)
    rets = get_returns(px).fillna(0.0)

    # ---- 2. current risk
    cov = rets.tail(params.cov_window).cov() * 252
    w = pd.Series(weights).reindex(cov.index).fillna(0.0)
    rep["forecast_vol"] = float(np.sqrt(max(w.values @ cov.values @ w.values, 0)))
    rep["risk_share"] = risk_contributions(w, cov)
    rep["corr"] = rets.tail(252).corr()
    rep["fig_corr"] = plots.heatmap(rep["corr"], "Correlation of daily returns, last 12 months") if len(assets) > 1 else None

    # ---- 3. assets and signals
    rep["snapshot"] = snapshot_table(px)
    lookbacks = tuple(params.signal_kwargs.get("lookbacks", (21, 63, 252)))
    sizing = copy.deepcopy(params.sizing)
    sizing.method = "vol_target"
    opt = {m: optimise(px, m, sizing, lookbacks, params.vol_halflife) for m in METHODS}
    rep["signals"] = opt["signals"].signals
    rep["optimal"] = pd.DataFrame({METHODS[m].split(":")[0]: r.weights for m, r in opt.items()})
    rep["optimal"].insert(0, "Current", pd.Series(weights))
    rep["optimal_stats"] = pd.DataFrame({
        METHODS[m].split(":")[0]: {"Expected volatility": r.forecast_vol, "Invested (long)": float(r.weights.clip(lower=0).sum()),
                                   "Cash": float(1 - r.weights.clip(lower=0).sum())}
        for m, r in opt.items()}).T
    for r in opt.values():
        rep["notes"].extend(n for n in r.notes if n not in rep["notes"])

    # ---- 4. history: the portfolio as held vs benchmark vs signals strategy
    p_fixed = BacktestParams(sizing=SizingParams(method="fixed"), rebalance=params.rebalance,
                             cost_bps=params.cost_bps, trade_buffer=params.trade_buffer, dd_trigger=None,
                             risk_free=params.risk_free)
    held = run_backtest(px, fixed_weight_signal(weights), p_fixed)
    p_sig = copy.deepcopy(params)
    p_sig.sizing.method = "vol_target"
    p_sig.signal_kwargs = {"lookbacks": lookbacks}
    sig = run_backtest(px, momentum.combined, p_sig)
    r_held = held.returns
    series = {"Portfolio as held": r_held, "Signals strategy, same assets": sig.returns.reindex(r_held.index).fillna(0)}
    kw = {"Portfolio as held": dict(turnover=held.turnover, gross=held.gross, rf=params.risk_free),
          "Signals strategy, same assets": dict(turnover=sig.turnover.reindex(r_held.index).fillna(0),
                                                gross=sig.gross.reindex(r_held.index), rf=params.risk_free)}
    if bench is not None:
        b = get_returns(bench.to_frame()).iloc[:, 0].reindex(r_held.index).fillna(0)
        series[f"Buy & hold {bench_name}"] = b
        for k in kw:
            kw[k]["benchmark"] = b
    rep["history_from"] = r_held.index[0].strftime("%d %b %Y")
    rep["stats"] = metrics.summary_table(series, **kw)
    weekly = {n: (1 + r).cumprod().resample("W").last() for n, r in series.items()}   # weekly keeps the file small
    rep["fig_equity"] = plots.equity_curves(weekly, log=True, title="Growth of 1 (log scale)")
    rep["fig_dd"] = plots.drawdown_chart({n: drawdown(v) for n, v in list(weekly.items())[:2]})
    rep["yearly"] = pd.DataFrame({n: (1 + r).groupby(r.index.year).prod() - 1 for n, r in series.items()})
    rep["monthly"] = metrics.monthly_table(r_held)
    rep["fig_monthly"] = plots.monthly_heatmap(rep["monthly"].tail(15), "Monthly returns, portfolio as held")
    rep["contrib"] = held.asset_pnl.sum()

    # ---- 5. robustness
    split = r_held.index[int(len(r_held) * 0.7)]
    rep["split_date"] = split.strftime("%d %b %Y")
    halves = {"First 70% of history": r_held[r_held.index < split], "Last 30% of history": r_held[r_held.index >= split]}
    rep["insample"] = metrics.summary_table({k: v for k, v in halves.items() if len(v) > 60})
    rs = rolling_sharpe(r_held).dropna().resample("W").last()
    rep["fig_rolling"] = plots.line_chart(rs.to_frame("Rolling 1-year Sharpe"), "Rolling 1-year Sharpe ratio",
                                          height=300) if len(rs) else None

    # ---- 6. Monte Carlo (next month)
    sims = mc.block_bootstrap(r_held, mc_horizon, 5000, mc_block, seed=1)
    paths = mc.paths(sims, value)
    final = paths[-1] / value - 1
    rep["mc"] = mc.outcome_stats(final)
    rep["mc_horizon"], rep["mc_block"] = mc_horizon, mc_block
    rep["fig_fan"] = plots.fan_chart(paths, f"5,000 simulated paths of the next {mc_horizon} trading days")
    rep["fig_hist"] = plots.histogram(final, "Distribution of simulated returns", marker=0)

    rep["settings"] = {
        "Currency": f"{currency}: all prices converted into it, so foreign assets include exchange-rate moves",
        "Price source": source,
        "Benchmark": bench_name,
        "Rebalancing (history)": {"W-FRI": "Weekly", "ME": "Monthly", "D": "Daily"}.get(params.rebalance, params.rebalance),
        "Trading cost assumed": f"{params.cost_bps:g} bps per unit traded",
        "Target volatility (signals)": f"{params.sizing.target_vol:.0%}",
        "Max weight per asset": f"{params.sizing.max_weight:.0%}",
        "Shorting allowed": "Yes" if params.sizing.allow_short else "No",
        "Momentum lookbacks": ", ".join(f"{x} days" for x in lookbacks),
    }
    return rep


# --------------------------------------------------------------------------
# HTML rendering
# --------------------------------------------------------------------------
_SYM = ["$"]      # set by render_html to the report's currency symbol


def _money(x, signed=False):
    if x is None or x != x:
        return "–"
    if abs(x) < 0.5:
        x = 0.0
    sign = "+" if signed and x > 0 else ("-" if x < 0 else "")
    return f"{sign}{_SYM[0]}{abs(x):,.0f}"


def _pct(x, signed=False, d=1):
    if x is None or x != x:
        return "–"
    return f"{x:+.{d}%}" if signed else f"{x:.{d}%}"


def _num(x, d=2, signed=False):
    if x is None or x != x:
        return "–"
    return f"{x:+.{d}f}" if signed else f"{x:.{d}f}"


def _table(df, fmt=None, index=True, help_col=None):
    """DataFrame -> HTML table with per-column formatting and optional explanation column."""
    fmt = fmt or {}
    out = df.copy().astype(object)
    for c in df.columns:
        f = fmt.get(c)
        if f:
            out[c] = [f(v) if not isinstance(v, str) else v for v in df[c]]
    classes = "t"
    if help_col is not None:
        out["What it shows"] = [help_col.get(i, "") for i in out.index]
        classes = "t help"
    return out.to_html(classes=classes, border=0, escape=True, index=index, index_names=False, na_rep="–")


def _metrics_table(df):
    """Summary-statistics table: rows are metrics, columns are portfolios."""
    fmt_rows = {r: (lambda v: _pct(v)) for r in metrics.PCT_ROWS}
    fmt_rows["Turnover / yr"] = lambda v: f"{v:.1f}×" if v == v else "–"
    out = df.copy().astype(object)
    for r in df.index:
        f = fmt_rows.get(r, lambda v: _num(v))
        out.loc[r] = [f(v) for v in df.loc[r]]
    out["What it shows"] = [METRIC_HELP.get(r, "") for r in out.index]
    return out.to_html(classes="t help", border=0, escape=True, index_names=False, na_rep="–")


def _fig(fig):
    if fig is None:
        return ""
    return fig.to_html(full_html=False, include_plotlyjs=False, config={"displayModeBar": False, "responsive": True})


CSS = """
:root { --fg:#111827; --muted:#5b6474; --line:#e3e7ee; --soft:#f4f6fa; --accent:#1d4ed8; --pos:#15803d; --neg:#b91c1c; }
* { box-sizing: border-box; }
body { margin:0; background:#fff; color:var(--fg); font:15px/1.55 "IBM Plex Sans", "Segoe UI", system-ui, sans-serif; }
.wrap { max-width: 1080px; margin: 0 auto; padding: 32px 20px 64px; }
header { border-bottom: 2px solid var(--fg); padding-bottom: 18px; margin-bottom: 8px; }
h1 { font-size: 30px; margin: 0 0 4px; letter-spacing: -0.01em; line-height: 1.2; }
h2 { font-size: 21px; margin: 44px 0 6px; padding-top: 8px; border-top: 1px solid var(--line); line-height: 1.25; }
h3 { font-size: 16px; margin: 24px 0 6px; }
.sub { color: var(--muted); margin: 0; }
.explain { color: var(--muted); max-width: 75ch; margin: 4px 0 14px; }
nav { margin: 18px 0 8px; display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 14px; }
nav a { color: var(--accent); text-decoration: none; }
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin: 16px 0; }
.kpi { background: var(--soft); border-radius: 10px; padding: 12px 14px; min-width: 0; }
.kpi .l { font-size: 12.5px; color: var(--muted); }
.kpi .v { font-size: 22px; font-weight: 600; margin-top: 2px; overflow-wrap: anywhere; }
.kpi .h { font-size: 12px; color: var(--muted); margin-top: 4px; }
.pos { color: var(--pos); } .neg { color: var(--neg); }
.tw { overflow-x: auto; margin: 8px 0 4px; }
table.t { border-collapse: collapse; width: 100%; font-size: 13.5px; font-variant-numeric: tabular-nums; }
table.t th, table.t td { border-bottom: 1px solid var(--line); padding: 6px 10px; text-align: right; vertical-align: top; }
table.t th { background: var(--soft); font-weight: 600; white-space: nowrap; }
table.t tbody th { text-align: left; }
table.help td:last-child { text-align: left; color: var(--muted); font-size: 12.5px; min-width: 260px; }
.notes { background: #fff7e6; border-left: 3px solid #d97706; padding: 10px 14px; border-radius: 0 8px 8px 0; margin: 16px 0; }
dl.gloss { display: grid; grid-template-columns: minmax(150px, 220px) 1fr; gap: 6px 18px; margin: 10px 0; }
dl.gloss dt { font-weight: 600; } dl.gloss dd { margin: 0; color: var(--muted); }
footer { margin-top: 48px; color: var(--muted); font-size: 12.5px; border-top: 1px solid var(--line); padding-top: 12px; }
@media (max-width: 640px) { dl.gloss { grid-template-columns: 1fr; } h1 { font-size: 24px; } }
@media print { nav { display: none; } h2 { break-before: page; } .js-plotly-plot { break-inside: avoid; } }
"""


def render_html(rep, embed_plotly=True):
    """Full HTML page. embed_plotly=True puts the chart library inside the file so it works offline."""
    e = html.escape
    _SYM[0] = rep.get("sym", "$")
    js = (f"<script>{get_plotlyjs()}</script>" if embed_plotly
          else f'<script src="https://cdn.plot.ly/plotly-{get_plotlyjs_version()}.min.js"></script>')
    sec = []

    def kpi(label, value, helptext="", cls=""):
        return (f'<div class="kpi"><div class="l">{e(label)}</div><div class="v {cls}">{e(value)}</div>'
                f'{f"<div class=h>{e(helptext)}</div>" if helptext else ""}</div>')

    def section(id_, title, explain, body):
        sec.append(f'<section id="{id_}"><h2>{e(title)}</h2><p class="explain">{e(explain)}</p>{body}</section>')

    cls_ret = "pos" if rep["ret"] >= 0 else "neg"
    owner = f" · {e(rep['owner'])}" if rep.get("owner") else ""
    note = f"<p class='sub'>Note: {e(rep['note'])}</p>" if rep.get("note") else ""
    head = (f"<header><h1>{e(rep['name'])}</h1>"
            f"<p class='sub'>Portfolio report{owner} · in {e(rep.get('currency', 'USD'))} · "
            f"prices to {e(rep['price_date'])} · "
            f"generated {e(rep['generated'])}</p>{note}</header>")

    toc = [("summary", "Summary"), ("holdings", "Holdings"), ("risk", "Risk today"), ("assets", "Assets"),
           ("signals", "Signals"), ("optimal", "Optimal weights"), ("history", "Historical performance"),
           ("robust", "Robustness"), ("montecarlo", "Next month: Monte Carlo"), ("settings", "Assumptions"),
           ("glossary", "Glossary")]
    nav = "<nav>" + "".join(f'<a href="#{i}">{t}</a>' for i, t in toc) + "</nav>"

    # Summary
    k = [kpi("Value now", _money(rep["value"]), "Holdings at the latest prices plus cash."),
         kpi("Start value", _money(rep["start_value"]), f"When first saved, {rep['created']:%d %b %Y}."),
         kpi("Gain since start", _money(rep["gain"], signed=True), "Value now minus start value.", cls_ret),
         kpi("Return since start", _pct(rep["ret"], signed=True), "Gain as a percentage of the start value.", cls_ret),
         kpi("Cash", _money(rep["cash"]), "Uninvested money, including any short-sale proceeds.")]
    if "forecast_vol" in rep:
        k.append(kpi("Expected volatility", _pct(rep["forecast_vol"]),
                     "Forecast yearly swing of the portfolio from the last year of correlations."))
        st_ = rep["stats"].iloc[:, 0]
        k.append(kpi("Sharpe (history)", _num(st_["Sharpe"]), "Return per unit of risk over the backtest."))
        k.append(kpi("Worst fall (history)", _pct(st_["Max drawdown"]), "Largest peak-to-trough loss in the backtest."))
        k.append(kpi("Chance of a losing month", _pct(rep["mc"]["Probability of loss"], d=0),
                     f"From 5,000 simulated next {rep['mc_horizon']} trading days."))
    notes = ("<div class='notes'>" + "<br>".join(e(n) for n in rep["notes"]) + "</div>") if rep["notes"] else ""
    section("summary", "Summary", "The headline numbers. Every figure is explained in the section it comes from "
            "and in the glossary at the end.", f'<div class="kpis">{"".join(k)}</div>{notes}')

    # Holdings
    h = rep["holdings"]
    body = ""
    if len(h):
        body = '<div class="tw">' + _table(h, {"Shares": lambda v: f"{v:,.3f}", "Price then": lambda v: f"{v:,.2f}",
                                               "Price now": lambda v: f"{v:,.2f}", "Invested": _money,
                                               "Value now": _money, "Gain": lambda v: _money(v, True),
                                               "Return": lambda v: _pct(v, True), "Weight": _pct}) + "</div>"
        body += _fig(rep["fig_alloc"])
        body += "<h3>Column guide</h3><dl class='gloss'>" + "".join(
            f"<dt>{e(c)}</dt><dd>{e(COLUMN_HELP[c])}</dd>" for c in
            ["Shares", "Price then", "Price now", "Invested", "Value now", "Gain", "Return", "Weight"]) + "</dl>"
    section("holdings", "Holdings", "What the portfolio owns and what each position is worth at the latest prices.", body)

    if "forecast_vol" not in rep:
        sec.append("<p>No price history was available for this portfolio's assets, so the analysis sections are omitted.</p>")
    else:
        # Risk today
        rs = rep["risk_share"].to_frame("Risk share")
        rs.insert(0, "Weight", rep["weights"].reindex(rs.index))
        body = ('<div class="tw">' + _table(rs, {"Weight": _pct, "Risk share": _pct}) + "</div>"
                "<p class='explain'>Risk share shows where the portfolio's ups and downs really come from. A volatile "
                "asset with a small weight can still dominate the risk.</p>" + _fig(rep["fig_corr"]) +
                "<p class='explain'>Correlation: +1 means two assets move together, 0 unrelated, −1 opposite. Low or "
                "negative correlations are what make diversification work.</p>")
        section("risk", "Risk today", f"Expected volatility is {_pct(rep['forecast_vol'])} a year, estimated from how "
                "the assets have moved together over the last year.", body)

        # Assets
        snap = rep["snapshot"]
        body = '<div class="tw">' + _table(snap, {c: (lambda v: _pct(v, True)) for c in ["1M", "3M", "6M", "12M"]} |
                                           {"Last": lambda v: f"{v:,.2f}", "Vol (EWMA)": _pct, "Sharpe (full)": _num,
                                            "Max DD": _pct, "Below peak": _pct}) + "</div>"
        body += "<dl class='gloss'>" + "".join(f"<dt>{e(c)}</dt><dd>{e(COLUMN_HELP[c])}</dd>" for c in
                                               ["1M / 3M / 6M / 12M", "Vol (EWMA)", "Sharpe (full)", "Max DD",
                                                "Below peak", "Trend"]) + "</dl>"
        section("assets", "Assets", "Recent performance, risk and trend of each asset on its own.", body)

        # Signals
        sg = rep["signals"]
        body = '<div class="tw">' + _table(sg, {c: (lambda v: _num(v, signed=True)) for c in sg.columns}) + "</div>"
        body += "<dl class='gloss'>" + "".join(f"<dt>{e(c)}</dt><dd>{e(COLUMN_HELP[c])}</dd>" for c in sg.columns
                                               if c in COLUMN_HELP) + "</dl>"
        section("signals", "Signals", "The app's trend signals for each asset today, from −1 (strong downtrend) to "
                "+1 (strong uptrend). Calculated from closing prices only.", body)

        # Optimal
        body = ('<div class="tw">' + _table(rep["optimal"], {c: _pct for c in rep["optimal"].columns}) + "</div>"
                "<h3>What each answer implies</h3><div class='tw'>" +
                _table(rep["optimal_stats"], {c: _pct for c in rep["optimal_stats"].columns}) + "</div>"
                "<dl class='gloss'>"
                "<dt>Signals</dt><dd>Trend signals sized so the portfolio's risk matches the target; may hold cash.</dd>"
                "<dt>Risk parity</dt><dd>Each asset contributes equal risk; fully invested.</dd>"
                "<dt>Minimum volatility</dt><dd>The mix that moved least over the last three years; fully invested.</dd>"
                "<dt>Maximum Sharpe ratio</dt><dd>Best past return per unit of risk. Past averages are a weak guide to "
                "the future, so treat this as a comparison.</dd></dl>")
        section("optimal", "Optimal weights", "How the app's four optimisers would weight these same assets today, "
                "next to your current weights.", body)

        # History
        yearly = rep["yearly"]
        body = ('<div class="tw">' + _metrics_table(rep["stats"]) + "</div>" + _fig(rep["fig_equity"]) +
                "<p class='explain'>Growth of 1: what each unit of money invested at the start would be worth. Log scale, "
                "so equal vertical distances mean equal percentage changes.</p>" + _fig(rep["fig_dd"]) +
                "<p class='explain'>Drawdown: how far below its previous peak each line was at every point.</p>"
                "<h3>Calendar-year returns</h3><div class='tw'>" +
                _table(yearly, {c: (lambda v: _pct(v, True)) for c in yearly.columns}) + "</div>" +
                _fig(rep["fig_monthly"]) +
                "<h3>Where the return came from</h3><div class='tw'>" +
                _table(rep["contrib"].to_frame("Contribution to return"), {"Contribution to return": lambda v: _pct(v, True)}) +
                "</div><p class='explain'>Sum of each asset's daily contribution over the whole history. Shows whether "
                "returns were broad-based or came from one asset.</p>")
        section("history", "Historical performance",
                f"How the portfolio would have done since {rep['history_from']} if held at today's weights and "
                "rebalanced on schedule, with trading costs, compared with the benchmark and with the signals strategy "
                "run on the same assets. History uses today's asset choice, which flatters it slightly.", body)

        # Robustness
        body = ('<div class="tw">' + _metrics_table(rep["insample"]) + "</div>" + _fig(rep["fig_rolling"]) +
                "<p class='explain'>Rolling Sharpe: the Sharpe ratio measured over each trailing year. A strategy that "
                "only worked in one period shows a single hump.</p>")
        section("robust", "Robustness", f"Is the result consistent over time? History is split at {rep['split_date']}: "
                "a big drop in the later part suggests the good results were luck or hindsight.", body)

        # Monte Carlo
        mct = pd.DataFrame({"Value": rep["mc"]})
        body = ('<div class="tw">' + _table(mct, {"Value": lambda v: _pct(v, True, 2)}, help_col=METRIC_HELP) + "</div>" +
                _fig(rep["fig_fan"]) + "<p class='explain'>Fan chart: the dark band holds the middle 50% of simulated "
                "paths, the light band 90%; the line is the median.</p>" + _fig(rep["fig_hist"]))
        section("montecarlo", "Next month: Monte Carlo",
                f"5,000 possible next {rep['mc_horizon']} trading days, built by stitching together random "
                f"{rep['mc_block']}-day blocks of the portfolio's real past daily returns (block bootstrap). Blocks "
                "keep calm and turbulent stretches together, so bad weeks cluster as they do in real markets.", body)

    # Settings & glossary
    body = "<dl class='gloss'>" + "".join(f"<dt>{e(k)}</dt><dd>{e(str(v))}</dd>"
                                         for k, v in rep.get("settings", {}).items()) + "</dl>"
    section("settings", "Assumptions", "Settings used for this report (from the app's sidebar).", body)
    body = "<dl class='gloss'>" + "".join(f"<dt>{e(k)}</dt><dd>{e(v)}</dd>" for k, v in METRIC_HELP.items()) + "</dl>"
    section("glossary", "Glossary", "Every summary statistic in this report, in plain English.", body)

    foot = ("<footer>Generated by Market Lab. Past performance and simulations are not a guarantee of future results. "
            "Prices from " + e(rep["source"]) + ".</footer>")
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' "
            f"content='width=device-width,initial-scale=1'><title>{e(rep['name'])}: portfolio report</title>"
            f"<link rel='preconnect' href='https://fonts.googleapis.com'><link rel='stylesheet' "
            f"href='https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;600&display=swap'>"
            f"<style>{CSS}</style>{js}</head><body><div class='wrap'>{head}{nav}{''.join(sec)}{foot}</div></body></html>")


__all__ = ["build_report", "render_html", "METRIC_HELP"]

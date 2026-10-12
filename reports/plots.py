"""
reports/plots.py - interactive charts (Plotly). No calculations here,
only drawing.
"""

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

# One consistent palette across the app
STRAT = "#2563eb"     # blue  - the strategy
BENCH = "#9ca3af"     # grey  - benchmark
POS = "#16a34a"
NEG = "#dc2626"
SEQ = px.colors.qualitative.Safe


def _layout(fig, title=None, height=420, pct_y=False):
    fig.update_layout(
        title=title, height=height, margin=dict(l=10, r=10, t=50 if title else 20, b=10),
        hovermode="x unified", legend=dict(orientation="h", y=1.02, x=0, yanchor="bottom"),
        template="plotly_white",
    )
    if pct_y:
        fig.update_yaxes(tickformat=".0%")
    return fig


def equity_curves(curves, log=True, title="Growth of 1"):
    """curves: dict name -> equity Series. First entry drawn as the strategy."""
    fig = go.Figure()
    for i, (name, s) in enumerate(curves.items()):
        color = STRAT if i == 0 else (BENCH if i == 1 else SEQ[i % len(SEQ)])
        fig.add_scatter(x=s.index, y=s.values, name=name,
                        line=dict(color=color, width=2.2 if i == 0 else 1.5))
    if log:
        fig.update_yaxes(type="log")
    return _layout(fig, title)


def drawdown_chart(drawdowns, title="Drawdown"):
    fig = go.Figure()
    for i, (name, s) in enumerate(drawdowns.items()):
        color = STRAT if i == 0 else BENCH
        fig.add_scatter(x=s.index, y=s.values, name=name, fill="tozeroy" if i == 0 else None,
                        line=dict(color=color, width=1.5))
    return _layout(fig, title, height=300, pct_y=True)


def weights_area(weights, title="Portfolio weights over time"):
    """Stacked weights; shorts drawn below zero."""
    w = weights.resample("W").last()
    fig = go.Figure()
    for i, col in enumerate(w.columns):
        color = SEQ[i % len(SEQ)]
        fig.add_bar(x=w.index, y=w[col], name=col, marker_color=color, marker_line_width=0)
    fig.update_layout(barmode="relative", bargap=0)
    return _layout(fig, title, height=380, pct_y=True)


def bar_weights(weights, title="Target weights"):
    w = weights.sort_values()
    colors = [POS if v > 0 else NEG for v in w.values]
    fig = go.Figure(go.Bar(x=w.values, y=w.index, orientation="h", marker_color=colors,
                           text=[f"{v:+.1%}" for v in w.values], textposition="outside"))
    fig.update_xaxes(tickformat=".0%")
    return _layout(fig, title, height=max(260, 28 * len(w) + 80))


def contribution_bar(contrib, title="Return contribution by asset"):
    c = contrib.sort_values()
    colors = [POS if v > 0 else NEG for v in c.values]
    fig = go.Figure(go.Bar(x=c.values, y=c.index, orientation="h", marker_color=colors))
    fig.update_xaxes(tickformat=".1%")
    return _layout(fig, title, height=max(260, 28 * len(c) + 80))


def heatmap(df, title=None, fmt=".2f", diverging=True, zmid=0):
    fig = px.imshow(df.astype(float), text_auto=fmt, aspect="auto",
                    color_continuous_scale="RdBu" if diverging else "Blues",
                    color_continuous_midpoint=zmid if diverging else None)
    fig.update_layout(coloraxis_showscale=False)
    return _layout(fig, title, height=max(300, 34 * len(df) + 100))


def monthly_heatmap(grid, title="Monthly returns"):
    fig = px.imshow(grid.astype(float), text_auto=".1%", aspect="auto",
                    color_continuous_scale="RdYlGn", color_continuous_midpoint=0)
    fig.update_layout(coloraxis_showscale=False)
    fig.update_yaxes(type="category")
    return _layout(fig, title, height=max(300, 26 * len(grid) + 100))


def price_chart(ohlc_or_close, ticker, sma=(50, 200)):
    s = ohlc_or_close
    fig = go.Figure()
    fig.add_scatter(x=s.index, y=s.values, name=ticker, line=dict(color=STRAT, width=1.8))
    for n, color in zip(sma, ["#f59e0b", "#7c3aed"]):
        if len(s) > n:
            m = s.rolling(n).mean()
            fig.add_scatter(x=m.index, y=m.values, name=f"{n}-day avg",
                            line=dict(color=color, width=1.2, dash="dot"))
    return _layout(fig, f"{ticker} price (adjusted)")


def line_chart(df, title=None, pct_y=False, height=380):
    fig = go.Figure()
    for i, c in enumerate(df.columns):
        fig.add_scatter(x=df.index, y=df[c], name=str(c),
                        line=dict(color=SEQ[i % len(SEQ)], width=1.6))
    return _layout(fig, title, height=height, pct_y=pct_y)


def histogram(x, title=None, marker=None):
    fig = go.Figure(go.Histogram(x=x, nbinsx=80, marker_color=STRAT, opacity=0.85))
    if marker is not None:
        fig.add_vline(x=marker, line_dash="dash", line_color=NEG)
    fig.update_xaxes(tickformat=".1%")
    return _layout(fig, title, height=340)


def fan_chart(paths, title="Simulated paths", n_show=60):
    """paths: array (horizon+1 x n_sims). Shows percentile bands plus a few sample paths."""
    t = np.arange(paths.shape[0])
    q = np.percentile(paths, [5, 25, 50, 75, 95], axis=1)
    fig = go.Figure()
    for j in range(min(n_show, paths.shape[1])):
        fig.add_scatter(x=t, y=paths[:, j], mode="lines", showlegend=False, hoverinfo="skip",
                        line=dict(color="rgba(37,99,235,0.08)", width=1))
    fig.add_scatter(x=t, y=q[0], line=dict(width=0), showlegend=False, hoverinfo="skip")
    fig.add_scatter(x=t, y=q[4], fill="tonexty", fillcolor="rgba(37,99,235,0.15)",
                    line=dict(width=0), name="5–95%")
    fig.add_scatter(x=t, y=q[1], line=dict(width=0), showlegend=False, hoverinfo="skip")
    fig.add_scatter(x=t, y=q[3], fill="tonexty", fillcolor="rgba(37,99,235,0.3)",
                    line=dict(width=0), name="25–75%")
    fig.add_scatter(x=t, y=q[2], line=dict(color=STRAT, width=2.5), name="Median")
    fig.update_xaxes(title="Trading days ahead")
    return _layout(fig, title)


def donut(values, title=None, hole=0.6):
    """Allocation donut. values: Series label -> positive amount."""
    v = values[values.abs() > 1e-9].abs()
    fig = go.Figure(go.Pie(labels=v.index, values=v.values, hole=hole, sort=False,
                           marker=dict(colors=SEQ[: len(v)], line=dict(color="white", width=2)),
                           textinfo="label+percent", textposition="outside"))
    fig.update_layout(showlegend=False)
    return _layout(fig, title, height=320)


def compare_weights(current, optimal, title="Current vs optimal weights"):
    idx = list(dict.fromkeys(list(current.index) + list(optimal.index)))
    c = current.reindex(idx).fillna(0)
    o = optimal.reindex(idx).fillna(0)
    fig = go.Figure()
    fig.add_bar(x=idx, y=c.values, name="Current", marker_color=BENCH)
    fig.add_bar(x=idx, y=o.values, name="Optimal", marker_color=STRAT)
    fig.update_layout(barmode="group", bargap=0.3)
    return _layout(fig, title, height=340, pct_y=True)


def return_bars(labels, returns, title=None):
    colors = [POS if r >= 0 else NEG for r in returns]
    fig = go.Figure(go.Bar(x=returns, y=labels, orientation="h", marker_color=colors,
                           text=[f"{r:+.1%}" for r in returns], textposition="auto"))
    fig.update_xaxes(tickformat=".0%")
    fig.update_yaxes(autorange="reversed")
    return _layout(fig, title, height=max(240, 34 * len(labels) + 80))

"""analytics/metrics.py - score a finished set of returns."""

import calendar

import numpy as np
import pandas as pd

from config import TRADING_DAYS
from analytics.risk import drawdown


def ann_return(r):
    """Compound annual growth rate."""
    r = r.dropna()
    if len(r) == 0:
        return np.nan
    growth = (1 + r).prod()
    return growth ** (TRADING_DAYS / len(r)) - 1 if growth > 0 else -1.0


def ann_vol(r):
    return r.std() * np.sqrt(TRADING_DAYS)


def sharpe(r, rf=0.0):
    excess = r - rf / TRADING_DAYS
    sd = excess.std()
    return excess.mean() / sd * np.sqrt(TRADING_DAYS) if sd > 0 else np.nan


def sortino(r, rf=0.0):
    excess = r - rf / TRADING_DAYS
    downside = np.sqrt((np.minimum(excess, 0) ** 2).mean())
    return excess.mean() / downside * np.sqrt(TRADING_DAYS) if downside > 0 else np.nan


def max_drawdown(r):
    return drawdown((1 + r.fillna(0)).cumprod()).min()


def monthly_returns(r):
    return (1 + r).resample("ME").prod() - 1


def summary(r, benchmark=None, turnover=None, gross=None, rf=0.0):
    """One dictionary of all headline statistics."""
    r = r.dropna()
    m = monthly_returns(r)
    mdd = max_drawdown(r)
    cagr = ann_return(r)
    out = {
        "CAGR": cagr,
        "Volatility": ann_vol(r),
        "Sharpe": sharpe(r, rf),
        "Sortino": sortino(r, rf),
        "Max drawdown": mdd,
        "Calmar": cagr / abs(mdd) if mdd < 0 else np.nan,
        "% positive months": (m > 0).mean(),
        "Best month": m.max(),
        "Worst month": m.min(),
        "Skew (daily)": r.skew(),
    }
    if benchmark is not None:
        b = benchmark.reindex(r.index).fillna(0)
        var_b = b.var()
        out["Correlation to bench"] = r.corr(b)
        out["Beta to bench"] = r.cov(b) / var_b if var_b > 0 else np.nan
    if turnover is not None:
        years = len(r) / TRADING_DAYS
        out["Turnover / yr"] = turnover.sum() / years if years > 0 else np.nan
    if gross is not None:
        out["Avg gross exposure"] = gross.mean()
    return out


PCT_ROWS = {"CAGR", "Volatility", "Max drawdown", "% positive months",
            "Best month", "Worst month", "Avg gross exposure"}


def summary_table(series_dict, **kwargs):
    """DataFrame of summary() for several return series side by side (raw numbers)."""
    return pd.DataFrame({name: summary(r, **kwargs.get(name, {})) for name, r in series_dict.items()})


def format_table(df):
    """Format a summary table for display: percentages vs ratios."""
    out = df.copy().astype(object)
    for row in df.index:
        for col in df.columns:
            v = df.loc[row, col]
            if pd.isna(v):
                out.loc[row, col] = "–"
            elif row in PCT_ROWS:
                out.loc[row, col] = f"{v:.1%}"
            elif row == "Turnover / yr":
                out.loc[row, col] = f"{v:.1f}×"
            else:
                out.loc[row, col] = f"{v:.2f}"
    return out


def monthly_table(r):
    """Year x month grid of returns, plus a full-year column."""
    m = monthly_returns(r)
    tbl = pd.DataFrame({"Year": m.index.year, "Month": m.index.month, "r": m.values})
    grid = tbl.pivot(index="Year", columns="Month", values="r")
    grid.columns = [calendar.month_abbr[c] for c in grid.columns]
    grid["Year"] = (1 + r).groupby(r.index.year).prod() - 1
    return grid

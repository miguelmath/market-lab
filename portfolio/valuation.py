"""
portfolio/valuation.py - turn amounts into holdings and value them at today's prices.

A holding is stored as {ticker, amount, shares, price}: the amount invested,
the price on the day it was set, and therefore the number of shares
(fractional shares are allowed so small portfolios still make sense).
A negative amount means a short position.
"""

import pandas as pd


def make_holdings(amounts, prices_now):
    """amounts: dict ticker -> money. prices_now: Series of latest prices."""
    out = []
    for t, amt in amounts.items():
        amt = float(amt or 0)
        px = float(prices_now.get(t, float("nan")))
        if amt == 0 or not px == px or px <= 0:
            continue
        out.append({"ticker": t, "amount": round(amt, 2), "shares": amt / px, "price": px})
    return out


def value_holdings(holdings, cash, prices_now):
    """Table of each position at today's prices, plus total value."""
    rows = []
    for h in holdings:
        px_now = float(prices_now.get(h["ticker"], float("nan")))
        if not px_now == px_now:
            px_now = h["price"]                  # no fresh price: carry the old one
        value = h["shares"] * px_now
        rows.append({
            "Asset": h["ticker"],
            "Shares": h["shares"],
            "Price then": h["price"],
            "Price now": px_now,
            "Invested": h["amount"],
            "Value now": value,
            "Gain": value - h["amount"],
            "Return": (px_now / h["price"] - 1) * (1 if h["amount"] >= 0 else -1),
        })
    table = pd.DataFrame(rows).set_index("Asset") if rows else pd.DataFrame(
        columns=["Shares", "Price then", "Price now", "Invested", "Value now", "Gain", "Return"])
    total = float(table["Value now"].sum()) + float(cash) if len(table) else float(cash)
    if len(table):
        table["Weight"] = table["Value now"] / total if total else 0.0
    return table, total


def current_weights(holdings, cash, prices_now):
    table, total = value_holdings(holdings, cash, prices_now)
    if not len(table) or total == 0:
        return pd.Series(dtype=float), total
    return table["Value now"] / total, total

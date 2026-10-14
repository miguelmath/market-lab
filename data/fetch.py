"""
data/fetch.py - everything that talks to the outside world.

Nothing else in the project imports yfinance. If you switch data source
later, this is the only file that changes.
"""

import zlib

import numpy as np
import pandas as pd

from data import cache


def is_current(end):
    """True when the request runs up to today, i.e. it should include the latest prices."""
    return end is None or pd.Timestamp(end).normalize() >= pd.Timestamp.today().normalize()


def yahoo_end(end):
    """
    Yahoo treats `end` as EXCLUSIVE, so passing today's date silently drops
    today's prices. Up to today -> no end at all (Yahoo returns everything up
    to the latest trade); a past date -> the day after, so that day is included.
    """
    if is_current(end):
        return None
    return str((pd.Timestamp(end) + pd.Timedelta(days=1)).date())


def fix_unit_glitches(prices):
    """
    Yahoo occasionally reports a London price in pounds instead of pence (or
    the reverse) for a day or two: a sudden 100x jump that reverses. Detect
    points ~100x away from their neighbours and scale them back.
    """
    out = prices.copy()
    for t in out.columns:
        s = out[t]
        ref = s.rolling(11, center=True, min_periods=3).median()
        ratio = s / ref
        too_big = ratio.between(50, 200)
        too_small = ratio.between(1 / 200, 1 / 50)
        if too_big.any() or too_small.any():
            s = s.where(~too_big, s / 100).where(~too_small, s * 100)
            out[t] = s
    return out


def get_prices(tickers, start, end=None, use_cache=True):
    """Download adjusted daily closing prices: dates as rows, one column per ticker."""
    import yfinance as yf  # imported here so offline/demo mode works without it

    tickers = list(dict.fromkeys(t.strip().upper() for t in tickers if t.strip()))
    if not tickers:
        raise ValueError("No tickers given.")

    current = is_current(end)
    # recent data is only reused for 15 minutes; past-only history can be kept for a day
    if use_cache:
        cached = cache.load(tickers, start, "latest" if current else end,
                            max_age_hours=0.25 if current else 24)
        if cached is not None:
            return cached

    raw = yf.download(tickers, start=start, end=yahoo_end(end), auto_adjust=True,
                      progress=False, threads=True)
    if raw is None or raw.empty:
        raise ValueError(f"No data returned for {tickers}. Check the tickers and dates.")

    # yfinance returns columns like ("Close", "SPY"); keep only the Close block
    if isinstance(raw.columns, pd.MultiIndex):
        prices = raw["Close"]
    else:
        prices = raw[["Close"]].rename(columns={"Close": tickers[0]})
    if isinstance(prices, pd.Series):
        prices = prices.to_frame(tickers[0])

    prices = prices.dropna(how="all")
    missing = [t for t in tickers if t not in prices.columns or prices[t].isna().all()]
    prices = prices.drop(columns=[t for t in missing if t in prices.columns])
    if prices.empty:
        raise ValueError(f"No valid data for any of {tickers}.")

    prices.index = pd.to_datetime(prices.index).tz_localize(None).normalize()
    prices = prices[~prices.index.duplicated(keep="last")].sort_index()
    prices = fix_unit_glitches(prices[[t for t in tickers if t in prices.columns]])
    prices.attrs["missing"] = missing

    if use_cache:
        cache.save(prices, tickers, start, "latest" if current else end)
    return prices


def latest_quotes(tickers):
    """
    The most recent price of each ticker in its OWN trading currency, with the
    date it was set: what you'd see on a broker or on finance.yahoo.com.
    Returns a DataFrame indexed by ticker: Price, Currency (as Yahoo quotes it), As of.
    """
    start = str((pd.Timestamp.today() - pd.Timedelta(days=12)).date())
    px = get_prices(tickers, start, None)
    rows = {}
    for t in px.columns:
        s = px[t].dropna()
        if len(s):
            rows[t] = {"Price": float(s.iloc[-1]), "As of": s.index[-1]}
    return pd.DataFrame.from_dict(rows, orient="index")


def get_info(ticker):
    """Return a dict of descriptive data (name, sector, valuation...) for one ticker."""
    import yfinance as yf

    try:
        info = yf.Ticker(ticker).info or {}
    except Exception:
        info = {}

    fields = {
        "Name": "longName", "Type": "quoteType", "Exchange": "exchange",
        "Currency": "currency", "Sector": "sector", "Industry": "industry",
        "Category": "category", "Market cap": "marketCap", "Total assets": "totalAssets",
        "Trailing P/E": "trailingPE", "Forward P/E": "forwardPE",
        "Price/Book": "priceToBook", "Dividend yield": "dividendYield",
        "Expense ratio": "netExpenseRatio", "Beta": "beta",
        "52w high": "fiftyTwoWeekHigh", "52w low": "fiftyTwoWeekLow",
    }
    out = {label: info.get(key) for label, key in fields.items()}
    out = {k: v for k, v in out.items() if v not in (None, "", "None")}
    out["_summary"] = info.get("longBusinessSummary", "")
    return out


def synthetic_prices(tickers, start="2006-01-01", end=None, seed=42):
    """
    Generate realistic fake prices (with trends and volatility regimes).

    Used for offline demo and for tests: lets you check the whole pipeline
    without internet. Never use these results for real decisions.
    """
    tickers = list(dict.fromkeys(tickers))
    dates = pd.bdate_range(start, end or pd.Timestamp.today().normalize())
    n = len(dates)
    common = np.random.default_rng(seed).normal(0, 1, n)          # shared market factor
    regime = 1 + 0.8 * (np.sin(np.arange(n) / 400) > 0.6)          # periodic stress
    cols = []
    for t in tickers:
        # each ticker gets its own random stream, so its prices don't depend
        # on which other tickers were requested alongside it
        rng = np.random.default_rng(seed + zlib.crc32(t.encode()))
        vol = rng.uniform(0.06, 0.35) / np.sqrt(252)
        loading = rng.uniform(-0.3, 0.8)
        level, drift = rng.normal(0, 0.15), np.empty(n)
        for i in range(n):                    # slowly changing drift = trends for momentum to find
            if i % 63 == 0:
                level = 0.7 * level + rng.normal(0, 0.15)
            drift[i] = level / 252
        shocks = (loading * common + np.sqrt(1 - loading ** 2) * rng.normal(0, 1, n)) * vol
        cols.append(100 * np.exp(np.cumsum(drift + shocks * regime)))
    prices = np.column_stack(cols) if cols else np.empty((n, 0))
    return pd.DataFrame(prices, index=dates, columns=list(tickers))


def load_csv(file):
    """Read a user-supplied CSV: first column dates, other columns prices."""
    df = pd.read_csv(file, index_col=0, parse_dates=True)
    df = df.apply(pd.to_numeric, errors="coerce").dropna(how="all").sort_index()
    if df.empty:
        raise ValueError("CSV contained no numeric price data.")
    return df


if __name__ == "__main__":
    print(get_prices(["SPY", "GLD"], "2024-01-01", "2024-03-01").head())

"""
data/cache.py - save downloaded prices to disk and load them back.

Downloading 20 years of data on every run is slow and Yahoo sometimes
rate-limits, so each download is saved as a CSV in data/cache/.
"""

import hashlib
import time
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).parent / "cache"


def _key(tickers, start, end):
    """Build a short, unique file name for this exact request."""
    text = ",".join(sorted(tickers)) + f"|{start}|{end}"
    return hashlib.md5(text.encode()).hexdigest()[:16]


def load(tickers, start, end, max_age_hours=12):
    """Return cached prices if a fresh enough copy exists, else None."""
    path = CACHE_DIR / f"{_key(tickers, start, end)}.csv"
    if not path.exists():
        return None
    age_hours = (time.time() - path.stat().st_mtime) / 3600
    if age_hours > max_age_hours:
        return None
    return pd.read_csv(path, index_col=0, parse_dates=True)


def save(prices, tickers, start, end):
    """Write a price table to the cache folder."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    prices.to_csv(CACHE_DIR / f"{_key(tickers, start, end)}.csv")


def clear():
    """Delete every cached file. Returns how many were removed."""
    files = list(CACHE_DIR.glob("*.csv"))
    for f in files:
        f.unlink()
    return len(files)

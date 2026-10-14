"""
data/fx.py - currencies and exchange rates.

Every price is converted into the base currency you choose in the sidebar,
so returns, risk and amounts all mean "in my money". A UK investor holding
a US ETF earns the ETF's return plus or minus the dollar's move against the
pound, which is exactly what the converted prices show.

London prices on Yahoo are usually quoted in pence ("GBp"); they are divided
by 100 to get pounds.
"""

import pandas as pd

from data.fetch import yahoo_end

CURRENCIES = {
    "GBP": "£", "USD": "$", "EUR": "€", "CHF": "CHF ", "JPY": "¥",
    "CAD": "C$", "AUD": "A$", "HKD": "HK$", "SEK": "SEK ", "INR": "₹",
}

# Yahoo ticker suffix -> trading currency (used when Yahoo doesn't say)
SUFFIX_CCY = {
    ".L": "GBp", ".IL": "USD", ".DE": "EUR", ".F": "EUR", ".PA": "EUR", ".AS": "EUR", ".MI": "EUR",
    ".MC": "EUR", ".BR": "EUR", ".LS": "EUR", ".VI": "EUR", ".HE": "EUR", ".IR": "EUR",
    ".SW": "CHF", ".T": "JPY", ".HK": "HKD", ".TO": "CAD", ".V": "CAD", ".AX": "AUD",
    ".ST": "SEK", ".CO": "DKK", ".OL": "NOK", ".NS": "INR", ".BO": "INR", ".KS": "KRW",
    ".SS": "CNY", ".SZ": "CNY", ".SA": "BRL", ".MX": "MXN", ".SI": "SGD", ".JO": "ZAc",
}

# Minor units quoted by some exchanges: (major currency, divisor)
MINOR_UNITS = {"GBp": ("GBP", 100), "GBX": ("GBP", 100), "ZAc": ("ZAR", 100), "ILA": ("ILS", 100)}


def symbol(ccy):
    return CURRENCIES.get(ccy, f"{ccy} ")


def guess_currency(ticker):
    """Trading currency from the ticker's exchange suffix (US tickers have none)."""
    t = ticker.upper()
    if t.endswith("=X") or t.startswith("^"):
        return "USD"
    for suffix, ccy in sorted(SUFFIX_CCY.items(), key=lambda kv: -len(kv[0])):
        if t.endswith(suffix.upper()):
            return ccy
    return "USD"


def major(ccy):
    """('GBP', 100) for 'GBp'; ('USD', 1) for 'USD'."""
    return MINOR_UNITS.get(ccy, (ccy.upper(), 1))


def lookup_currencies(tickers):
    """Ask Yahoo what currency each ticker trades in; fall back to the suffix."""
    out = {}
    try:
        import yfinance as yf
    except Exception:
        yf = None
    for t in tickers:
        ccy = None
        if yf is not None:
            tk = yf.Ticker(t)
            # two independent Yahoo endpoints before falling back to a guess: London lines can be
            # quoted in pence (GBp) or in dollars (e.g. CSPX.L), and a wrong guess is a 100x error
            for read in (lambda: tk.fast_info.get("currency"),
                         lambda: tk.get_history_metadata().get("currency")):
                try:
                    ccy = read()
                except Exception:
                    ccy = None
                if ccy:
                    break
        out[t] = ccy or guess_currency(t)
    return out


def download_rates(currencies, base, start, end=None):
    """
    Daily rate to turn 1 unit of each currency into the base currency.
    Returns a DataFrame (dates x currencies). Tries "XXXBBB=X", then the inverse.
    """
    import yfinance as yf

    need = sorted({c for c in currencies if c != base})
    rates = {}
    for c in need:
        series = None
        for pair, invert in ((f"{c}{base}=X", False), (f"{base}{c}=X", True)):
            try:
                raw = yf.download(pair, start=start, end=yahoo_end(end), auto_adjust=True, progress=False)
            except Exception:
                raw = None
            if raw is None or raw.empty:
                continue
            close = raw["Close"]
            if isinstance(close, pd.DataFrame):
                close = close.iloc[:, 0]
            close = close.dropna()
            if close.empty:
                continue
            series = 1 / close if invert else close
            break
        if series is None:
            raise ValueError(f"Couldn't download the {c}/{base} exchange rate.")
        series.index = pd.to_datetime(series.index).tz_localize(None)
        rates[c] = series
    return pd.DataFrame(rates)


def convert(prices, currencies, base, rates):
    """
    prices     : DataFrame of local-currency prices (dates x tickers)
    currencies : dict ticker -> trading currency as Yahoo reports it (e.g. 'GBp')
    rates      : DataFrame from download_rates (major currency -> base)
    """
    out = prices.copy()
    for t in prices.columns:
        ccy, divisor = major(currencies.get(t, "USD"))
        col = prices[t] / divisor
        if ccy != base:
            r = rates[ccy].reindex(prices.index.union(rates.index)).ffill().reindex(prices.index)
            col = col * r
        out[t] = col
    return out


def to_base(prices, base, start, end=None, currencies=None):
    """Convert a price table into the base currency. Returns (converted prices, currency map)."""
    currencies = currencies or lookup_currencies(list(prices.columns))
    majors = {major(c)[0] for c in currencies.values()}
    rates = download_rates(majors, base, start, end) if majors - {base} else pd.DataFrame()
    return convert(prices, currencies, base, rates), currencies

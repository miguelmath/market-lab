"""
config.py - the strategy rulebook.

Every setting the platform uses by default lives here. When judges ask
"what are your rules?", this file is the answer. The app lets you change
these values interactively, but these are the pre-committed defaults.
"""

# ---------------------------------------------------------------------------
# Universe: ticker -> asset class
# ---------------------------------------------------------------------------
UNIVERSE = {
    "SPY": "US equities",
    "EFA": "Intl equities",
    "EEM": "EM equities",
    "TLT": "Long bonds",
    "IEF": "Mid bonds",
    "GLD": "Gold",
    "DBC": "Commodities",
    "USO": "Oil",
    "UUP": "US dollar",
    "VNQ": "Real estate",
}
TICKERS = list(UNIVERSE.keys())

# Ready-made baskets for the app's dropdown
PRESETS = {
    "Cross-asset core (10 ETFs)": TICKERS,
    "US sectors": ["XLK", "XLF", "XLE", "XLV", "XLY", "XLP", "XLI", "XLU", "XLB", "XLRE", "XLC"],
    "Global equity indices": ["SPY", "EFA", "EEM", "EWU", "EWJ", "EWG", "FXI", "INDA"],
    "Commodities": ["GLD", "SLV", "USO", "UNG", "DBA", "CPER", "DBC"],
    "Bonds & rates": ["SHY", "IEF", "TLT", "TIP", "LQD", "HYG", "EMB"],
}

START_DATE = "2006-01-01"
END_DATE = None            # None = up to today
BENCHMARK = "SPY"

# ---------------------------------------------------------------------------
# Signal: blended time-series momentum
# ---------------------------------------------------------------------------
LOOKBACKS = [21, 63, 252]  # trading days: ~1, 3 and 12 months
SKIP_DAYS = 0              # set to 21 for the "12-1" variant

# ---------------------------------------------------------------------------
# Sizing and risk
# ---------------------------------------------------------------------------
VOL_HALFLIFE = 30          # days, for exponentially weighted volatility
COV_WINDOW = 252           # days of history for the covariance matrix
TARGET_VOL = 0.10          # 10% annualised portfolio volatility
MAX_WEIGHT = 0.25          # max |weight| in any single asset
MAX_GROSS = 1.0            # max sum of |weights| (1.0 = no leverage)
ALLOW_SHORT = True         # False = long/flat (negative signal -> cash)
DD_TRIGGER = 0.08          # drawdown from peak that halves positions
DD_SCALE = 0.5

# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------
REBALANCE = "W-FRI"        # weekly on Fridays; "ME" = month end, "D" = daily
COST_BPS = 5               # cost per unit of turnover, in basis points
TRADE_BUFFER = 0.02        # skip trades smaller than 2% of capital
RISK_FREE = 0.0            # annual rate earned on cash and used in Sharpe

TRADING_DAYS = 252

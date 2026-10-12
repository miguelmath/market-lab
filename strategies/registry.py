"""
strategies/registry.py - the menu of strategies the app can run.

Each entry says which signal function to use, which sizing method, and
which parameters the user can tweak. Add a new strategy by adding an entry.
"""

from strategies import momentum

STRATEGIES = {
    "Time-series momentum (vol-targeted)": {
        "signal": momentum.tsmom,
        "sizing": "vol_target",
        "description": "Long assets in an uptrend, short (or flat) those in a downtrend, "
                       "averaged over several lookbacks and sized so each asset carries similar risk. "
                       "This is the competition strategy.",
    },
    "Combined signals (momentum + trend)": {
        "signal": momentum.combined,
        "sizing": "vol_target",
        "description": "Average of time-series momentum, cross-sectional momentum and the 50/200-day trend, "
                       "sized so each asset carries similar risk and the portfolio hits the target volatility.",
    },
    "Cross-sectional momentum (vol-targeted)": {
        "signal": momentum.xsmom,
        "sizing": "vol_target",
        "description": "Rank assets by 12-1 month return; long the top third, short the bottom third.",
    },
    "Moving-average trend (vol-targeted)": {
        "signal": momentum.sma_trend,
        "sizing": "vol_target",
        "description": "Long when the 50-day average is above the 200-day, short or flat otherwise.",
    },
    "Risk parity (always long, vol-targeted)": {
        "signal": momentum.always_long,
        "sizing": "vol_target",
        "description": "Hold everything long, sized by inverse volatility and scaled to the target volatility.",
    },
    "Equal weight (rebalanced)": {
        "signal": momentum.always_long,
        "sizing": "equal",
        "description": "Equal capital in every asset, rebalanced on schedule. A naive benchmark.",
    },
}

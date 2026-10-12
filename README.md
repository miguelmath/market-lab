# Market Lab

A personal research and backtesting platform for the investment competition.
Built around a cross-asset time-series momentum strategy with volatility targeting.

## Quick start (no terminal needed)

1. Install Python 3.10+ from python.org (Windows: tick **Add python.exe to PATH**).
2. Unzip this folder.
3. Double-click `start_windows.bat` (Windows) or `start_mac.command` (Mac).
   The first run sets everything up (2-5 minutes); after that it starts in seconds.
4. Keep the black window open while you use the app; close it to stop.

## Manual setup in VS Code (alternative)

Open the `market_lab` folder in VS Code, open the terminal (`` Ctrl+` ``) and run:

```
python -m venv .venv
.venv\Scripts\activate          (Windows)
source .venv/bin/activate       (Mac)
pip install -r requirements.txt
```

Then `Ctrl+Shift+P` → **Python: Select Interpreter** → choose `.venv`.

## Run

```
streamlit run app.py
```

Your browser opens at `http://localhost:8501`. Stop it with `Ctrl+C` in the terminal.

Other commands:

```
python main.py          # backtest + today's weights in the terminal
python main.py --demo   # same, with offline synthetic data
pytest -q               # run the test suite
```

## Pages

| Page | What it's for |
|---|---|
| Market explorer | Snapshot of every instrument (trailing returns, volatility, trend), price charts with moving averages, fundamentals, comparisons, correlations, risk |
| Backtest | Run the strategy over history with costs; equity curve, drawdowns, statistics vs benchmark and equal weight, monthly returns, positions, attribution by asset and year, trade log, auto-generated rulebook |
| Robustness | In-sample vs out-of-sample split, rolling Sharpe, and a parameter grid (lookbacks × target volatility × rebalance × costs) |
| Monte Carlo | Block-bootstrap or normal simulation of the next N days: probability of loss, VaR, CVaR, fan chart |
| Live signals | Today's signals and target weights, risk contributions, exact share orders for your account, and a decision journal saved to `journal.csv` |

All settings live in the sidebar. Their defaults come from `config.py` - your pre-committed rulebook.

## Project layout

```
app.py                  the interface (start here)
main.py                 terminal version
config.py               default rules and universes
data/fetch.py           Yahoo Finance download, synthetic data, CSV upload
data/cache.py           saves downloads to data/cache/ (12-hour expiry)
analytics/returns.py    returns, cumulative growth
analytics/risk.py       volatility, covariance, drawdown, risk contributions
analytics/metrics.py    Sharpe, Sortino, CAGR, drawdown, summary tables
analytics/montecarlo.py simulations
strategies/momentum.py  signal functions (time-series momentum, cross-sectional, MA trend)
strategies/registry.py  the strategy menu - add new strategies here
portfolio/sizing.py     signals -> weights: volatility targeting, caps, orders
backtest/engine.py      the day-by-day simulator
backtest/robustness.py  parameter sweeps, in/out-of-sample split
reports/plots.py        all charts
ui/                     one file per page, plus the shared sidebar
tests/                  pytest tests
```

Data flows one way: `data → analytics → strategies → portfolio → backtest → reports/ui`.

## How the backtest avoids cheating

* Signals on day *t* use prices up to *t*'s close only; trades are placed at that close and earn day *t+1*'s return onwards.
* Positions drift with prices between rebalances (no free daily rebalancing).
* Costs are charged on every trade; trades smaller than the buffer are skipped.
* `tests/test_core.py` checks that changing future prices never changes past signals.

## Caveats

* Yahoo Finance is free but unofficial: data can have gaps, and ETFs only exist from their launch date (e.g. UUP 2007, USO 2006), so the early backtest has fewer assets.
* ETF universe has survivorship bias - you picked funds that exist today.
* "Synthetic demo" data is random and only for trying the app offline.

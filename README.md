# Market Lab

A research, portfolio and backtesting platform for the investment competition,
built around a cross-asset momentum strategy with volatility targeting.

Live at your Streamlit address (e.g. `less-market-lab.streamlit.app`). Every push to
the `main` branch of this repository updates the website automatically within a minute or two.

## Pages

| Section | Page | What it's for |
|---|---|---|
| | Home | Overview and shortcuts |
| Portfolios | Make my portfolio | Choose assets and amounts, analyse the mix, find the optimal weights (4 methods), save |
| | Saved portfolios | Live value and return of each saved portfolio, today's suggested adjustments, a full **report** (view or download), edit/delete |
| | Groups | Create a group, share the 6-character join code, see members' portfolios, a leaderboard and **Compare portfolios** (any number side by side on 27 metrics, best one highlighted, with charts) |
| Research | Market explorer | Trailing returns, trend, volatility, correlations, fundamentals |
| | Backtest | The strategy over history with costs, statistics, attribution, rulebook |
| | Robustness | In/out-of-sample split, rolling Sharpe, parameter grid |
| | Monte Carlo | Range of outcomes over the competition horizon |
| Trading | Live signals | This week's signals, exact orders, decision journal (saved to your account) |
| Account | Account | Sign in / create account |

**Research subject** (top of the sidebar) chooses what the Research and Live signals pages
analyse: the research universe, the portfolio you're building, or any saved portfolio. With a
portfolio selected, the strategy list adds **My portfolio, as held**, which tests your exact
weights (rebalanced on schedule); pick any other strategy to run it on the same assets instead.
The **Test in Research tools** buttons on the portfolio pages do this in one click.

**Currency** (sidebar, default GBP) converts every price into your chosen currency using daily
exchange rates from Yahoo, so foreign assets include currency moves; London prices quoted in pence
are converted to pounds. Each saved portfolio stays in the currency it was saved in.
Any Yahoo ticker works, including other exchanges by suffix (`.L` London, `.DE` Frankfurt, `.PA` Paris,
`.T` Tokyo, `.HK` Hong Kong, `.TO` Toronto, `.AX` Sydney); presets include UK-listed UCITS ETFs and
country ETFs.

Settings in the sidebar (data, strategy, risk, execution) apply to every page. Their
defaults come from `config.py`, the pre-committed rulebook.

### Optimiser methods (Make my portfolio)

* **Signals (recommended):** averages every signal in the app (time-series momentum,
  cross-sectional momentum, 50/200-day trend), sizes by volatility and scales to the
  target volatility. May keep part of the money in cash; that is the "optimal amount invested".
* **Risk parity:** equal risk from each asset, fully invested.
* **Minimum volatility:** lowest historical volatility, fully invested.
* **Maximum Sharpe:** best historical return per unit of risk. Past averages are noisy; use as a comparison.

## Connect a database (needed once, so accounts survive restarts)

Without a database, accounts and saved portfolios live in a file on the Streamlit server
and are wiped whenever the app restarts or updates. To keep them permanently, connect a
free Postgres database:

1. Go to **neon.tech**, click **Sign up**, and sign in with GitHub.
2. Create a project (any name, nearest region e.g. *Europe (London)* or *Frankfurt*).
3. On the project dashboard click **Connect**, and copy the **connection string**.
   It looks like `postgresql://user:password@ep-xxx.eu-central-1.aws.neon.tech/neondb?sslmode=require`.
4. On **share.streamlit.io**, open your app's **⋮ → Settings → Secrets** and paste:

   ```toml
   [connections.db]
   url = "postgresql://...the string you copied..."
   ```

5. Click **Save**. The app restarts and creates its tables automatically.

The Account page shows a warning while no database is connected.
Never put the connection string in a file in this repository: it contains a password.

## Running on your own computer

1. Install Python 3.12 or 3.13 from python.org (not newer: some libraries lag behind).
2. Double-click `start_windows.bat` (Windows) or `start_mac.command` (Mac), or run
   `bash start_mac.command` in Terminal if macOS blocks it.

Locally, data is kept in `app_data.db` in this folder. To use the same online database
locally, create `.streamlit/secrets.toml` with the same `[connections.db]` block (it is git-ignored).

Other commands:

```
python main.py          # backtest + today's weights in the terminal
python main.py --demo   # same, with offline synthetic data
pytest -q               # run the test suite
MARKET_LAB_OFFLINE=1 streamlit run app.py   # start with synthetic data selected
```

## Project layout

```
app.py                  navigation, styling, sidebar  (start here)
views/                  one file per page
ui/common.py            sidebar settings, data loading, sign-in helpers, layout helpers
ui/portfolio_tools.py   optimiser/backtest helpers shared by the portfolio pages
ui/compare.py           side-by-side portfolio comparison (Groups page)
ui/*_page.py            the research and trading pages
store/db.py             accounts, portfolios, groups, journal (Postgres or SQLite)
portfolio/optimise.py   the four optimisation methods
portfolio/valuation.py  holdings and live valuation
portfolio/sizing.py     signals -> weights: volatility targeting, caps, orders
strategies/momentum.py  signal functions (time-series, cross-sectional, trend, combined)
strategies/registry.py  the strategy menu
backtest/engine.py      the day-by-day simulator
analytics/              returns, risk, metrics, Monte Carlo
data/fetch.py           Yahoo Finance download, synthetic data, CSV upload
config.py               default rules and universes
tests/                  pytest tests (core maths + every page and flow)
```

## How the backtest avoids cheating

* Signals on day *t* use prices up to *t*'s close only; trades earn day *t+1*'s return onwards.
* Positions drift with prices between rebalances; costs are charged on every trade.
* `tests/test_core.py` checks that changing future prices never changes past signals.

## Caveats

* Yahoo Finance is free but unofficial; it occasionally refuses requests from shared servers.
  Prices include today's (live during market hours, ~15 min delayed) and refresh every 15 minutes;
  **Refresh prices** in the sidebar fetches them immediately. Portfolio pages show each asset's price in
  its own currency next to the converted one, so you can check it against your broker.
* ETFs only exist from their launch date, so early backtests have fewer assets.
* Sign-in lasts for the browser tab: refreshing the page signs you out.
* Passwords are stored as salted PBKDF2 hashes, but this is a student project; use a unique password.

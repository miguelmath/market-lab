"""
main.py - run the competition strategy from the terminal, no interface.

    python main.py            # real data from Yahoo Finance
    python main.py --demo     # synthetic offline data

Prints the backtest statistics and today's target weights.
"""

import sys

import pandas as pd

import config
from analytics import metrics
from analytics.returns import get_returns
from backtest.engine import BacktestParams, current_targets, run_backtest
from data.fetch import get_prices, synthetic_prices
from strategies.momentum import tsmom


def main():
    demo = "--demo" in sys.argv
    tickers = config.TICKERS
    load = synthetic_prices if demo else get_prices
    prices = load(list(dict.fromkeys(tickers + [config.BENCHMARK])), config.START_DATE, config.END_DATE)
    bench = prices[config.BENCHMARK]
    prices = prices[[t for t in tickers if t in prices.columns]]

    params = BacktestParams(signal_kwargs={"lookbacks": tuple(config.LOOKBACKS), "skip": config.SKIP_DAYS})
    res = run_backtest(prices, tsmom, params)
    b = get_returns(bench.to_frame()).iloc[:, 0].reindex(res.returns.index).fillna(0)

    table = metrics.summary_table(
        {"Strategy": res.returns, f"Buy & hold {config.BENCHMARK}": b},
        Strategy=dict(benchmark=b, turnover=res.turnover, gross=res.gross),
    )
    pd.set_option("display.width", 120)
    print(f"\nBacktest {res.returns.index[0]:%Y-%m-%d} to {res.returns.index[-1]:%Y-%m-%d}"
          + ("  [SYNTHETIC DATA]" if demo else ""))
    print(metrics.format_table(table))

    _, _, w, _ = current_targets(prices, tsmom, params)
    print(f"\nTarget weights at {prices.index[-1]:%Y-%m-%d} close:")
    print(w.map(lambda x: f"{x:+.1%}").to_string())


if __name__ == "__main__":
    main()

"""Thin wrapper: runs the backtest page with the current sidebar settings."""

from ui import backtest_page
from ui.common import settings

backtest_page.page(settings())

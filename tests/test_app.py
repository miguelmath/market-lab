"""Headless test: every page of the app renders without errors on demo data."""

import pytest
from streamlit.testing.v1 import AppTest

PAGES = ["📊 Market explorer", "🧪 Backtest", "🛡️ Robustness", "🎲 Monte Carlo", "🎯 Live signals"]


@pytest.mark.parametrize("page", PAGES)
def test_page_renders(page):
    at = AppTest.from_file("../app.py", default_timeout=120)
    at.run()
    at.sidebar.radio[0].set_value(page)
    at.sidebar.selectbox[0].set_value("Synthetic demo (offline)")
    at.run()
    assert not at.exception, at.exception
    assert not at.error, [e.value for e in at.error]

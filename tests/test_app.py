"""
Headless tests: every page renders, and the account / portfolio / group
flows work end to end. Uses synthetic prices and a throwaway database.
"""

import os
import tempfile
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app.py")
DB = Path(tempfile.mkdtemp()) / "test.db"
os.environ["MARKET_LAB_DB_URL"] = f"sqlite:///{DB}"

PAGES = ["views/home.py", "views/make_portfolio.py", "views/saved_portfolios.py", "views/groups.py",
         "views/explorer.py", "views/backtest.py", "views/robustness.py", "views/montecarlo.py",
         "views/live.py", "views/account.py"]


def open_app(page=None, user=None):
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    at.selectbox(key="src").set_value("Synthetic demo (offline)")
    if user:
        at.session_state["user"] = user
    at.run()
    if page:
        at.switch_page(page)
        at.run()
    return at


def ok(at):
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


@pytest.mark.parametrize("page", PAGES)
def test_page_renders_signed_out(page):
    ok(open_app(page))


def _user(name):
    from store.db import Store
    store = Store(os.environ["MARKET_LAB_DB_URL"])
    try:
        return store.create_user(name, "password1")
    except ValueError:
        return store.authenticate(name, "password1")


def test_signup_through_form():
    at = open_app("views/account.py")
    at.text_input(key="su_user").set_value("newperson")
    at.text_input(key="su_p1").set_value("abcdef1")
    at.text_input(key="su_p2").set_value("abcdef1")
    at.button[1].click()          # second form's submit button
    at.run()
    ok(at)
    assert at.session_state["user"]["username"] == "newperson"


def test_make_optimise_save_and_track():
    user = _user("builder")
    at = open_app("views/make_portfolio.py", user)
    ok(at)
    # optimise with every method
    for method in ["risk_parity", "min_var", "max_sharpe", "signals"]:
        at.radio(key="pf_method").set_value(method)
        at.run()
        next(b for b in at.button if b.label == "Find the optimal portfolio").click()
        at.run()
        ok(at)
    next(b for b in at.button if b.label == "Use these amounts").click()
    at.run()
    ok(at)
    next(b for b in at.button if "Save portfolio" in b.label).click()
    at.run()
    ok(at)

    from store.db import Store
    saved = Store(os.environ["MARKET_LAB_DB_URL"]).list_portfolios(user["id"])
    assert len(saved) == 1 and saved[0]["holdings"]

    at.switch_page("views/saved_portfolios.py")
    at.run()
    ok(at)
    assert any("Portfolios" == m.label for m in at.metric)
    apply_btn = next(b for b in at.button if b.label == "Apply these adjustments")
    apply_btn.click()
    at.run()
    ok(at)

    # full report: build, view and download
    next(b for b in at.button if b.label == "Build report").click()
    at.run()
    ok(at)
    assert at.get("download_button"), "report download button missing"


def test_groups_create_join_leaderboard():
    owner, friend = _user("owner1"), _user("friend1")
    at = open_app("views/groups.py", owner)
    at.text_input[0].set_value("Test team")
    next(b for b in at.button if b.label == "Create group").click()
    at.run()
    ok(at)
    from store.db import Store
    store = Store(os.environ["MARKET_LAB_DB_URL"])
    code = store.list_groups(owner["id"])[0]["code"]
    store.save_portfolio(owner["id"], "Owner pf", [{"ticker": "SPY", "amount": 1000, "shares": 10, "price": 100}], 0)
    store.save_portfolio(friend["id"], "Friend pf", [{"ticker": "GLD", "amount": 500, "shares": 5, "price": 100}], 500)

    at2 = open_app("views/groups.py", friend)
    at2.text_input[1].set_value(code)
    next(b for b in at2.button if b.label == "Join group").click()
    at2.run()
    ok(at2)
    assert any("Leaderboard" in m.value for m in at2.markdown)


def test_groups_compare_portfolios():
    a, b = _user("cmp_a"), _user("cmp_b")
    from store.db import Store
    store = Store(os.environ["MARKET_LAB_DB_URL"])
    g = store.create_group("Compare team", a["id"])
    store.join_group(g["code"], b["id"])
    store.save_portfolio(a["id"], "Equity heavy", [
        {"ticker": "SPY", "amount": 6000, "shares": 60, "price": 100},
        {"ticker": "EFA", "amount": 3000, "shares": 30, "price": 100}], 1000)
    store.save_portfolio(b["id"], "Defensive", [
        {"ticker": "IEF", "amount": 5000, "shares": 50, "price": 100},
        {"ticker": "GLD", "amount": 3000, "shares": 30, "price": 100},
        {"ticker": "TLT", "amount": -1000, "shares": -10, "price": 100}], 3000, {"currency": "GBP"})
    store.save_portfolio(b["id"], "Mixed", [
        {"ticker": "SPY", "amount": 4000, "shares": 40, "price": 100},
        {"ticker": "GLD", "amount": 4000, "shares": 40, "price": 100}], 2000)
    at = open_app("views/groups.py", a)
    ok(at)
    assert any("Compare portfolios" in m.value for m in at.markdown)
    assert any(" / " in str(m.value) for m in at.metric), "scorecard missing"
    assert any("Scorecard" in m.value for m in at.markdown)
    # every history length and metric choice renders
    for period in ["1 year", "Longest shared history"]:
        at.selectbox(key=f"cmp_period_{g['id']}").set_value(period)
        at.run()
        ok(at)
    at.selectbox(key=f"cmp_metric_{g['id']}").set_value("Max drawdown")
    at.run()
    ok(at)
    for i in range(5):                                # more than the old 6-portfolio limit
        u = _user(f"cmp_x{i}")
        store.join_group(g["code"], u["id"])
        store.save_portfolio(u["id"], f"Extra {i}", [{"ticker": "SPY", "amount": 1000, "shares": 10, "price": 100},
                                                     {"ticker": "IEF", "amount": 1000 + i * 100, "shares": 10, "price": 100}], 0)
    at = open_app("views/groups.py", a)
    ok(at)
    next(btn for btn in at.button if btn.label.startswith("Select all")).click()
    at.run()
    ok(at)
    assert len(at.multiselect(key=f"cmp_pick_{g['id']}").value) == 8
    assert sum(" / " in str(m.value) for m in at.metric) == 8
    at.multiselect(key=f"cmp_pick_{g['id']}").set_value(["cmp_a · Equity heavy"])
    at.run()
    ok(at)


RESEARCH = ["views/explorer.py", "views/backtest.py", "views/robustness.py", "views/montecarlo.py", "views/live.py"]


@pytest.mark.parametrize("page", RESEARCH)
def test_research_pages_with_portfolio_subject(page):
    user = _user("researcher")
    from store.db import Store
    store = Store(os.environ["MARKET_LAB_DB_URL"])
    if not store.list_portfolios(user["id"]):
        store.save_portfolio(user["id"], "Test mix", [
            {"ticker": "SPY", "amount": 5000, "shares": 50, "price": 100},
            {"ticker": "GLD", "amount": 3000, "shares": 30, "price": 100},
            {"ticker": "TLT", "amount": -1000, "shares": -10, "price": 100}], 3000)
    pid = store.list_portfolios(user["id"])[0]["id"]
    for subject in ["builder", f"saved:{pid}"]:
        at = AppTest.from_file(APP, default_timeout=180)
        at.session_state["user"] = user
        at.session_state["builder"] = {"id": None, "name": "", "note": "", "shared": True, "method": "signals",
                                       "tickers": ["SPY", "EFA", "IEF"],
                                       "amounts": {"SPY": 6000.0, "EFA": 2000.0, "IEF": 2000.0}, "cash": 0.0}
        at.session_state["subject_next"] = subject
        at.run()
        at.selectbox(key="src").set_value("Synthetic demo (offline)")
        at.run()
        at.switch_page(page)
        at.run()
        ok(at)
        assert at.selectbox(key="strategy").value == "My portfolio, as held"
        if page.endswith("robustness.py"):
            next(b for b in at.button if b.label == "Run grid").click()
            at.run()
            ok(at)
        # the same page with a signal strategy on the portfolio's assets
        at.selectbox(key="strategy").set_value("Time-series momentum (vol-targeted)")
        at.run()
        ok(at)

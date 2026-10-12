"""Groups: share portfolios with teammates through a join code, with a leaderboard."""

import pandas as pd
import streamlit as st

from portfolio.valuation import value_holdings
from reports import plots
from ui import compare
from ui.common import get_store, money, page_header, require_user, settings

s = settings()
store = get_store()

page_header("Groups",
            "Create a group for your team and share the join code. Everyone in a group sees each "
            "other's shared portfolios and a live leaderboard.")
user = require_user("create or join groups")

c1, c2 = st.columns(2)
with c1.container(border=True):
    st.markdown("**Create a group**")
    with st.form("create_group", clear_on_submit=True, border=False):
        gname = st.text_input("Group name", placeholder="e.g. UCL Investment Team")
        if st.form_submit_button("Create group", type="primary", icon=":material/group_add:"):
            try:
                g = store.create_group(gname, user["id"])
                st.session_state["group_pick"] = g["id"]
                st.success(f"Created **{g['name']}**. Join code: **{g['code']}**")
            except ValueError as e:
                st.error(str(e))
with c2.container(border=True):
    st.markdown("**Join a group**")
    with st.form("join_group", clear_on_submit=True, border=False):
        code = st.text_input("Join code", placeholder="6 characters, e.g. K7M2QX", max_chars=10)
        if st.form_submit_button("Join group", icon=":material/login:"):
            try:
                g = store.join_group(code, user["id"])
                st.session_state["group_pick"] = g["id"]
                st.success(f"You joined **{g['name']}**.")
            except ValueError as e:
                st.error(str(e))

my_groups = store.list_groups(user["id"])
if not my_groups:
    st.info("You're not in any groups yet. Create one or ask a teammate for their join code.",
            icon=":material/groups:")
    st.stop()

ids = [g["id"] for g in my_groups]
if st.session_state.get("group_pick") not in ids:
    st.session_state["group_pick"] = ids[0]
labels = {g["id"]: f"{g['name']} · {g['member_count']} member{'s' if g['member_count'] != 1 else ''}"
          for g in my_groups}
gid = st.selectbox("Your groups", ids, format_func=labels.get, key="group_pick")
g = next(x for x in my_groups if x["id"] == gid)

with st.container(border=True):
    c1, c2 = st.columns([3, 2], vertical_alignment="center")
    c1.subheader(g["name"])
    c1.caption("Share this code so others can join from their own Groups page:")
    c1.code(g["code"], language=None)
    members = store.group_members(gid)
    c2.metric("Members", len(members))
    c2.caption(", ".join(m["username"] for m in members))

    ports = store.group_portfolios(gid)
    if not ports:
        st.info("No shared portfolios in this group yet. Portfolios saved with **Share with my groups** "
                "switched on appear here.", icon=":material/folder_shared:")
    else:
        # each portfolio is valued in its own currency; the ranking uses % returns, so it's fair across currencies
        by_ccy = {}
        for p in ports:
            p["_ccy"] = p["settings"].get("currency", "USD")
            by_ccy.setdefault(p["_ccy"], set()).update(h["ticker"] for h in p["holdings"])
        px_by = {c: (s.prices_for(sorted(t), base=c) if t else pd.DataFrame()) for c, t in by_ccy.items()}
        rows, seen = [], {}
        for p in ports:
            lab = f"{p['username']} · {p['name']}"
            seen[lab] = seen.get(lab, 0) + 1
            p["_label"] = lab if seen[lab] == 1 else f"{lab} ({seen[lab]})"
            px_c = px_by[p["_ccy"]]
            latest = px_c.ffill().iloc[-1] if len(px_c) else pd.Series(dtype=float)
            table, value = value_holdings(p["holdings"], p["cash"], latest)
            p["_table"], p["_value"] = table, value
            rows.append({"Member": p["username"], "Portfolio": p["name"], "Currency": p["_ccy"],
                         "Started": p["created_at"].date(),
                         "Start value": money(p["start_value"], ccy=p["_ccy"]),
                         "Value now": money(value, ccy=p["_ccy"]),
                         "Return": value / p["start_value"] - 1 if p["start_value"] else 0.0,
                         "Assets": ", ".join(h["ticker"] for h in p["holdings"])})
        board = pd.DataFrame(rows).sort_values("Return", ascending=False).reset_index(drop=True)
        board.index = board.index + 1
        board.index.name = "Rank"

        tab_board, tab_cmp, tab_peek = st.tabs(["Leaderboard", "Compare portfolios", "Look inside a portfolio"])

        with tab_board:
            st.markdown("#### Leaderboard")
            st.caption("Ranked by return since each portfolio was started, at the latest prices. Each portfolio is "
                       "valued in its own currency, so returns compare fairly across members.")
            c1, c2 = st.columns([3, 2])
            c1.dataframe(board.style.format({"Return": "{:+.1%}"}), width="stretch")
            c2.plotly_chart(plots.return_bars([f"{r.Member} · {r.Portfolio}" for r in board.itertuples()],
                                              list(board["Return"])), width="stretch")

        with tab_cmp:
            st.markdown("#### Compare portfolios")
            st.caption("Pick two or more portfolios to see which does better on every metric: live return, "
                       "risk-adjusted return, drawdowns, recent momentum, diversification and how well each "
                       "lines up with the app's signals. The best value on each row is highlighted.")
            bench_by = {}
            if s.benchmark:
                for c in by_ccy:
                    b = s.prices_for([s.benchmark], base=c)
                    bench_by[c] = b[s.benchmark] if s.benchmark in b.columns else None
            compare.render(s, ports, px_by, bench_by, key=gid)

        with tab_peek:
            opts = {i: p["_label"] for i, p in enumerate(ports)}
            i = st.selectbox("Portfolio", list(opts), format_func=opts.get, key=f"peek_{gid}")
            p = ports[i]
            c1, c2 = st.columns([3, 2])
            if len(p["_table"]):
                c1.dataframe(p["_table"][["Value now", "Weight", "Return"]].style.format(
                    {"Value now": lambda v: money(v, ccy=p["_ccy"]), "Weight": "{:.1%}", "Return": "{:+.1%}"}),
                    width="stretch")
                alloc = p["_table"]["Value now"].copy()
                if p["cash"] > 0:
                    alloc["Cash"] = p["cash"]
                c2.plotly_chart(plots.donut(alloc), width="stretch")
            if p["note"]:
                st.caption(f"Note: {p['note']}")

with st.expander("Leave this group"):
    st.caption("You can rejoin later with the code. A group is deleted when its last member leaves.")
    if st.checkbox("I want to leave " + g["name"], key=f"leavechk_{gid}"):
        if st.button("Leave group", icon=":material/logout:", key=f"leave_{gid}"):
            store.leave_group(gid, user["id"])
            st.session_state.pop("group_pick", None)
            st.rerun()


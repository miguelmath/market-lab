"""Account: sign in, create an account, sign out."""

import streamlit as st

from ui.common import current_user, get_store, page_header

store = get_store()
page_header("Account", "An account keeps your saved portfolios, groups and decision journal.")

if not store.persistent:
    st.warning("This copy of the app isn't connected to a permanent database yet, so accounts and "
               "saved portfolios are wiped whenever the app restarts. See **Connect a database** in "
               "the README to fix this.", icon=":material/warning:")

user = current_user()
if user:
    with st.container(border=True):
        st.markdown(f"Signed in as **{user['username']}**.")
        c1, c2, c3 = st.columns(3)
        c1.page_link("views/saved_portfolios.py", label="Saved portfolios", icon=":material/folder_open:")
        c2.page_link("views/groups.py", label="Groups", icon=":material/groups:")
        if c3.button("Sign out", icon=":material/logout:"):
            st.session_state.pop("user", None)
            st.rerun()
    st.caption("You'll need to sign in again if you refresh the page or open the app in a new tab.")
    st.stop()

c = st.columns([1, 2, 1])[1]
with c:
    tab_in, tab_new = st.tabs(["Sign in", "Create account"])
    with tab_in:
        with st.form("signin"):
            u = st.text_input("Username", key="si_user")
            p = st.text_input("Password", type="password", key="si_pass")
            if st.form_submit_button("Sign in", type="primary", width="stretch"):
                found = store.authenticate(u, p)
                if found:
                    st.session_state["user"] = found
                    st.rerun()
                else:
                    st.error("Username or password is incorrect.")
    with tab_new:
        with st.form("signup"):
            u = st.text_input("Choose a username", help="3–30 characters: letters, numbers, dot, dash, underscore.",
                              key="su_user")
            p1 = st.text_input("Choose a password", type="password", help="At least 6 characters.", key="su_p1")
            p2 = st.text_input("Repeat password", type="password", key="su_p2")
            if st.form_submit_button("Create account", type="primary", width="stretch"):
                if p1 != p2:
                    st.error("The two passwords don't match.")
                else:
                    try:
                        st.session_state["user"] = store.create_user(u, p1)
                        st.rerun()
                    except ValueError as e:
                        st.error(str(e))
        st.caption("Passwords are stored as a secure one-way hash, but this is a student project: "
                   "don't reuse a password you use anywhere important.")

"""
store/db.py - accounts, saved portfolios and groups.

Data lives in a real database so it survives the app restarting:
  * Online: a Postgres database whose address is in Streamlit "Secrets"
    (see README: "Connect a database").
  * Locally / not configured: a SQLite file, app_data.db, in the project folder.

Passwords are never stored - only a salted PBKDF2 hash of them.
"""

import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets
from pathlib import Path

import sqlalchemy as sa

meta = sa.MetaData()

users = sa.Table(
    "users", meta,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("username", sa.String(40), nullable=False, unique=True),
    sa.Column("pw_hash", sa.String(128), nullable=False),
    sa.Column("salt", sa.String(64), nullable=False),
    sa.Column("created_at", sa.DateTime, nullable=False),
)

portfolios = sa.Table(
    "portfolios", meta,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    sa.Column("name", sa.String(80), nullable=False),
    sa.Column("note", sa.Text, nullable=False, default=""),
    sa.Column("holdings", sa.Text, nullable=False),        # JSON list of {ticker, amount, shares, price}
    sa.Column("cash", sa.Float, nullable=False, default=0.0),
    sa.Column("start_value", sa.Float, nullable=False),
    sa.Column("settings", sa.Text, nullable=False, default="{}"),   # JSON: optimiser method etc.
    sa.Column("shared", sa.Boolean, nullable=False, default=True),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("updated_at", sa.DateTime, nullable=False),
)

groups = sa.Table(
    "lab_groups", meta,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("name", sa.String(60), nullable=False),
    sa.Column("code", sa.String(12), nullable=False, unique=True),
    sa.Column("owner_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    sa.Column("created_at", sa.DateTime, nullable=False),
)

members = sa.Table(
    "group_members", meta,
    sa.Column("group_id", sa.Integer, sa.ForeignKey("lab_groups.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("joined_at", sa.DateTime, nullable=False),
)

journal = sa.Table(
    "journal", meta,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    sa.Column("entry_date", sa.String(10), nullable=False),
    sa.Column("kind", sa.String(20), nullable=False),
    sa.Column("decision", sa.Text, nullable=False, default=""),
    sa.Column("reasoning", sa.Text, nullable=False, default=""),
    sa.Column("expectation", sa.Text, nullable=False, default=""),
    sa.Column("review", sa.Text, nullable=False, default=""),
    sa.Column("created_at", sa.DateTime, nullable=False),
)

JOURNAL_FIELDS = ["entry_date", "kind", "decision", "reasoning", "expectation", "review"]

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O or 1/I confusion
PBKDF2_ROUNDS = 200_000


def _now():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None, microsecond=0)


def _hash(password, salt_hex):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), PBKDF2_ROUNDS).hex()


def normalise_url(url):
    """Accept the connection string exactly as Neon/Supabase/Heroku print it."""
    url = url.strip().strip('"').strip("'")
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


class Store:
    """All database reads and writes go through this class."""

    def __init__(self, url=None):
        if url:
            self.engine = sa.create_engine(normalise_url(url), pool_pre_ping=True, pool_recycle=280)
            self.persistent = True
        else:
            path = Path(__file__).resolve().parent.parent / "app_data.db"
            self.engine = sa.create_engine(f"sqlite:///{path}")
            self.persistent = False
        meta.create_all(self.engine)

    @classmethod
    def in_memory(cls):
        """Throwaway database for tests."""
        obj = cls.__new__(cls)
        obj.engine = sa.create_engine("sqlite://")
        obj.persistent = False
        meta.create_all(obj.engine)
        return obj

    # ------------------------------------------------------------- accounts
    def create_user(self, username, password):
        username = (username or "").strip()
        if not USERNAME_RE.match(username):
            raise ValueError("Username must be 3–30 characters: letters, numbers, dot, dash or underscore.")
        if len(password or "") < 6:
            raise ValueError("Password must be at least 6 characters.")
        salt = secrets.token_hex(16)
        with self.engine.begin() as c:
            taken = c.execute(sa.select(users.c.id).where(
                sa.func.lower(users.c.username) == username.lower())).first()
            if taken:
                raise ValueError("That username is taken. Try another.")
            uid = c.execute(users.insert().values(
                username=username, pw_hash=_hash(password, salt), salt=salt, created_at=_now())
            ).inserted_primary_key[0]
        return {"id": uid, "username": username}

    def authenticate(self, username, password):
        with self.engine.connect() as c:
            row = c.execute(sa.select(users).where(
                sa.func.lower(users.c.username) == (username or "").strip().lower())).mappings().first()
        if row and hmac.compare_digest(row["pw_hash"], _hash(password or "", row["salt"])):
            return {"id": row["id"], "username": row["username"]}
        return None

    # ----------------------------------------------------------- portfolios
    @staticmethod
    def _decode(row):
        p = dict(row)
        p["holdings"] = json.loads(p["holdings"])
        p["settings"] = json.loads(p["settings"] or "{}")
        return p

    def save_portfolio(self, user_id, name, holdings, cash, settings=None, note="", shared=True,
                       portfolio_id=None, start_value=None):
        name = (name or "").strip()[:80]
        if not name:
            raise ValueError("Give the portfolio a name.")
        value = sum(h["amount"] for h in holdings) + cash
        vals = dict(name=name, note=note or "", holdings=json.dumps(holdings), cash=float(cash),
                    settings=json.dumps(settings or {}), shared=bool(shared), updated_at=_now())
        with self.engine.begin() as c:
            if portfolio_id is None:
                vals.update(user_id=user_id, created_at=_now(),
                            start_value=float(start_value if start_value is not None else value))
                return c.execute(portfolios.insert().values(**vals)).inserted_primary_key[0]
            if start_value is not None:
                vals["start_value"] = float(start_value)
            res = c.execute(portfolios.update().where(
                (portfolios.c.id == portfolio_id) & (portfolios.c.user_id == user_id)).values(**vals))
            if res.rowcount == 0:
                raise ValueError("Portfolio not found.")
            return portfolio_id

    def list_portfolios(self, user_id):
        with self.engine.connect() as c:
            rows = c.execute(sa.select(portfolios).where(portfolios.c.user_id == user_id)
                             .order_by(portfolios.c.updated_at.desc())).mappings().all()
        return [self._decode(r) for r in rows]

    def get_portfolio(self, portfolio_id, user_id):
        with self.engine.connect() as c:
            row = c.execute(sa.select(portfolios).where(
                (portfolios.c.id == portfolio_id) & (portfolios.c.user_id == user_id))).mappings().first()
        return self._decode(row) if row else None

    def delete_portfolio(self, portfolio_id, user_id):
        with self.engine.begin() as c:
            c.execute(portfolios.delete().where(
                (portfolios.c.id == portfolio_id) & (portfolios.c.user_id == user_id)))

    # --------------------------------------------------------------- groups
    def create_group(self, name, owner_id):
        name = (name or "").strip()[:60]
        if not name:
            raise ValueError("Give the group a name.")
        with self.engine.begin() as c:
            for _ in range(20):
                code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
                if not c.execute(sa.select(groups.c.id).where(groups.c.code == code)).first():
                    break
            gid = c.execute(groups.insert().values(
                name=name, code=code, owner_id=owner_id, created_at=_now())).inserted_primary_key[0]
            c.execute(members.insert().values(group_id=gid, user_id=owner_id, joined_at=_now()))
        return {"id": gid, "name": name, "code": code}

    def join_group(self, code, user_id):
        code = (code or "").strip().upper().replace(" ", "").replace("-", "")
        with self.engine.begin() as c:
            g = c.execute(sa.select(groups).where(groups.c.code == code)).mappings().first()
            if not g:
                raise ValueError("No group has that code. Check it and try again.")
            already = c.execute(sa.select(members).where(
                (members.c.group_id == g["id"]) & (members.c.user_id == user_id))).first()
            if not already:
                c.execute(members.insert().values(group_id=g["id"], user_id=user_id, joined_at=_now()))
        return dict(g)

    def leave_group(self, group_id, user_id):
        with self.engine.begin() as c:
            c.execute(members.delete().where(
                (members.c.group_id == group_id) & (members.c.user_id == user_id)))
            left = c.execute(sa.select(sa.func.count()).select_from(members)
                             .where(members.c.group_id == group_id)).scalar()
            if left == 0:
                c.execute(groups.delete().where(groups.c.id == group_id))

    def list_groups(self, user_id):
        m2 = members.alias("m2")
        count = (sa.select(sa.func.count()).select_from(m2)
                 .where(m2.c.group_id == groups.c.id).correlate(groups).scalar_subquery())
        q = (sa.select(groups, count.label("member_count"))
             .join(members, members.c.group_id == groups.c.id)
             .where(members.c.user_id == user_id).order_by(groups.c.name))
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(q).mappings().all()]

    def group_members(self, group_id):
        q = (sa.select(users.c.id, users.c.username, members.c.joined_at)
             .join(members, members.c.user_id == users.c.id)
             .where(members.c.group_id == group_id).order_by(users.c.username))
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(q).mappings().all()]

    def group_portfolios(self, group_id):
        """Every shared portfolio belonging to a member of the group."""
        q = (sa.select(portfolios, users.c.username)
             .join(users, users.c.id == portfolios.c.user_id)
             .join(members, members.c.user_id == users.c.id)
             .where((members.c.group_id == group_id) & (portfolios.c.shared.is_(True)))
             .order_by(users.c.username, portfolios.c.name))
        with self.engine.connect() as c:
            return [self._decode(r) for r in c.execute(q).mappings().all()]

    # -------------------------------------------------------------- journal
    def add_journal(self, user_id, **fields):
        vals = {k: str(fields.get(k, "") or "") for k in JOURNAL_FIELDS}
        with self.engine.begin() as c:
            c.execute(journal.insert().values(user_id=user_id, created_at=_now(), **vals))

    def list_journal(self, user_id):
        with self.engine.connect() as c:
            rows = c.execute(sa.select(journal).where(journal.c.user_id == user_id)
                             .order_by(journal.c.entry_date.desc(), journal.c.id.desc())).mappings().all()
        return [dict(r) for r in rows]

    def replace_journal(self, user_id, entries):
        """Overwrite a user's journal (used after editing the table)."""
        with self.engine.begin() as c:
            c.execute(journal.delete().where(journal.c.user_id == user_id))
            for e in entries:
                vals = {k: str(e.get(k, "") or "") for k in JOURNAL_FIELDS}
                if any(vals.values()):
                    c.execute(journal.insert().values(user_id=user_id, created_at=_now(), **vals))


def database_url():
    """Find the database address in Streamlit secrets or an environment variable."""
    try:
        import streamlit as st
        return st.secrets["connections"]["db"]["url"]
    except Exception:
        return os.environ.get("MARKET_LAB_DB_URL")

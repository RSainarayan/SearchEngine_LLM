"""Database connections and tenant isolation.

Two logins (see docker-compose.yml / db/init):
- admin (DATABASE_ADMIN_URL): creates tables and tenants. Used by `python -m src.db ...`.
- app   (DATABASE_URL): everything else. A normal login, so PostgreSQL row-level
  security (RLS) applies: each query only sees rows of the tenant set for the session.

Use `tenant_session(tenant_id)` for all app work. Without a tenant it sees nothing.
"""

import os
import uuid
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from ..config import require_env  # noqa: F401  (also loads .env)
from .models import TENANT_TABLES, Base, Tenant


@lru_cache
def admin_engine() -> Engine:
    return create_engine(_url("DATABASE_ADMIN_URL"), pool_pre_ping=True)


@lru_cache
def app_engine() -> Engine:
    return create_engine(_url("DATABASE_URL"), pool_pre_ping=True)


def _url(name: str) -> str:
    url = os.getenv(name)
    if not url:
        raise RuntimeError(f"{name} is not set in .env (see .env.example).")
    return url


@contextmanager
def admin_session():
    with sessionmaker(admin_engine(), expire_on_commit=False)() as s, s.begin():
        yield s


@contextmanager
def tenant_session(tenant_id: uuid.UUID | str):
    """A transaction where PostgreSQL only shows/accepts rows of this tenant."""
    with sessionmaker(app_engine(), expire_on_commit=False)() as s, s.begin():
        # set_config(..., true) = only for this transaction, so pooled connections stay clean.
        s.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        yield s


NEW_COLUMNS = [("orders", "gmail_question_message_id", "VARCHAR(100)")]

_CURRENT_TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def init_db() -> None:
    """Creates missing tables and (re)applies row-level security. Safe to run again."""
    engine = admin_engine()
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        # Columns added after the first version (create_all only adds new tables).
        # A migration tool such as Alembic takes over this job as the schema grows.
        for table, column, sql_type in NEW_COLUMNS:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {sql_type}"))
        for table in TENANT_TABLES + ["tenants"]:
            column = "id" if table == "tenants" else "tenant_id"
            conn.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
            conn.execute(text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
            conn.execute(text(f"DROP POLICY IF EXISTS tenant_isolation ON {table}"))
            conn.execute(text(
                f"CREATE POLICY tenant_isolation ON {table} "
                f"USING ({column} = {_CURRENT_TENANT}) WITH CHECK ({column} = {_CURRENT_TENANT})"))
            conn.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO route_app"))
        # The app may read/update its own tenant, but only admins create or delete tenants.
        conn.execute(text("REVOKE INSERT, DELETE ON tenants FROM route_app"))


def create_tenant(name: str, slug: str, settings: dict | None = None) -> Tenant:
    with admin_session() as s:
        tenant = Tenant(name=name, slug=slug, settings=settings or {})
        s.add(tenant)
        s.flush()
        return tenant


def list_tenants() -> list[Tenant]:
    """Admin view of all businesses (for the local tenant picker / CLI)."""
    with admin_session() as s:
        return list(s.query(Tenant).order_by(Tenant.name))


def tenant_by_slug(slug: str) -> Tenant:
    with admin_session() as s:
        tenant = s.query(Tenant).filter_by(slug=slug).one_or_none()
        if tenant is None:
            raise RuntimeError(f"No tenant '{slug}'. Create it: python -m src.db create-tenant ...")
        return tenant

"""Needs the local PostgreSQL (docker compose up -d). Skipped if it isn't running."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from src.db.importer import parse_file, save_import
from src.db.models import Customer, Order, Tenant

try:
    from src.db.session import admin_session, create_tenant, init_db, tenant_session
    init_db()
    DB_OK = True
except Exception:  # database not running / not configured
    DB_OK = False

pytestmark = pytest.mark.skipif(not DB_OK, reason="local PostgreSQL not available")

SHEET = b"""order_id,customer_name,email,address,reply
T1,Ann,ann@example.com,"1 A St",I'm home Mondays
T2,Bob,bob@example.com,"2 B St",
"""


@pytest.fixture
def two_tenants():
    a = create_tenant("Test A", f"test-a-{uuid.uuid4().hex[:8]}")
    b = create_tenant("Test B", f"test-b-{uuid.uuid4().hex[:8]}")
    yield a.id, b.id
    with admin_session() as s:
        s.query(Tenant).filter(Tenant.id.in_([a.id, b.id])).delete()


def test_import_and_isolation(two_tenants):
    a, b = two_tenants
    with tenant_session(a) as s:
        save_import(s, a, parse_file(SHEET, "orders.csv"))
    with tenant_session(a) as s:
        assert s.query(Order).count() == 2
        assert s.query(Order).filter_by(order_ref="T1").one().status == "replied"
        assert s.query(Order).filter_by(order_ref="T2").one().status == "new"
    with tenant_session(b) as s:  # the other business sees nothing
        assert s.query(Order).count() == 0
        assert s.query(Customer).count() == 0
        assert s.query(Tenant).count() == 1  # only itself


def test_cannot_write_into_another_tenant(two_tenants):
    a, b = two_tenants
    with pytest.raises(DBAPIError, match="row-level security"):
        with tenant_session(b) as s:
            s.add(Customer(tenant_id=a, name="X", email="x@example.com", address="Y"))
            s.flush()


def test_no_tenant_means_no_rows(two_tenants):
    a, _ = two_tenants
    with tenant_session(a) as s:
        save_import(s, a, parse_file(SHEET, "orders.csv"))
    from src.db.session import app_engine
    with app_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM orders")).scalar() == 0


def test_reimport_updates_instead_of_duplicating(two_tenants):
    a, _ = two_tenants
    for _ in range(2):
        with tenant_session(a) as s:
            save_import(s, a, parse_file(SHEET, "orders.csv"))
    with tenant_session(a) as s:
        assert s.query(Order).count() == 2
        assert s.query(Customer).count() == 2

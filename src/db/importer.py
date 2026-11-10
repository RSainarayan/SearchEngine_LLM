"""Spreadsheet (CSV / Excel) import of orders or drivers into the database.

Two steps, so the app can show a preview before saving:
1. parse_file(...)  -> checks every row; returns good rows + errors (no database needed)
2. save_import(...) -> writes good rows for one tenant (customers/orders/replies or drivers)

Orders sheet columns (header names are flexible, case doesn't matter):
    order_id*, customer_name*, email*, address*, phone, notes, reply
  * required. "reply" lets you paste the customer's reply text until Gmail is connected.
Drivers sheet columns:
    name*, email*, phone
"""

import io
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy.orm import Session

from .models import Customer, Driver, ImportBatch, Order, Reply

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Accepted header names -> our field name
SYNONYMS = {
    "orders": {
        "order_ref": ["order_id", "order id", "order", "order no", "order number", "order_ref",
                      "order #", "order_number"],
        "customer_name": ["customer_name", "customer name", "customer", "name", "full name"],
        "email": ["email", "e-mail", "email address", "customer email"],
        "address": ["address", "delivery address", "shipping address", "delivery_address"],
        "phone": ["phone", "mobile", "phone number", "contact number"],
        "notes": ["notes", "note", "delivery notes", "comments"],
        "reply": ["reply", "customer reply", "reply text", "response"],
    },
    "drivers": {
        "name": ["name", "driver", "driver name", "full name"],
        "email": ["email", "e-mail", "email address"],
        "phone": ["phone", "mobile", "phone number"],
    },
}
REQUIRED = {
    "orders": ["order_ref", "customer_name", "email", "address"],
    "drivers": ["name", "email"],
}
TEMPLATES = {
    "orders": "order_id,customer_name,email,address,phone,notes,reply\n"
              "1001,Priya Nair,priya.nair@example.com,\"120 Lygon St, Carlton VIC 3053, Australia\","
              "0400 000 000,Fragile,\n",
    "drivers": "name,email,phone\nAlex Driver,alex.driver@example.com,0400 000 001\n",
}


@dataclass
class ParsedImport:
    kind: str
    filename: str
    rows: list[dict] = field(default_factory=list)  # valid rows, each with "_row" (sheet row no.)
    errors: list[dict] = field(default_factory=list)  # {"row", "message"}
    total: int = 0
    missing_columns: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.missing_columns


def read_table(data: bytes, filename: str) -> pd.DataFrame:
    name = filename.lower()
    if name.endswith((".xlsx", ".xlsm", ".xls")):
        df = pd.read_excel(io.BytesIO(data), dtype=str)
    elif name.endswith(".csv"):
        df = pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False, encoding="utf-8-sig")
    else:
        raise ValueError("Please upload a .csv or .xlsx file")
    return df.fillna("")


def _map_columns(columns, kind: str) -> dict[str, str]:
    """Spreadsheet header -> our field name."""
    lookup = {alias: f for f, aliases in SYNONYMS[kind].items() for alias in aliases}
    mapping = {}
    for col in columns:
        key = re.sub(r"\s+", " ", str(col).strip().lower().replace("_", " "))
        f = lookup.get(key) or lookup.get(key.replace(" ", "_"))
        if f and f not in mapping.values():
            mapping[col] = f
    return mapping


def parse_file(data: bytes, filename: str, kind: str = "orders") -> ParsedImport:
    if kind not in SYNONYMS:
        raise ValueError(f"kind must be one of {list(SYNONYMS)}")
    df = read_table(data, filename)
    mapping = _map_columns(df.columns, kind)
    result = ParsedImport(kind=kind, filename=filename, total=len(df))
    result.missing_columns = [f for f in REQUIRED[kind] if f not in mapping.values()]
    if result.missing_columns:
        return result

    df = df.rename(columns=mapping)[list(mapping.values())]
    seen: dict[str, int] = {}
    key_field = "order_ref" if kind == "orders" else "email"
    for i, raw in enumerate(df.to_dict("records")):
        row_no = i + 2  # row 1 is the header
        row = {k: str(v).strip() for k, v in raw.items()}
        if not any(row.values()):
            result.total -= 1  # ignore blank lines
            continue
        problems = [f"'{f}' is empty" for f in REQUIRED[kind] if not row.get(f)]
        if row.get("email") and not EMAIL_RE.match(row["email"]):
            problems.append(f"'{row['email']}' is not a valid email")
        if row.get("email"):
            row["email"] = row["email"].lower()
        key = row.get(key_field, "").lower()
        if key and key in seen:
            problems.append(f"duplicate {key_field.replace('_', ' ')} (also on row {seen[key]})")
        if problems:
            result.errors.append({"row": row_no, "message": "; ".join(problems)})
            continue
        seen[key] = row_no
        row["_row"] = row_no
        result.rows.append(row)
    return result


def parse_path(path: str | Path, kind: str = "orders") -> ParsedImport:
    path = Path(path)
    return parse_file(path.read_bytes(), path.name, kind)


def save_import(session: Session, tenant_id, parsed: ParsedImport) -> ImportBatch:
    """Writes valid rows for this tenant. Existing records are updated (matched by
    order id for orders, email for customers/drivers), so re-uploading a sheet is safe."""
    if parsed.kind == "orders":
        for row in parsed.rows:
            _save_order_row(session, tenant_id, row)
    else:
        for row in parsed.rows:
            _save_driver_row(session, tenant_id, row)

    batch = ImportBatch(
        tenant_id=tenant_id, filename=parsed.filename, kind=parsed.kind,
        rows_total=parsed.total, rows_ok=len(parsed.rows), rows_failed=len(parsed.errors),
        errors=parsed.errors,
    )
    session.add(batch)
    session.flush()
    return batch


def _save_order_row(session: Session, tenant_id, row: dict) -> None:
    customer = session.query(Customer).filter_by(tenant_id=tenant_id, email=row["email"]).one_or_none()
    if customer is None:
        customer = Customer(tenant_id=tenant_id, email=row["email"], name=row["customer_name"],
                            address=row["address"])
        session.add(customer)
    customer.name = row["customer_name"]
    if customer.address != row["address"]:
        customer.address, customer.lat, customer.lng = row["address"], None, None
    if row.get("phone"):
        customer.phone = row["phone"]
    session.flush()

    order = session.query(Order).filter_by(tenant_id=tenant_id, order_ref=row["order_ref"]).one_or_none()
    if order is None:
        order = Order(tenant_id=tenant_id, order_ref=row["order_ref"], customer_id=customer.id,
                      delivery_address=row["address"], status="new")
        session.add(order)
    elif order.status not in ("scheduled", "delivered", "cancelled"):
        order.customer_id = customer.id
        order.delivery_address = row["address"]
    if row.get("notes"):
        order.notes = row["notes"]
    session.flush()

    reply = row.get("reply", "")
    if reply:
        latest = (session.query(Reply).filter_by(tenant_id=tenant_id, order_id=order.id)
                  .order_by(Reply.received_at.desc()).first())
        if latest is None or latest.body != reply:
            session.add(Reply(tenant_id=tenant_id, order_id=order.id, body=reply, source="upload",
                              received_at=datetime.now(timezone.utc)))
            if order.status in ("new", "questions_sent"):
                order.status = "replied"


def _save_driver_row(session: Session, tenant_id, row: dict) -> None:
    driver = session.query(Driver).filter_by(tenant_id=tenant_id, email=row["email"]).one_or_none()
    if driver is None:
        driver = Driver(tenant_id=tenant_id, email=row["email"], name=row["name"])
        session.add(driver)
    driver.name = row["name"]
    if row.get("phone"):
        driver.phone = row["phone"]
    driver.active = True

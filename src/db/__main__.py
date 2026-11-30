"""Database commands.

    python -m src.db init                                  # create tables + security rules
    python -m src.db create-tenant "Jenny's Deliveries" jennys
    python -m src.db list-tenants
    python -m src.db import jennys orders.xlsx             # or a .csv; --kind drivers
    python -m src.db seed-sample jennys                    # load data/orders.csv + replies
    python -m src.db plan jennys                           # plan routes from the database
"""

import argparse
import io
import sys

import pandas as pd

from ..config import DATA_DIR, load_config, load_orders, load_reply
from .importer import parse_file, parse_path, save_import
from .repo import counts
from .session import create_tenant, init_db, list_tenants, tenant_by_slug, tenant_session


def print_import(parsed, batch=None) -> None:
    if parsed.missing_columns:
        print(f"Missing required columns: {', '.join(parsed.missing_columns)}")
        return
    print(f"{parsed.total} rows: {len(parsed.rows)} ok, {len(parsed.errors)} with problems")
    for e in parsed.errors:
        print(f"  row {e['row']}: {e['message']}")
    if batch:
        print("Saved.")


def sample_sheet() -> bytes:
    rows = [{"order_id": o.order_id, "customer_name": o.customer_name, "email": o.email,
             "address": o.address, "reply": load_reply(o.order_id) or ""} for o in load_orders()]
    buf = io.StringIO()
    pd.DataFrame(rows).to_csv(buf, index=False)
    return buf.getvalue().encode()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m src.db")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    t = sub.add_parser("create-tenant"); t.add_argument("name"); t.add_argument("slug")
    sub.add_parser("list-tenants")
    i = sub.add_parser("import"); i.add_argument("slug"); i.add_argument("file")
    i.add_argument("--kind", choices=["orders", "drivers"], default="orders")
    sd = sub.add_parser("seed-sample"); sd.add_argument("slug")
    p = sub.add_parser("plan"); p.add_argument("slug")
    p.add_argument("--fresh", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "init":
        init_db()
        print("Tables and row-level security ready.")
    elif args.cmd == "create-tenant":
        tenant = create_tenant(args.name, args.slug)
        print(f"Created '{tenant.name}' (slug {tenant.slug}, id {tenant.id})")
    elif args.cmd == "list-tenants":
        for tenant in list_tenants():
            with tenant_session(tenant.id) as s:
                print(f"{tenant.slug:20} {tenant.name:30} {counts(s)}")
    elif args.cmd in ("import", "seed-sample"):
        tenant = tenant_by_slug(args.slug)
        if args.cmd == "import":
            parsed = parse_path(args.file, args.kind)
        else:
            parsed = parse_file(sample_sheet(), "sample_orders.csv", "orders")
        if not parsed.ok:
            print_import(parsed)
            sys.exit(1)
        with tenant_session(tenant.id) as s:
            batch = save_import(s, tenant.id, parsed)
            if args.cmd == "seed-sample":  # reuse answers Gemini already gave for these replies
                from ..extract import FilePreferenceCache
                from .repo import DbPreferenceCache
                files, db = FilePreferenceCache(), DbPreferenceCache(s)
                reused = 0
                for row in parsed.rows:
                    prefs = files.get(row["order_ref"], row.get("reply", ""))
                    if prefs is not None:
                        db.put(row["order_ref"], row["reply"], prefs, "from-file-cache")
                        reused += 1
                print(f"Reused {reused} saved Gemini answers.")
        print_import(parsed, batch)
    elif args.cmd == "plan":
        from ..llm import setup_tracing
        from .service import plan_for_tenant
        from ..windows import min_to_hhmm
        setup_tracing()
        tenant = tenant_by_slug(args.slug)
        result, _ = plan_for_tenant(tenant.id, load_config(), fresh=args.fresh)
        print(f"Planned {len(result.plan.routes)} routes, {result.plan.total_km} km (saved)")
        for r in result.plan.routes:
            names = ", ".join(result.orders[s.order_id].customer_name for s in r.stops)
            print(f"  {r.day_name} driver {r.driver} leave {min_to_hhmm(r.start)}: {names}")
        for oid, reason in result.plan.dropped.items():
            print(f"  not scheduled {oid}: {reason}")


if __name__ == "__main__":
    main()

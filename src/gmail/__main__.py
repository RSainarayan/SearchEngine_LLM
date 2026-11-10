"""Gmail commands (one business at a time, by its slug).

    python -m src.gmail connect jennys          # Google sign-in in your browser
    python -m src.gmail status jennys
    python -m src.gmail send-questions jennys   # orders with status 'new'
    python -m src.gmail fetch-replies jennys    # read replies into the database
    python -m src.gmail live jennys on|off      # off (default) = test mode, emails go to yourself
"""

import argparse

from ..db.models import Order, Tenant
from ..db.session import tenant_by_slug, tenant_session
from .auth import connect_gmail, connected_email
from .service import fetch_replies, is_live, send_questions, set_live


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m src.gmail")
    ap.add_argument("command", choices=["connect", "status", "send-questions", "fetch-replies",
                                        "live"])
    ap.add_argument("slug")
    ap.add_argument("value", nargs="?", help="for 'live': on or off")
    ap.add_argument("--orders", help="comma-separated order ids (send-questions only)")
    args = ap.parse_args(argv)
    tenant = tenant_by_slug(args.slug)

    if args.command == "connect":
        print(f"Connected {connect_gmail(tenant.id)}")
    elif args.command == "status":
        with tenant_session(tenant.id) as s:
            live = is_live(s.query(Tenant).one().settings)
            by_status = {}
            for (st,) in s.query(Order.status):
                by_status[st] = by_status.get(st, 0) + 1
        print(f"Gmail: {connected_email(tenant.id) or 'not connected'}")
        print(f"Mode: {'LIVE - emails go to customers' if live else 'TEST - emails go to yourself'}")
        print(f"Orders: {by_status}")
    elif args.command == "send-questions":
        refs = [r.strip() for r in args.orders.split(",")] if args.orders else None
        rows = send_questions(tenant.id, refs)
        for r in rows:
            print(f"  {r['order']}: {r['result']} -> {r['to']}")
        print(f"{len(rows)} email(s) processed." if rows else "No orders waiting for questions.")
    elif args.command == "fetch-replies":
        rows = fetch_replies(tenant.id)
        for r in rows:
            print(f"  {r['order']} {r['received']} {r['from']}: {r['preview']}")
        print(f"{len(rows)} new repl{'y' if len(rows) == 1 else 'ies'}.")
    elif args.command == "live":
        if args.value not in ("on", "off"):
            ap.error("use: live <slug> on|off")
        set_live(tenant.id, args.value == "on")
        print("LIVE: emails now go to real customers." if args.value == "on"
              else "TEST mode: emails go to your own mailbox.")


if __name__ == "__main__":
    main()

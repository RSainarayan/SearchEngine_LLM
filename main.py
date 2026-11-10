"""Command-line run of the whole pipeline.

    python main.py              # plan routes, write outputs/schedule.csv and outputs/map.html
    python main.py --emails     # also draft confirmation emails into outputs/emails/
    python main.py --fresh      # call Gemini again (needed to see new LangSmith traces)
    python main.py --debug      # print every LangChain step in the terminal
"""

import argparse

import pandas as pd

from src.config import OUTPUT_DIR, load_config
from src.directions import stop_link
from src.driver_sheet import build_driver_sheet
from src.llm import setup_tracing
from src.mapview import build_map
from src.pipeline import draft_confirmations, run_pipeline
from src.schemas import WEEKDAYS
from src.windows import min_to_hhmm


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--emails", action="store_true", help="draft confirmation emails")
    parser.add_argument("--drivers", help='override num_drivers: a number or "auto"')
    parser.add_argument("--fresh", action="store_true",
                        help="ignore cached Gemini answers and call Gemini again")
    parser.add_argument("--debug", action="store_true", help="print every LangChain step")
    args = parser.parse_args()
    setup_tracing(debug=args.debug)

    cfg = load_config()
    if args.drivers:
        cfg["num_drivers"] = args.drivers

    result = run_pipeline(cfg, fresh=args.fresh)
    OUTPUT_DIR.mkdir(exist_ok=True)

    plan = result.plan
    print(f"\nPlanned {len(plan.routes)} route(s) for {sum(len(r.stops) for r in plan.routes)} "
          f"orders: {plan.total_km} km, {plan.total_travel_minutes} min driving")
    print("Drivers needed: " + ", ".join(
        f"{WEEKDAYS[d]} {n}" for d, n in sorted(plan.drivers_per_day.items())) + "\n")
    for route in plan.routes:
        print(f"{route.day_name} - Driver {route.driver}: {len(route.stops)} orders, "
              f"{route.km} km (leave {min_to_hhmm(route.start)}, back {min_to_hhmm(route.end)})")
        for n, stop in enumerate(route.stops, start=1):
            name = result.orders[stop.order_id].customer_name
            print(f"  {n}. {min_to_hhmm(stop.arrival)}  {name}  (+{stop.travel_km} km)")
        for link in result.route_links(route):
            print(f"  Directions: {link}")
    if result.plan.dropped:
        print("\nNot scheduled:")
        for oid, reason in result.plan.dropped.items():
            print(f"  {result.orders[oid].customer_name}: {reason}")
    unclear = [o for o, p in result.preferences.items() if p.needs_clarification]
    if unclear:
        print("\nFollow up with these customers:")
        for oid in unclear:
            print(f"  {result.orders[oid].customer_name}: "
                  f"{result.preferences[oid].clarification_reason}")

    pd.DataFrame(result.schedule_rows(cfg["week_start"])).to_csv(
        OUTPUT_DIR / "schedule.csv", index=False)
    names = {o: result.orders[o].customer_name for o in result.coords}
    notes = {o: result.driver_notes(o) for o in result.coords}
    links = {o: stop_link(result.orders[o].address) for o in result.coords}
    build_map(result.plan, result.depot, result.coords, names, notes, links).save(
        str(OUTPUT_DIR / "map.html"))
    (OUTPUT_DIR / "driver_routes.html").write_text(
        build_driver_sheet(result, cfg["week_start"]), encoding="utf-8")
    print(f"\nWrote {OUTPUT_DIR / 'schedule.csv'}, {OUTPUT_DIR / 'map.html'} and "
          f"{OUTPUT_DIR / 'driver_routes.html'} (send this page to drivers)")

    if args.emails:
        email_dir = OUTPUT_DIR / "emails"
        email_dir.mkdir(exist_ok=True)
        for oid, text in draft_confirmations(result, cfg).items():
            (email_dir / f"{oid}.txt").write_text(text, encoding="utf-8")
        print(f"Wrote {len(result.emails)} email drafts to {email_dir}")


if __name__ == "__main__":
    main()

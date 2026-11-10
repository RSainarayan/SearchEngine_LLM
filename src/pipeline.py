"""Runs the whole flow. Used by both main.py (command line) and app.py (Streamlit).

orders + replies -> Gemini extraction -> delivery windows -> geocode -> travel times
-> OR-Tools routes -> (optional) confirmation email drafts
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from .confirm import build_confirmation_chain
from .directions import route_links, stop_link
from .config import load_orders
from .extract import extract_preferences
from .geocode import geocode_addresses
from .matrix import travel_matrix
from .schemas import CustomerPreferences, Order
from .solver import Plan, Route, solve_routes
from .windows import DeliveryWindows, build_windows, hhmm_to_min, min_to_hhmm


@dataclass
class PipelineResult:
    orders: dict[str, Order]
    preferences: dict[str, CustomerPreferences]
    windows: dict[str, DeliveryWindows]
    depot: tuple[float, float]
    coords: dict[str, tuple[float, float]]
    plan: Plan
    depot_address: str = ""
    emails: dict[str, str] = field(default_factory=dict)

    def route_links(self, route: Route) -> list[str]:
        """Google Maps links for the whole route (split if it has many stops)."""
        stops = [self.orders[s.order_id].address for s in route.stops]
        return route_links(self.depot_address, stops)

    def driver_notes(self, order_id: str) -> str:
        p = self.preferences[order_id]
        parts = []
        if p.safe_drop_allowed and p.safe_drop_instructions:
            parts.append(f"Safe drop: {p.safe_drop_instructions}")
        elif p.safe_drop_allowed is False:
            parts.append("Hand to customer, do not leave")
        if p.other_notes:
            parts.append(p.other_notes)
        return " | ".join(parts)

    def schedule_rows(self, week_start: str) -> list[dict]:
        start = date.fromisoformat(week_start)
        rows = []
        for route in self.plan.routes:
            for n, stop in enumerate(route.stops, start=1):
                o = self.orders[stop.order_id]
                rows.append({
                    "date": (start + timedelta(days=route.day)).isoformat(),
                    "day": route.day_name,
                    "driver": route.driver,
                    "stop": n,
                    "arrival": min_to_hhmm(stop.arrival),
                    "order_id": o.order_id,
                    "customer": o.customer_name,
                    "address": o.address,
                    "drive_min": stop.travel_minutes,
                    "drive_km": stop.travel_km,
                    "notes": self.driver_notes(o.order_id),
                    "navigate": stop_link(o.address),
                })
        return rows


def run_pipeline(cfg: dict, fresh: bool = False, orders=None, replies=None, cache=None,
                 known_coords: dict | None = None) -> PipelineResult:
    """Plans routes. With no orders given, uses the sample files in data/.
    The database version passes orders/replies/cache from src/db/repo.py."""
    orders = load_orders() if orders is None else orders
    by_id = {o.order_id: o for o in orders}

    prefs = extract_preferences(orders, cfg, use_cache=not fresh, replies=replies, cache=cache)
    windows = {o.order_id: build_windows(o.order_id, prefs[o.order_id], cfg) for o in orders}

    known = dict(known_coords or {})
    to_find = [a for a in [cfg["depot_address"]] + [o.address for o in orders] if a not in known]
    geo = {**known, **(geocode_addresses(to_find) if to_find else {})}
    depot = geo[cfg["depot_address"]]
    if depot is None:
        raise RuntimeError(f"Could not find the depot address: {cfg['depot_address']}")

    found = [o for o in orders if geo[o.address] is not None]
    coords = {o.order_id: geo[o.address] for o in found}
    if not found:
        empty = Plan(routes=[], dropped={}, total_km=0.0, total_travel_minutes=0)
        for o in orders:
            empty.dropped[o.order_id] = "Google Maps could not find this address"
        return PipelineResult(by_id, prefs, windows, depot, coords, empty, cfg["depot_address"])
    matrix = travel_matrix([depot] + [coords[o.order_id] for o in found])

    plan = solve_routes([o.order_id for o in found], windows, matrix, cfg)
    for o in orders:
        if geo[o.address] is None:
            plan.dropped[o.order_id] = "Google Maps could not find this address"

    return PipelineResult(by_id, prefs, windows, depot, coords, plan, cfg["depot_address"])


def draft_confirmations(result: PipelineResult, cfg: dict) -> dict[str, str]:
    chain = build_confirmation_chain(cfg)
    start = date.fromisoformat(cfg["week_start"])
    shift_start = hhmm_to_min(cfg["shift_start"])
    emails = {}
    for route in result.plan.routes:
        day_date = start + timedelta(days=route.day)
        for stop in route.stops:
            o = result.orders[stop.order_id]
            p = result.preferences[stop.order_id]
            earliest = max(stop.arrival - 60, route.day * 1440 + shift_start)
            window = f"{min_to_hhmm(earliest)} - {min_to_hhmm(stop.arrival + 60)}"
            emails[o.order_id] = chain.invoke({
                "customer_name": o.customer_name,
                "address": o.address,
                "date": f"{route.day_name} {day_date.strftime('%d %B %Y')}",
                "window": window,
                "safe_drop": p.safe_drop_instructions if p.safe_drop_allowed else
                             "No, someone needs to be home",
            }, config={"run_name": f"Confirmation email - {o.order_id} {o.customer_name}",
                       "tags": ["confirmation-email"],
                       "metadata": {"order_id": o.order_id, "customer": o.customer_name}})
    result.emails = emails
    return emails


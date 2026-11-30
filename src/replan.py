"""Re-plans one driver's route from where the driver actually is (live location).

The weekly plan is made in advance from the depot. On the day, the driver shares
their location and we re-order that route's stops:
- start and finish at the driver's position (round trip),
- start no earlier than "now" if the route is today,
- every stop still inside its delivery window.

This reuses the normal solver: the driver's position simply takes the depot's place.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .directions import route_links
from .matrix import travel_matrix
from .schemas import WEEKDAYS
from .solver import Plan, Route, solve_routes
from .windows import hhmm_to_min, min_to_hhmm


@dataclass
class LiveRoute:
    plan: Plan  # one route (or empty if nothing fits any more)
    start: tuple[float, float]
    links: list[str]  # Google Maps: driver position -> stops -> driver position


def parse_latlng(text: str) -> tuple[float, float] | None:
    """'-37.81, 144.96' -> (-37.81, 144.96); anything else -> None."""
    try:
        lat, lng = (float(x) for x in text.replace(" ", "").split(","))
    except ValueError:
        return None
    return (lat, lng) if -90 <= lat <= 90 and -180 <= lng <= 180 else None


def replan_from_location(result, route: Route, start: tuple[float, float], cfg: dict,
                         now: datetime | None = None) -> LiveRoute:
    order_ids = [s.order_id for s in route.stops]
    matrix = travel_matrix([start] + [result.coords[o] for o in order_ids])

    sub_cfg = {
        **cfg,
        "working_days": [WEEKDAYS[route.day]],
        "num_drivers": 1,
        "max_orders_per_route": len(order_ids),
        "max_km_per_route": None,
        # One driver's handful of stops: a few seconds of search is plenty.
        "solver_time_limit_s": min(int(cfg["solver_time_limit_s"]), 3),
    }
    route_date = date.fromisoformat(cfg["week_start"]) + timedelta(days=route.day)
    now = now or datetime.now()
    if now.date() == route_date:  # can't deliver in the past
        now_min = now.hour * 60 + now.minute
        sub_cfg["shift_start"] = min_to_hhmm(max(hhmm_to_min(cfg["shift_start"]), now_min))

    if hhmm_to_min(sub_cfg["shift_start"]) >= hhmm_to_min(cfg["shift_end"]):
        plan = Plan(routes=[], dropped={o: "Shift is already over for today" for o in order_ids},
                    total_km=0.0, total_travel_minutes=0)
    else:
        plan = solve_routes(order_ids, result.windows, matrix, sub_cfg)
        for o in plan.dropped:
            plan.dropped[o] = "Can no longer make this customer's delivery window today"

    here = f"{start[0]:.6f},{start[1]:.6f}"
    stops = [result.orders[s.order_id].address for r in plan.routes for s in r.stops]
    return LiveRoute(plan=plan, start=start, links=route_links(here, stops) if stops else [])

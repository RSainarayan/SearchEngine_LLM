"""Plans the week's delivery routes with Google OR-Tools.

This is a Vehicle Routing Problem with Time Windows (VRPTW):
- Each "vehicle" is one driver on one working day (drivers x days),
  so a single model plans the whole week.
- The goal is the shortest total driving distance (km).
- Each route is limited to `max_orders_per_route` orders and `max_km_per_route` km,
  so work is spread across drivers and days.
- Driving time (absolute minutes from Monday 00:00) is used to keep every stop
  inside the customer's delivery windows.
- Every route used has a fixed cost (`route_fixed_cost_km`), so the solver opens a new
  route only when it is needed. With `num_drivers: auto` it decides how many drivers
  each day needs from the number of orders and the distances.
- Every hour a driver is out (driving or waiting) counts as `driver_hour_cost_km`,
  so the planner avoids long idle gaps between stops.
- Visiting on a non-preferred day counts as extra km, so preferred days win when possible.
- Customers that can't fit are dropped (and reported) instead of breaking the whole plan.
"""

from dataclasses import dataclass, field

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from .matrix import TravelMatrix
from .schemas import WEEKDAYS
from .windows import DAY_MINUTES, DeliveryWindows, hhmm_to_min

DROP_PENALTY = 100_000_000  # metres; far more than any real route


@dataclass
class Stop:
    order_id: str
    arrival: int  # absolute minutes
    travel_minutes: int  # from the previous stop
    travel_km: float  # from the previous stop


@dataclass
class Route:
    driver: int  # 1-based
    day: int  # 0 = Monday
    start: int  # leaves depot, absolute minutes
    end: int  # back at depot, absolute minutes
    stops: list[Stop] = field(default_factory=list)
    km: float = 0.0  # includes the drive back to the depot

    @property
    def day_name(self) -> str:
        return WEEKDAYS[self.day]


@dataclass
class Plan:
    routes: list[Route]
    dropped: dict[str, str]  # order_id -> reason
    total_km: float
    total_travel_minutes: int
    drivers_per_day: dict[int, int] = field(default_factory=dict)  # day -> drivers needed


def solve_routes(
    order_ids: list[str],
    windows: dict[str, DeliveryWindows],
    matrix: TravelMatrix,
    cfg: dict,
) -> Plan:
    """
    order_ids: customers in the same order as rows 1..n of the matrix.
    matrix: (n+1)x(n+1) minutes and metres, index 0 is the depot.
    """
    service = int(cfg["service_minutes"])
    penalty_m = int(float(cfg.get("non_preferred_day_penalty_km", 40)) * 1000)
    # metres of cost per minute a driver is out (start to finish of the route)
    minute_cost_m = round(float(cfg.get("driver_hour_cost_km", 10)) * 1000 / 60)
    max_orders = int(cfg.get("max_orders_per_route") or len(order_ids) or 1)
    max_km = cfg.get("max_km_per_route")
    shift_start = hhmm_to_min(cfg["shift_start"])
    shift_end = hhmm_to_min(cfg["shift_end"])
    days = [WEEKDAYS.index(d) for d in cfg["working_days"]]
    auto = str(cfg["num_drivers"]).lower() == "auto"
    num_drivers = int(cfg.get("max_drivers_per_day", 5)) if auto else int(cfg["num_drivers"])
    fixed_cost_m = int(float(cfg.get("route_fixed_cost_km", 20)) * 1000)

    dropped: dict[str, str] = {}
    # Model nodes: 0 = depot, then only customers that have at least one window.
    node_matrix_idx = [0]
    node_order: list[str | None] = [None]
    # Latest arrival = window end minus the stop time, so the handover finishes in time.
    arrivals: dict[str, list[tuple[int, int]]] = {}
    for i, oid in enumerate(order_ids, start=1):
        ok = [(st, en - service + 1) for st, en in windows[oid].absolute_intervals()
              if en - service + 1 > st]
        if ok:
            arrivals[oid] = ok
            node_matrix_idx.append(i)
            node_order.append(oid)
        else:
            dropped[oid] = "No possible delivery time from the customer's answers"

    vehicles = [(driver, day) for day in days for driver in range(num_drivers)]
    if len(node_order) == 1 or not vehicles:
        return Plan(routes=[], dropped=dropped, total_km=0.0, total_travel_minutes=0)

    manager = pywrapcp.RoutingIndexManager(len(node_order), len(vehicles), 0)
    routing = pywrapcp.RoutingModel(manager)

    def cells(from_index: int, to_index: int) -> tuple[int, int]:
        return (node_matrix_idx[manager.IndexToNode(from_index)],
                node_matrix_idx[manager.IndexToNode(to_index)])

    def minutes_between(from_index: int, to_index: int) -> int:
        a, b = cells(from_index, to_index)
        return matrix.minutes[a][b]

    def meters_between(from_index: int, to_index: int) -> int:
        a, b = cells(from_index, to_index)
        return matrix.meters[a][b]

    # --- Time: travel + service time at the stop we are leaving (not at the depot).
    def time_callback(from_index: int, to_index: int) -> int:
        node = manager.IndexToNode(from_index)
        return minutes_between(from_index, to_index) + (service if node != 0 else 0)

    time_cb = routing.RegisterTransitCallback(time_callback)
    routing.AddDimension(time_cb, shift_end - shift_start, 7 * DAY_MINUTES, False, "Time")
    time_dim = routing.GetDimensionOrDie("Time")
    time_dim.SetSpanCostCoefficientForAllVehicles(minute_cost_m)

    # --- Distance per route, capped at max_km_per_route.
    dist_cb = routing.RegisterTransitCallback(meters_between)
    max_m = int(float(max_km) * 1000) if max_km else DROP_PENALTY
    routing.AddDimension(dist_cb, 0, max_m, True, "Distance")

    # --- Number of orders per route, capped at max_orders_per_route.
    def demand(from_index: int) -> int:
        return 0 if manager.IndexToNode(from_index) == 0 else 1

    demand_cb = routing.RegisterUnaryTransitCallback(demand)
    routing.AddDimensionWithVehicleCapacity(
        demand_cb, 0, [max_orders] * len(vehicles), True, "Orders")

    # --- Cost = metres driven, plus a penalty for arriving on a non-preferred day.
    def make_cost_callback(day: int):
        def cost(from_index: int, to_index: int) -> int:
            c = meters_between(from_index, to_index)
            oid = node_order[manager.IndexToNode(to_index)]
            if oid is not None:
                pref = windows[oid].preferred_days
                if pref and day not in pref:
                    c += penalty_m
            return c
        return cost

    routing.SetFixedCostOfAllVehicles(fixed_cost_m)
    cost_cbs = {day: routing.RegisterTransitCallback(make_cost_callback(day)) for day in days}
    for v, (_, day) in enumerate(vehicles):
        routing.SetArcCostEvaluatorOfVehicle(cost_cbs[day], v)
        lo, hi = day * DAY_MINUTES + shift_start, day * DAY_MINUTES + shift_end
        time_dim.CumulVar(routing.Start(v)).SetRange(lo, hi)
        time_dim.CumulVar(routing.End(v)).SetRange(lo, hi)
        # Leave as late as possible and finish as early as possible (less waiting).
        routing.AddVariableMaximizedByFinalizer(time_dim.CumulVar(routing.Start(v)))
        routing.AddVariableMinimizedByFinalizer(time_dim.CumulVar(routing.End(v)))

    for node in range(1, len(node_order)):
        w = windows[node_order[node]]
        index = manager.NodeToIndex(node)
        intervals = arrivals[node_order[node]]  # sorted, end exclusive
        cumul = time_dim.CumulVar(index)
        cumul.SetRange(intervals[0][0], intervals[-1][1] - 1)
        for (_, gap_start), (gap_end, _) in zip(intervals, intervals[1:]):
            if gap_start < gap_end:
                cumul.RemoveInterval(gap_start, gap_end - 1)
        allowed = [v for v, (_, day) in enumerate(vehicles) if day in w.by_day]
        # Only drivers working on the customer's allowed days may visit (-1 = not visited).
        # (Same as SetAllowedVehiclesForIndex, whose Python binding rejects lists in 9.15.)
        routing.VehicleVar(index).SetValues([-1] + allowed)
        routing.AddDisjunction([index], DROP_PENALTY)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    )
    params.time_limit.FromSeconds(int(cfg["solver_time_limit_s"]))

    solution = routing.SolveWithParameters(params)
    if solution is None:
        for oid in node_order[1:]:
            dropped[oid] = "Solver found no feasible plan"
        return Plan(routes=[], dropped=dropped, total_km=0.0, total_travel_minutes=0)

    routes: list[Route] = []
    visited: set[str] = set()
    total_m = 0
    total_min = 0
    for v, (driver, day) in enumerate(vehicles):
        index = routing.Start(v)
        if routing.IsEnd(solution.Value(routing.NextVar(index))):
            continue  # this driver has no stops that day
        route = Route(driver=driver + 1, day=day,
                      start=solution.Value(time_dim.CumulVar(index)), end=0)
        route_m = 0
        while not routing.IsEnd(index):
            nxt = solution.Value(routing.NextVar(index))
            leg_min, leg_m = minutes_between(index, nxt), meters_between(index, nxt)
            route_m += leg_m
            total_min += leg_min
            node = manager.IndexToNode(nxt)
            if node != 0:
                oid = node_order[node]
                visited.add(oid)
                route.stops.append(Stop(oid, solution.Value(time_dim.CumulVar(nxt)),
                                        leg_min, round(leg_m / 1000, 1)))
            index = nxt
        route.end = solution.Value(time_dim.CumulVar(index))
        route.km = round(route_m / 1000, 1)
        total_m += route_m
        routes.append(route)

    # Number drivers 1..k per day in the order their routes were used.
    per_day: dict[int, int] = {}
    for route in routes:
        per_day[route.day] = per_day.get(route.day, 0) + 1
        route.driver = per_day[route.day]

    for oid in node_order[1:]:
        if oid not in visited:
            dropped[oid] = ("Could not fit: routes are full (max orders/km per route), "
                            "too few drivers, or delivery windows too tight")

    return Plan(routes=routes, dropped=dropped, total_km=round(total_m / 1000, 1),
                total_travel_minutes=total_min, drivers_per_day=per_day)

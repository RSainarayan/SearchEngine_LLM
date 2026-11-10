from src.matrix import TravelMatrix
from src.schemas import CustomerPreferences, UnavailableSlot
from src.solver import solve_routes
from src.windows import DAY_MINUTES, build_windows


def prefs(**kw):
    kw.setdefault("address_type", "Residential")
    kw.setdefault("needs_clarification", False)
    return CustomerPreferences(**kw)


def toy_matrix(n, minutes=15, km=5):
    size = range(n + 1)
    return TravelMatrix(
        minutes=[[0 if i == j else minutes for j in size] for i in size],
        meters=[[0 if i == j else km * 1000 for j in size] for i in size],
    )


def plan_for(cfg, prefs_by_id, matrix=None, **matrix_kw):
    ids = list(prefs_by_id)
    windows = {o: build_windows(o, p, cfg) for o, p in prefs_by_id.items()}
    matrix = matrix or toy_matrix(len(ids), **matrix_kw)
    return solve_routes(ids, windows, matrix, cfg), windows


def stops_by_id(plan):
    return {s.order_id: (r, s) for r in plan.routes for s in r.stops}


def test_every_stop_is_inside_its_window(cfg):
    plan, windows = plan_for(cfg, {
        "a": prefs(available_until="11:00"),
        "b": prefs(unavailable_slots=[UnavailableSlot(day="Any", start="08:00", end="15:00")]),
        "c": prefs(address_type="Business"),
    })
    assert not plan.dropped
    for oid, (route, stop) in stops_by_id(plan).items():
        day, minute = divmod(stop.arrival, DAY_MINUTES)
        assert day == route.day
        assert any(s <= minute < e for s, e in windows[oid].by_day[day])


def test_preferred_day_is_used(cfg):
    plan, _ = plan_for(cfg, {"a": prefs(preferred_days=["Thursday"])})
    route, _ = stops_by_id(plan)["a"]
    assert route.day_name == "Thursday"


def test_allowed_days_are_respected(cfg):
    blocked = [UnavailableSlot(day=d) for d in ["Monday", "Tuesday", "Wednesday", "Thursday"]]
    plan, _ = plan_for(cfg, {"a": prefs(unavailable_slots=blocked)})
    route, _ = stops_by_id(plan)["a"]
    assert route.day_name == "Friday"


def test_impossible_customer_is_dropped_not_crash(cfg):
    every_day = [UnavailableSlot(day="Any")]
    plan, _ = plan_for(cfg, {"a": prefs(), "b": prefs(unavailable_slots=every_day)})
    assert "b" in plan.dropped
    assert "a" in stops_by_id(plan)


def test_too_much_work_for_one_driver_spills_or_drops(cfg):
    # 30 customers, all only on Monday 09:00-10:00 -> one driver can't do them all.
    cfg = {**cfg, "working_days": ["Monday"]}
    many = {str(i): prefs(available_from="09:00", available_until="10:00") for i in range(30)}
    plan, _ = plan_for(cfg, many, minutes=10)
    assert plan.dropped
    two = plan_for({**cfg, "num_drivers": 2}, many, minutes=10)[0]
    assert len(two.dropped) < len(plan.dropped)


def test_minimises_distance_not_time(cfg):
    # depot=0, a=1, b=2. Order 0->a->b->0 is short in km but slow; 0->b->a->0 is fast but long.
    m = TravelMatrix(
        minutes=[[0, 10, 10], [10, 0, 60], [10, 5, 0]],
        meters=[[0, 1000, 1000], [1000, 0, 1000], [1000, 20000, 0]],
    )
    cfg = {**cfg, "working_days": ["Monday"]}
    plan, _ = plan_for(cfg, {"a": prefs(), "b": prefs()}, matrix=m)
    assert [s.order_id for s in plan.routes[0].stops] == ["a", "b"]
    assert plan.total_km == 3.0


def test_max_orders_per_route_spreads_work(cfg):
    cfg = {**cfg, "working_days": ["Monday"], "num_drivers": 3, "max_orders_per_route": 4}
    plan, _ = plan_for(cfg, {str(i): prefs() for i in range(10)})
    assert not plan.dropped
    assert all(len(r.stops) <= 4 for r in plan.routes)
    assert len(plan.routes) == 3


def test_max_km_per_route(cfg):
    # Each leg is 5 km: 3 stops = 4 legs = 20 km. Cap at 15 km -> max 2 stops per route.
    cfg = {**cfg, "working_days": ["Monday"], "num_drivers": 3, "max_km_per_route": 15}
    plan, _ = plan_for(cfg, {str(i): prefs() for i in range(4)})
    assert not plan.dropped
    assert all(r.km <= 15 for r in plan.routes)


def test_auto_drivers_uses_only_what_is_needed(cfg):
    cfg = {**cfg, "working_days": ["Monday"], "num_drivers": "auto",
           "max_drivers_per_day": 5, "max_orders_per_route": 4}
    plan, _ = plan_for(cfg, {str(i): prefs() for i in range(10)})
    assert not plan.dropped
    assert plan.drivers_per_day == {0: 3}  # 10 orders / 4 per route -> 3 drivers, not 5
    assert sorted(r.driver for r in plan.routes) == [1, 2, 3]


def test_driver_leaves_late_instead_of_waiting(cfg):
    # Only customer is available 15:00-17:00, 15 min from the depot.
    cfg = {**cfg, "working_days": ["Monday"]}
    plan, _ = plan_for(cfg, {"a": prefs(available_from="15:00")})
    route = plan.routes[0]
    assert route.start >= 14 * 60 + 30  # leaves around 14:45, not 08:00


def test_idle_gap_is_avoided_when_another_day_works(cfg):
    # "eve" can only be done Monday 17:00+; "am" is any weekday morning.
    # Putting both on Monday leaves the driver waiting for hours, so "am" moves day
    # (or both run as two short routes) instead of one long idle day.
    cfg = {**cfg, "working_days": ["Monday", "Tuesday"], "route_fixed_cost_km": 5}
    plan, _ = plan_for(cfg, {
        "am": prefs(available_until="10:00"),
        "eve": prefs(after_5pm_ok=True, available_from="17:00",
                     unavailable_slots=[UnavailableSlot(day="Tuesday")]),
    })
    assert not plan.dropped
    assert all(r.end - r.start < 4 * 60 for r in plan.routes)


def test_preferred_day_beats_small_detour(cfg):
    # Joining Monday's route would save km, but the customer prefers Friday.
    cfg = {**cfg, "working_days": ["Monday", "Friday"]}
    plan, _ = plan_for(cfg, {
        "mon": prefs(preferred_days=["Monday"]),
        "fri": prefs(preferred_days=["Friday"]),
    }, km=3)
    days = {s.order_id: r.day_name for r in plan.routes for s in r.stops}
    assert days == {"mon": "Monday", "fri": "Friday"}


def test_handover_finishes_before_window_closes(cfg):
    # Closes at 16:30 and is only reachable late; 10 min stop -> arrive by 16:20.
    cfg = {**cfg, "working_days": ["Monday"]}
    plan, _ = plan_for(cfg, {"cafe": prefs(available_from="16:00", available_until="16:30")})
    stop = plan.routes[0].stops[0]
    assert stop.arrival % DAY_MINUTES + cfg["service_minutes"] <= 16 * 60 + 30

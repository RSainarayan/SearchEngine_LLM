import pytest


@pytest.fixture
def cfg():
    return {
        "shift_start": "08:00",
        "shift_end": "19:00",
        "standard_end": "17:00",
        "business_start": "09:00",
        "business_end": "17:00",
        "working_days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"],
        "num_drivers": 1,
        "service_minutes": 10,
        "non_preferred_day_penalty_km": 40,
        "driver_hour_cost_km": 10,
        "max_orders_per_route": 50,
        "max_km_per_route": None,
        "route_fixed_cost_km": 20,
        "solver_time_limit_s": 2,
    }

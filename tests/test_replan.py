import math
from datetime import datetime
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import src.replan as replan
from src.matrix import TravelMatrix
from src.schemas import CustomerPreferences, Order
from src.solver import Route, Stop
from src.windows import build_windows

# Three customers on a line west->east; "far west" driver vs "far east" driver.
COORDS = {"w": (0.0, 0.0), "m": (0.0, 0.1), "e": (0.0, 0.2)}


def fake_matrix(points):
    d = [[0 if i == j else max(1, round(math.dist(a, b) * 100)) for j, b in enumerate(points)]
         for i, a in enumerate(points)]
    return TravelMatrix(minutes=d, meters=[[x * 1000 for x in row] for row in d])


def make_result(cfg, prefs_by_id):
    return SimpleNamespace(
        orders={o: Order(order_id=o, customer_name=o.upper(), email="x@example.com",
                         address=f"{o} street") for o in prefs_by_id},
        coords=COORDS,
        windows={o: build_windows(o, p, cfg) for o, p in prefs_by_id.items()},
    )


def prefs(**kw):
    kw.setdefault("address_type", "Residential")
    kw.setdefault("needs_clarification", False)
    return CustomerPreferences(**kw)


def week_cfg(cfg):
    return {**cfg, "week_start": "2026-11-16"}  # Monday


def monday_route():
    return Route(driver=1, day=0, start=0, end=0,
                 stops=[Stop("e", 0, 0, 0), Stop("m", 0, 0, 0), Stop("w", 0, 0, 0)])


def test_route_starts_from_driver_location(cfg, monkeypatch):
    monkeypatch.setattr(replan, "travel_matrix", fake_matrix)
    cfg = week_cfg(cfg)
    result = make_result(cfg, {o: prefs() for o in COORDS})
    live = replan.replan_from_location(result, monday_route(), (0.0, -0.05), cfg,
                                       now=datetime(2026, 11, 1, 9, 0))
    order = [s.order_id for s in live.plan.routes[0].stops]
    assert order[0] == "w"  # nearest to a driver standing west of everything
    p = {k: v[0] for k, v in parse_qs(urlparse(live.links[0]).query).items()}
    assert p["origin"] == p["destination"] == "0.000000,-0.050000"  # round trip from here


def test_today_starts_from_now_and_drops_missed_windows(cfg, monkeypatch):
    monkeypatch.setattr(replan, "travel_matrix", fake_matrix)
    cfg = week_cfg(cfg)
    result = make_result(cfg, {"w": prefs(available_until="10:00"), "m": prefs(), "e": prefs()})
    live = replan.replan_from_location(result, monday_route(), (0.0, 0.0), cfg,
                                       now=datetime(2026, 11, 16, 11, 0))  # Monday 11:00
    assert "w" in live.plan.dropped  # its window closed at 10:00
    assert all(s.arrival % 1440 >= 11 * 60 for s in live.plan.routes[0].stops)


def test_parse_latlng():
    assert replan.parse_latlng("-37.81, 144.96") == (-37.81, 144.96)
    assert replan.parse_latlng("Flinders St") is None
    assert replan.parse_latlng("200,10") is None

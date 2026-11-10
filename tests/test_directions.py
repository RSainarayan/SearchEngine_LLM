from urllib.parse import parse_qs, urlparse

from src.directions import route_links, stop_link


def params(url):
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def test_stop_link():
    p = params(stop_link("18 Acland St, St Kilda VIC 3182"))
    assert p == {"api": "1", "destination": "18 Acland St, St Kilda VIC 3182",
                 "travelmode": "driving"}


def test_route_link_goes_depot_stops_depot_in_order():
    links = route_links("Depot", ["A", "B", "C"])
    assert len(links) == 1
    p = params(links[0])
    assert (p["origin"], p["destination"], p["waypoints"]) == ("Depot", "Depot", "A|B|C")


def test_long_route_is_split_into_connected_legs():
    stops = [f"S{i}" for i in range(12)]
    links = route_links("Depot", stops, max_waypoints=9)
    legs = [params(u) for u in links]
    assert len(legs) == 2
    assert legs[0]["origin"] == "Depot" and legs[-1]["destination"] == "Depot"
    assert legs[1]["origin"] == legs[0]["destination"]  # next leg starts where last ended
    visited = []
    for leg in legs:
        visited += leg.get("waypoints", "").split("|") if leg.get("waypoints") else []
        visited.append(leg["destination"])
    assert visited[:-1] == stops  # every stop once, in order, then back to depot

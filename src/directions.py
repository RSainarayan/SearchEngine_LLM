"""Google Maps navigation links for drivers (free "Maps URLs", no API key needed).

Opening a link on a phone starts turn-by-turn directions in the Google Maps app.
https://developers.google.com/maps/documentation/urls/get-started#directions-action
"""

from urllib.parse import quote, urlencode

BASE = "https://www.google.com/maps/dir/"
# Google Maps links take up to 9 stops in between start and finish
# (mobile *browsers* only take 3; the Google Maps app takes 9).
MAX_WAYPOINTS = 9


def _url(params: dict) -> str:
    return BASE + "?" + urlencode({"api": 1, **params, "travelmode": "driving"}, quote_via=quote)


def stop_link(address: str) -> str:
    """Directions from wherever the driver is now to this address."""
    return _url({"destination": address})


def route_links(depot: str, stops: list[str], max_waypoints: int = MAX_WAYPOINTS) -> list[str]:
    """Links for a whole route: depot -> stops in order -> back to depot.

    Long routes are split into legs; each leg starts where the previous one ended.
    """
    points = [depot] + stops + [depot]
    links = []
    i = 0
    while i < len(points) - 1:
        end = min(i + max_waypoints + 1, len(points) - 1)
        params = {"origin": points[i], "destination": points[end]}
        middle = points[i + 1:end]
        if middle:
            params["waypoints"] = "|".join(middle)
        links.append(_url(params))
        i = end
    return links

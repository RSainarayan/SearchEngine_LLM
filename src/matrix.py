"""Driving times and distances between every pair of locations.

Uses the Google Routes API (computeRouteMatrix), which replaced the legacy
Distance Matrix API. One request can hold up to 625 origin x destination pairs,
so we ask in 25 x 25 blocks. Results are cached by the list of coordinates.
"""

import hashlib
import json
import math
from dataclasses import dataclass

import requests

from .config import CACHE_DIR, require_env

URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
BLOCK = 25  # 25 x 25 = 625 elements per request
UNREACHABLE_MIN = 24 * 60  # makes the solver avoid that leg
UNREACHABLE_M = 1_000_000


@dataclass
class TravelMatrix:
    minutes: list[list[int]]  # driving time, used for delivery windows
    meters: list[list[int]]  # driving distance, used as the cost to minimise


def _waypoint(point: tuple[float, float]) -> dict:
    lat, lng = point
    return {"waypoint": {"location": {"latLng": {"latitude": lat, "longitude": lng}}}}


def _request_block(origins, destinations, api_key: str) -> list[dict]:
    resp = requests.post(
        URL,
        headers={
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": "originIndex,destinationIndex,duration,distanceMeters,status,condition",
        },
        json={
            "origins": [_waypoint(p) for p in origins],
            "destinations": [_waypoint(p) for p in destinations],
            "travelMode": "DRIVE",
            "routingPreference": "TRAFFIC_UNAWARE",
        },
        timeout=60,
    )
    if resp.status_code != 200:
        try:
            message = resp.json()[0]["error"]["message"] if isinstance(resp.json(), list) \
                else resp.json()["error"]["message"]
        except Exception:
            message = resp.text[:300]
        raise RuntimeError(f"Google Routes API error ({resp.status_code}): {message}")
    return resp.json()


def travel_matrix(points: list[tuple[float, float]]) -> TravelMatrix:
    """Returns NxN driving minutes and metres between the points."""
    key = hashlib.sha1(json.dumps(["routes-v1", points]).encode()).hexdigest()[:16]
    cache_file = CACHE_DIR / f"matrix_{key}.json"
    if cache_file.exists():
        return TravelMatrix(**json.loads(cache_file.read_text(encoding="utf-8")))

    api_key = require_env("GOOGLE_MAPS_API_KEY")
    n = len(points)
    minutes = [[0 if i == j else UNREACHABLE_MIN for j in range(n)] for i in range(n)]
    meters = [[0 if i == j else UNREACHABLE_M for j in range(n)] for i in range(n)]

    for oi in range(0, n, BLOCK):
        for di in range(0, n, BLOCK):
            elements = _request_block(points[oi:oi + BLOCK], points[di:di + BLOCK], api_key)
            for el in elements:
                i = oi + el.get("originIndex", 0)
                j = di + el.get("destinationIndex", 0)
                if i == j or el.get("condition") != "ROUTE_EXISTS":
                    continue
                seconds = float(el.get("duration", "0s").rstrip("s"))
                minutes[i][j] = math.ceil(seconds / 60)
                meters[i][j] = int(el.get("distanceMeters", 0))

    result = TravelMatrix(minutes, meters)
    CACHE_DIR.mkdir(exist_ok=True)
    cache_file.write_text(json.dumps(result.__dict__), encoding="utf-8")
    return result

"""Address -> (lat, lng) using the Google Maps Geocoding API. Cached in cache/geocode.json."""

import json

import googlemaps

from .config import CACHE_DIR, require_env

_CACHE_FILE = CACHE_DIR / "geocode.json"


def maps_client() -> googlemaps.Client:
    return googlemaps.Client(key=require_env("GOOGLE_MAPS_API_KEY"))


def geocode_addresses(addresses: list[str], client: googlemaps.Client | None = None
                      ) -> dict[str, tuple[float, float] | None]:
    """Returns {address: (lat, lng)}, or None for addresses Google could not find."""
    CACHE_DIR.mkdir(exist_ok=True)
    cache = json.loads(_CACHE_FILE.read_text(encoding="utf-8")) if _CACHE_FILE.exists() else {}
    out: dict[str, tuple[float, float] | None] = {}

    for address in addresses:
        if address not in cache:
            client = client or maps_client()
            results = client.geocode(address)
            loc = results[0]["geometry"]["location"] if results else None
            cache[address] = [loc["lat"], loc["lng"]] if loc else None
        out[address] = tuple(cache[address]) if cache[address] else None

    _CACHE_FILE.write_text(json.dumps(cache, indent=2), encoding="utf-8")
    return out

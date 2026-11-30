"""A phone-friendly HTML page for drivers: each route with tap-to-navigate links."""

from datetime import date, timedelta
import json
from html import escape

from .directions import MAX_WAYPOINTS, stop_link
from .windows import min_to_hhmm

STYLE = """
:root { --bg:#f6f7f9; --card:#fff; --text:#1c1e21; --muted:#5f6368; --accent:#1a73e8; --line:#e3e5e8; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#16181b; --card:#22252a; --text:#e8eaed; --muted:#9aa0a6; --accent:#8ab4f8; --line:#33373d; }
}
* { box-sizing: border-box; }
body { margin:0; padding:16px; background:var(--bg); color:var(--text);
       font:16px/1.45 system-ui, -apple-system, Segoe UI, Roboto, sans-serif; }
h1 { font-size:1.3rem; margin:0 0 16px; }
section { background:var(--card); border:1px solid var(--line); border-radius:12px;
          padding:16px; margin:0 0 16px; max-width:640px; }
h2 { font-size:1.1rem; margin:0 0 4px; }
.meta { color:var(--muted); font-size:.9rem; margin-bottom:12px; }
a.btn, button.btn { display:block; text-align:center; background:var(--accent); color:#fff;
        font-weight:600; text-decoration:none; padding:12px; border-radius:8px; margin:0 0 8px; }
button.btn { width:100%; border:0; font:inherit; font-weight:600; cursor:pointer; }
a.btn.secondary { background:transparent; color:var(--accent); border:1px solid var(--accent); }
@media (prefers-color-scheme: dark) {
  a.btn, button.btn { color:#16181b; }
  a.btn.secondary { color:var(--accent); }
}
.status { color:var(--muted); font-size:.85rem; min-height:1.2em; margin:-4px 0 8px; }
ol { padding-left:1.4rem; margin:12px 0 0; }
li { padding:10px 0; border-top:1px solid var(--line); }
.time { font-weight:700; }
.addr, .note { color:var(--muted); font-size:.92rem; }
.note { margin-top:2px; }
li a { color:var(--accent); font-weight:600; text-decoration:none; }
"""


def build_driver_sheet(result, week_start: str) -> str:
    start = date.fromisoformat(week_start)
    parts = ["<!doctype html><html lang='en'><head><meta charset='utf-8'>",
             "<meta name='viewport' content='width=device-width, initial-scale=1'>",
             f"<title>Driver Routes</title><style>{STYLE}</style></head><body>",
             "<h1>Delivery routes</h1>"]

    for route in result.plan.routes:
        day = start + timedelta(days=route.day)
        parts.append("<section>")
        parts.append(f"<h2>{route.day_name} {day.strftime('%d %b')} &middot; Driver {route.driver}</h2>")
        parts.append(f"<div class='meta'>{len(route.stops)} stops &middot; {route.km} km &middot; "
                     f"leave depot {min_to_hhmm(route.start)}, back {min_to_hhmm(route.end)}</div>")
        stops_json = escape(json.dumps([result.orders[s.order_id].address for s in route.stops]))
        parts.append(f"<button class='btn' data-stops='{stops_json}' onclick='startHere(this)'>"
                     "Start from my location</button><div class='status'></div>")
        links = result.route_links(route)
        for i, link in enumerate(links, start=1):
            label = "Start from depot" if len(links) == 1 else \
                    f"From depot: part {i} of {len(links)}"
            parts.append(f"<a class='btn secondary' href='{escape(link)}' target='_blank' "
                         f"rel='noopener'>{label}</a>")
        parts.append("<ol>")
        for stop in route.stops:
            o = result.orders[stop.order_id]
            note = result.driver_notes(o.order_id)
            parts.append(
                "<li>"
                f"<span class='time'>{min_to_hhmm(stop.arrival)}</span> {escape(o.customer_name)}"
                f"<div class='addr'>{escape(o.address)}</div>"
                + (f"<div class='note'>{escape(note)}</div>" if note else "")
                + f"<a href='{escape(stop_link(o.address))}' target='_blank' rel='noopener'>Navigate here</a>"
                "</li>"
            )
        parts.append("</ol></section>")

    if not result.plan.routes:
        parts.append("<p>No routes planned.</p>")
    parts.append(SCRIPT.replace("__MAX__", str(MAX_WAYPOINTS)))
    parts.append("</body></html>")
    return "\n".join(parts)


# Gets the phone's location and opens Google Maps: here -> stops (planned order) -> here.
SCRIPT = """<script>
function mapsUrl(origin, destination, waypoints) {
  const p = new URLSearchParams({api: "1", origin, destination, travelmode: "driving"});
  if (waypoints.length) p.set("waypoints", waypoints.join("|"));
  return "https://www.google.com/maps/dir/?" + p.toString();
}
function startHere(btn) {
  const status = btn.nextElementSibling;
  const stops = JSON.parse(btn.dataset.stops);
  if (!navigator.geolocation) { status.textContent = "Location not available on this device."; return; }
  status.textContent = "Getting your location...";
  navigator.geolocation.getCurrentPosition(pos => {
    const here = pos.coords.latitude.toFixed(6) + "," + pos.coords.longitude.toFixed(6);
    const points = [here, ...stops, here];
    const legs = [];
    let i = 0;
    while (i < points.length - 1) {
      const end = Math.min(i + __MAX__ + 1, points.length - 1);
      legs.push(mapsUrl(points[i], points[end], points.slice(i + 1, end)));
      i = end;
    }
    status.textContent = legs.length > 1
      ? "Opened part 1 of " + legs.length + ". This route has more stops than one link can hold."
      : "";
    window.open(legs[0], "_blank");
  }, err => {
    status.textContent = "Could not get your location (" + err.message + "). Use 'Start from depot'.";
  }, {enableHighAccuracy: true, timeout: 15000});
}
</script>"""

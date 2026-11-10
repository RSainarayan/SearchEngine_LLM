"""A phone-friendly HTML page for drivers: each route with tap-to-navigate links."""

from datetime import date, timedelta
from html import escape

from .directions import stop_link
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
a.btn { display:block; text-align:center; background:var(--accent); color:#fff; font-weight:600;
        text-decoration:none; padding:12px; border-radius:8px; margin:0 0 8px; }
@media (prefers-color-scheme: dark) { a.btn { color:#16181b; } }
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
        links = result.route_links(route)
        for i, link in enumerate(links, start=1):
            label = "Start full route in Google Maps" if len(links) == 1 else \
                    f"Navigate part {i} of {len(links)}"
            parts.append(f"<a class='btn' href='{escape(link)}' target='_blank' rel='noopener'>{label}</a>")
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
    parts.append("</body></html>")
    return "\n".join(parts)

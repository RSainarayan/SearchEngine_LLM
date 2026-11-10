"""Draws the planned routes on an interactive Folium (Leaflet) map."""

import folium

from .solver import Plan
from .windows import min_to_hhmm

COLORS = ["red", "blue", "green", "purple", "orange", "darkred", "cadetblue",
          "darkgreen", "pink", "darkblue", "gray", "black"]


def build_map(plan: Plan, depot: tuple[float, float], coords: dict[str, tuple[float, float]],
              names: dict[str, str], notes: dict[str, str],
              links: dict[str, str] | None = None,
              start_label: str = "Depot") -> folium.Map:
    """coords/names/notes/links are keyed by order_id. links = Google Maps directions."""
    links = links or {}
    fmap = folium.Map(location=depot, zoom_start=12)
    folium.Marker(depot, tooltip=start_label, icon=folium.Icon(color="black", icon="home")).add_to(fmap)

    for i, route in enumerate(plan.routes):
        color = COLORS[i % len(COLORS)]
        label = f"{route.day_name} - Driver {route.driver}"
        layer = folium.FeatureGroup(name=label)
        path = [depot] + [coords[s.order_id] for s in route.stops] + [depot]
        folium.PolyLine(path, color=color, weight=4, opacity=0.8, tooltip=label).add_to(layer)
        for n, stop in enumerate(route.stops, start=1):
            popup = (f"<b>{n}. {names[stop.order_id]}</b><br>{label}<br>"
                     f"Arrive {min_to_hhmm(stop.arrival)}<br>{notes.get(stop.order_id, '')}")
            if stop.order_id in links:
                popup += (f"<br><a href='{links[stop.order_id]}' target='_blank' "
                          f"rel='noopener'>Navigate here</a>")
            folium.Marker(
                coords[stop.order_id],
                tooltip=f"{n}. {names[stop.order_id]} ({min_to_hhmm(stop.arrival)})",
                popup=folium.Popup(popup, max_width=260),
                icon=folium.DivIcon(html=(
                    f'<div style="background:{color};color:white;border-radius:50%;'
                    f'width:24px;height:24px;text-align:center;line-height:24px;'
                    f'font-weight:bold;border:2px solid white">{n}</div>')),
            ).add_to(layer)
        layer.add_to(fmap)

    folium.LayerControl(collapsed=False).add_to(fmap)
    return fmap

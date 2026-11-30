"""Streamlit UI.   Run with:  streamlit run app.py"""

import pandas as pd
import streamlit as st
from streamlit_folium import st_folium
from streamlit_js_eval import get_geolocation

from src.config import load_config
from src.directions import stop_link
from src.driver_sheet import build_driver_sheet
from src.geocode import geocode_addresses
from src.mapview import build_map
from src.pipeline import draft_confirmations, run_pipeline
from src.replan import parse_latlng, replan_from_location
from src.schemas import WEEKDAYS
from src.windows import min_to_hhmm

st.set_page_config(page_title="Delivery Route Organiser", layout="wide")
st.title("Delivery Route Organiser")
st.caption("Customer replies → Gemini (LangChain) → time windows → OR-Tools routes → map")

cfg = load_config()
SIDEBAR_KEYS = ("num_drivers", "max_drivers_per_day", "max_orders_per_route", "max_km_per_route",
                "shift_start", "shift_end", "solver_time_limit_s")


@st.cache_data(ttl=30)
def tenant_choices() -> list[tuple[str, str, str]]:
    """(id, slug, name) for every business in the database; empty if the DB isn't running."""
    try:
        from src.db.session import list_tenants
        return [(str(t.id), t.slug, t.name) for t in list_tenants()]
    except Exception:
        return []


with st.sidebar:
    st.header("Business")
    tenants = tenant_choices()
    options = [None] + tenants
    picked = st.selectbox(
        "Data from", options,
        format_func=lambda t: "Sample files (no database)" if t is None else f"{t[2]} ({t[1]})")
    tenant_id = picked[0] if picked else None
    if not tenants:
        st.caption("Database not reachable: start it with `docker compose up -d`.")
    if tenant_id:
        from src.db.repo import tenant_config
        from src.db.session import tenant_session
        with tenant_session(tenant_id) as s:
            cfg = tenant_config(s, cfg)
    if st.session_state.get("tenant_id") != tenant_id:  # switched business: clear old plan
        st.session_state.pop("result", None)
        st.session_state["tenant_id"] = tenant_id

    st.header("Settings")
    auto = st.toggle("Let the planner choose the number of drivers",
                     str(cfg["num_drivers"]).lower() == "auto")
    if auto:
        cfg["num_drivers"] = "auto"
        cfg["max_drivers_per_day"] = st.number_input(
            "Max drivers per day", 1, 20, int(cfg.get("max_drivers_per_day", 5)))
    else:
        default = 2 if str(cfg["num_drivers"]).lower() == "auto" else int(cfg["num_drivers"])
        cfg["num_drivers"] = st.number_input("Drivers per day", 1, 20, default)
    cfg["max_orders_per_route"] = st.number_input(
        "Max orders per route", 1, 100, int(cfg["max_orders_per_route"]))
    cfg["max_km_per_route"] = st.number_input(
        "Max km per route (0 = no limit)", 0, 2000, int(cfg.get("max_km_per_route") or 0)) or None
    cfg["shift_start"] = st.text_input("Shift start (HH:MM)", cfg["shift_start"])
    cfg["shift_end"] = st.text_input("Shift end (HH:MM)", cfg["shift_end"])
    cfg["solver_time_limit_s"] = st.slider("Solver time (s)", 5, 60, int(cfg["solver_time_limit_s"]))
    run = st.button("Plan routes", type="primary")

if tenant_id:
    from src.db.data_page import render_data_section
    render_data_section(tenant_id, picked[2])

if run:
    with st.spinner("Reading replies, geocoding and planning routes..."):
        try:
            if tenant_id:
                from src.db.service import plan_for_tenant
                result, used_cfg = plan_for_tenant(
                    tenant_id, load_config(), overrides={k: cfg[k] for k in SIDEBAR_KEYS if k in cfg})
                st.session_state["result"], st.session_state["cfg"] = result, used_cfg
                st.toast("Plan saved to the database.")
            else:
                st.session_state["result"] = run_pipeline(cfg)
                st.session_state["cfg"] = dict(cfg)
        except Exception as exc:  # show setup problems (missing keys etc.) in the page
            st.error(str(exc))

result = st.session_state.get("result")
if result is None:
    st.info("Set your options in the sidebar and click **Plan routes**.")
    st.stop()
cfg = st.session_state["cfg"]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Routes", len(result.plan.routes))
c2.metric("Orders scheduled", sum(len(r.stops) for r in result.plan.routes))
c3.metric("Total distance (km)", result.plan.total_km)
c4.metric("Total driving (min)", result.plan.total_travel_minutes)
st.caption("Drivers needed: " + ", ".join(
    f"{WEEKDAYS[d]} {n}" for d, n in sorted(result.plan.drivers_per_day.items())))

tab_driver, tab_map, tab_sched, tab_prefs, tab_emails = st.tabs(
    ["Driver: start from my location", "Map", "Schedule", "Customer answers",
     "Confirmation emails"])

with tab_driver:
    if not result.plan.routes:
        st.info("No routes planned.")
    else:
        st.write("Pick your route, share your location, and the stops are re-ordered "
                 "starting from where you are now (and ending back here).")
        labels = [f"{r.day_name} - Driver {r.driver} ({len(r.stops)} stops)"
                  for r in result.plan.routes]
        route = result.plan.routes[st.selectbox("Your route", range(len(labels)),
                                                format_func=lambda i: labels[i])]

        start = None
        if st.toggle("Use my phone/computer location"):
            loc = get_geolocation()
            if loc is None:
                st.caption("Waiting for location... allow location access if your browser asks.")
            elif "coords" in loc:
                start = (loc["coords"]["latitude"], loc["coords"]["longitude"])
                st.caption(f"Location found (accurate to about {loc['coords'].get('accuracy', 0):.0f} m).")
            else:
                st.warning("Could not get your location. Type it below instead.")
        typed = st.text_input("...or type where you are (address, or lat,lng)")
        if start is None and typed.strip():
            start = parse_latlng(typed)
            if start is None:
                start = geocode_addresses([typed.strip()]).get(typed.strip())
                if start is None:
                    st.error("Google Maps could not find that address.")

        if start is not None:
            with st.spinner("Re-planning your route from here..."):
                live = replan_from_location(result, route, start, cfg)
            for r in live.plan.routes:
                st.success(f"{len(r.stops)} stops, {r.km} km, leave {min_to_hhmm(r.start)}, "
                           f"back {min_to_hhmm(r.end)}")
                for i, link in enumerate(live.links, start=1):
                    st.link_button("Start in Google Maps" if len(live.links) == 1
                                   else f"Start part {i}", link, type="primary")
                st.dataframe(pd.DataFrame([{
                    "stop": n,
                    "arrive": min_to_hhmm(s.arrival),
                    "customer": result.orders[s.order_id].customer_name,
                    "address": result.orders[s.order_id].address,
                    "km": s.travel_km,
                    "notes": result.driver_notes(s.order_id),
                    "navigate": stop_link(result.orders[s.order_id].address),
                } for n, s in enumerate(r.stops, start=1)]), hide_index=True,
                    use_container_width=True,
                    column_config={"navigate": st.column_config.LinkColumn(
                        "navigate", display_text="Navigate")})
                names = {o: result.orders[o].customer_name for o in result.coords}
                notes = {o: result.driver_notes(o) for o in result.coords}
                links = {o: stop_link(result.orders[o].address) for o in result.coords}
                st_folium(build_map(live.plan, start, result.coords, names, notes, links,
                                    start_label="You are here"),
                          use_container_width=True, height=450, returned_objects=[],
                          key="live_map")
            for oid, reason in live.plan.dropped.items():
                st.warning(f"{result.orders[oid].customer_name}: {reason}")

with tab_map:
    names = {o: result.orders[o].customer_name for o in result.coords}
    notes = {o: result.driver_notes(o) for o in result.coords}
    links = {o: stop_link(result.orders[o].address) for o in result.coords}
    fmap = build_map(result.plan, result.depot, result.coords, names, notes, links)
    st_folium(fmap, use_container_width=True, height=600, returned_objects=[])

with tab_sched:
    st.subheader("Directions for drivers")
    for r in result.plan.routes:
        links = result.route_links(r)
        cols = st.columns([3] + [1] * len(links))
        cols[0].markdown(f"**{r.day_name} - Driver {r.driver}**: {len(r.stops)} orders, {r.km} km, "
                         f"leave {min_to_hhmm(r.start)}")
        for i, (col, link) in enumerate(zip(cols[1:], links), start=1):
            col.link_button("Open in Google Maps" if len(links) == 1 else f"Part {i}", link)
    st.download_button("Download driver page (HTML, works on phones)",
                       build_driver_sheet(result, cfg["week_start"]), "driver_routes.html",
                       mime="text/html")

    rows = result.schedule_rows(cfg["week_start"])
    if rows:
        st.subheader("All stops")
        df = pd.DataFrame(rows)
        st.dataframe(df, use_container_width=True, hide_index=True, column_config={
            "navigate": st.column_config.LinkColumn("navigate", display_text="Navigate")})
        st.download_button("Download schedule CSV", df.to_csv(index=False), "schedule.csv")
    if result.plan.dropped:
        st.subheader("Not scheduled")
        st.dataframe(pd.DataFrame(
            [{"customer": result.orders[o].customer_name, "reason": r}
             for o, r in result.plan.dropped.items()]), hide_index=True)

with tab_prefs:
    st.dataframe(pd.DataFrame([
        {
            "customer": result.orders[o].customer_name,
            "type": p.address_type,
            "preferred": ", ".join(p.preferred_days),
            "safe drop": p.safe_drop_allowed,
            "after 5pm": p.after_5pm_ok,
            "weekends": p.weekends_ok,
            "allowed times": result.windows[o].describe(),
            "follow up": p.clarification_reason if p.needs_clarification else "",
        }
        for o, p in result.preferences.items()
    ]), use_container_width=True, hide_index=True)

with tab_emails:
    if st.button("Draft confirmation emails with Gemini"):
        with st.spinner("Drafting emails..."):
            draft_confirmations(result, cfg)
    for oid, text in result.emails.items():
        with st.expander(f"{result.orders[oid].customer_name} <{result.orders[oid].email}>"):
            st.text(text)

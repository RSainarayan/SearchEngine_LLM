# Delivery Route Organiser

A LangChain learning project. It reads customer replies to a delivery-questions email,
works out when each customer can receive their order, and plans the best delivery routes
for the week across several drivers, shown on a map.

```
orders.csv + reply emails
   │
   ▼  LangChain chain #1: prompt | Gemini.with_structured_output(CustomerPreferences)
structured answers (residential/business, preferred days, unavailable times, safe drop, after 5pm, weekends)
   │
   ▼  src/windows.py (plain Python rules)
allowed delivery times per customer per day
   │
   ▼  Google Maps: geocoding + Distance Matrix
travel-time matrix
   │
   ▼  Google OR-Tools (vehicle routing with time windows)
routes per driver per day  ──► map, schedule CSV
   │
   ▼  LangChain chain #2: prompt | Gemini | StrOutputParser
confirmation email drafts (not sent)
```

The LLM only does the language work. Route optimisation is done by OR-Tools, which is far
better at that than an LLM.

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
copy .env.example .env          # then put your keys in .env
```

Keys needed in `.env`:
- `GOOGLE_API_KEY` – Gemini key from https://aistudio.google.com/apikey
- `GOOGLE_MAPS_API_KEY` – Google Cloud key with **Geocoding API** and **Distance Matrix API** enabled

## Run

```bash
python -m src.extract           # just see what Gemini extracts from each reply
python main.py                  # plan routes -> outputs/schedule.csv, outputs/map.html
python main.py --emails         # also draft confirmation emails -> outputs/emails/
python main.py --drivers 3      # try a different number of drivers
streamlit run app.py            # web UI
pytest                          # tests (no API keys needed)
```

## Driver starting from their live location

The weekly plan uses the depot as an estimated start. On the day:

- **Streamlit app → "Driver: start from my location" tab:** pick the route, turn on
  "Use my phone/computer location" (or type an address / `lat,lng`). The stops are
  re-ordered from where the driver is, starting no earlier than now, ending back at
  that spot, with a "Start in Google Maps" button.
- **Driver page (`outputs/driver_routes.html`):** "Start from my location" opens Google
  Maps from the phone's position through the stops (planned order) and back.

Browsers only share location on `localhost` or `https://` pages. To use the app's
location button on a phone, host the app on HTTPS (for example Streamlit Community
Cloud); over plain `http://<computer-ip>:8501` the driver can type their location instead.

## Using your own data

- `data/orders.csv` – one row per order: `order_id, customer_name, email, address`
- `data/replies/<order_id>.txt` – the customer's reply. No file = not replied yet
  (scheduled with safe defaults and flagged for follow-up).
- `config.yaml` – depot address, week start, drivers, shift hours, stop time, etc.

## How the plan is chosen

- The planner minimises **total km driven** (Google's road distances).
- Each route (one driver, one day) takes at most `max_orders_per_route` orders and
  `max_km_per_route` km.
- With `num_drivers: auto` the planner decides how many drivers each day needs from the
  number of orders and the distances (up to `max_drivers_per_day`). Each extra route
  "costs" `route_fixed_cost_km`, so a driver is only added when routes are full or it
  saves more driving than that.
- Each hour a driver is out (driving or waiting) counts as `driver_hour_cost_km`, so
  plans avoid long idle gaps and drivers leave as late as their first stop allows.
- Delivering on a day the customer didn't prefer counts as `non_preferred_day_penalty_km`
  extra km.
- Travel *time* is used to make sure every stop, including the `service_minutes`
  handover, fits inside the customer's delivery window.

Gemini results and Google Maps results are cached in `cache/`, so re-running is free.
Delete `cache/` to force a refresh.

## Files

| File | What it does |
|---|---|
| `src/schemas.py` | Pydantic model Gemini fills in from each reply |
| `src/extract.py` | LangChain extraction chain |
| `src/windows.py` | Rules turning answers into delivery time windows |
| `src/geocode.py`, `src/matrix.py` | Google Maps calls (cached) |
| `src/solver.py` | OR-Tools route planner |
| `src/confirm.py` | LangChain confirmation-email chain |
| `src/mapview.py` | Folium map |
| `src/pipeline.py` | Runs everything in order |
| `main.py` / `app.py` | Command line / Streamlit UI |

## Ideas for next steps

- Read replies straight from Gmail (LangChain has a Gmail toolkit)
- Preferred *times* (e.g. "Thursday afternoon ideal") as a soft rule, not just preferred days
- Real road shapes on the map with the Directions API
- Re-plan when a late reply arrives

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

## Database (multi-tenant)

Each delivery business is a **tenant**. Its customers, orders, replies, drivers and saved
plans live in PostgreSQL, and **row-level security** in the database makes sure a business
only ever sees its own rows (the app logs in as a normal user, `route_app`).

```bash
docker compose up -d                                   # start PostgreSQL (Docker Desktop)
.venv\Scripts\python -m src.db init                    # create tables + security rules
.venv\Scripts\python -m src.db create-tenant "Jenny's Deliveries" jennys
.venv\Scripts\python -m src.db import jennys my_orders.xlsx      # or .csv; --kind drivers
.venv\Scripts\python -m src.db seed-sample jennys      # or load the sample data
.venv\Scripts\python -m src.db plan jennys             # plan from the database (saved)
.venv\Scripts\python -m src.db list-tenants
```

In the Streamlit app, pick the business under **Business → Data from**, then use
**Your data → Upload spreadsheet**. Templates: `data/templates/`. Orders sheet columns:
`order_id, customer_name, email, address` (required) and `phone, notes, reply` (optional;
`reply` holds the customer's reply text until Gmail is connected). Re-uploading a sheet
updates existing orders/customers instead of duplicating them.

| Table | Holds |
|---|---|
| `tenants` | each business + its settings (override `config.yaml`) |
| `customers`, `drivers` | contacts (unique email per business) |
| `orders` | deliveries, status, Gmail thread id (for the Gmail step) |
| `replies` | reply text + Gemini's extracted answers (read once, then reused) |
| `route_plans`, `route_stops` | saved plans |
| `import_batches` | upload history with row errors |

## Gmail (send questions, read replies)

**One-time Google Cloud setup** (same project as your Maps key):
1. **APIs & Services → Library → Gmail API → Enable.**
2. **Google Auth Platform / OAuth consent screen:** User type **External**, app name, your
   email. Under **Audience → Test users**, add the Gmail address you'll send from.
   (Leave it in "Testing": no Google review needed for your own test users.)
3. **Clients → Create client → Application type "Desktop app"** → Download JSON →
   save it as `secrets/gmail_client_secret.json` (the `secrets/` folder is git-ignored).

**Use it:**
```bash
.venv\Scripts\python -m src.gmail connect jennys          # sign in with Google once
.venv\Scripts\python -m src.gmail send-questions jennys   # emails orders with status "new"
.venv\Scripts\python -m src.gmail fetch-replies jennys    # reads replies into the database
.venv\Scripts\python -m src.db plan jennys                # plan with the new replies
```
Or in the app: **Your data → Gmail** (Connect, Send questions, Check for replies).

- **Test mode is on by default:** every email goes to *your own* inbox as
  `you+order1001@...`, so you can reply to it yourself and see the whole flow. Only
  `python -m src.gmail live jennys on` (or the app toggle) sends to real customers.
- Each sent email's **thread id** is saved on the order; replies are read from that
  thread only, quoted text is removed, and the thread gets the label **Delivery replies**.
- The Gmail token is stored **encrypted** in the database (`TOKEN_ENCRYPTION_KEY`,
  created in `.env` on first connect).
- Before letting *other* businesses connect their Gmail, Google requires app verification
  and a security assessment for the Gmail read permission (see the scaling notes).

## Seeing what LangChain does (LangSmith)

1. Create a free account at https://smith.langchain.com, then **Settings → API Keys → Create API Key**.
2. In `.env` (not `.env.example`), fill in and un-comment:
   ```
   LANGSMITH_TRACING=true
   LANGSMITH_API_KEY=<your key>
   LANGSMITH_PROJECT=delivery-route-organiser
   ```
3. Run with fresh Gemini calls (cached answers make no LangChain calls, so no traces):
   ```bash
   .venv\Scripts\python main.py --fresh --emails
   ```
4. Open the project in LangSmith. Each customer appears as
   "Extract preferences - <order> <name>": the prompt, the email, Gemini's structured
   answer, which model (or fallback) answered, time and tokens. Confirmation emails
   appear as "Confirmation email - …".

Without LangSmith, `--debug` prints the same steps in the terminal:
```bash
.venv\Scripts\python -m src.extract --fresh --debug
```

Note: traces send the prompts (including customer emails) to LangSmith.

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

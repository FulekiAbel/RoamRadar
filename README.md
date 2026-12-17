# RoamRadar

Local round-trip flight deal tracker, price history monitor, and personal Travel Map built with FastAPI, SQLite, and live airline/metasearch feeds.

## How Pricing Works (Live vs. Cached)

RoamRadar combines multiple data sources while clearly labeling accuracy and exact airports (e.g., `BUD → CRL` instead of generic `BRU`):

1. **Ryanair Direct (`ryanair_direct`) — Live & Free**
   - Queries Ryanair's FareFinder v4 API directly for real-time bookable round-trip fares, exact flight times, exact airports (`STN`, `CRL`, `BVA`, `CIA`, `FCO`, etc.), and direct Ryanair booking links.
   - Powers both tracked target scans and the **Explore Anywhere (Live)** tab with zero API key or quota limits.
2. **Travelpayouts / Aviasales (`travelpayouts`) — Secondary Cached Discovery**
   - Surfaces non-Ryanair carriers (e.g., Wizz Air, easyJet, legacy airlines), filtered by direct flights and cache freshness (`MAX_CACHE_AGE_DAYS=2`), and clearly labeled `Cached Est.` until verified live.
3. **Google Flights via SerpApi (`google_flights`) — Exact-Airport Live Verification**
   - Verifies exact airports (`CRL`, `BVA`, `STN`, `LTN`) and nonstop flights on demand via **Check Live**, or automatically capped at `MAX_VERIFICATIONS_PER_SCAN` during a verified scan.
4. **Price History Tracking**
   - Every scan and live verification logs changes into `deal_price_history` so you can view price deltas (`↓ €12`, `↑ €8`), all-time lows, and historical sparklines per flight.

## Travel Map (3D Globe, 2D World Map & Passport Stats)

Track your personal travel history locally in SQLite (`logged_flights` and `country_visits`) from the **Travel Map** tab with zero build step:

- **Unified 3D Globe & 2D World Map:** Switch seamlessly between an interactive `globe.gl` 3D globe (animated great-circle flight arcs, glowing airport pins, elevated country polygons, auto-rotate) and a zoomable/pannable D3 `geoNaturalEarth1` 2D world map (with automatic 2D fallback when WebGL is unavailable).
- **Click-to-Tag Countries & Microstate Checklist:** Click any country on either view — or search the **Countries Checklist** for small nations like Monaco, Malta, or Singapore — to toggle **Visited**, **Lived in**, **Wishlist**, or **Clear**.
- **Personal Flight Log & Smart Auto-Sync:** Log one-way or round-trip flights using worldwide airport autocomplete (~4,000 commercial airports stored locally in `roamradar/data/world_airports.json`, plus 195 UN countries & territories in `roamradar/data/world_countries.json`; rebuildable via `python scripts/build_world_data.py`). Logging flights computes Haversine distances and automatically marks touched countries as visited without downgrading `Lived in` or overwriting manual entries; deleting the last flight prunes orphaned `auto_flight` entries while preserving manual marks.
- **Passport Stats:** Live KPIs for UN countries visited & `% of the world`, total flight legs, distance flown (`km` / `mi` toggle + Earth circumferences), unique airports & routes, 6-continent progress bars (click to focus), and highlights for top airports, routes, airlines, and longest flight.

## Wishlist Target Category

Countries marked as **Wishlist** on the Travel Map automatically sync into RoamRadar's deal tracking:

- **Auto-Synced Country Targets:** Marking any country worldwide as **Wishlist** creates a `category="wishlist"` target (using `COUNTRY_CATALOG` or automatically selecting the country's top commercial airports from `world_airports.json`), with editable regional/long-haul defaults.
- **Dedicated Wishlist Views:** Browse and scan your wishlist countries from **Targets → ★ Wishlist** (showing wishlist targets alongside their matching flights) or filter directly in **Deals → ★ Wishlist**, with one-click **Scan Wishlist** (`POST /api/targets/wishlist/scan`).
- **Bidirectional Cleanup:** Upgrading a wishlist country to Visited/Lived (manually or by logging a flight) or clearing it removes its auto-synced wishlist target while preserving any manually created custom targets. Removing an auto-synced wishlist target in the Targets tab also clears it from the Travel Map wishlist.

## Quick Start

```bash
# 1. Create virtual environment & install dependencies
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

# 2. Configure environment variables
copy .env.example .env
# Edit .env (Ryanair Direct works out of the box with no keys; add Travelpayouts / SerpApi / Telegram optionally)

# 3. Run the local dashboard & background monitor
python run_server.py
```

Open `http://127.0.0.1:8000` in your browser.

## Running Tests

```bash
pytest -v
```

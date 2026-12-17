# RoamRadar

Local round-trip flight deal tracker and price history monitor built with FastAPI, SQLite, and live airline/metasearch feeds.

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

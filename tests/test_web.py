"""Route and integration tests for FastAPI web dashboard and API endpoints."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from roamradar.core.engine import MonitoringEngine
from roamradar.db.database import Base, init_db
from roamradar.providers.mock import MockFlightProvider
from roamradar.web.app import app
from roamradar.web.routes import get_db_session


@pytest.fixture
def client_with_test_db():
    """Create a TestClient with an isolated in-memory SQLite database and initialized engine."""
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    init_db(target_engine=test_engine, seed=True)
    TestingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=test_engine
    )

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db_session] = override_get_db

    mock_provider = MockFlightProvider(seed=42)
    engine = MonitoringEngine(
        db_session_factory=TestingSessionLocal,
        discovery_provider=mock_provider,
        verification_provider=mock_provider,
        origin="BUD",
    )

    with TestClient(app) as client:
        client.app.state.engine = engine
        yield client

    app.dependency_overrides.clear()


def test_get_dashboard_html(client_with_test_db):
    response = client_with_test_db.get("/")
    assert response.status_code == 200
    assert "RoamRadar" in response.text
    assert "Origin: BUD" in response.text


def test_get_targets(client_with_test_db):
    response = client_with_test_db.get("/api/targets")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 4
    dest_codes = {t["destination_code"] for t in data}
    assert "LON" in dest_codes
    assert "FCO" in dest_codes


def test_create_and_update_target(client_with_test_db):
    payload = {
        "destination_code": "VCE",
        "destination_name": "Venice, Italy",
        "max_price": 55.0,
        "min_nights": 2,
        "max_nights": 5,
        "window_months": 3,
        "enabled": True,
    }
    # Create target
    res = client_with_test_db.post("/api/targets", json=payload)
    assert res.status_code == 200
    created = res.json()
    assert created["destination_code"] == "VCE"
    assert created["max_price"] == 55.0

    # Update existing target
    update_payload = {
        **payload,
        "max_price": 49.0,
        "destination_name": "Venice Marco Polo",
    }
    res_update = client_with_test_db.post("/api/targets", json=update_payload)
    assert res_update.status_code == 200
    updated = res_update.json()
    assert updated["id"] == created["id"]
    assert updated["max_price"] == 49.0
    assert updated["destination_name"] == "Venice Marco Polo"


def test_toggle_and_delete_target(client_with_test_db):
    # Fetch targets to get an ID
    res = client_with_test_db.get("/api/targets")
    targets = res.json()
    target_id = targets[0]["id"]
    initial_enabled = targets[0]["enabled"]

    # Toggle status
    res_toggle = client_with_test_db.patch(f"/api/targets/{target_id}/toggle")
    assert res_toggle.status_code == 200
    assert res_toggle.json()["enabled"] is not initial_enabled

    # Delete target
    res_del = client_with_test_db.delete(f"/api/targets/{target_id}")
    assert res_del.status_code == 200
    assert res_del.json()["deleted_id"] == target_id

    # Deleting non-existent target should return 404
    res_del_404 = client_with_test_db.delete("/api/targets/99999")
    assert res_del_404.status_code == 404


def test_api_status(client_with_test_db):
    response = client_with_test_db.get("/api/status")
    assert response.status_code == 200
    data = response.json()
    assert "discovery_mode" in data
    assert "verification_mode" in data
    assert data["origin"] == "BUD"


def test_deals_and_scan_flow(client_with_test_db):
    # Initial deals should be empty
    res_initial = client_with_test_db.get("/api/deals")
    assert res_initial.status_code == 200
    assert res_initial.json() == []

    # Trigger scan with verify=True
    res_scan = client_with_test_db.post("/api/scan?verify=true")
    assert res_scan.status_code == 200
    scan_data = res_scan.json()
    assert scan_data["status"] == "completed"
    assert scan_data["routes_scanned"] > 0
    assert scan_data["deals_found"] > 0

    # Check deals are now populated and include google_flights_url
    res_deals = client_with_test_db.get("/api/deals")
    assert res_deals.status_code == 200
    deals = res_deals.json()
    assert len(deals) > 0
    assert "origin" in deals[0]
    assert "price" in deals[0]
    assert "google_flights_url" in deals[0]
    assert "google.com/travel/flights" in deals[0]["google_flights_url"]

    # Test filtering by destination
    res_filtered = client_with_test_db.get("/api/deals?destination=LON")
    assert res_filtered.status_code == 200
    for d in res_filtered.json():
        assert d["destination"] == "LON"

    # Check runs endpoint
    res_runs = client_with_test_db.get("/api/runs")
    assert res_runs.status_code == 200
    runs = res_runs.json()
    assert len(runs) >= 1
    assert runs[0]["status"] == "completed"

    # Test single deal on-demand verification
    first_deal_id = deals[0]["id"]
    res_verify = client_with_test_db.post(f"/api/deals/{first_deal_id}/verify")
    assert res_verify.status_code == 200
    verify_data = res_verify.json()
    assert "verified" in verify_data
    assert "deal" in verify_data
    assert "status_label" in verify_data
    assert "old_price" in verify_data
    assert "live_price" in verify_data

    # Test verifying non-existent deal returns 404
    res_verify_404 = client_with_test_db.post("/api/deals/999999/verify")
    assert res_verify_404.status_code == 404


def test_verify_deal_tolerance_price_jump(client_with_test_db):
    from roamradar.providers.base import FlightVerificationProvider

    class PriceJumpVerificationProvider(FlightVerificationProvider):
        async def verify_deal(self, deal):
            return deal.model_copy(update={"price": deal.price * 1.5, "is_verified": True})

    # Trigger initial scan to ensure deals exist
    client_with_test_db.post("/api/scan")
    deals = client_with_test_db.get("/api/deals").json()
    assert len(deals) > 0
    deal_id = deals[0]["id"]
    old_p = deals[0]["price"]

    client_with_test_db.app.state.engine.verification_provider = PriceJumpVerificationProvider()

    res = client_with_test_db.post(f"/api/deals/{deal_id}/verify")
    assert res.status_code == 200
    data = res.json()
    assert data["verified"] is False
    assert data["status_label"] == "price_increased"
    assert data["live_price"] == old_p * 1.5
    assert "jumped" in data["message"].lower()

    # Confirm price history recorded both initial and jumped verification snapshots
    hist_res = client_with_test_db.get(f"/api/deals/{deal_id}/history")
    assert hist_res.status_code == 200
    hist_data = hist_res.json()
    assert len(hist_data["history"]) >= 2
    assert hist_data["history"][-1]["price"] == old_p * 1.5


def test_health_and_status_fields(client_with_test_db):
    health = client_with_test_db.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    status = client_with_test_db.get("/api/status").json()
    assert "discovery_sources" in status
    assert "max_verifications_per_scan" in status
    assert "scheduler_enabled" in status
    assert "telegram_configured" in status


def test_location_autocomplete_and_city_country_target_creation(client_with_test_db):
    # 1. Typing partial city name returns matching city suggestion
    res_city = client_with_test_db.get("/api/locations/suggest?q=barc")
    assert res_city.status_code == 200
    suggestions = res_city.json()
    assert len(suggestions) >= 1
    assert suggestions[0]["code"] == "BCN"
    assert suggestions[0]["kind"] == "city"
    assert "Barcelona" in suggestions[0]["name"]

    # 2. Typing country name returns country suggestion with top 3 cities
    res_country = client_with_test_db.get("/api/locations/suggest?q=spain")
    assert res_country.status_code == 200
    country_sugg = res_country.json()
    assert country_sugg[0]["code"] == "ES"
    assert country_sugg[0]["kind"] == "country"
    assert "MAD" in country_sugg[0]["airports"]
    assert "BCN" in country_sugg[0]["airports"]
    assert "AGP" in country_sugg[0]["airports"]

    # 3. Create target using ONLY city name (no destination_code required!)
    res_create_city = client_with_test_db.post(
        "/api/targets",
        json={"query": "Barcelona", "max_price": 75.0, "min_nights": 2, "max_nights": 6},
    )
    assert res_create_city.status_code == 200
    created_city = res_create_city.json()
    assert created_city["destination_code"] == "BCN"
    assert created_city["kind"] == "city"
    assert "Barcelona" in created_city["destination_name"]

    # 4. Create target using ONLY country name -> scans top 3 cities
    res_create_country = client_with_test_db.post(
        "/api/targets",
        json={"query": "Italy", "max_price": 65.0, "min_nights": 2, "max_nights": 5},
    )
    assert res_create_country.status_code == 200
    created_country = res_create_country.json()
    assert created_country["destination_code"] == "IT"
    assert created_country["kind"] == "country"
    assert "Rome" in created_country["cities_summary"]
    assert "Milan" in created_country["cities_summary"]
    assert "Venice" in created_country["cities_summary"]

    # 5. Unrecognized text without a valid code returns 400
    res_bad = client_with_test_db.post(
        "/api/targets",
        json={"query": "NonexistentAtlantisXYZ", "max_price": 75.0},
    )
    assert res_bad.status_code == 400


def test_single_target_scan_pin_watchlist_and_settings(client_with_test_db):
    # 1. Create a city target and immediately scan just that target
    created = client_with_test_db.post(
        "/api/targets",
        json={"query": "Barcelona", "max_price": 90.0, "min_nights": 2, "max_nights": 5},
    ).json()
    target_id = created["id"]

    scan_res = client_with_test_db.post(f"/api/targets/{target_id}/scan")
    assert scan_res.status_code == 200
    scan_data = scan_res.json()
    assert scan_data["status"] == "completed"
    assert scan_data["destination_code"] == "BCN"
    assert scan_data["deals_found"] > 0

    # 2. Pin the first deal to the watchlist and filter by pinned_only=true
    deals = client_with_test_db.get("/api/deals?destination=BCN").json()
    assert len(deals) > 0
    deal_id = deals[0]["id"]
    assert deals[0]["is_pinned"] is False

    pin_res = client_with_test_db.patch(f"/api/deals/{deal_id}/pin")
    assert pin_res.status_code == 200
    assert pin_res.json()["is_pinned"] is True

    pinned_list = client_with_test_db.get("/api/deals?pinned_only=true").json()
    assert len(pinned_list) == 1
    assert pinned_list[0]["id"] == deal_id

    # 3. Update runtime origin & scan settings without restarting
    upd = client_with_test_db.patch(
        "/api/settings",
        json={"origin": "Vienna", "scan_interval_minutes": 180, "max_verifications_per_scan": 8},
    )
    assert upd.status_code == 200
    cfg = upd.json()
    assert cfg["origin"] == "VIE"
    assert cfg["scan_interval_minutes"] == 180
    assert cfg["max_verifications_per_scan"] == 8

    # Verify /api/status immediately reflects new origin
    status = client_with_test_db.get("/api/status").json()
    assert status["origin"] == "VIE"
    assert status["max_verifications_per_scan"] == 8

    # Verify /api/quota reports limits across all providers
    quota = client_with_test_db.get("/api/quota").json()
    assert "google_flights" in quota
    assert "ryanair_direct" in quota
    assert "travelpayouts" in quota
    assert quota["google_flights"]["per_scan_cap"] == 8

    # 4. Deleting a target removes its deals from the dashboard
    del_res = client_with_test_db.delete(f"/api/targets/{target_id}")
    assert del_res.status_code == 200
    remaining_bcn = client_with_test_db.get("/api/deals?destination=BCN").json()
    assert remaining_bcn == []
    all_remaining = client_with_test_db.get("/api/deals").json()
    assert all(d["destination"] != "BCN" for d in all_remaining)


def test_route_trend_and_target_date_window(client_with_test_db):
    # Create target with date range + weekends_only
    res = client_with_test_db.post(
        "/api/targets",
        json={
            "query": "Valencia",
            "max_price": 80.0,
            "min_nights": 2,
            "max_nights": 4,
            "date_from": "2027-02-01",
            "date_to": "2027-03-31",
            "weekends_only": True,
        },
    )
    assert res.status_code == 200
    t = res.json()
    assert t["destination_code"] == "VLC"
    assert t["date_from"] == "2027-02-01"
    assert t["date_to"] == "2027-03-31"
    assert t["weekends_only"] is True

    # Trigger scan and inspect route trend endpoint
    client_with_test_db.post(f"/api/targets/{t['id']}/scan")
    trend_res = client_with_test_db.get("/api/routes/VLC/trend?days=30")
    assert trend_res.status_code == 200
    trend = trend_res.json()
    assert trend["destination_code"] == "VLC"
    assert "verdict" in trend
    assert "series" in trend


def test_passenger_count_totals_and_booking_links(client_with_test_db):
    # Create a target specifically for 3 adults (independent of other targets!)
    created = client_with_test_db.post(
        "/api/targets",
        json={"query": "Barcelona", "max_price": 90.0, "adults": 3, "min_nights": 2, "max_nights": 5},
    )
    assert created.status_code == 200
    target = created.json()
    assert target["adults"] == 3

    # Scan just that 3-adult target + a 1-adult target (LON)
    client_with_test_db.post(f"/api/targets/{target['id']}/scan")
    client_with_test_db.post("/api/scan")

    bcn_deals = client_with_test_db.get("/api/deals?destination=BCN").json()
    lon_deals = client_with_test_db.get("/api/deals?destination=LON").json()
    assert len(bcn_deals) > 0 and len(lon_deals) > 0

    # Barcelona deals have 3 adults & 3x total; London deals remain 1 adult!
    d_bcn = bcn_deals[0]
    assert d_bcn["adults"] == 3
    assert d_bcn["total_price"] == round(d_bcn["price"] * 3, 2)
    assert "for%203%20adults" in d_bcn["google_flights_url"]
    if d_bcn["booking_url"] and "aviasales.com/search/" in d_bcn["booking_url"]:
        assert d_bcn["booking_url"].endswith("3")

    d_lon = lon_deals[0]
    assert d_lon["adults"] == 1
    assert d_lon["total_price"] == d_lon["price"]
    assert "for%203%20adults" not in d_lon["google_flights_url"]

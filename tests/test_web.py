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

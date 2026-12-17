"""Tests for the Travel Map feature: world data, flight CRUD, country auto-sync, and passport stats."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from roamradar.core.airports import AIRPORT_NAMES, CITY_CATALOG, COUNTRY_CATALOG
from roamradar.core.engine import MonitoringEngine
from roamradar.core.world_data import (
    airport_distance_km,
    continent_totals,
    get_airport,
    load_countries,
    search_airports,
)
from roamradar.db.database import init_db
from roamradar.providers.mock import MockFlightProvider
from roamradar.web.app import app
from roamradar.web.routes import get_db_session


@pytest.fixture
def client():
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    init_db(target_engine=test_engine, seed=False)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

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
    with TestClient(app) as c:
        c.app.state.engine = engine
        yield c
    app.dependency_overrides.clear()


def _log(client, origin, dest, **extra):
    payload = {"origin_iata": origin, "destination_iata": dest, **extra}
    res = client.post("/api/travel/flights", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def _summary(client):
    res = client.get("/api/travel/summary")
    assert res.status_code == 200
    return res.json()


# ---------------------------------------------------------------------------
# World datasets
# ---------------------------------------------------------------------------
def test_world_countries_dataset_has_195_un_members():
    countries = load_countries()
    assert len(countries) >= 240
    assert sum(1 for c in countries.values() if c["is_un_member"]) == 195
    hu = countries["HU"]
    assert hu["iso_numeric"] == "348" and hu["continent"] == "Europe" and hu["flag"] == "🇭🇺"
    assert countries["BR"]["iso_numeric"] == "076"  # zero-padded numeric ids
    assert countries["XK"]["is_un_member"] is False
    assert countries["VA"]["is_un_member"] is True
    totals = continent_totals()
    assert sum(totals.values()) == 195
    assert set(totals) == {"Europe", "Asia", "North America", "South America", "Africa", "Oceania"}


def test_world_airports_cover_existing_catalog():
    referenced = set(AIRPORT_NAMES)
    for code, meta in CITY_CATALOG.items():
        referenced.add(code)
        referenced.update(meta["airports"])
    for meta in COUNTRY_CATALOG.values():
        referenced.update(meta["top_cities"])
    missing = [c for c in referenced if get_airport(c) is None]
    assert missing == []
    bud = get_airport("BUD")
    assert bud["country_code"] == "HU" and 47 < bud["lat"] < 48 and 19 < bud["lon"] < 20


def test_haversine_bud_lhr_distance():
    dist = airport_distance_km("BUD", "LHR")
    assert 1450 <= dist <= 1500


# ---------------------------------------------------------------------------
# Airport search
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("query,expected", [("BUD", "BUD"), ("jfk", "JFK"), ("NRT", "NRT")])
def test_airport_search_exact_iata_first(client, query, expected):
    res = client.get("/api/travel/airports/search", params={"q": query})
    assert res.status_code == 200
    data = res.json()
    assert data[0]["iata"] == expected
    assert {"iata", "name", "city", "country_code", "country_name", "flag", "lat", "lon"} <= set(data[0])


def test_airport_search_by_city_name(client):
    data = client.get("/api/travel/airports/search", params={"q": "Tokyo"}).json()
    codes = [a["iata"] for a in data]
    assert "HND" in codes and "NRT" in codes
    assert len(data) <= 12
    assert all(a["country_code"] == "JP" for a in data[:2])


def test_airport_search_empty_query():
    assert search_airports("") == []


def test_country_catalog_endpoint(client):
    data = client.get("/api/travel/countries/catalog").json()
    assert len(data) >= 240
    assert any(c["code"] == "FR" and c["iso_numeric"] == "250" for c in data)


# ---------------------------------------------------------------------------
# Flight CRUD
# ---------------------------------------------------------------------------
def test_create_flight_computes_distance_and_marks_countries(client):
    body = _log(client, "bud", "lhr", flight_date="2026-03-01", airline="Wizz Air")
    flight = body["flight"]
    assert flight["origin_iata"] == "BUD" and flight["destination_iata"] == "LHR"
    assert 1450 <= flight["distance_km"] <= 1500
    assert flight["total_distance_km"] == flight["distance_km"]
    assert flight["origin"]["country_code"] == "HU" and flight["destination"]["flag"] == "🇬🇧"

    countries = body["summary"]["countries"]
    assert countries["HU"]["status"] == "visited" and countries["HU"]["source"] == "auto_flight"
    assert countries["GB"]["status"] == "visited" and countries["GB"]["flight_count"] == 1


def test_round_trip_counts_two_legs_and_double_distance(client):
    body = _log(client, "BUD", "LHR", is_round_trip=True, flight_date="2026-03-01", return_date="2026-03-05")
    flight = body["flight"]
    assert flight["legs"] == 2
    assert flight["total_distance_km"] == pytest.approx(flight["distance_km"] * 2, abs=0.2)
    stats = body["summary"]["stats"]
    assert stats["total_flights"] == 2
    assert stats["total_entries"] == 1
    assert stats["total_distance_km"] == pytest.approx(flight["distance_km"] * 2, abs=0.2)


def test_create_flight_validation(client):
    assert client.post("/api/travel/flights", json={"origin_iata": "XXX", "destination_iata": "LHR"}).status_code == 400
    assert client.post("/api/travel/flights", json={"origin_iata": "BUD", "destination_iata": "BUD"}).status_code == 400
    res = client.post(
        "/api/travel/flights",
        json={"origin_iata": "BUD", "destination_iata": "LHR", "is_round_trip": True,
              "flight_date": "2026-03-05", "return_date": "2026-03-01"},
    )
    assert res.status_code == 400


def test_update_flight_resyncs_countries(client):
    flight_id = _log(client, "BUD", "FCO")["flight"]["id"]
    res = client.put(f"/api/travel/flights/{flight_id}", json={"origin_iata": "BUD", "destination_iata": "CDG"})
    assert res.status_code == 200
    body = res.json()
    assert body["flight"]["destination_iata"] == "CDG"
    countries = body["summary"]["countries"]
    assert "IT" not in countries  # orphaned auto country pruned
    assert countries["FR"]["status"] == "visited"
    assert client.put("/api/travel/flights/9999", json={"origin_iata": "BUD", "destination_iata": "CDG"}).status_code == 404


def test_delete_last_flight_removes_auto_countries_keeps_manual(client):
    client.put("/api/travel/countries/HU", json={"status": "lived"})
    flight_id = _log(client, "BUD", "LHR")["flight"]["id"]
    res = client.delete(f"/api/travel/flights/{flight_id}")
    assert res.status_code == 200
    countries = res.json()["summary"]["countries"]
    assert "GB" not in countries
    assert countries["HU"]["status"] == "lived" and countries["HU"]["source"] == "manual"
    assert client.delete(f"/api/travel/flights/{flight_id}").status_code == 404


def test_deleting_one_flight_keeps_countries_still_referenced(client):
    first = _log(client, "BUD", "LHR")["flight"]["id"]
    _log(client, "STN", "DUB")
    countries = client.delete(f"/api/travel/flights/{first}").json()["summary"]["countries"]
    assert "GB" in countries and "IE" in countries
    assert "HU" not in countries


# ---------------------------------------------------------------------------
# Auto-sync & manual override rules
# ---------------------------------------------------------------------------
def test_flight_never_downgrades_lived_and_preserves_manual(client):
    client.put("/api/travel/countries/HU", json={"status": "lived"})
    client.put("/api/travel/countries/GB", json={"status": "visited"})
    countries = _log(client, "BUD", "LHR")["summary"]["countries"]
    assert countries["HU"]["status"] == "lived" and countries["HU"]["source"] == "manual"
    assert countries["GB"]["status"] == "visited" and countries["GB"]["source"] == "manual"


def test_flight_upgrades_wishlist_to_visited(client):
    client.put("/api/travel/countries/JP", json={"status": "wishlist"})
    countries = _log(client, "BUD", "NRT")["summary"]["countries"]
    assert countries["JP"]["status"] == "visited" and countries["JP"]["source"] == "auto_flight"


def test_manual_country_toggles_and_clear(client):
    for status in ("visited", "lived", "wishlist"):
        res = client.put("/api/travel/countries/mc", json={"status": status})
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == status and body["source"] == "manual"
        assert body["summary"]["countries"]["MC"]["status"] == status

    res = client.put("/api/travel/countries/MC", json={"status": "none"})
    assert res.status_code == 200 and res.json()["status"] is None
    assert "MC" not in _summary(client)["countries"]

    client.put("/api/travel/countries/MC", json={"status": "visited"})
    assert client.put("/api/travel/countries/MC", json={"status": None}).json()["status"] is None
    assert client.put("/api/travel/countries/ZZ", json={"status": "visited"}).status_code == 400
    assert client.put("/api/travel/countries/MC", json={"status": "bogus"}).status_code == 400


def test_manually_cleared_country_with_flights_is_not_silently_readded(client):
    _log(client, "BUD", "LHR")
    client.put("/api/travel/countries/GB", json={"status": "none"})
    summary = _summary(client)
    gb = summary["countries"]["GB"]
    assert gb["status"] is None and gb["flight_count"] == 1  # UI can show "Via 1 flight"
    # A brand new flight to GB marks it again
    countries = _log(client, "BUD", "STN")["summary"]["countries"]
    assert countries["GB"]["status"] == "visited"


# ---------------------------------------------------------------------------
# Summary stats
# ---------------------------------------------------------------------------
def test_summary_stats_accuracy(client):
    _log(client, "BUD", "LHR", airline="Wizz Air", is_round_trip=True, flight_date="2026-01-10", return_date="2026-01-14")
    _log(client, "LHR", "BUD", airline="wizz air", flight_date="2026-02-01")
    _log(client, "BUD", "JFK", airline="LOT", flight_date="2026-05-01")
    client.put("/api/travel/countries/HU", json={"status": "lived"})
    client.put("/api/travel/countries/MC", json={"status": "visited"})
    client.put("/api/travel/countries/PE", json={"status": "wishlist"})
    client.put("/api/travel/countries/PR", json={"status": "visited"})  # territory, not UN

    data = _summary(client)
    stats = data["stats"]
    # HU (lived), GB, US, MC = 4 UN countries
    assert stats["visited_countries_count"] == 4
    assert stats["lived_count"] == 1
    assert stats["visited_only_count"] == 3
    assert stats["wishlist_count"] == 1
    assert stats["territories_count"] == 1
    assert stats["total_un_countries"] == 195
    assert stats["world_percentage"] == round(4 / 195 * 100, 1)

    continents = {c["name"]: c for c in stats["continents"]}
    assert len(continents) == 6
    assert continents["Europe"]["visited"] == 3
    assert continents["North America"]["visited"] == 1
    assert continents["South America"]["visited"] == 0
    assert continents["Europe"]["percentage"] == round(3 / continents["Europe"]["total"] * 100, 1)

    assert stats["total_flights"] == 4
    assert stats["total_entries"] == 3
    assert stats["unique_airports_count"] == 3
    assert stats["unique_routes_count"] == 2
    expected_km = round(sum(f["total_distance_km"] for f in data["flights"]), 1)
    assert stats["total_distance_km"] == pytest.approx(expected_km, abs=0.2)
    assert stats["total_distance_mi"] == pytest.approx(expected_km / 1.609344, abs=0.2)
    assert stats["earth_circumferences"] == round(stats["total_distance_km"] / 40075, 2)

    assert stats["top_airports"][0]["iata"] == "BUD" and stats["top_airports"][0]["legs"] == 4
    assert stats["top_routes"][0]["key"] == "BUD-LHR" and stats["top_routes"][0]["legs"] == 3
    assert stats["top_airlines"][0]["legs"] == 3 and stats["top_airlines"][0]["name"].lower() == "wizz air"
    assert stats["longest_flight"]["destination_iata"] == "JFK"

    # Routes aggregate repeated airport pairs regardless of direction
    route = next(r for r in data["routes"] if r["key"] == "BUD-LHR")
    assert route["flight_count"] == 2 and route["legs"] == 3
    assert route["label"] == "BUD ⇄ LHR"

    # Airports list is deduplicated with coordinates
    airports = {a["iata"]: a for a in data["airports"]}
    assert set(airports) == {"BUD", "LHR", "JFK"}
    assert airports["JFK"]["lat"] is not None

    # Flight log is newest first
    assert [f["destination_iata"] for f in data["flights"]] == ["JFK", "BUD", "LHR"]


def test_empty_summary(client):
    stats = _summary(client)["stats"]
    assert stats["visited_countries_count"] == 0
    assert stats["world_percentage"] == 0.0
    assert stats["longest_flight"] is None
    assert stats["top_airports"] == []


def test_dashboard_includes_travel_tab(client):
    html = client.get("/").text
    assert 'id="tabTravel"' in html and 'id="panelTravel"' in html
    assert "/static/travel_map.js" in html
    assert 'id="targetCategoryPills"' in html
    assert 'id="wishlistDealsBanner"' in html
    assert 'id="wishlistTargetsFlights"' in html


# ---------------------------------------------------------------------------
# Wishlist target category (Travel Map -> Targets & Deals)
# ---------------------------------------------------------------------------
def test_wishlist_country_auto_syncs_target_and_cleans_up(client):
    # Mark Spain (in COUNTRY_CATALOG) and Thailand (worldwide country outside COUNTRY_CATALOG)
    assert client.put("/api/travel/countries/ES", json={"status": "wishlist"}).status_code == 200
    assert client.put("/api/travel/countries/TH", json={"status": "wishlist"}).status_code == 200
    # Microstate with no commercial airports should still show in wishlist countries without crashing
    assert client.put("/api/travel/countries/MC", json={"status": "wishlist"}).status_code == 200

    targets = client.get("/api/targets?category=wishlist").json()
    by_code = {t["destination_code"]: t for t in targets}
    assert {"ES", "TH"} <= set(by_code)
    assert "MC" not in by_code
    assert by_code["ES"]["category"] == "wishlist" and by_code["ES"]["is_wishlist"] is True
    assert by_code["ES"]["direct_only"] is True and by_code["ES"]["max_price"] == 150.0
    assert by_code["TH"]["category"] == "wishlist" and by_code["TH"]["direct_only"] is False
    assert by_code["TH"]["max_price"] == 650.0
    assert len(by_code["TH"]["airports"]) >= 1

    # Logging a flight to Spain upgrades ES from wishlist -> visited and prunes the wishlist target
    _log(client, "BUD", "MAD")
    wl_targets = client.get("/api/targets?category=wishlist").json()
    assert [t["destination_code"] for t in wl_targets] == ["TH"]

    # Clearing TH removes its wishlist target too
    client.put("/api/travel/countries/TH", json={"status": "none"})
    assert client.get("/api/targets?category=wishlist").json() == []


def test_wishlist_preserves_custom_targets_and_syncs_delete(client):
    # User already created a custom target for Spain
    res = client.post(
        "/api/targets",
        json={"destination_code": "ES", "destination_name": "Spain", "max_price": 80.0, "min_nights": 2, "max_nights": 5},
    )
    assert res.status_code == 200
    assert res.json()["category"] == "custom"

    # Marking ES as wishlist keeps the custom target's max_price and category
    client.put("/api/travel/countries/ES", json={"status": "wishlist"})
    targets = {t["destination_code"]: t for t in client.get("/api/targets").json()}
    assert targets["ES"]["category"] == "custom"
    assert targets["ES"]["max_price"] == 80.0
    assert targets["ES"]["is_wishlist"] is True

    # Removing ES from wishlist never deletes the user's custom target
    client.put("/api/travel/countries/ES", json={"status": "none"})
    targets = {t["destination_code"]: t for t in client.get("/api/targets").json()}
    assert "ES" in targets and targets["ES"]["is_wishlist"] is False

    # Deleting an auto-synced wishlist target also clears wishlist status on the Travel Map
    client.put("/api/travel/countries/PT", json={"status": "wishlist"})
    pt_target = next(t for t in client.get("/api/targets").json() if t["destination_code"] == "PT")
    assert pt_target["category"] == "wishlist"
    del_res = client.delete(f"/api/targets/{pt_target['id']}")
    assert del_res.status_code == 200 and del_res.json()["removed_from_wishlist"] is True
    assert "PT" not in _summary(client)["countries"]
    assert all(t["destination_code"] != "PT" for t in client.get("/api/targets").json())


def test_wishlist_scan_and_deals_filtering(client):
    # Create a non-wishlist target (LON) + mark Portugal (PT) as wishlist
    client.post(
        "/api/targets",
        json={"destination_code": "LON", "destination_name": "London, United Kingdom", "max_price": 120.0},
    )
    client.put("/api/travel/countries/PT", json={"status": "wishlist"})

    # Scan ONLY wishlist targets
    scan_res = client.post("/api/targets/wishlist/scan")
    assert scan_res.status_code == 200
    scan_body = scan_res.json()
    assert scan_body["status"] == "completed"
    assert scan_body["routes_scanned"] == 1
    assert scan_body["deals_found"] > 0
    assert scan_body["wishlist_countries"] == ["PT"]

    # /api/targets/wishlist exposes countries, targets, and discovered wishlist deals
    wl = client.get("/api/targets/wishlist").json()
    assert len(wl["countries"]) == 1 and wl["countries"][0]["code"] == "PT"
    assert wl["countries"][0]["deals_count"] > 0
    assert wl["countries"][0]["cheapest_price"] is not None
    assert len(wl["deals"]) > 0
    assert all(d["destination_country_code"] == "PT" and d["is_wishlist"] is True for d in wl["deals"])

    # /api/deals?wishlist_only=true returns only wishlist-country flights
    wl_deals = client.get("/api/deals?wishlist_only=true").json()
    assert len(wl_deals) == len(wl["deals"])
    assert all(d["is_wishlist"] is True for d in wl_deals)

    # Now also mark GB as wishlist and scan LON — deals from custom city target LON appear in Wishlist too!
    client.put("/api/travel/countries/GB", json={"status": "wishlist"})
    lon_target = next(t for t in client.get("/api/targets").json() if t["destination_code"] == "LON")
    assert lon_target["is_wishlist"] is True
    client.post(f"/api/targets/{lon_target['id']}/scan")
    wl_deals_after = client.get("/api/deals?wishlist_only=true").json()
    countries_in_deals = {d["destination_country_code"] for d in wl_deals_after}
    assert {"PT", "GB"} <= countries_in_deals


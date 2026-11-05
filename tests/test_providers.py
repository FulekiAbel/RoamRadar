"""Unit tests for RoamRadar flight discovery and verification providers."""

import asyncio
from datetime import date
import pytest
import httpx

from roamradar.core.models import FlightDeal, SearchTarget
from roamradar.providers.mock import MockFlightProvider
from roamradar.providers.travelpayouts import TravelpayoutsDataApiProvider, generate_month_range
from roamradar.providers.serpapi import SerpApiGoogleFlightsProvider


def test_generate_month_range():
    months = generate_month_range("2026-11", "2027-02")
    assert months == ["2026-11", "2026-12", "2027-01", "2027-02"]

    single = generate_month_range("2026-11", "2026-11")
    assert single == ["2026-11"]

    inverted = generate_month_range("2027-01", "2026-11")
    assert inverted == ["2027-01"]


def test_mock_provider_discovery():
    async def _run():
        provider = MockFlightProvider(seed=123)
        target = SearchTarget(
            destination_code="LON",
            destination_name="London",
            max_price=60.0,
            min_nights=2,
            max_nights=5,
        )

        deals = await provider.discover_deals(
            origin="BUD",
            target=target,
            from_month="2026-12",
            to_month="2026-12",
        )

        assert len(deals) > 0
        for deal in deals:
            assert deal.origin == "BUD"
            assert deal.destination == "LON"
            assert deal.price <= 60.0
            assert 2 <= deal.duration_nights <= 5
            assert deal.is_verified is False

    asyncio.run(_run())


def test_mock_provider_verification():
    async def _run():
        provider = MockFlightProvider()
        candidate = FlightDeal(
            origin="BUD",
            destination="FCO",
            departure_date=date(2026, 12, 10),
            return_date=date(2026, 12, 14),
            airline="Ryanair",
            flight_number="FR 4371",
            price=45.0,
        )

        verified = await provider.verify_deal(candidate)
        assert verified.is_verified is True
        assert verified.price == 45.0
        assert "google.com" in (verified.booking_url or "")

    asyncio.run(_run())


def test_travelpayouts_missing_token():
    async def _run():
        provider = TravelpayoutsDataApiProvider(token="")
        target = SearchTarget(
            destination_code="LON",
            destination_name="London",
            max_price=80.0,
        )
        deals = await provider.discover_deals("BUD", target, "2026-12", "2026-12")
        assert deals == []

    asyncio.run(_run())


def test_travelpayouts_request_and_parsing():
    async def _run():
        recorded_requests = []

        def mock_handler(request: httpx.Request) -> httpx.Response:
            recorded_requests.append(request)
            json_body = {
                "success": True,
                "data": [
                    {
                        "origin": "BUD",
                        "destination": "LON",
                        "departure_at": "2026-12-05T06:15:00Z",
                        "return_at": "2026-12-09T20:30:00Z",  # 4 nights
                        "price": 54.0,
                        "airline": "W6",
                        "flight_number": "2201",
                        "link": "/search/BUD0512LON09121",
                    },
                    {
                        "origin": "BUD",
                        "destination": "LON",
                        "departure_at": "2026-12-05T06:15:00Z",
                        "return_at": "2026-12-06T20:30:00Z",  # 1 night (should be filtered out by min_nights=2)
                        "price": 40.0,
                        "airline": "W6",
                        "flight_number": "2203",
                        "link": "/search/BUD0512LON06121",
                    },
                    {
                        "origin": "BUD",
                        "destination": "LON",
                        "departure_at": "2026-12-10T06:15:00Z",
                        "return_at": "2026-12-14T20:30:00Z",  # 4 nights, but price > max_price
                        "price": 120.0,
                        "airline": "BA",
                        "flight_number": "865",
                        "link": "/search/BUD1012LON14121",
                    },
                ],
                "currency": "eur",
            }
            return httpx.Response(200, json=json_body)

        transport = httpx.MockTransport(mock_handler)
        async with httpx.AsyncClient(transport=transport) as client:
            provider = TravelpayoutsDataApiProvider(token="test_token_xyz", client=client)
            target = SearchTarget(
                destination_code="LON",
                destination_name="London",
                max_price=80.0,
                min_nights=2,
                max_nights=7,
            )
            deals = await provider.discover_deals("BUD", target, "2026-12", "2026-12")

        assert len(recorded_requests) == 1
        req = recorded_requests[0]
        assert req.url.path == "/aviasales/v3/prices_for_dates"
        assert "origin=BUD" in str(req.url)
        assert "destination=LON" in str(req.url)
        assert "token=test_token_xyz" in str(req.url)
        assert req.headers["x-access-token"] == "test_token_xyz"

        # Only the first flight qualifies (price 54 <= 80 and nights 4 in [2, 7])
        assert len(deals) == 1
        deal = deals[0]
        assert deal.origin == "BUD"
        assert deal.destination == "LON"
        assert deal.price == 54.0
        assert deal.duration_nights == 4
        assert deal.airline == "W6"
        assert deal.flight_number == "2201"
        assert deal.booking_url == "https://www.aviasales.com/search/BUD0512LON09121"

    asyncio.run(_run())


def test_travelpayouts_handles_rate_limit():
    async def _run():
        def mock_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(429, text="Too Many Requests")

        transport = httpx.MockTransport(mock_handler)
        async with httpx.AsyncClient(transport=transport) as client:
            provider = TravelpayoutsDataApiProvider(token="test_token", client=client)
            target = SearchTarget(destination_code="LON", destination_name="London", max_price=100.0)
            deals = await provider.discover_deals("BUD", target, "2026-12", "2027-01")

        assert deals == []

    asyncio.run(_run())


def test_serpapi_missing_key():
    async def _run():
        provider = SerpApiGoogleFlightsProvider(api_key="")
        deal = FlightDeal(
            origin="BUD",
            destination="LON",
            departure_date=date(2026, 12, 1),
            return_date=date(2026, 12, 5),
            airline="Wizz Air",
            price=50.0,
        )
        res = await provider.verify_deal(deal)
        assert res.is_verified is False

    asyncio.run(_run())


def test_serpapi_request_and_verification():
    async def _run():
        recorded_requests = []

        def mock_handler(request: httpx.Request) -> httpx.Response:
            recorded_requests.append(request)
            json_body = {
                "search_metadata": {
                    "google_flights_url": "https://www.google.com/travel/flights?q=test"
                },
                "best_flights": [
                    {
                        "flights": [
                            {
                                "departure_airport": {"id": "BUD"},
                                "arrival_airport": {"id": "LTN"},
                                "airline": "Wizz Air",
                                "flight_number": "W6 2201",
                            }
                        ],
                        "price": 48.0,
                    }
                ],
            }
            return httpx.Response(200, json=json_body)

        transport = httpx.MockTransport(mock_handler)
        async with httpx.AsyncClient(transport=transport) as client:
            provider = SerpApiGoogleFlightsProvider(api_key="serp_key_123", client=client)
            candidate = FlightDeal(
                origin="BUD",
                destination="LON",
                departure_date=date(2026, 12, 5),
                return_date=date(2026, 12, 9),
                airline="Wizz Air",
                price=54.0,
            )
            verified = await provider.verify_deal(candidate)

        assert len(recorded_requests) == 1
        req = recorded_requests[0]
        assert req.url.path == "/search.json"
        assert "engine=google_flights" in str(req.url)
        assert "type=1" in str(req.url)
        assert "departure_id=BUD" in str(req.url)
        assert "arrival_id=LON" in str(req.url)
        assert "outbound_date=2026-12-05" in str(req.url)
        assert "return_date=2026-12-09" in str(req.url)
        assert "api_key=serp_key_123" in str(req.url)

        assert verified.is_verified is True
        assert verified.price == 48.0
        assert verified.airline == "Wizz Air"
        assert verified.flight_number == "W6 2201"
        assert verified.booking_url == "https://www.google.com/travel/flights?q=test"

    asyncio.run(_run())

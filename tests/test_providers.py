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
        assert deal.destination_airport == "LON"
        assert deal.price == 54.0
        assert deal.duration_nights == 4
        assert deal.airline == "Wizz Air"
        assert deal.flight_number == "W6 2201"
        assert deal.source == "travelpayouts"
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
        # Metro code LON must be expanded into concrete Google Flights airport codes
        assert "arrival_id=STN%2CLTN%2CLGW%2CLHR%2CLCY" in str(req.url)
        assert "stops=1" in str(req.url)
        assert "outbound_date=2026-12-05" in str(req.url)
        assert "return_date=2026-12-09" in str(req.url)
        assert "api_key=serp_key_123" in str(req.url)

        assert verified.is_verified is True
        assert verified.price == 48.0
        assert verified.airline == "Wizz Air"
        assert verified.flight_number == "W6 2201"
        assert verified.destination_airport == "LTN"
        assert verified.source == "google_flights"
        assert verified.booking_url == "https://www.google.com/travel/flights?q=test"

    asyncio.run(_run())


def test_serpapi_uses_exact_destination_airport():
    async def _run():
        recorded_requests = []

        def mock_handler(request: httpx.Request) -> httpx.Response:
            recorded_requests.append(request)
            return httpx.Response(
                200,
                json={
                    "best_flights": [
                        {
                            "flights": [
                                {
                                    "departure_airport": {"id": "BUD", "time": "2027-02-20 18:50"},
                                    "arrival_airport": {"id": "CRL"},
                                    "airline": "Ryanair",
                                    "flight_number": "FR 54",
                                }
                            ],
                            "price": 44.0,
                        }
                    ]
                },
            )

        transport = httpx.MockTransport(mock_handler)
        async with httpx.AsyncClient(transport=transport) as client:
            provider = SerpApiGoogleFlightsProvider(api_key="serp_key_123", client=client)
            candidate = FlightDeal(
                origin="BUD",
                destination="BRU",
                destination_airport="CRL",
                departure_date=date(2027, 2, 20),
                return_date=date(2027, 2, 27),
                airline="Ryanair",
                price=42.0,
            )
            verified = await provider.verify_deal(candidate)

        assert len(recorded_requests) == 1
        assert "arrival_id=CRL" in str(recorded_requests[0].url)
        assert verified.is_verified is True
        assert verified.destination_airport == "CRL"
        assert verified.price == 44.0

    asyncio.run(_run())


def test_travelpayouts_filters_stale_cache_and_extracts_airport():
    from datetime import timedelta

    async def _run():
        today = date.today()
        fresh_str = today.strftime("%d%m%Y")
        stale_str = (today - timedelta(days=5)).strftime("%d%m%Y")

        def mock_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "origin": "BUD",
                            "origin_airport": "BUD",
                            "destination": "BRU",
                            "destination_airport": "CRL",
                            "departure_at": "2027-02-10T06:15:00+01:00",
                            "return_at": "2027-02-14T09:00:00+01:00",
                            "price": 45.0,
                            "airline": "W6",
                            "flight_number": "2281",
                            "transfers": 0,
                            "return_transfers": 0,
                            "gate": "Kupi.com",
                            "link": f"/search/BUD1002BRU14021?search_date={fresh_str}",
                        },
                        {
                            "origin": "BUD",
                            "origin_airport": "BUD",
                            "destination": "BRU",
                            "destination_airport": "CRL",
                            "departure_at": "2027-02-15T06:15:00+01:00",
                            "return_at": "2027-02-18T09:00:00+01:00",
                            "price": 29.0,
                            "airline": "W6",
                            "flight_number": "2281",
                            "transfers": 0,
                            "return_transfers": 0,
                            "gate": "OldOTA",
                            "link": f"/search/BUD1502BRU18021?search_date={stale_str}",
                        },
                    ]
                },
            )

        transport = httpx.MockTransport(mock_handler)
        async with httpx.AsyncClient(transport=transport) as client:
            provider = TravelpayoutsDataApiProvider(
                token="tok", client=client, max_cache_age_days=2
            )
            target = SearchTarget(destination_code="BRU", destination_name="Brussels", max_price=65.0)
            deals = await provider.discover_deals("BUD", target, "2027-02", "2027-02")

        assert len(deals) == 1
        assert deals[0].destination == "BRU"
        assert deals[0].destination_airport == "CRL"
        assert deals[0].airline == "Wizz Air"
        assert deals[0].source_gate == "Kupi.com"
        assert "Flights%20to%20CRL%20from%20BUD" in deals[0].google_flights_url

    asyncio.run(_run())


def test_ryanair_direct_provider_and_composite_priority():
    from roamradar.providers.composite import CompositeDiscoveryProvider
    from roamradar.providers.ryanair import RyanairDirectProvider

    async def _run():
        def ryanair_handler(request: httpx.Request) -> httpx.Response:
            if "arrivalAirportIataCode=CRL" not in str(request.url):
                return httpx.Response(200, json={"fares": []})
            return httpx.Response(
                200,
                json={
                    "fares": [
                        {
                            "outbound": {
                                "departureAirport": {"iataCode": "BUD"},
                                "arrivalAirport": {"iataCode": "CRL"},
                                "departureDate": "2027-02-20T18:50:00",
                                "flightNumber": "FR54",
                                "price": {"value": 20.99, "currencyCode": "EUR"},
                                "priceUpdated": 1797504955000,
                            },
                            "inbound": {
                                "departureAirport": {"iataCode": "CRL"},
                                "arrivalAirport": {"iataCode": "BUD"},
                                "departureDate": "2027-02-24T21:20:00",
                                "price": {"value": 18.99, "currencyCode": "EUR"},
                            },
                            "summary": {
                                "price": {"value": 39.98, "currencyCode": "EUR"}
                            },
                        }
                    ]
                },
            )

        def tp_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "origin": "BUD",
                            "origin_airport": "BUD",
                            "destination": "BRU",
                            "destination_airport": "CRL",
                            "departure_at": "2027-02-20T18:50:00+01:00",
                            "return_at": "2027-02-24T21:20:00+01:00",
                            "price": 31.0,  # Cheaper stale OTA cache for same Ryanair flight
                            "airline": "FR",
                            "flight_number": "54",
                            "transfers": 0,
                            "return_transfers": 0,
                            "link": "/search/BUD2002BRU24021",
                        }
                    ]
                },
            )

        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(ryanair_handler)) as r_client,
            httpx.AsyncClient(transport=httpx.MockTransport(tp_handler)) as t_client,
        ):
            ryanair = RyanairDirectProvider(client=r_client)
            tp = TravelpayoutsDataApiProvider(token="tok", client=t_client)
            composite = CompositeDiscoveryProvider([tp, ryanair])
            target = SearchTarget(destination_code="BRU", destination_name="Brussels", max_price=65.0)
            deals = await composite.discover_deals("BUD", target, "2027-02", "2027-02")

        assert len(deals) == 1
        d = deals[0]
        assert d.source == "ryanair_direct"
        assert d.is_verified is True
        assert d.price == 39.98
        assert d.destination_airport == "CRL"
        assert d.outbound_departure_time == "18:50"
        assert "ryanair.com" in (d.booking_url or "")

    asyncio.run(_run())


def test_country_target_expands_top_3_cities_in_providers():
    from roamradar.providers.ryanair import RyanairDirectProvider

    async def _run():
        ryanair_airports_queried = set()
        tp_destinations_queried = set()

        def ryanair_handler(request: httpx.Request) -> httpx.Response:
            ap = request.url.params.get("arrivalAirportIataCode")
            ryanair_airports_queried.add(ap)
            if ap == "AGP":
                return httpx.Response(
                    200,
                    json={
                        "fares": [
                            {
                                "outbound": {
                                    "departureAirport": {"iataCode": "BUD"},
                                    "arrivalAirport": {"iataCode": "AGP"},
                                    "departureDate": "2027-02-10T10:00:00",
                                    "flightNumber": "FR100",
                                    "price": {"value": 24.0, "currencyCode": "EUR"},
                                },
                                "inbound": {
                                    "departureAirport": {"iataCode": "AGP"},
                                    "arrivalAirport": {"iataCode": "BUD"},
                                    "departureDate": "2027-02-14T14:00:00",
                                    "price": {"value": 25.0, "currencyCode": "EUR"},
                                },
                                "summary": {"price": {"value": 49.0, "currencyCode": "EUR"}},
                            }
                        ]
                    },
                )
            return httpx.Response(200, json={"fares": []})

        def tp_handler(request: httpx.Request) -> httpx.Response:
            dest = request.url.params.get("destination")
            tp_destinations_queried.add(dest)
            return httpx.Response(200, json={"data": []})

        spain_target = SearchTarget(
            destination_code="ES",
            destination_name="Spain",
            max_price=70.0,
            min_nights=2,
            max_nights=7,
        )

        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(ryanair_handler)) as r_client,
            httpx.AsyncClient(transport=httpx.MockTransport(tp_handler)) as t_client,
        ):
            r_deals = await RyanairDirectProvider(client=r_client).discover_deals(
                "BUD", spain_target, "2027-02", "2027-02"
            )
            await TravelpayoutsDataApiProvider(token="tok", client=t_client).discover_deals(
                "BUD", spain_target, "2027-02", "2027-02"
            )

        # Spain expands to Madrid (MAD), Barcelona (BCN/GRO/REU), and Malaga (AGP)
        assert {"MAD", "BCN", "AGP"}.issubset(ryanair_airports_queried)
        assert tp_destinations_queried == {"MAD", "BCN", "AGP"}
        assert len(r_deals) == 1
        assert r_deals[0].destination == "ES"
        assert r_deals[0].destination_airport == "AGP"
        assert r_deals[0].price == 49.0

    asyncio.run(_run())


def test_serpapi_account_quota_lookup():
    async def _run():
        def mock_handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/account.json"
            return httpx.Response(
                200,
                json={
                    "plan_name": "Free Plan",
                    "searches_per_month": 250,
                    "this_month_usage": 12,
                    "total_searches_left": 238,
                    "this_hour_searches": 2,
                    "account_rate_limit_per_hour": 250,
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)) as client:
            provider = SerpApiGoogleFlightsProvider(api_key="test_key", client=client)
            quota = await provider.get_account_quota()

        assert quota is not None
        assert quota["plan_name"] == "Free Plan"
        assert quota["monthly_limit"] == 250
        assert quota["used_this_month"] == 12
        assert quota["remaining"] == 238

    asyncio.run(_run())


def test_ryanair_daily_calendar_pairing_finds_multiple_trips():
    from roamradar.providers.ryanair import RyanairDirectProvider

    async def _run():
        def mock_handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if "/oneWayFares/BUD/VLC/cheapestPerDay" in path:
                return httpx.Response(
                    200,
                    json={
                        "outbound": {
                            "fares": [
                                {"day": "2027-02-05", "departureDate": "2027-02-05T17:40:00", "price": {"value": 20.0, "currencyCode": "EUR"}, "soldOut": False, "unavailable": False},
                                {"day": "2027-02-12", "departureDate": "2027-02-12T17:40:00", "price": {"value": 22.0, "currencyCode": "EUR"}, "soldOut": False, "unavailable": False},
                            ]
                        }
                    },
                )
            if "/oneWayFares/VLC/BUD/cheapestPerDay" in path:
                return httpx.Response(
                    200,
                    json={
                        "outbound": {
                            "fares": [
                                {"day": "2027-02-07", "departureDate": "2027-02-07T21:00:00", "price": {"value": 19.0, "currencyCode": "EUR"}, "soldOut": False, "unavailable": False},
                                {"day": "2027-02-08", "departureDate": "2027-02-08T21:00:00", "price": {"value": 18.0, "currencyCode": "EUR"}, "soldOut": False, "unavailable": False},
                                {"day": "2027-02-15", "departureDate": "2027-02-15T21:00:00", "price": {"value": 21.0, "currencyCode": "EUR"}, "soldOut": False, "unavailable": False},
                            ]
                        }
                    },
                )
            return httpx.Response(404)

        async with httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)) as client:
            provider = RyanairDirectProvider(client=client)
            target = SearchTarget(
                destination_code="VLC",
                destination_name="Valencia, Spain",
                max_price=50.0,
                min_nights=2,
                max_nights=4,
            )
            deals = await provider.discover_deals("BUD", target, "2027-02", "2027-02")

        # Should find all 3 valid paired round-trips (Feb 5->7 €39, Feb 5->8 €38, Feb 12->15 €43)
        assert len(deals) == 3
        assert deals[0].price == 38.0
        assert deals[0].departure_date == date(2027, 2, 5)
        assert deals[0].return_date == date(2027, 2, 8)
        assert deals[0].outbound_departure_time == "17:40"
        assert deals[0].return_departure_time == "21:00"
        assert deals[0].is_verified is True
        assert deals[0].source == "ryanair_direct"

    asyncio.run(_run())


def test_ryanair_computes_unfiltered_monthly_median_baseline():
    from roamradar.providers.ryanair import RyanairDirectProvider

    async def _run():
        def mock_handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if "/oneWayFares/BUD/STN/cheapestPerDay" in path:
                return httpx.Response(
                    200,
                    json={
                        "outbound": {
                            "fares": [
                                {"day": "2027-02-01", "departureDate": "2027-02-01T08:00:00", "price": {"value": 20.0, "currencyCode": "EUR"}, "soldOut": False, "unavailable": False},
                                {"day": "2027-02-02", "departureDate": "2027-02-02T08:00:00", "price": {"value": 45.0, "currencyCode": "EUR"}, "soldOut": False, "unavailable": False},
                                {"day": "2027-02-03", "departureDate": "2027-02-03T08:00:00", "price": {"value": 60.0, "currencyCode": "EUR"}, "soldOut": False, "unavailable": False},
                            ]
                        }
                    },
                )
            if "/oneWayFares/STN/BUD/cheapestPerDay" in path:
                return httpx.Response(
                    200,
                    json={
                        "outbound": {
                            "fares": [
                                {"day": "2027-02-03", "departureDate": "2027-02-03T18:00:00", "price": {"value": 20.0, "currencyCode": "EUR"}, "soldOut": False, "unavailable": False},
                                {"day": "2027-02-04", "departureDate": "2027-02-04T18:00:00", "price": {"value": 45.0, "currencyCode": "EUR"}, "soldOut": False, "unavailable": False},
                                {"day": "2027-02-05", "departureDate": "2027-02-05T18:00:00", "price": {"value": 60.0, "currencyCode": "EUR"}, "soldOut": False, "unavailable": False},
                            ]
                        }
                    },
                )
            return httpx.Response(404)

        async with httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)) as client:
            provider = RyanairDirectProvider(client=client)
            # Even with max_price=45 (which only keeps the €40 trip), median must reflect ALL pairings!
            target = SearchTarget(destination_code="STN", destination_name="London Stansted", max_price=45.0, min_nights=2, max_nights=3)
            deals = await provider.discover_deals("BUD", target, "2027-02", "2027-02")
            baselines = provider.consume_monthly_baselines()

        assert len(deals) == 1
        assert deals[0].price == 40.0
        assert len(baselines) == 1
        assert baselines[0]["month"] == "2027-02"
        # Unfiltered pairings include €40, €65, €90, €105, €120 -> median is much higher than €45 max_price!
        assert baselines[0]["median_price"] > 60.0
        assert baselines[0]["sample_count"] >= 5

    asyncio.run(_run())


def test_ryanair_multi_passenger_uses_exact_seat_bucket_pricing():
    from roamradar.providers.ryanair import RyanairDirectProvider

    async def _run():
        def mock_handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if "/oneWayFares/BUD/STN/cheapestPerDay" in path:
                return httpx.Response(
                    200,
                    json={
                        "outbound": {
                            "fares": [
                                {"day": "2027-01-15", "departureDate": "2027-01-15T21:30:00", "price": {"value": 17.49, "currencyCode": "EUR"}, "soldOut": False, "unavailable": False}
                            ]
                        }
                    },
                )
            if "/oneWayFares/STN/BUD/cheapestPerDay" in path:
                return httpx.Response(
                    200,
                    json={
                        "outbound": {
                            "fares": [
                                {"day": "2027-01-17", "departureDate": "2027-01-17T06:25:00", "price": {"value": 17.49, "currencyCode": "EUR"}, "soldOut": False, "unavailable": False}
                            ]
                        }
                    },
                )
            if path.endswith("/roundTripFares"):
                # Must pass adultPaxCount=4 and return real 4-seat bucket price (€183.44 total = €45.86/pp, NOT €34.98!)
                assert request.url.params.get("adultPaxCount") == "4"
                return httpx.Response(
                    200,
                    json={
                        "fares": [
                            {
                                "outbound": {
                                    "departureAirport": {"iataCode": "BUD"},
                                    "arrivalAirport": {"iataCode": "STN"},
                                    "departureDate": "2027-01-15T21:30:00",
                                    "flightNumber": "FR3718",
                                    "price": {"value": 91.72, "currencyCode": "EUR"},
                                },
                                "inbound": {
                                    "departureAirport": {"iataCode": "STN"},
                                    "arrivalAirport": {"iataCode": "BUD"},
                                    "departureDate": "2027-01-17T06:25:00",
                                    "price": {"value": 91.72, "currencyCode": "EUR"},
                                },
                                "summary": {"price": {"value": 183.44, "currencyCode": "EUR"}},
                            }
                        ]
                    },
                )
            return httpx.Response(404)

        async with httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)) as client:
            provider = RyanairDirectProvider(client=client)
            target = SearchTarget(
                destination_code="STN",
                destination_name="London Stansted",
                max_price=60.0,
                adults=4,
                min_nights=2,
                max_nights=4,
            )
            deals = await provider.discover_deals("BUD", target, "2027-01", "2027-01")

        assert len(deals) == 1
        assert deals[0].adults == 4
        assert deals[0].price == 45.86
        assert "adults=4" in (deals[0].booking_url or "")

    asyncio.run(_run())


def test_serpapi_google_flights_calendar_discovery():
    async def _run():
        def mock_handler(request: httpx.Request) -> httpx.Response:
            assert request.url.params.get("engine") == "google_flights_calendar"
            assert request.url.params.get("departure_id") == "BUD"
            assert request.url.params.get("arrival_id") == "STN,LTN,LGW,LHR,LCY"
            return httpx.Response(
                200,
                json={
                    "prices": [
                        {"outbound_date": "2027-02-05", "return_date": "2027-02-09", "price": 44, "low_price": True},
                        {"outbound_date": "2027-02-12", "return_date": "2027-02-16", "price": 95, "low_price": False},
                    ]
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)) as client:
            provider = SerpApiGoogleFlightsProvider(api_key="test_key", client=client)
            target = SearchTarget(destination_code="LON", destination_name="London", max_price=70.0)
            deals = await provider.discover_calendar_deals("BUD", target, trip_days=4)

        assert len(deals) == 1
        assert deals[0].price == 44.0
        assert deals[0].source == "google_flights"
        assert deals[0].is_verified is True

    asyncio.run(_run())

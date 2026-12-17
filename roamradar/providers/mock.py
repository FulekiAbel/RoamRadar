"""Mock flight discovery and verification provider for local development and offline testing."""

from datetime import date, datetime, timedelta, timezone
from typing import List
import random

from roamradar.core.airports import get_airports_for_target
from roamradar.core.models import FlightDeal, SearchTarget
from roamradar.providers.base import FlightDiscoveryProvider, FlightVerificationProvider
from roamradar.providers.travelpayouts import generate_month_range


# Pre-configured synthetic flight catalog from Budapest (BUD)
SYNTHETIC_ROUTES = {
    "LON": {
        "airline": "Wizz Air",
        "airport": "LTN",
        "flight_prefix": "W6 22",
        "base_prices": [38.0, 49.0, 55.0, 72.0, 89.0, 135.0, 180.0],
    },
    "FCO": {
        "airline": "Ryanair",
        "airport": "FCO",
        "flight_prefix": "FR 43",
        "base_prices": [42.0, 52.0, 64.0, 79.0, 95.0, 125.0],
    },
    "PAR": {
        "airline": "Ryanair",
        "airport": "BVA",
        "flight_prefix": "FR 83",
        "base_prices": [45.0, 59.0, 75.0, 89.0, 110.0, 160.0],
    },
    "BRU": {
        "airline": "Wizz Air",
        "airport": "CRL",
        "flight_prefix": "W6 22",
        "base_prices": [35.0, 48.0, 58.0, 74.0, 92.0, 115.0],
    },
}

DEFAULT_FALLBACK_ROUTE = {
    "airline": "Eurowings",
    "airport": None,
    "flight_prefix": "EW 77",
    "base_prices": [49.0, 65.0, 85.0, 120.0],
}


class MockFlightProvider(FlightDiscoveryProvider, FlightVerificationProvider):
    """Provides synthetic flight data for development, testing, and offline modes."""

    def __init__(self, seed: int = 42):
        self.seed = seed

    async def discover_deals(
        self,
        origin: str,
        target: SearchTarget,
        from_month: str,
        to_month: str,
    ) -> List[FlightDeal]:
        """Generate deterministic, realistic synthetic flight deals for target destination."""
        months = generate_month_range(from_month, to_month)
        deals: List[FlightDeal] = []

        route_info = SYNTHETIC_ROUTES.get(
            target.destination_code.upper(), DEFAULT_FALLBACK_ROUTE
        )
        dest_airport = route_info["airport"] or get_airports_for_target(target.destination_code)[0]

        rng = random.Random(f"{self.seed}-{origin}-{target.destination_code}-{from_month}")

        for month in months:
            year, m = map(int, month.split("-"))
            for day in [4, 8, 12, 16, 20, 24]:
                try:
                    dep_date = date(year, m, day)
                except ValueError:
                    continue

                for dur in [2, 3, 4, 5, 8]:
                    ret_date = dep_date + timedelta(days=dur)
                    price_choice = rng.choice(route_info["base_prices"])
                    flight_num = f"{route_info['flight_prefix']}{rng.randint(10, 99)}"

                    deal = FlightDeal(
                        origin=origin.upper(),
                        destination=target.destination_code.upper(),
                        origin_airport=origin.upper(),
                        destination_airport=dest_airport,
                        departure_date=dep_date,
                        return_date=ret_date,
                        outbound_departure_time="06:30",
                        return_departure_time="20:45",
                        airline=route_info["airline"],
                        flight_number=flight_num,
                        transfers=0,
                        return_transfers=0,
                        price=price_choice,
                        currency="EUR",
                        booking_url=f"https://www.aviasales.com/search/{origin.upper()}{dep_date.strftime('%d%m')}{dest_airport}{ret_date.strftime('%d%m')}1",
                        is_verified=False,
                        source="mock",
                        source_gate="Mock Demo",
                        price_updated_at=datetime.now(timezone.utc),
                    )

                    if target.matches(deal):
                        deals.append(deal)

        return deals

    async def verify_deal(self, deal: FlightDeal) -> FlightDeal:
        """Simulate verification of exact dates with Google Flights."""
        return FlightDeal(
            origin=deal.origin,
            destination=deal.destination,
            origin_airport=deal.origin_airport,
            destination_airport=deal.destination_airport,
            departure_date=deal.departure_date,
            return_date=deal.return_date,
            outbound_departure_time=deal.outbound_departure_time,
            return_departure_time=deal.return_departure_time,
            airline=deal.airline,
            flight_number=deal.flight_number,
            transfers=deal.transfers,
            return_transfers=deal.return_transfers,
            price=deal.price,
            currency=deal.currency,
            booking_url=deal.booking_url or deal.google_flights_url,
            is_verified=True,
            source="google_flights",
            source_gate="Google Flights (Mock)",
            price_updated_at=datetime.now(timezone.utc),
            status="verified",
            previous_price=deal.price,
            lowest_price=deal.lowest_price,
            discovered_at=deal.discovered_at,
        )

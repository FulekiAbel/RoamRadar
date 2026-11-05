"""Mock flight discovery and verification provider for local development and offline testing."""

from datetime import date, timedelta
from typing import List
import random

from roamradar.core.models import FlightDeal, SearchTarget
from roamradar.providers.base import FlightDiscoveryProvider, FlightVerificationProvider
from roamradar.providers.travelpayouts import generate_month_range


# Pre-configured synthetic flight catalog from Budapest (BUD)
SYNTHETIC_ROUTES = {
    "LON": {
        "airline": "Wizz Air",
        "flight_prefix": "W6 22",
        "base_prices": [38.0, 49.0, 55.0, 72.0, 89.0, 135.0, 180.0],
    },
    "FCO": {
        "airline": "Ryanair",
        "flight_prefix": "FR 43",
        "base_prices": [42.0, 52.0, 64.0, 79.0, 95.0, 125.0],
    },
    "PAR": {
        "airline": "Ryanair",
        "flight_prefix": "FR 83",
        "base_prices": [45.0, 59.0, 75.0, 89.0, 110.0, 160.0],
    },
    "BRU": {
        "airline": "Wizz Air",
        "flight_prefix": "W6 22",
        "base_prices": [35.0, 48.0, 58.0, 74.0, 92.0, 115.0],
    },
}

DEFAULT_FALLBACK_ROUTE = {
    "airline": "EuroWings",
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

        rng = random.Random(f"{self.seed}-{origin}-{target.destination_code}-{from_month}")

        for month in months:
            year, m = map(int, month.split("-"))
            # Generate candidate departures on days 4, 8, 12, 16, 20, 24
            for day in [4, 8, 12, 16, 20, 24]:
                try:
                    dep_date = date(year, m, day)
                except ValueError:
                    continue

                # Generate candidates with various durations (e.g. 2, 3, 4, 5, 8 nights)
                # Durations include some within target [min_nights, max_nights] and some outside
                for dur in [2, 3, 4, 5, 8]:
                    ret_date = dep_date + timedelta(days=dur)
                    price_choice = rng.choice(route_info["base_prices"])
                    flight_num = f"{route_info['flight_prefix']}{rng.randint(10, 99)}"

                    deal = FlightDeal(
                        origin=origin.upper(),
                        destination=target.destination_code.upper(),
                        departure_date=dep_date,
                        return_date=ret_date,
                        airline=route_info["airline"],
                        flight_number=flight_num,
                        price=price_choice,
                        currency="EUR",
                        booking_url=f"https://www.aviasales.com/search/{origin.upper()}{dep_date.strftime('%d%m')}{target.destination_code.upper()}{ret_date.strftime('%d%m')}1",
                        is_verified=False,
                    )

                    # Only return deals matching target destination, nights, and max_price
                    if target.matches(deal):
                        deals.append(deal)

        return deals

    async def verify_deal(self, deal: FlightDeal) -> FlightDeal:
        """Simulate verification of exact dates with Google Flights."""
        # Confirm live deal verification
        return FlightDeal(
            origin=deal.origin,
            destination=deal.destination,
            departure_date=deal.departure_date,
            return_date=deal.return_date,
            airline=deal.airline,
            flight_number=deal.flight_number,
            price=deal.price,
            currency=deal.currency,
            booking_url=deal.booking_url
            or f"https://www.google.com/travel/flights?q=Flights%20to%20{deal.destination}%20from%20{deal.origin}",
            is_verified=True,
            discovered_at=deal.discovered_at,
        )


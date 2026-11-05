"""SerpApi Google Flights verification provider."""

import logging
from typing import Optional
import httpx

from roamradar.config import settings
from roamradar.core.models import FlightDeal
from roamradar.providers.base import FlightVerificationProvider

logger = logging.getLogger(__name__)


class SerpApiGoogleFlightsProvider(FlightVerificationProvider):
    """Verifies candidate flight deals with Google Flights live fares via SerpApi."""

    BASE_URL = "https://serpapi.com/search.json"

    def __init__(
        self,
        api_key: Optional[str] = None,
        client: Optional[httpx.AsyncClient] = None,
    ):
        self.api_key = settings.SERPAPI_API_KEY if api_key is None else api_key
        self._client = client

    async def verify_deal(self, deal: FlightDeal) -> FlightDeal:
        """Verify the candidate deal on exact departure and return dates via SerpApi.

        Args:
            deal: FlightDeal candidate.

        Returns:
            FlightDeal with updated verification status and live price if verified.
        """
        if not self.api_key:
            logger.warning(
                "SERPAPI_API_KEY is missing. Skipping live Google Flights verification."
            )
            return deal

        params = {
            "engine": "google_flights",
            "departure_id": deal.origin.upper(),
            "arrival_id": deal.destination.upper(),
            "outbound_date": deal.departure_date.isoformat(),
            "return_date": deal.return_date.isoformat(),
            "type": "1",  # 1 = Round trip
            "currency": deal.currency.upper(),
            "api_key": self.api_key,
        }

        should_close_client = False
        client = self._client
        if client is None:
            client = httpx.AsyncClient(timeout=20.0)
            should_close_client = True

        try:
            response = await client.get(self.BASE_URL, params=params)
            if response.status_code == 429:
                logger.warning("SerpApi rate limit reached (HTTP 429).")
                return deal

            if response.status_code != 200:
                logger.warning(
                    f"SerpApi returned status {response.status_code}: {response.text}"
                )
                return deal

            payload = response.json()
            if "error" in payload:
                logger.warning(f"SerpApi error: {payload['error']}")
                return deal

            # Check best_flights and other_flights
            flight_options = payload.get("best_flights", []) + payload.get("other_flights", [])
            if not flight_options:
                logger.info(
                    f"No flights found via Google Flights for {deal.origin}->{deal.destination} on {deal.departure_date} to {deal.return_date}"
                )
                return deal

            # Find minimum price
            min_price: Optional[float] = None
            verified_airline: Optional[str] = None
            verified_flight_number: Optional[str] = None

            for option in flight_options:
                raw_price = option.get("price")
                if raw_price is not None:
                    try:
                        p = float(raw_price)
                        if min_price is None or p < min_price:
                            min_price = p
                            legs = option.get("flights", [])
                            if legs:
                                verified_airline = legs[0].get("airline")
                                verified_flight_number = legs[0].get("flight_number")
                    except (ValueError, TypeError):
                        continue

            if min_price is not None:
                # Build updated deal
                return FlightDeal(
                    origin=deal.origin,
                    destination=deal.destination,
                    departure_date=deal.departure_date,
                    return_date=deal.return_date,
                    airline=verified_airline or deal.airline,
                    flight_number=verified_flight_number or deal.flight_number,
                    price=min_price,
                    currency=deal.currency,
                    booking_url=deal.booking_url or payload.get("search_metadata", {}).get("google_flights_url"),
                    is_verified=True,
                    discovered_at=deal.discovered_at,
                )

        except httpx.RequestError as exc:
            logger.error(f"Network error during SerpApi verification: {exc}")
        finally:
            if should_close_client:
                await client.aclose()

        return deal


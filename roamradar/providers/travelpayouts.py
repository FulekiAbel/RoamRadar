"""Travelpayouts Data API flight discovery provider."""

import logging
from datetime import date, datetime
from typing import List, Optional
import httpx

from roamradar.config import settings
from roamradar.core.models import FlightDeal, SearchTarget
from roamradar.providers.base import FlightDiscoveryProvider

logger = logging.getLogger(__name__)


def generate_month_range(from_month: str, to_month: str) -> List[str]:
    """Generate list of 'YYYY-MM' strings between from_month and to_month inclusive."""
    start_dt = datetime.strptime(from_month, "%Y-%m")
    end_dt = datetime.strptime(to_month, "%Y-%m")
    if start_dt > end_dt:
        return [from_month]

    months = []
    curr = start_dt
    while curr <= end_dt:
        months.append(curr.strftime("%Y-%m"))
        # Advance 1 month
        if curr.month == 12:
            curr = curr.replace(year=curr.year + 1, month=1)
        else:
            curr = curr.replace(month=curr.month + 1)
    return months


class TravelpayoutsDataApiProvider(FlightDiscoveryProvider):
    """Discovers flights using Travelpayouts / Aviasales Data API."""

    BASE_URL = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"

    def __init__(
        self,
        token: Optional[str] = None,
        client: Optional[httpx.AsyncClient] = None,
    ):
        self.token = settings.TRAVELPAYOUTS_TOKEN if token is None else token
        self._client = client

    async def discover_deals(
        self,
        origin: str,
        target: SearchTarget,
        from_month: str,
        to_month: str,
    ) -> List[FlightDeal]:
        """Query Travelpayouts API across given months and filter qualifying deals."""
        if not self.token:
            logger.warning(
                "TRAVELPAYOUTS_TOKEN is missing. Cannot fetch live data from Travelpayouts."
            )
            return []

        months = generate_month_range(from_month, to_month)
        deals: List[FlightDeal] = []

        headers = {
            "x-access-token": self.token,
            "Accept-Encoding": "gzip, deflate",
        }

        should_close_client = False
        client = self._client
        if client is None:
            client = httpx.AsyncClient(timeout=15.0)
            should_close_client = True

        try:
            for month in months:
                params = {
                    "origin": origin.upper(),
                    "destination": target.destination_code.upper(),
                    "departure_at": month,
                    "one_way": "false",
                    "currency": "eur",
                    "sorting": "price",
                    "token": self.token,
                }

                try:
                    response = await client.get(
                        self.BASE_URL, params=params, headers=headers
                    )
                    if response.status_code == 429:
                        logger.warning("Travelpayouts API rate limit reached (HTTP 429).")
                        break
                    if response.status_code != 200:
                        logger.warning(
                            f"Travelpayouts API returned status {response.status_code}: {response.text}"
                        )
                        continue

                    data = response.json()
                    flights_raw = data.get("data", [])
                    if isinstance(flights_raw, dict):
                        flights_raw = list(flights_raw.values())

                    for item in flights_raw:
                        try:
                            dep_str = item.get("departure_at", "")[:10]
                            ret_str = item.get("return_at", "")[:10]
                            if not dep_str or not ret_str:
                                continue

                            dep_date = date.fromisoformat(dep_str)
                            ret_date = date.fromisoformat(ret_str)
                            if ret_date < dep_date:
                                continue

                            price = float(item.get("price", 0))
                            airline = item.get("airline", "Unknown")
                            flight_num = item.get("flight_number")
                            flight_number_str = (
                                str(flight_num) if flight_num is not None else None
                            )

                            link = item.get("link", "")
                            booking_url = (
                                f"https://www.aviasales.com{link}"
                                if link and not link.startswith("http")
                                else link or None
                            )

                            deal = FlightDeal(
                                origin=item.get("origin", origin).upper(),
                                destination=item.get("destination", target.destination_code).upper(),
                                departure_date=dep_date,
                                return_date=ret_date,
                                airline=airline,
                                flight_number=flight_number_str,
                                price=price,
                                currency=item.get("currency", "EUR").upper(),
                                booking_url=booking_url,
                                is_verified=False,
                            )

                            if target.matches(deal):
                                deals.append(deal)
                        except Exception as parse_err:
                            logger.debug(f"Failed to parse flight item: {parse_err}")
                            continue

                except httpx.RequestError as exc:
                    logger.error(f"Network error querying Travelpayouts for {month}: {exc}")
                    continue

        finally:
            if should_close_client:
                await client.aclose()

        return deals


"""Travelpayouts Data API flight discovery provider with airport & cache-freshness parsing."""

import asyncio
from datetime import date, datetime, timezone
import logging
from typing import List, Optional
from urllib.parse import parse_qs, urlparse
import httpx

from roamradar.config import settings
from roamradar.core.airports import (
    get_travelpayouts_destinations_for_target,
    resolve_airline_name,
)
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
        if curr.month == 12:
            curr = curr.replace(year=curr.year + 1, month=1)
        else:
            curr = curr.replace(month=curr.month + 1)
    return months


def parse_aviasales_search_date(link: str) -> Optional[date]:
    """Extract cached search_date (DDMMYYYY) from an Aviasales deep-link query string."""
    if not link or "search_date=" not in link:
        return None
    try:
        parsed = urlparse(link)
        values = parse_qs(parsed.query).get("search_date")
        if not values:
            return None
        raw = values[0].strip()
        if len(raw) == 8 and raw.isdigit():
            return datetime.strptime(raw, "%d%m%Y").date()
    except Exception:
        return None
    return None


class TravelpayoutsDataApiProvider(FlightDiscoveryProvider):
    """Discovers candidate flights using Travelpayouts / Aviasales cached Data API."""

    BASE_URL = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"

    def __init__(
        self,
        token: Optional[str] = None,
        client: Optional[httpx.AsyncClient] = None,
        max_cache_age_days: Optional[int] = None,
        currency: Optional[str] = None,
    ):
        self.token = settings.TRAVELPAYOUTS_TOKEN if token is None else token
        self._client = client
        self.max_cache_age_days = (
            settings.MAX_CACHE_AGE_DAYS if max_cache_age_days is None else max_cache_age_days
        )
        self.currency = (currency or settings.DEFAULT_CURRENCY or "EUR").lower()

    async def discover_deals(
        self,
        origin: str,
        target: SearchTarget,
        from_month: str,
        to_month: str,
    ) -> List[FlightDeal]:
        """Query Travelpayouts API across given months and filter fresh qualifying deals."""
        if not self.token:
            logger.warning(
                "TRAVELPAYOUTS_TOKEN is missing. Cannot fetch live data from Travelpayouts."
            )
            return []

        months = generate_month_range(from_month, to_month)
        dest_codes = get_travelpayouts_destinations_for_target(target.destination_code)
        deals: List[FlightDeal] = []
        today = date.today()
        rate_limited = False
        semaphore = asyncio.Semaphore(6)

        headers = {
            "x-access-token": self.token,
            "Accept-Encoding": "gzip, deflate",
        }

        should_close_client = False
        client = self._client
        if client is None:
            client = httpx.AsyncClient(timeout=15.0)
            should_close_client = True

        async def _fetch_dest_month(dest_query_code: str, month: str) -> List[FlightDeal]:
            nonlocal rate_limited
            if rate_limited:
                return []

            params = {
                "origin": origin.upper(),
                "destination": dest_query_code.upper(),
                "departure_at": month,
                "one_way": "false",
                "currency": self.currency,
                "sorting": "price",
                "token": self.token,
            }
            if target.direct_only:
                params["direct"] = "true"

            month_deals: List[FlightDeal] = []
            async with semaphore:
                if rate_limited:
                    return []
                try:
                    response = await client.get(
                        self.BASE_URL, params=params, headers=headers
                    )
                    if response.status_code == 429:
                        logger.warning("Travelpayouts API rate limit reached (HTTP 429).")
                        rate_limited = True
                        return []
                    if response.status_code != 200:
                        logger.warning(
                            f"Travelpayouts API returned status {response.status_code}: {response.text}"
                        )
                        return []

                    data = response.json()
                    flights_raw = data.get("data", [])
                    if isinstance(flights_raw, dict):
                        flights_raw = list(flights_raw.values())

                    for item in flights_raw:
                        try:
                            dep_raw = item.get("departure_at", "")
                            ret_raw = item.get("return_at", "")
                            dep_str = dep_raw[:10]
                            ret_str = ret_raw[:10]
                            if not dep_str or not ret_str:
                                continue

                            dep_date = date.fromisoformat(dep_str)
                            ret_date = date.fromisoformat(ret_str)
                            if ret_date < dep_date:
                                continue

                            link = item.get("link", "")
                            cache_date = parse_aviasales_search_date(link)
                            if (
                                cache_date is not None
                                and self.max_cache_age_days is not None
                                and (today - cache_date).days > self.max_cache_age_days
                            ):
                                continue

                            price = float(item.get("price", 0))
                            if price <= 0:
                                continue

                            raw_airline = item.get("airline", "Unknown")
                            airline = resolve_airline_name(raw_airline)
                            flight_num = item.get("flight_number")
                            flight_number_str = (
                                f"{raw_airline.upper()} {flight_num}"
                                if flight_num is not None and len(str(raw_airline).strip()) == 2
                                else (str(flight_num) if flight_num is not None else None)
                            )

                            origin_ap = (
                                item.get("origin_airport") or item.get("origin") or origin
                            ).upper()
                            dest_ap = (
                                item.get("destination_airport")
                                or item.get("destination")
                                or dest_query_code
                            ).upper()

                            transfers = int(item.get("transfers") or 0)
                            return_transfers = int(item.get("return_transfers") or 0)
                            target_adults = max(1, min(9, int(getattr(target, "adults", 1) or 1)))
                            raw_gate = item.get("gate") or "Aviasales OTA"
                            gate = f"{raw_gate} (1-pax est.)" if target_adults > 1 else raw_gate

                            booking_url = (
                                f"https://www.aviasales.com{link}"
                                if link and not link.startswith("http")
                                else link or None
                            )

                            price_updated_at = (
                                datetime(
                                    cache_date.year,
                                    cache_date.month,
                                    cache_date.day,
                                    tzinfo=timezone.utc,
                                )
                                if cache_date is not None
                                else datetime.now(timezone.utc)
                            )

                            deal = FlightDeal(
                                origin=origin.upper(),
                                destination=target.destination_code.upper(),
                                origin_airport=origin_ap,
                                destination_airport=dest_ap,
                                departure_date=dep_date,
                                return_date=ret_date,
                                outbound_departure_time=dep_raw[11:16] if len(dep_raw) >= 16 else None,
                                return_departure_time=ret_raw[11:16] if len(ret_raw) >= 16 else None,
                                airline=airline,
                                flight_number=flight_number_str,
                                transfers=transfers,
                                return_transfers=return_transfers,
                                adults=target_adults,
                                price=price,
                                currency=(item.get("currency") or self.currency).upper(),
                                booking_url=booking_url,
                                is_verified=False,
                                source="travelpayouts",
                                source_gate=gate,
                                price_updated_at=price_updated_at,
                                status="active",
                            )

                            if target.matches(deal):
                                month_deals.append(deal)
                        except Exception as parse_err:
                            logger.debug(f"Failed to parse flight item: {parse_err}")
                            continue
                except httpx.RequestError as exc:
                    logger.error(
                        f"Network error querying Travelpayouts for {dest_query_code} {month}: {exc}"
                    )
            return month_deals

        try:
            tasks = [
                _fetch_dest_month(dc, m)
                for dc in dest_codes
                for m in months
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for res in results:
                if isinstance(res, list):
                    deals.extend(res)
        finally:
            if should_close_client:
                await client.aclose()

        return deals

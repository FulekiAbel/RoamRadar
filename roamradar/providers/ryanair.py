"""Direct live flight discovery provider using Ryanair's public FareFinder v4 API."""

import asyncio
import calendar
from datetime import date, datetime, timedelta, timezone
import logging
from typing import List, Optional
import httpx

from roamradar.config import settings
from roamradar.core.airports import get_airports_for_target
from roamradar.core.models import FlightDeal, SearchTarget
from roamradar.providers.base import FlightDiscoveryProvider

logger = logging.getLogger(__name__)


def _month_bounds(from_month: str, to_month: str) -> tuple[date, date]:
    """Convert YYYY-MM start/end strings into inclusive (start_date, end_date)."""
    start_dt = datetime.strptime(from_month, "%Y-%m")
    end_dt = datetime.strptime(to_month, "%Y-%m")
    if start_dt > end_dt:
        end_dt = start_dt
    start_date = date(start_dt.year, start_dt.month, 1)
    last_day = calendar.monthrange(end_dt.year, end_dt.month)[1]
    end_date = date(end_dt.year, end_dt.month, last_day)
    return start_date, end_date


def _build_ryanair_booking_url(
    origin_airport: str,
    destination_airport: str,
    departure_date: date,
    return_date: date,
) -> str:
    """Build a direct Ryanair flight selection deep-link."""
    return (
        "https://www.ryanair.com/gb/en/trip/flights/select"
        f"?adults=1&teens=0&children=0&infants=0"
        f"&dateOut={departure_date.isoformat()}"
        f"&dateIn={return_date.isoformat()}"
        f"&isConnectedFlight=false&isReturn=true"
        f"&originIata={origin_airport.upper()}"
        f"&destinationIata={destination_airport.upper()}"
    )


class RyanairDirectProvider(FlightDiscoveryProvider):
    """Fetches real-time, bookable round-trip fares directly from Ryanair FareFinder v4."""

    BASE_URL = "https://www.ryanair.com/api/farfnd/v4/roundTripFares"
    DEFAULT_HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
    }

    def __init__(
        self,
        currency: Optional[str] = None,
        market: str = "en-gb",
        limit_per_airport: int = 20,
        client: Optional[httpx.AsyncClient] = None,
    ):
        self.currency = (currency or settings.DEFAULT_CURRENCY or "EUR").upper()
        self.market = market
        # Ryanair FareFinder v4 rejects limit > 20 with HTTP 400 InvalidLimit
        self.limit_per_airport = min(max(1, limit_per_airport), 20)
        self._client = client

    async def _fetch_airport_fares(
        self,
        client: httpx.AsyncClient,
        origin: str,
        target: SearchTarget,
        arrival_airport: str,
        outbound_from: date,
        outbound_to: date,
        inbound_from: date,
        inbound_to: date,
    ) -> List[FlightDeal]:
        params = {
            "departureAirportIataCode": origin.upper(),
            "arrivalAirportIataCode": arrival_airport.upper(),
            "outboundDepartureDateFrom": outbound_from.isoformat(),
            "outboundDepartureDateTo": outbound_to.isoformat(),
            "inboundDepartureDateFrom": inbound_from.isoformat(),
            "inboundDepartureDateTo": inbound_to.isoformat(),
            "durationFrom": max(0, target.min_nights),
            "durationTo": max(target.min_nights, target.max_nights),
            "currency": self.currency,
            "market": self.market,
            "adultPaxCount": 1,
            "limit": self.limit_per_airport,
        }

        try:
            response = await client.get(
                self.BASE_URL, params=params, headers=self.DEFAULT_HEADERS
            )
            if response.status_code == 429:
                logger.warning("Ryanair FareFinder rate limit reached (HTTP 429).")
                return []
            if response.status_code != 200:
                logger.debug(
                    f"Ryanair FareFinder returned HTTP {response.status_code} for "
                    f"{origin}->{arrival_airport}"
                )
                return []

            payload = response.json()
            fares = payload.get("fares", [])
            return self._parse_fares(origin, target, fares)
        except httpx.RequestError as exc:
            logger.warning(f"Network error querying Ryanair for {origin}->{arrival_airport}: {exc}")
            return []
        except Exception as exc:
            logger.debug(f"Failed parsing Ryanair fares for {origin}->{arrival_airport}: {exc}")
            return []

    def _parse_fares(
        self, origin: str, target: Optional[SearchTarget], fares: list
    ) -> List[FlightDeal]:
        deals: List[FlightDeal] = []
        for fare in fares:
            try:
                outbound = fare.get("outbound") or {}
                inbound = fare.get("inbound") or {}
                dep_raw = outbound.get("departureDate", "")
                ret_raw = inbound.get("departureDate", "")
                if len(dep_raw) < 10 or len(ret_raw) < 10:
                    continue

                dep_date = date.fromisoformat(dep_raw[:10])
                ret_date = date.fromisoformat(ret_raw[:10])
                if ret_date < dep_date:
                    continue

                dep_time = dep_raw[11:16] if len(dep_raw) >= 16 else None
                ret_time = ret_raw[11:16] if len(ret_raw) >= 16 else None

                summary_price = (fare.get("summary") or {}).get("price") or {}
                out_price = (outbound.get("price") or {}).get("value")
                in_price = (inbound.get("price") or {}).get("value")

                if summary_price.get("value") is not None:
                    total_price = round(float(summary_price["value"]), 2)
                    currency = (summary_price.get("currencyCode") or self.currency).upper()
                elif out_price is not None and in_price is not None:
                    total_price = round(float(out_price) + float(in_price), 2)
                    currency = (
                        (outbound.get("price") or {}).get("currencyCode") or self.currency
                    ).upper()
                else:
                    continue

                orig_ap = (
                    (outbound.get("departureAirport") or {}).get("iataCode") or origin
                ).upper()
                dest_ap = (
                    (outbound.get("arrivalAirport") or {}).get("iataCode")
                    or (target.destination_code if target else "")
                ).upper()
                if not dest_ap:
                    continue

                flight_num = outbound.get("flightNumber")
                price_updated_ms = outbound.get("priceUpdated")
                updated_at = (
                    datetime.fromtimestamp(price_updated_ms / 1000.0, tz=timezone.utc)
                    if isinstance(price_updated_ms, (int, float))
                    else datetime.now(timezone.utc)
                )

                target_dest = target.destination_code.upper() if target else dest_ap
                deal = FlightDeal(
                    origin=origin.upper(),
                    destination=target_dest,
                    origin_airport=orig_ap,
                    destination_airport=dest_ap,
                    departure_date=dep_date,
                    return_date=ret_date,
                    outbound_departure_time=dep_time,
                    return_departure_time=ret_time,
                    airline="Ryanair",
                    flight_number=str(flight_num) if flight_num else None,
                    transfers=0,
                    return_transfers=0,
                    price=total_price,
                    currency=currency,
                    booking_url=_build_ryanair_booking_url(
                        orig_ap, dest_ap, dep_date, ret_date
                    ),
                    is_verified=True,
                    source="ryanair_direct",
                    source_gate="Ryanair Direct",
                    price_updated_at=updated_at,
                    status="verified",
                )

                if target is None or target.matches(deal):
                    deals.append(deal)
            except Exception as err:
                logger.debug(f"Skipping malformed Ryanair fare item: {err}")
                continue
        return deals

    async def discover_deals(
        self,
        origin: str,
        target: SearchTarget,
        from_month: str,
        to_month: str,
    ) -> List[FlightDeal]:
        """Query Ryanair live round-trip fares month-by-month across concrete airports for a target."""
        from roamradar.providers.travelpayouts import generate_month_range

        months = generate_month_range(from_month, to_month)
        airports = get_airports_for_target(target.destination_code)
        today = date.today()
        semaphore = asyncio.Semaphore(6)

        should_close_client = False
        client = self._client
        if client is None:
            client = httpx.AsyncClient(timeout=15.0)
            should_close_client = True

        async def _bounded_fetch(ap: str, month_str: str) -> List[FlightDeal]:
            m_start, m_end = _month_bounds(month_str, month_str)
            outbound_from = max(m_start, today + timedelta(days=1)) if m_end >= today else m_start
            if outbound_from > m_end:
                return []
            inbound_from = outbound_from + timedelta(days=max(0, target.min_nights))
            inbound_to = m_end + timedelta(days=max(target.min_nights, target.max_nights))
            async with semaphore:
                return await self._fetch_airport_fares(
                    client=client,
                    origin=origin,
                    target=target,
                    arrival_airport=ap,
                    outbound_from=outbound_from,
                    outbound_to=m_end,
                    inbound_from=inbound_from,
                    inbound_to=inbound_to,
                )

        try:
            tasks = [_bounded_fetch(ap, m) for ap in airports for m in months]
            results = await asyncio.gather(*tasks, return_exceptions=True)

            deduped = {}
            for res in results:
                if isinstance(res, list):
                    for deal in res:
                        key = (
                            deal.origin_airport,
                            deal.destination_airport,
                            deal.departure_date,
                            deal.return_date,
                        )
                        if key not in deduped or deal.price < deduped[key].price:
                            deduped[key] = deal
            return sorted(deduped.values(), key=lambda d: (d.price, d.departure_date))
        finally:
            if should_close_client:
                await client.aclose()

    async def discover_anywhere(
        self,
        origin: str,
        max_price: float,
        min_nights: int = 2,
        max_nights: int = 7,
        months_ahead: int = 3,
        limit: int = 20,
    ) -> List[FlightDeal]:
        """Explore cheapest live Ryanair round-trip flights from origin to any destination."""
        today = date.today()
        outbound_from = today + timedelta(days=1)
        outbound_to = today + timedelta(days=30 * max(1, months_ahead))
        inbound_from = outbound_from + timedelta(days=max(0, min_nights))
        inbound_to = outbound_to + timedelta(days=max(min_nights, max_nights))

        # Ryanair v4 caps limit at 20 per request
        safe_limit = min(max(1, limit), 20)
        params = {
            "departureAirportIataCode": origin.upper(),
            "outboundDepartureDateFrom": outbound_from.isoformat(),
            "outboundDepartureDateTo": outbound_to.isoformat(),
            "inboundDepartureDateFrom": inbound_from.isoformat(),
            "inboundDepartureDateTo": inbound_to.isoformat(),
            "durationFrom": max(0, min_nights),
            "durationTo": max(min_nights, max_nights),
            "currency": self.currency,
            "market": self.market,
            "adultPaxCount": 1,
            "limit": safe_limit,
        }

        should_close_client = False
        client = self._client
        if client is None:
            client = httpx.AsyncClient(timeout=15.0)
            should_close_client = True

        try:
            response = await client.get(
                self.BASE_URL, params=params, headers=self.DEFAULT_HEADERS
            )
            if response.status_code != 200:
                return []
            payload = response.json()
            deals = self._parse_fares(origin, None, payload.get("fares", []))
            return [
                d
                for d in deals
                if d.price <= max_price and min_nights <= d.duration_nights <= max_nights
            ]
        except Exception as exc:
            logger.warning(f"Ryanair explore anywhere failed: {exc}")
            return []
        finally:
            if should_close_client:
                await client.aclose()

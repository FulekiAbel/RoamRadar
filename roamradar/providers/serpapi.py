"""SerpApi Google Flights verification provider with exact airport resolution."""

from datetime import date, datetime, timedelta, timezone
import logging
import statistics
import time
from typing import Any, Dict, List, Optional
import httpx

from roamradar.config import settings
from roamradar.core.airports import get_google_flights_arrival_id, resolve_airline_name
from roamradar.core.models import FlightDeal, SearchTarget
from roamradar.providers.base import FlightVerificationProvider

logger = logging.getLogger(__name__)


class SerpApiGoogleFlightsProvider(FlightVerificationProvider):
    """Verifies candidate flight deals with Google Flights live fares via SerpApi."""

    BASE_URL = "https://serpapi.com/search.json"
    ACCOUNT_URL = "https://serpapi.com/account.json"

    def __init__(
        self,
        api_key: Optional[str] = None,
        client: Optional[httpx.AsyncClient] = None,
    ):
        self.api_key = settings.SERPAPI_API_KEY if api_key is None else api_key
        self._client = client
        self._quota_cache: Optional[Dict[str, Any]] = None
        self._quota_cached_at: float = 0.0
        self._pending_baselines: List[Dict[str, Any]] = []

    def consume_monthly_baselines(self) -> List[Dict[str, Any]]:
        """Return and clear unfiltered monthly medians collected during calendar scans."""
        items = list(self._pending_baselines)
        self._pending_baselines.clear()
        return items

    def invalidate_quota_cache(self) -> None:
        """Clear cached account quota so the next lookup fetches fresh remaining credits."""
        self._quota_cache = None
        self._quota_cached_at = 0.0

    async def get_account_quota(self, force_refresh: bool = False) -> Optional[Dict[str, Any]]:
        """Query SerpApi's free /account.json endpoint (0 credits) for monthly/hourly quota."""
        if not self.api_key:
            return None

        now_mono = time.monotonic()
        if (
            not force_refresh
            and self._quota_cache is not None
            and (now_mono - self._quota_cached_at) < 60.0
        ):
            return self._quota_cache

        should_close_client = False
        client = self._client
        if client is None:
            client = httpx.AsyncClient(timeout=10.0)
            should_close_client = True

        try:
            response = await client.get(self.ACCOUNT_URL, params={"api_key": self.api_key})
            if response.status_code != 200:
                logger.warning(f"SerpApi account check returned HTTP {response.status_code}")
                return self._quota_cache

            data = response.json()
            quota = {
                "plan_name": data.get("plan_name") or "SerpApi",
                "monthly_limit": int(data.get("searches_per_month") or 0),
                "used_this_month": int(data.get("this_month_usage") or 0),
                "remaining": int(
                    data.get("total_searches_left")
                    if data.get("total_searches_left") is not None
                    else (data.get("plan_searches_left") or 0)
                ),
                "hourly_used": int(data.get("this_hour_searches") or 0),
                "hourly_limit": int(data.get("account_rate_limit_per_hour") or 0),
            }
            self._quota_cache = quota
            self._quota_cached_at = now_mono
            return quota
        except Exception as exc:
            logger.debug(f"Could not fetch SerpApi account quota: {exc}")
            return self._quota_cache
        finally:
            if should_close_client:
                await client.aclose()

    async def verify_deal(self, deal: FlightDeal, adults: Optional[int] = None) -> FlightDeal:
        """Verify the candidate deal on exact airports, dates, and passenger count via SerpApi."""
        if not self.api_key:
            logger.warning(
                "SERPAPI_API_KEY is missing. Skipping live Google Flights verification."
            )
            return deal

        pax = max(1, min(9, int(adults if adults is not None else getattr(deal, "adults", 1) or 1)))
        departure_id = (deal.origin_airport or deal.origin).upper()
        arrival_id = get_google_flights_arrival_id(deal.destination, deal.destination_airport)

        params = {
            "engine": "google_flights",
            "departure_id": departure_id,
            "arrival_id": arrival_id,
            "outbound_date": deal.departure_date.isoformat(),
            "return_date": deal.return_date.isoformat(),
            "type": "1",  # 1 = Round trip
            "currency": deal.currency.upper(),
            "hl": "en",
            "api_key": self.api_key,
        }
        if pax > 1:
            params["adults"] = str(pax)
        # Match nonstop flights against nonstop flights for apples-to-apples pricing
        if deal.is_direct:
            params["stops"] = "1"

        should_close_client = False
        client = self._client
        if client is None:
            client = httpx.AsyncClient(timeout=20.0)
            should_close_client = True

        try:
            response = await client.get(self.BASE_URL, params=params)
            self.invalidate_quota_cache()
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

            flight_options = payload.get("best_flights", []) + payload.get("other_flights", [])
            if not flight_options:
                logger.info(
                    f"No flights found via Google Flights for {departure_id}->{arrival_id} "
                    f"on {deal.departure_date} to {deal.return_date}"
                )
                return deal

            min_price: Optional[float] = None
            verified_airline: Optional[str] = None
            verified_flight_number: Optional[str] = None
            verified_dest_airport: Optional[str] = None
            verified_out_time: Optional[str] = None
            verified_transfers: int = deal.transfers

            for option in flight_options:
                raw_price = option.get("price")
                if raw_price is None:
                    continue
                try:
                    p = float(raw_price)
                except (ValueError, TypeError):
                    continue

                if min_price is None or p < min_price:
                    min_price = p
                    legs = option.get("flights", [])
                    if legs:
                        first_leg = legs[0]
                        last_leg = legs[-1]
                        verified_airline = resolve_airline_name(first_leg.get("airline"))
                        verified_flight_number = first_leg.get("flight_number")
                        arr_ap = (last_leg.get("arrival_airport") or {}).get("id")
                        if arr_ap:
                            verified_dest_airport = arr_ap.upper()
                        dep_t = (first_leg.get("departure_airport") or {}).get("time", "")
                        if len(dep_t) >= 16:
                            verified_out_time = dep_t[11:16]
                        verified_transfers = max(0, len(legs) - 1)

            if min_price is not None:
                # Google Flights returns total fare for all requested adults -> store canonical per-person fare
                per_person_price = round(min_price / pax, 2)
                now = datetime.now(timezone.utc)
                return FlightDeal(
                    origin=deal.origin,
                    destination=deal.destination,
                    origin_airport=departure_id,
                    destination_airport=verified_dest_airport or deal.destination_airport,
                    departure_date=deal.departure_date,
                    return_date=deal.return_date,
                    outbound_departure_time=verified_out_time or deal.outbound_departure_time,
                    return_departure_time=deal.return_departure_time,
                    airline=verified_airline or deal.airline,
                    flight_number=verified_flight_number or deal.flight_number,
                    transfers=verified_transfers,
                    return_transfers=deal.return_transfers,
                    adults=pax,
                    price=per_person_price,
                    currency=deal.currency,
                    booking_url=payload.get("search_metadata", {}).get("google_flights_url")
                    or deal.booking_url,
                    is_verified=True,
                    source="google_flights",
                    source_gate="Google Flights",
                    price_updated_at=now,
                    status="verified",
                    previous_price=deal.price,
                    lowest_price=min(deal.lowest_price or deal.price, per_person_price),
                    discovered_at=deal.discovered_at,
                )

        except httpx.RequestError as exc:
            logger.error(f"Network error during SerpApi verification: {exc}")
        finally:
            if should_close_client:
                await client.aclose()

        return deal

    async def discover_calendar_deals(
        self,
        origin: str,
        target: SearchTarget,
        trip_days: Optional[int] = None,
        date_range_start: Optional[date] = None,
        date_range_end: Optional[date] = None,
        adults: Optional[int] = None,
    ) -> List[FlightDeal]:
        """Use 1 SerpApi google_flights_calendar credit to fetch up to 60 days of live all-airline fares."""
        if not self.api_key:
            logger.warning("SERPAPI_API_KEY is missing. Cannot run Google Flights Calendar scan.")
            return []

        pax = max(1, min(9, int(adults if adults is not None else getattr(target, "adults", 1) or 1)))
        today = date.today()
        start_d = date_range_start or target.date_from or (today + timedelta(days=3))
        if start_d < today:
            start_d = today + timedelta(days=1)
        end_d = date_range_end or target.date_to or (start_d + timedelta(days=60))
        if end_d < start_d:
            end_d = start_d + timedelta(days=30)

        nights = (
            trip_days
            if trip_days is not None
            else max(target.min_nights, min(target.max_nights, 3 if target.weekends_only else 4))
        )

        departure_id = origin.upper()
        arrival_id = get_google_flights_arrival_id(target.destination_code)
        primary_dest_ap = arrival_id.split(",")[0]

        params = {
            "engine": "google_flights_calendar",
            "departure_id": departure_id,
            "arrival_id": arrival_id,
            "date_range_start": start_d.isoformat(),
            "date_range_end": end_d.isoformat(),
            "type": "1",
            "round_trip_days": str(max(1, nights)),
            "currency": settings.DEFAULT_CURRENCY.upper(),
            "hl": "en",
            "api_key": self.api_key,
        }
        if pax > 1:
            params["adults"] = str(pax)
        if target.direct_only:
            params["stops"] = "1"

        should_close_client = False
        client = self._client
        if client is None:
            client = httpx.AsyncClient(timeout=25.0)
            should_close_client = True

        deals: List[FlightDeal] = []
        now = datetime.now(timezone.utc)

        try:
            response = await client.get(self.BASE_URL, params=params)
            self.invalidate_quota_cache()
            if response.status_code != 200:
                logger.warning(
                    f"SerpApi google_flights_calendar returned HTTP {response.status_code}: {response.text}"
                )
                return []

            payload = response.json()
            if "error" in payload:
                logger.warning(f"SerpApi calendar error: {payload['error']}")
                return []

            entries = payload.get("prices") or payload.get("calendar") or []
            unfiltered_by_month: Dict[str, List[float]] = {}
            for entry in entries:
                try:
                    raw_price = entry.get("price")
                    dep_str = entry.get("outbound_date") or entry.get("departure")
                    ret_str = entry.get("return_date") or entry.get("return")
                    if raw_price is None or not dep_str or not ret_str:
                        continue

                    dep_d = date.fromisoformat(str(dep_str)[:10])
                    ret_d = date.fromisoformat(str(ret_str)[:10])
                    price = round(float(raw_price) / pax, 2)
                    if price <= 0 or ret_d < dep_d:
                        continue

                    unfiltered_by_month.setdefault(dep_d.strftime("%Y-%m"), []).append(price)

                    deal = FlightDeal(
                        origin=departure_id,
                        destination=target.destination_code.upper(),
                        origin_airport=departure_id,
                        destination_airport=primary_dest_ap,
                        departure_date=dep_d,
                        return_date=ret_d,
                        airline="All Airlines (Google)",
                        transfers=0,
                        return_transfers=0,
                        adults=pax,
                        price=price,
                        currency=settings.DEFAULT_CURRENCY.upper(),
                        is_verified=True,
                        source="google_flights",
                        source_gate="Google Flights Calendar",
                        price_updated_at=now,
                        status="verified",
                    )
                    if target.matches(deal):
                        deals.append(deal)
                except Exception as parse_err:
                    logger.debug(f"Skipping calendar entry: {parse_err}")
                    continue

            for ym, prices_list in unfiltered_by_month.items():
                if len(prices_list) < 4:
                    continue
                sorted_p = sorted(prices_list)
                self._pending_baselines.append(
                    {
                        "origin": departure_id,
                        "destination_airport": primary_dest_ap,
                        "month": ym,
                        "median_price": round(statistics.median(sorted_p), 2),
                        "p25_price": round(sorted_p[max(0, len(sorted_p) // 4)], 2),
                        "min_price": round(sorted_p[0], 2),
                        "sample_count": len(sorted_p),
                        "currency": settings.DEFAULT_CURRENCY.upper(),
                        "source": "google_flights",
                    }
                )

            deals.sort(key=lambda d: (d.price, d.departure_date))
            return deals[:15]
        except httpx.RequestError as exc:
            logger.error(f"Network error during SerpApi calendar scan: {exc}")
            return []
        finally:
            if should_close_client:
                await client.aclose()

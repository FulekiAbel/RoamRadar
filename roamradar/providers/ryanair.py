"""Direct live flight discovery provider using Ryanair FareFinder v4 (daily calendar pairing + roundTrip fallback)."""

import asyncio
import calendar
from datetime import date, datetime, timedelta, timezone
import logging
import statistics
from typing import Any, Dict, List, Optional, Tuple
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


def _next_month_str(month_str: str) -> str:
    dt = datetime.strptime(month_str, "%Y-%m")
    if dt.month == 12:
        return f"{dt.year + 1:04d}-01"
    return f"{dt.year:04d}-{dt.month + 1:02d}"


def _build_ryanair_booking_url(
    origin_airport: str,
    destination_airport: str,
    departure_date: date,
    return_date: date,
    adults: int = 1,
) -> str:
    """Build a direct Ryanair flight selection deep-link for N adult passengers."""
    pax = max(1, min(9, int(adults)))
    return (
        "https://www.ryanair.com/gb/en/trip/flights/select"
        f"?adults={pax}&teens=0&children=0&infants=0"
        f"&dateOut={departure_date.isoformat()}"
        f"&dateIn={return_date.isoformat()}"
        f"&isConnectedFlight=false&isReturn=true"
        f"&originIata={origin_airport.upper()}"
        f"&destinationIata={destination_airport.upper()}"
    )


class RyanairDirectProvider(FlightDiscoveryProvider):
    """Fetches real-time, bookable round-trip fares directly from Ryanair FareFinder v4."""

    BASE_URL = "https://www.ryanair.com/api/farfnd/v4/roundTripFares"
    ONE_WAY_CALENDAR_URL = "https://www.ryanair.com/api/farfnd/v4/oneWayFares/{origin}/{dest}/cheapestPerDay"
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
        max_deals_per_month_per_airport: int = 4,
        use_daily_calendar: bool = True,
        client: Optional[httpx.AsyncClient] = None,
    ):
        self.currency = (currency or settings.DEFAULT_CURRENCY or "EUR").upper()
        self.market = market
        # Ryanair FareFinder v4 rejects limit > 20 with HTTP 400 InvalidLimit
        self.limit_per_airport = min(max(1, limit_per_airport), 20)
        self.max_deals_per_month_per_airport = max(1, max_deals_per_month_per_airport)
        self.use_daily_calendar = use_daily_calendar
        self._client = client
        self._pending_baselines: List[Dict[str, Any]] = []

    def consume_monthly_baselines(self) -> List[Dict[str, Any]]:
        """Return and clear unfiltered monthly median baselines computed during the last scan."""
        items = list(self._pending_baselines)
        self._pending_baselines.clear()
        return items

    async def _fetch_one_way_month_calendar(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        dep_airport: str,
        arr_airport: str,
        month_str: str,
    ) -> Tuple[bool, Dict[date, Dict[str, Any]]]:
        """Fetch cheapest daily one-way fares for a single airport pair and month.

        Returns (endpoint_ok, {date: {price, currency, departure_time}}).
        """
        url = self.ONE_WAY_CALENDAR_URL.format(
            origin=dep_airport.upper(),
            dest=arr_airport.upper(),
        )
        params = {
            "outboundMonthOfDate": f"{month_str}-01",
            "currency": self.currency,
        }
        async with semaphore:
            try:
                response = await client.get(url, params=params, headers=self.DEFAULT_HEADERS)
                if response.status_code != 200:
                    return False, {}
                payload = response.json()
                fares = (payload.get("outbound") or {}).get("fares")
                if not isinstance(fares, list):
                    return False, {}

                by_date: Dict[date, Dict[str, Any]] = {}
                for item in fares:
                    if item.get("unavailable") or item.get("soldOut"):
                        continue
                    price_obj = item.get("price") or {}
                    val = price_obj.get("value")
                    day_str = item.get("day") or (item.get("departureDate") or "")[:10]
                    if val is None or len(day_str) < 10:
                        continue
                    try:
                        d = date.fromisoformat(day_str[:10])
                        dep_iso = item.get("departureDate") or ""
                        by_date[d] = {
                            "price": float(val),
                            "currency": (price_obj.get("currencyCode") or self.currency).upper(),
                            "time": dep_iso[11:16] if len(dep_iso) >= 16 else None,
                        }
                    except (ValueError, TypeError):
                        continue
                return True, by_date
            except Exception as exc:
                logger.debug(
                    f"Ryanair daily calendar fetch error for {dep_airport}->{arr_airport} {month_str}: {exc}"
                )
                return False, {}

    async def _discover_airport_via_calendar(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        origin: str,
        target: SearchTarget,
        arrival_airport: str,
        months: List[str],
    ) -> Tuple[bool, List[FlightDeal]]:
        """Fetch outbound & inbound daily calendars and pair all qualifying cheap round-trips."""
        if not months:
            return False, []

        inbound_months = list(months)
        overflow_month = _next_month_str(months[-1])
        if overflow_month not in inbound_months:
            inbound_months.append(overflow_month)

        out_tasks = [
            self._fetch_one_way_month_calendar(client, semaphore, origin, arrival_airport, m)
            for m in months
        ]
        in_tasks = [
            self._fetch_one_way_month_calendar(client, semaphore, arrival_airport, origin, m)
            for m in inbound_months
        ]

        out_results, in_results = await asyncio.gather(
            asyncio.gather(*out_tasks, return_exceptions=True),
            asyncio.gather(*in_tasks, return_exceptions=True),
        )

        endpoint_supported = False
        outbound_days: Dict[date, Dict[str, Any]] = {}
        inbound_days: Dict[date, Dict[str, Any]] = {}

        for res in out_results:
            if isinstance(res, tuple):
                ok, mapping = res
                if ok:
                    endpoint_supported = True
                    outbound_days.update(mapping)

        for res in in_results:
            if isinstance(res, tuple):
                ok, mapping = res
                if ok:
                    endpoint_supported = True
                    inbound_days.update(mapping)

        if not endpoint_supported:
            return False, []
        if not outbound_days or not inbound_days:
            return True, []

        now = datetime.now(timezone.utc)
        today = date.today()
        by_month: Dict[str, List[FlightDeal]] = {}
        unfiltered_prices_by_month: Dict[str, List[float]] = {}
        currency_seen = self.currency

        for d_out, out_info in outbound_days.items():
            if d_out < today:
                continue
            ym = d_out.strftime("%Y-%m")
            currency_seen = out_info.get("currency") or currency_seen

            for nights in range(max(0, target.min_nights), max(target.min_nights, target.max_nights) + 1):
                d_in = d_out + timedelta(days=nights)
                in_info = inbound_days.get(d_in)
                if not in_info:
                    continue

                total_price = round(out_info["price"] + in_info["price"], 2)
                # Always record unfiltered pair price into monthly baseline (no max_price bias!)
                unfiltered_prices_by_month.setdefault(ym, []).append(total_price)

                if target.date_from and d_out < target.date_from:
                    continue
                if target.date_to and d_out > target.date_to:
                    continue
                if total_price > target.max_price:
                    continue

                deal = FlightDeal(
                    origin=origin.upper(),
                    destination=target.destination_code.upper(),
                    origin_airport=origin.upper(),
                    destination_airport=arrival_airport.upper(),
                    departure_date=d_out,
                    return_date=d_in,
                    outbound_departure_time=out_info.get("time"),
                    return_departure_time=in_info.get("time"),
                    airline="Ryanair",
                    flight_number=None,
                    transfers=0,
                    return_transfers=0,
                    price=total_price,
                    currency=currency_seen,
                    booking_url=_build_ryanair_booking_url(
                        origin.upper(), arrival_airport.upper(), d_out, d_in
                    ),
                    is_verified=True,
                    source="ryanair_direct",
                    source_gate="Ryanair Live Calendar",
                    price_updated_at=now,
                    status="verified",
                )

                if target.matches(deal):
                    by_month.setdefault(ym, []).append(deal)

        # Compute unfiltered monthly medians whenever sample size is meaningful (>= 4 pairings)
        for ym, all_prices in unfiltered_prices_by_month.items():
            if len(all_prices) < 4:
                continue
            sorted_p = sorted(all_prices)
            p25 = sorted_p[max(0, len(sorted_p) // 4)]
            self._pending_baselines.append(
                {
                    "origin": origin.upper(),
                    "destination_airport": arrival_airport.upper(),
                    "month": ym,
                    "median_price": round(statistics.median(sorted_p), 2),
                    "p25_price": round(p25, 2),
                    "min_price": round(sorted_p[0], 2),
                    "sample_count": len(sorted_p),
                    "currency": currency_seen,
                    "source": "ryanair_direct",
                }
            )

        # Keep the top cheapest combinations per month so every month gets balanced coverage
        selected: List[FlightDeal] = []
        for ym in sorted(by_month.keys()):
            month_deals = sorted(by_month[ym], key=lambda d: (d.price, d.departure_date))
            selected.extend(month_deals[: self.max_deals_per_month_per_airport])

        pax = max(1, min(9, int(getattr(target, "adults", 1) or 1)))
        if pax == 1:
            return True, selected

        # For multi-passenger targets (adults > 1), cheapestPerDay only reflects 1-seat pricing.
        # Verify each candidate pair + each month directly via roundTripFares(adultPaxCount=pax)
        # so we get exact live multi-seat bucket pricing and real seat availability!
        exact_tasks = []
        for cand in selected:
            async def _verify_pair(c=cand):
                async with semaphore:
                    return await self._fetch_airport_fares(
                        client=client,
                        origin=origin,
                        target=target,
                        arrival_airport=arrival_airport,
                        outbound_from=c.departure_date,
                        outbound_to=c.departure_date,
                        inbound_from=c.return_date,
                        inbound_to=c.return_date,
                        adults=pax,
                    )

            exact_tasks.append(_verify_pair())

        # Also query each month broadly with adultPaxCount=pax so we catch cheaper dates that DO have N seats
        for month_str in months:
            m_start, m_end = _month_bounds(month_str, month_str)
            outbound_from = max(m_start, today + timedelta(days=1)) if m_end >= today else m_start
            if target.date_from:
                outbound_from = max(outbound_from, target.date_from)
            outbound_to = min(m_end, target.date_to) if target.date_to else m_end
            if outbound_from > outbound_to:
                continue
            inbound_from = outbound_from + timedelta(days=max(0, target.min_nights))
            inbound_to = outbound_to + timedelta(days=max(target.min_nights, target.max_nights))

            async def _month_pax(of=outbound_from, ot=outbound_to, inf=inbound_from, int_=inbound_to):
                async with semaphore:
                    return await self._fetch_airport_fares(
                        client=client,
                        origin=origin,
                        target=target,
                        arrival_airport=arrival_airport,
                        outbound_from=of,
                        outbound_to=ot,
                        inbound_from=inf,
                        inbound_to=int_,
                        adults=pax,
                    )

            exact_tasks.append(_month_pax())

        verified_lists = await asyncio.gather(*exact_tasks, return_exceptions=True)
        deduped_pax: Dict[Tuple, FlightDeal] = {}
        for item in verified_lists:
            if isinstance(item, list):
                for d in item:
                    key = (d.origin_airport, d.destination_airport, d.departure_date, d.return_date)
                    if key not in deduped_pax or d.price < deduped_pax[key].price:
                        deduped_pax[key] = d

        return True, sorted(deduped_pax.values(), key=lambda d: (d.price, d.departure_date))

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
        adults: Optional[int] = None,
    ) -> List[FlightDeal]:
        pax = max(1, min(9, int(adults if adults is not None else getattr(target, "adults", 1) or 1)))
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
            "adultPaxCount": pax,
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
            return self._parse_fares(origin, target, fares, adults=pax)
        except httpx.RequestError as exc:
            logger.warning(f"Network error querying Ryanair for {origin}->{arrival_airport}: {exc}")
            return []
        except Exception as exc:
            logger.debug(f"Failed parsing Ryanair fares for {origin}->{arrival_airport}: {exc}")
            return []

    def _parse_fares(
        self, origin: str, target: Optional[SearchTarget], fares: list, adults: int = 1
    ) -> List[FlightDeal]:
        pax = max(1, min(9, int(adults)))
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
                    raw_total = float(summary_price["value"])
                    currency = (summary_price.get("currencyCode") or self.currency).upper()
                elif out_price is not None and in_price is not None:
                    raw_total = float(out_price) + float(in_price)
                    currency = (
                        (outbound.get("price") or {}).get("currencyCode") or self.currency
                    ).upper()
                else:
                    continue

                # Ryanair roundTripFares returns total across adultPaxCount -> normalize to per-person fare
                per_person_price = round(raw_total / pax, 2)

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
                    adults=pax,
                    price=per_person_price,
                    currency=currency,
                    booking_url=_build_ryanair_booking_url(
                        orig_ap, dest_ap, dep_date, ret_date, adults=pax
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
        """Query Ryanair live fares via daily calendar pairing (with roundTripFares fallback)."""
        from roamradar.providers.travelpayouts import generate_month_range

        months = generate_month_range(from_month, to_month)
        airports = get_airports_for_target(target.destination_code)
        today = date.today()
        semaphore = asyncio.Semaphore(8)

        should_close_client = False
        client = self._client
        if client is None:
            client = httpx.AsyncClient(timeout=15.0)
            should_close_client = True

        async def _discover_for_airport(ap: str) -> List[FlightDeal]:
            if self.use_daily_calendar:
                supported, cal_deals = await self._discover_airport_via_calendar(
                    client=client,
                    semaphore=semaphore,
                    origin=origin,
                    target=target,
                    arrival_airport=ap,
                    months=months,
                )
                if supported:
                    return cal_deals

            # Fallback to /roundTripFares per month when daily calendar isn't available
            fallback_tasks = []
            for month_str in months:
                m_start, m_end = _month_bounds(month_str, month_str)
                outbound_from = max(m_start, today + timedelta(days=1)) if m_end >= today else m_start
                if target.date_from:
                    outbound_from = max(outbound_from, target.date_from)
                outbound_to = min(m_end, target.date_to) if target.date_to else m_end
                if outbound_from > outbound_to:
                    continue
                inbound_from = outbound_from + timedelta(days=max(0, target.min_nights))
                inbound_to = outbound_to + timedelta(days=max(target.min_nights, target.max_nights))

                async def _bounded_rt(of=outbound_from, ot=outbound_to, inf=inbound_from, int_=inbound_to):
                    async with semaphore:
                        return await self._fetch_airport_fares(
                            client=client,
                            origin=origin,
                            target=target,
                            arrival_airport=ap,
                            outbound_from=of,
                            outbound_to=ot,
                            inbound_from=inf,
                            inbound_to=int_,
                        )

                fallback_tasks.append(_bounded_rt())

            res_list = await asyncio.gather(*fallback_tasks, return_exceptions=True)
            out: List[FlightDeal] = []
            for r in res_list:
                if isinstance(r, list):
                    out.extend(r)
            return out

        try:
            results = await asyncio.gather(
                *[_discover_for_airport(ap) for ap in airports],
                return_exceptions=True,
            )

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
        adults: int = 1,
    ) -> List[FlightDeal]:
        """Explore cheapest live Ryanair round-trip flights from origin to any destination."""
        pax = max(1, min(9, int(adults)))
        today = date.today()
        outbound_from = today + timedelta(days=1)
        outbound_to = today + timedelta(days=30 * max(1, months_ahead))
        inbound_from = outbound_from + timedelta(days=max(0, min_nights))
        inbound_to = outbound_to + timedelta(days=max(min_nights, max_nights))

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
            "adultPaxCount": pax,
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
            deals = self._parse_fares(origin, None, payload.get("fares", []), adults=pax)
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

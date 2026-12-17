"""FastAPI router providing REST API endpoints and dashboard HTML views."""

from datetime import date, datetime, timezone
from pathlib import Path
import re
import statistics
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from roamradar.config import settings
from roamradar.core.airports import (
    get_airport_label,
    get_google_flights_arrival_id,
    get_target_country_code,
    get_target_metadata,
    resolve_location_input,
    search_locations,
)
from roamradar.core.models import FlightDeal, SearchTarget
from roamradar.core.world_data import get_country, get_top_airports_for_country
from roamradar.db.database import SessionLocal
from roamradar.db.repository import (
    delete_target,
    get_all_targets,
    get_app_setting,
    get_check_run,
    get_deal_price_history,
    get_deals,
    get_monthly_baselines_for_destination,
    get_monthly_baselines_map,
    get_recent_runs,
    get_route_price_trend,
    get_target_by_id,
    record_price_snapshot,
    save_deal,
    set_app_setting,
    toggle_deal_pinned,
    toggle_target_enabled,
    upsert_route_monthly_baseline,
    upsert_target,
)
from roamradar.db.schema import CountryVisitORM, DiscoveredDealORM
from roamradar.db.travel_repository import get_wishlist_country_codes, sync_wishlist_targets
from roamradar.providers.ryanair import RyanairDirectProvider
from roamradar.providers.serpapi import SerpApiGoogleFlightsProvider

router = APIRouter()

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def get_db_session():
    """Dependency to provide a database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class TargetPayload(BaseModel):
    destination_code: Optional[str] = Field(None, min_length=2, max_length=10)
    destination_name: Optional[str] = Field(None, min_length=1, max_length=100)
    query: Optional[str] = Field(None, max_length=100)
    max_price: float = Field(..., gt=0)
    min_nights: int = Field(2, ge=0)
    max_nights: int = Field(7, ge=0)
    window_months: int = Field(6, ge=1, le=12)
    adults: int = Field(1, ge=1, le=9)
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    weekends_only: bool = False
    direct_only: bool = True
    enabled: bool = True


class SettingsUpdatePayload(BaseModel):
    origin: Optional[str] = Field(None, min_length=2, max_length=80)
    adults: Optional[int] = Field(None, ge=1, le=9)
    scan_interval_minutes: Optional[int] = Field(None, ge=15, le=1440)
    max_verifications_per_scan: Optional[int] = Field(None, ge=1, le=50)


def _rewrite_booking_url_adults(url: Optional[str], adults: int) -> Optional[str]:
    """Adjust Ryanair and Aviasales booking URLs so the selected passenger count is pre-filled."""
    if not url:
        return url
    pax = max(1, min(9, int(adults)))
    if "ryanair.com" in url:
        if "adults=" in url:
            return re.sub(r"adults=\d+", f"adults={pax}", url)
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}adults={pax}"
    if "aviasales.com/search/" in url:
        # Format: /search/BUD1501BRU18011?... -> trailing digit before ? is adult count
        return re.sub(r"(/search/[A-Z]{3}\d{4}[A-Z]{3}\d{4})\d", rf"\g<1>{pax}", url)
    return url


def target_to_dict(
    t,
    monthly_baselines: Optional[List[Dict[str, Any]]] = None,
    wishlist_codes: Optional[set] = None,
) -> Dict[str, Any]:
    meta = get_target_metadata(t.destination_code)
    baselines = monthly_baselines if monthly_baselines is not None else []
    typical_median = (
        round(statistics.median([b["median_price"] for b in baselines]), 2)
        if baselines
        else None
    )
    country_code = meta.get("country_code") or get_target_country_code(t.destination_code)
    category = getattr(t, "category", "custom") or "custom"
    wl = wishlist_codes or set()
    is_wishlist = category == "wishlist" or (country_code in wl if country_code else False)
    return {
        "id": t.id,
        "destination_code": t.destination_code,
        "destination_name": t.destination_name,
        "category": category,
        "country_code": country_code,
        "is_wishlist": is_wishlist,
        "kind": meta.get("kind", "city"),
        "flag": meta.get("flag", "✈️"),
        "cities_summary": meta.get("cities_summary", t.destination_name),
        "subtitle": meta.get("subtitle", ""),
        "airports": meta.get("airports", [t.destination_code]),
        "max_price": t.max_price,
        "min_nights": t.min_nights,
        "max_nights": t.max_nights,
        "window_months": t.window_months,
        "adults": int(getattr(t, "adults", 1) or 1),
        "date_from": t.date_from.isoformat() if getattr(t, "date_from", None) else None,
        "date_to": t.date_to.isoformat() if getattr(t, "date_to", None) else None,
        "weekends_only": bool(getattr(t, "weekends_only", False)),
        "direct_only": bool(getattr(t, "direct_only", True)),
        "enabled": t.enabled,
        "typical_median": typical_median,
        "monthly_baselines": baselines,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }


def _iso_dt(val) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            return val.replace(tzinfo=timezone.utc).isoformat()
        return val.isoformat()
    return str(val)


def deal_to_dict(
    d,
    baselines_map: Optional[Dict[tuple, Dict[str, Any]]] = None,
    adults: Optional[int] = None,
    wishlist_codes: Optional[set] = None,
) -> Dict[str, Any]:
    pax = max(1, min(9, int(adults if adults is not None else getattr(d, "adults", 1) or 1)))
    orig_ap = (getattr(d, "origin_airport", None) or d.origin).upper()
    dest_ap = (getattr(d, "destination_airport", None) or d.destination).upper()

    dep_str = (
        d.departure_date.isoformat()
        if hasattr(d.departure_date, "isoformat")
        else str(d.departure_date)
    )
    ret_str = (
        d.return_date.isoformat()
        if hasattr(d.return_date, "isoformat")
        else str(d.return_date)
    )

    google_dest = get_google_flights_arrival_id(d.destination, dest_ap)
    google_query_dest = google_dest.split(",")[0] if "," in google_dest else google_dest
    pax_suffix = f"%20for%20{pax}%20adults" if pax > 1 else ""
    google_url = (
        f"https://www.google.com/travel/flights?q=Flights%20to%20{google_query_dest}"
        f"%20from%20{orig_ap}%20on%20{dep_str}%20through%20{ret_str}{pax_suffix}"
    )

    transfers = int(getattr(d, "transfers", 0) or 0)
    return_transfers = int(getattr(d, "return_transfers", 0) or 0)
    prev_price = getattr(d, "previous_price", None)
    lowest_price = getattr(d, "lowest_price", None)
    price_change = (
        round(float(d.price) - float(prev_price), 2)
        if prev_price is not None and abs(float(d.price) - float(prev_price)) >= 0.01
        else None
    )

    dest_meta = get_target_metadata(dest_ap)
    dest_country_code = (
        dest_meta.get("country_code")
        or get_target_country_code(dest_ap)
        or get_target_country_code(d.destination)
    )
    dest_country_info = get_country(dest_country_code) if dest_country_code else None
    is_wishlist = bool(dest_country_code and wishlist_codes and dest_country_code in wishlist_codes)

    typical_month_price: Optional[float] = None
    vs_typical_pct: Optional[int] = None
    typical_sample_count: Optional[int] = None
    if baselines_map:
        ym = dep_str[:7]
        b = baselines_map.get((dest_ap, ym))
        if b and b.get("median_price"):
            typical_month_price = float(b["median_price"])
            typical_sample_count = int(b.get("sample_count") or 0)
            if typical_month_price > 0:
                vs_typical_pct = round(
                    ((float(d.price) - typical_month_price) / typical_month_price) * 100
                )

    per_person = float(d.price)
    total_price = round(per_person * pax, 2)

    return {
        "id": getattr(d, "id", None),
        "target_id": getattr(d, "target_id", None),
        "origin": d.origin,
        "destination": d.destination,
        "origin_airport": orig_ap,
        "destination_airport": dest_ap,
        "destination_airport_name": get_airport_label(dest_ap),
        "destination_city_name": dest_meta.get("name", get_airport_label(dest_ap)),
        "destination_country_code": dest_country_code,
        "destination_country_name": (
            dest_country_info.get("name") if dest_country_info else dest_meta.get("country")
        ),
        "destination_flag": dest_meta.get("flag", "✈️"),
        "is_wishlist": is_wishlist,
        "departure_date": dep_str,
        "return_date": ret_str,
        "outbound_departure_time": getattr(d, "outbound_departure_time", None),
        "return_departure_time": getattr(d, "return_departure_time", None),
        "duration_nights": d.duration_nights,
        "airline": d.airline,
        "flight_number": d.flight_number,
        "transfers": transfers,
        "return_transfers": return_transfers,
        "is_direct": transfers == 0 and return_transfers == 0,
        "adults": pax,
        "price": per_person,
        "total_price": total_price,
        "previous_price": float(prev_price) if prev_price is not None else None,
        "lowest_price": float(lowest_price) if lowest_price is not None else per_person,
        "price_change": price_change,
        "typical_month_price": typical_month_price,
        "typical_total_price": round(typical_month_price * pax, 2) if typical_month_price is not None else None,
        "vs_typical_pct": vs_typical_pct,
        "typical_sample_count": typical_sample_count,
        "currency": d.currency,
        "booking_url": _rewrite_booking_url_adults(d.booking_url, pax),
        "google_flights_url": google_url,
        "is_verified": bool(d.is_verified),
        "is_pinned": bool(getattr(d, "is_pinned", False)),
        "source": getattr(d, "source", "unknown") or "unknown",
        "source_gate": getattr(d, "source_gate", None),
        "status": getattr(d, "status", "active") or "active",
        "price_updated_at": _iso_dt(getattr(d, "price_updated_at", None)),
        "verified_at": _iso_dt(getattr(d, "verified_at", None)),
        "discovered_at": _iso_dt(getattr(d, "discovered_at", None)),
    }


def run_to_dict(r) -> Dict[str, Any]:
    return {
        "id": r.id,
        "started_at": _iso_dt(r.started_at),
        "completed_at": _iso_dt(r.completed_at),
        "routes_scanned": r.routes_scanned,
        "deals_found": r.deals_found,
        "new_qualifying_deals": r.new_qualifying_deals,
        "status": r.status,
        "error_message": r.error_message,
    }


@router.get("/", response_class=HTMLResponse)
async def dashboard_view(request: Request):
    """Render the primary single-page RoamRadar dashboard."""
    engine = getattr(request.app.state, "engine", None)
    origin = getattr(engine, "origin", settings.DEFAULT_ORIGIN) if engine else settings.DEFAULT_ORIGIN
    adults = getattr(engine, "adults", settings.DEFAULT_ADULTS) if engine else settings.DEFAULT_ADULTS
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "origin": origin,
            "adults": adults,
            "max_verifications_per_scan": settings.MAX_VERIFICATIONS_PER_SCAN,
        },
    )


@router.get("/health")
def health_check(request: Request, db: Session = Depends(get_db_session)) -> Dict[str, Any]:
    """Basic health check verifying DB access and background scheduler state."""
    targets_count = len(get_all_targets(db))
    scheduler = getattr(request.app.state, "scheduler", None)
    return {
        "status": "ok",
        "targets_count": targets_count,
        "scheduler_running": bool(scheduler and scheduler.is_running),
    }


@router.get("/api/locations/suggest")
def suggest_locations(
    q: str = Query("", max_length=80),
    limit: int = Query(10, ge=1, le=25),
) -> List[Dict[str, Any]]:
    """Return live city and country autocomplete suggestions for adding targets."""
    return search_locations(q, limit=limit)


@router.get("/api/targets")
def list_targets(
    request: Request,
    category: Optional[str] = Query(None, max_length=20),
    db: Session = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """Return all search targets (auto-syncing Travel Map wishlist countries) enriched with baselines."""
    engine = getattr(request.app.state, "engine", None)
    origin = getattr(engine, "origin", settings.DEFAULT_ORIGIN) if engine else settings.DEFAULT_ORIGIN
    sync_wishlist_targets(db, origin=origin)
    wishlist_codes = get_wishlist_country_codes(db)
    targets = get_all_targets(db)
    serialized = [
        target_to_dict(
            t,
            monthly_baselines=get_monthly_baselines_for_destination(
                db, t.destination_code, origin=origin
            ),
            wishlist_codes=wishlist_codes,
        )
        for t in targets
    ]
    if category == "wishlist":
        return [t for t in serialized if t["is_wishlist"]]
    if category == "custom":
        return [t for t in serialized if t["category"] != "wishlist"]
    return serialized


@router.get("/api/targets/wishlist")
def get_wishlist_category(
    request: Request, db: Session = Depends(get_db_session)
) -> Dict[str, Any]:
    """Return Travel Map wishlist countries, synced wishlist targets, and all matching flight deals."""
    engine = getattr(request.app.state, "engine", None)
    origin = getattr(engine, "origin", settings.DEFAULT_ORIGIN) if engine else settings.DEFAULT_ORIGIN
    sync_wishlist_targets(db, origin=origin)
    wishlist_codes = get_wishlist_country_codes(db)

    all_targets = get_all_targets(db)
    targets_by_id = {t.id: t for t in all_targets}
    baselines_map = get_monthly_baselines_map(db, origin=origin)

    wishlist_targets = []
    target_by_country: Dict[str, Dict[str, Any]] = {}
    for t in all_targets:
        td = target_to_dict(
            t,
            monthly_baselines=get_monthly_baselines_for_destination(
                db, t.destination_code, origin=origin
            ),
            wishlist_codes=wishlist_codes,
        )
        if td["is_wishlist"]:
            wishlist_targets.append(td)
            if td["destination_code"] in wishlist_codes:
                target_by_country[td["destination_code"]] = td

    raw_deals = get_deals(db, include_expired=False, limit=500)
    wishlist_deals = []
    deals_by_country: Dict[str, List[Dict[str, Any]]] = {}
    for d in raw_deals:
        pax = (
            int(getattr(targets_by_id[d.target_id], "adults", 1) or 1)
            if d.target_id and d.target_id in targets_by_id
            else int(getattr(d, "adults", 1) or 1)
        )
        dd = deal_to_dict(d, baselines_map=baselines_map, adults=pax, wishlist_codes=wishlist_codes)
        if dd["is_wishlist"]:
            wishlist_deals.append(dd)
            cc = dd["destination_country_code"]
            if cc:
                deals_by_country.setdefault(cc, []).append(dd)

    countries = []
    for code in sorted(wishlist_codes):
        meta = get_country(code) or {}
        top_airports = get_top_airports_for_country(code, limit=3)
        c_deals = deals_by_country.get(code, [])
        t_info = target_by_country.get(code)
        countries.append(
            {
                "code": code,
                "name": meta.get("name", code),
                "flag": meta.get("flag", "✈️"),
                "continent": meta.get("continent"),
                "airports": top_airports,
                "has_airports": bool(top_airports),
                "target_id": t_info["id"] if t_info else None,
                "deals_count": len(c_deals),
                "cheapest_price": min((x["price"] for x in c_deals), default=None),
            }
        )
    countries.sort(key=lambda c: c["name"])

    return {
        "countries": countries,
        "targets": wishlist_targets,
        "deals": wishlist_deals,
    }


@router.post("/api/targets/wishlist/scan")
async def scan_wishlist_targets(
    request: Request,
    verify: bool = Query(False),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Sync and scan all enabled targets corresponding to Travel Map wishlist countries."""
    engine = getattr(request.app.state, "engine", None)
    if not engine:
        raise HTTPException(status_code=503, detail="MonitoringEngine is not initialized")
    if engine.is_scanning:
        raise HTTPException(status_code=409, detail="A scan is already in progress.")

    origin = getattr(engine, "origin", settings.DEFAULT_ORIGIN)
    sync_wishlist_targets(db, origin=origin)
    wishlist_codes = get_wishlist_country_codes(db)

    if not wishlist_codes:
        return {
            "status": "no_wishlist_countries",
            "routes_scanned": 0,
            "deals_found": 0,
            "wishlist_countries": [],
        }

    target_ids = [
        t.id
        for t in get_all_targets(db)
        if t.enabled
        and (
            getattr(t, "category", "custom") == "wishlist"
            or get_target_country_code(t.destination_code) in wishlist_codes
        )
    ]

    if not target_ids:
        return {
            "status": "no_scannable_targets",
            "routes_scanned": 0,
            "deals_found": 0,
            "wishlist_countries": sorted(wishlist_codes),
        }

    summary = await engine.run_scan(verify=verify, target_ids_filter=target_ids)
    if summary.get("status") == "already_running":
        raise HTTPException(status_code=409, detail="A scan is already in progress.")

    return {
        "run_id": summary.get("run_id"),
        "status": summary.get("status"),
        "routes_scanned": summary.get("routes_scanned", 0),
        "deals_found": summary.get("deals_found", 0),
        "verifications_used": summary.get("verifications_used", 0),
        "wishlist_countries": sorted(wishlist_codes),
    }


@router.post("/api/targets")
def create_or_update_target(
    payload: TargetPayload, db: Session = Depends(get_db_session)
) -> Dict[str, Any]:
    """Create or update a search target by city name, country name, or IATA/country code."""
    if payload.max_nights < payload.min_nights:
        raise HTTPException(
            status_code=400,
            detail="max_nights must be greater than or equal to min_nights",
        )
    if payload.date_from and payload.date_to and payload.date_to < payload.date_from:
        raise HTTPException(
            status_code=400,
            detail="End date must be on or after start date",
        )

    resolved = resolve_location_input(
        destination_code=payload.destination_code,
        destination_name=payload.destination_name,
        query=payload.query,
    )
    if not resolved:
        raise HTTPException(
            status_code=400,
            detail="Could not recognize city or country. Select a suggestion from the dropdown or enter a 3-letter airport code.",
        )

    data = payload.model_dump(exclude={"query"})
    data["destination_code"] = resolved["destination_code"]
    data["destination_name"] = resolved["destination_name"]

    target = upsert_target(db, data)
    return target_to_dict(target, wishlist_codes=get_wishlist_country_codes(db))


@router.delete("/api/targets/{target_id}")
def remove_target(target_id: int, db: Session = Depends(get_db_session)) -> Dict[str, Any]:
    """Delete a search target by ID (clearing Travel Map wishlist status if it was an auto-synced wishlist target)."""
    target = get_target_by_id(db, target_id)
    if not target:
        raise HTTPException(status_code=404, detail="Target not found")
    was_wishlist = getattr(target, "category", "custom") == "wishlist"
    dest_code = target.destination_code.upper()
    deleted = delete_target(db, target_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Target not found")
    if was_wishlist:
        visit = db.get(CountryVisitORM, dest_code)
        if visit and visit.status == "wishlist":
            db.delete(visit)
            db.commit()
    return {"status": "success", "deleted_id": target_id, "removed_from_wishlist": was_wishlist}


@router.patch("/api/targets/{target_id}/toggle")
def toggle_target(target_id: int, db: Session = Depends(get_db_session)) -> Dict[str, Any]:
    """Toggle enabled status of a search target."""
    updated = toggle_target_enabled(db, target_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Target not found")
    return target_to_dict(updated, wishlist_codes=get_wishlist_country_codes(db))


@router.post("/api/targets/{target_id}/scan")
async def scan_single_target(
    target_id: int,
    request: Request,
    verify: bool = Query(False),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Run an immediate focused scan for a single destination target."""
    target = get_target_by_id(db, target_id)
    if not target:
        raise HTTPException(status_code=404, detail="Target not found")

    engine = getattr(request.app.state, "engine", None)
    if not engine:
        raise HTTPException(status_code=503, detail="MonitoringEngine is not initialized")
    if engine.is_scanning:
        raise HTTPException(status_code=409, detail="A scan is already in progress.")

    summary = await engine.run_scan(verify=verify, target_id_filter=target_id)
    if summary.get("status") == "already_running":
        raise HTTPException(status_code=409, detail="A scan is already in progress.")

    return {
        "run_id": summary.get("run_id"),
        "target_id": target_id,
        "destination_code": target.destination_code,
        "destination_name": target.destination_name,
        "status": summary.get("status"),
        "deals_found": summary.get("deals_found", 0),
        "verifications_used": summary.get("verifications_used", 0),
    }


@router.post("/api/targets/{target_id}/calendar-scan")
async def calendar_scan_target(
    target_id: int,
    request: Request,
    trip_days: Optional[int] = Query(None, ge=1, le=21),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Spend 1 SerpApi credit to pull up to 60 days of live all-airline Google Flights prices."""
    target_orm = get_target_by_id(db, target_id)
    if not target_orm:
        raise HTTPException(status_code=404, detail="Target not found")

    engine = getattr(request.app.state, "engine", None)
    verification_provider = getattr(engine, "verification_provider", None) if engine else None
    if not isinstance(verification_provider, SerpApiGoogleFlightsProvider) or not verification_provider.api_key:
        raise HTTPException(
            status_code=400,
            detail="SerpApi key is not configured. Add SERPAPI_API_KEY in .env to run Google Flights Calendar scans.",
        )

    origin = getattr(engine, "origin", settings.DEFAULT_ORIGIN) if engine else settings.DEFAULT_ORIGIN
    target_adults = int(getattr(target_orm, "adults", 1) or 1)
    target_model = SearchTarget(
        destination_code=target_orm.destination_code,
        destination_name=target_orm.destination_name,
        max_price=target_orm.max_price,
        min_nights=target_orm.min_nights,
        max_nights=target_orm.max_nights,
        window_months=target_orm.window_months,
        adults=target_adults,
        date_from=getattr(target_orm, "date_from", None),
        date_to=getattr(target_orm, "date_to", None),
        weekends_only=bool(getattr(target_orm, "weekends_only", False)),
        direct_only=bool(getattr(target_orm, "direct_only", True)),
        enabled=True,
    )

    deals = await verification_provider.discover_calendar_deals(
        origin=origin,
        target=target_model,
        trip_days=trip_days,
        adults=target_adults,
    )

    saved_count = 0
    for deal in deals:
        save_deal(db, deal, target_id=target_orm.id)
        saved_count += 1

    for b in verification_provider.consume_monthly_baselines():
        upsert_route_monthly_baseline(
            db,
            origin=b["origin"],
            destination_airport=b["destination_airport"],
            month=b["month"],
            median_price=b["median_price"],
            min_price=b["min_price"],
            sample_count=b["sample_count"],
            p25_price=b.get("p25_price"),
            currency=b.get("currency", "EUR"),
            source=b.get("source", "google_flights"),
        )

    return {
        "target_id": target_orm.id,
        "destination_code": target_orm.destination_code,
        "destination_name": target_orm.destination_name,
        "credits_used": 1,
        "deals_found": saved_count,
    }


@router.get("/api/routes/{destination_code}/trend")
def get_route_trend_endpoint(
    destination_code: str,
    request: Request,
    days: int = Query(30, ge=1, le=180),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Return 30-day route-level best/average price trend, unfiltered monthly medians, and verdict."""
    engine = getattr(request.app.state, "engine", None)
    origin = getattr(engine, "origin", settings.DEFAULT_ORIGIN) if engine else settings.DEFAULT_ORIGIN
    trend = get_route_price_trend(db, destination_code, days=days, origin=origin)
    meta = get_target_metadata(destination_code)
    return {
        **trend,
        "name": meta.get("name", destination_code),
        "flag": meta.get("flag", "✈️"),
    }


@router.get("/api/deals")
def list_deals(
    request: Request,
    destination: Optional[str] = None,
    verified_only: bool = False,
    direct_only: bool = False,
    pinned_only: bool = False,
    wishlist_only: bool = False,
    source: Optional[str] = None,
    include_expired: bool = False,
    adults: Optional[int] = Query(None, ge=1, le=9),
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """Return discovered flight deals enriched with monthly medians, passenger totals, and wishlist status."""
    engine = getattr(request.app.state, "engine", None)
    origin = getattr(engine, "origin", settings.DEFAULT_ORIGIN) if engine else settings.DEFAULT_ORIGIN
    baselines_map = get_monthly_baselines_map(db, origin=origin)
    targets_by_id = {t.id: t for t in get_all_targets(db)}
    wishlist_codes = get_wishlist_country_codes(db)
    deals = get_deals(
        db,
        destination=destination,
        verified_only=verified_only,
        direct_only=direct_only,
        pinned_only=pinned_only,
        source=source,
        include_expired=include_expired,
        limit=limit,
    )
    out = []
    for d in deals:
        if adults is not None:
            pax = adults
        elif d.target_id and d.target_id in targets_by_id:
            pax = int(getattr(targets_by_id[d.target_id], "adults", 1) or 1)
        else:
            pax = int(getattr(d, "adults", 1) or 1)
        dd = deal_to_dict(
            d,
            baselines_map=baselines_map,
            adults=pax,
            wishlist_codes=wishlist_codes,
        )
        if wishlist_only and not dd["is_wishlist"]:
            continue
        out.append(dd)
    return out


@router.patch("/api/deals/{deal_id}/pin")
def toggle_pin_deal_endpoint(
    deal_id: int,
    request: Request,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Pin or unpin a specific flight deal to the user's watchlist."""
    updated = toggle_deal_pinned(db, deal_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Deal not found")
    engine = getattr(request.app.state, "engine", None)
    origin = getattr(engine, "origin", settings.DEFAULT_ORIGIN) if engine else settings.DEFAULT_ORIGIN
    baselines_map = get_monthly_baselines_map(db, origin=origin)
    target = get_target_by_id(db, updated.target_id) if updated.target_id else None
    pax = int(getattr(target, "adults", None) or getattr(updated, "adults", 1) or 1)
    return deal_to_dict(updated, baselines_map=baselines_map, adults=pax)


@router.get("/api/deals/{deal_id}/history")
def get_deal_history_endpoint(
    deal_id: int,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Return chronological price history snapshots for a single deal."""
    deal_orm = db.query(DiscoveredDealORM).filter(DiscoveredDealORM.id == deal_id).first()
    if not deal_orm:
        raise HTTPException(status_code=404, detail="Deal not found")

    snapshots = get_deal_price_history(db, deal_id, limit=limit)
    return {
        "deal": deal_to_dict(deal_orm),
        "history": [
            {
                "id": s.id,
                "price": float(s.price),
                "currency": s.currency,
                "source": s.source,
                "is_verified": bool(s.is_verified),
                "recorded_at": _iso_dt(s.recorded_at),
            }
            for s in snapshots
        ],
    }


@router.post("/api/deals/{deal_id}/verify")
async def verify_deal_endpoint(
    deal_id: int,
    request: Request,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Verify live price and availability for an individual flight deal on exact airports."""
    deal_orm = db.query(DiscoveredDealORM).filter(DiscoveredDealORM.id == deal_id).first()
    if not deal_orm:
        raise HTTPException(status_code=404, detail="Deal not found")

    engine = getattr(request.app.state, "engine", None)
    verification_provider = getattr(engine, "verification_provider", None) if engine else None

    if not verification_provider:
        return {
            "verified": False,
            "message": "No verification provider available.",
            "deal": deal_to_dict(deal_orm),
        }

    if isinstance(verification_provider, SerpApiGoogleFlightsProvider) and not verification_provider.api_key:
        return {
            "verified": False,
            "message": "No SerpApi key configured in .env. Click 'Google Flights' to view live price in browser.",
            "deal": deal_to_dict(deal_orm),
        }

    flight_deal = FlightDeal(
        origin=deal_orm.origin,
        destination=deal_orm.destination,
        origin_airport=deal_orm.origin_airport or deal_orm.origin,
        destination_airport=deal_orm.destination_airport or deal_orm.destination,
        departure_date=deal_orm.departure_date,
        return_date=deal_orm.return_date,
        outbound_departure_time=deal_orm.outbound_departure_time,
        return_departure_time=deal_orm.return_departure_time,
        airline=deal_orm.airline,
        flight_number=deal_orm.flight_number,
        transfers=deal_orm.transfers,
        return_transfers=deal_orm.return_transfers,
        price=deal_orm.price,
        currency=deal_orm.currency,
        booking_url=deal_orm.booking_url,
        is_verified=deal_orm.is_verified,
        source=deal_orm.source or "unknown",
        source_gate=deal_orm.source_gate,
        lowest_price=deal_orm.lowest_price,
        discovered_at=deal_orm.discovered_at,
    )

    try:
        old_price = float(deal_orm.price)
        target_orm = get_target_by_id(db, deal_orm.target_id) if deal_orm.target_id else None
        pax = int(getattr(target_orm, "adults", None) or getattr(deal_orm, "adults", 1) or 1)
        if isinstance(verification_provider, SerpApiGoogleFlightsProvider):
            verified_deal = await verification_provider.verify_deal(flight_deal, adults=pax)
        else:
            verified_deal = await verification_provider.verify_deal(flight_deal)
        now = datetime.now(timezone.utc)

        if verified_deal.is_verified:
            live_price = float(verified_deal.price)
            is_within_tolerance = live_price <= (old_price * 1.15)

            if abs(live_price - old_price) >= 0.01:
                deal_orm.previous_price = old_price
            deal_orm.price = live_price
            deal_orm.lowest_price = min(
                float(deal_orm.lowest_price) if deal_orm.lowest_price is not None else old_price,
                live_price,
            )
            deal_orm.airline = verified_deal.airline
            deal_orm.flight_number = verified_deal.flight_number
            if verified_deal.destination_airport:
                deal_orm.destination_airport = verified_deal.destination_airport
            if verified_deal.outbound_departure_time:
                deal_orm.outbound_departure_time = verified_deal.outbound_departure_time
            deal_orm.transfers = verified_deal.transfers
            deal_orm.adults = pax
            if verified_deal.booking_url:
                deal_orm.booking_url = verified_deal.booking_url
            deal_orm.source = "google_flights"
            deal_orm.source_gate = "Google Flights"
            deal_orm.price_updated_at = now
            deal_orm.verified_at = now

            if is_within_tolerance:
                deal_orm.is_verified = True
                deal_orm.status = "verified"
                status_label = "verified"
                message = f"Verified Live on Google Flights ({deal_orm.destination_airport}): €{live_price:.2f}"
            else:
                deal_orm.is_verified = False
                deal_orm.status = "price_increased"
                status_label = "price_increased"
                message = (
                    f"Price jumped to €{live_price:.2f} (was €{old_price:.2f}) "
                    f"on {deal_orm.origin_airport}→{deal_orm.destination_airport}."
                )

            db.commit()
            db.refresh(deal_orm)

            record_price_snapshot(
                db,
                deal_orm,
                price=live_price,
                source="google_flights",
                is_verified=is_within_tolerance,
                force=True,
            )

            deal_dict = deal_to_dict(deal_orm, adults=pax)
            deal_dict["old_price"] = old_price
            deal_dict["status_label"] = status_label

            return {
                "verified": is_within_tolerance,
                "status_label": status_label,
                "old_price": old_price,
                "live_price": live_price,
                "message": message,
                "deal": deal_dict,
            }

        return {
            "verified": False,
            "status_label": "unverified",
            "old_price": old_price,
            "live_price": old_price,
            "message": f"No live match found on Google Flights for {flight_deal.origin_airport}→{flight_deal.destination_airport}.",
            "deal": deal_to_dict(deal_orm),
        }
    except Exception as exc:
        return {
            "verified": False,
            "status_label": "error",
            "message": f"Verification error: {str(exc)}",
            "deal": deal_to_dict(deal_orm),
        }


@router.get("/api/explore")
async def explore_anywhere(
    request: Request,
    max_price: float = Query(60.0, gt=0, le=1000),
    min_nights: int = Query(2, ge=1, le=30),
    max_nights: int = Query(7, ge=1, le=30),
    months: int = Query(3, ge=1, le=6),
    adults: Optional[int] = Query(None, ge=1, le=9),
    limit: int = Query(20, ge=1, le=20),
) -> Dict[str, Any]:
    """Explore cheapest live direct Ryanair round-trips from origin to anywhere in Europe."""
    if max_nights < min_nights:
        raise HTTPException(status_code=400, detail="max_nights must be >= min_nights")

    engine = getattr(request.app.state, "engine", None)
    origin = getattr(engine, "origin", settings.DEFAULT_ORIGIN) if engine else settings.DEFAULT_ORIGIN
    pax = adults if adults is not None else (getattr(engine, "adults", settings.DEFAULT_ADULTS) if engine else settings.DEFAULT_ADULTS)

    provider = RyanairDirectProvider(currency=settings.DEFAULT_CURRENCY)
    deals = await provider.discover_anywhere(
        origin=origin,
        max_price=max_price,
        min_nights=min_nights,
        max_nights=max_nights,
        months_ahead=months,
        limit=limit,
        adults=pax,
    )
    deals.sort(key=lambda d: (d.price, d.departure_date))
    return {
        "origin": origin,
        "adults": pax,
        "source": "ryanair_direct",
        "count": len(deals),
        "deals": [deal_to_dict(d, adults=pax) for d in deals],
    }


@router.get("/api/runs")
def list_runs(
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """Return recent check runs."""
    runs = get_recent_runs(db, limit=limit)
    return [run_to_dict(r) for r in runs]


@router.get("/api/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db_session)) -> Dict[str, Any]:
    """Return a single monitoring check run by ID."""
    run = get_check_run(db, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Check run not found")
    return run_to_dict(run)


@router.get("/api/status")
def get_status(request: Request) -> Dict[str, Any]:
    """Return provider modes, scheduler status, and configuration summary."""
    engine = getattr(request.app.state, "engine", None)
    scheduler = getattr(request.app.state, "scheduler", None)
    notifier = getattr(request.app.state, "notifier", None)

    sources: List[str] = []
    if settings.ENABLE_RYANAIR_DIRECT:
        sources.append("ryanair_direct")
    if settings.TRAVELPAYOUTS_TOKEN:
        sources.append("travelpayouts")

    has_live_discovery = len(sources) > 0
    origin = getattr(engine, "origin", settings.DEFAULT_ORIGIN) if engine else settings.DEFAULT_ORIGIN
    adults = getattr(engine, "adults", settings.DEFAULT_ADULTS) if engine else settings.DEFAULT_ADULTS
    max_verif = getattr(engine, "max_verifications_per_scan", settings.MAX_VERIFICATIONS_PER_SCAN) if engine else settings.MAX_VERIFICATIONS_PER_SCAN
    interval_min = getattr(scheduler, "interval_minutes", settings.SCAN_INTERVAL_MINUTES) if scheduler else settings.SCAN_INTERVAL_MINUTES

    return {
        "discovery_mode": "live" if has_live_discovery else "mock",
        "discovery_sources": sources if sources else ["mock"],
        "verification_mode": "live" if bool(settings.SERPAPI_API_KEY) else "mock",
        "origin": origin,
        "origin_label": get_airport_label(origin),
        "adults": adults,
        "currency": settings.DEFAULT_CURRENCY,
        "max_verifications_per_scan": max_verif,
        "is_scanning": bool(engine and engine.is_scanning),
        "scheduler_enabled": bool(scheduler and scheduler.is_running),
        "scan_interval_minutes": interval_min,
        "next_scan_at": scheduler.next_run_iso if scheduler else None,
        "telegram_configured": bool(notifier and notifier.is_configured),
    }


@router.get("/api/quota")
async def get_quota(
    request: Request,
    refresh: bool = Query(False),
) -> Dict[str, Any]:
    """Return live API rate-limit and monthly verification quota status across providers."""
    engine = getattr(request.app.state, "engine", None)
    verification_provider = getattr(engine, "verification_provider", None) if engine else None
    per_scan_cap = (
        getattr(engine, "max_verifications_per_scan", settings.MAX_VERIFICATIONS_PER_SCAN)
        if engine
        else settings.MAX_VERIFICATIONS_PER_SCAN
    )

    google_info: Dict[str, Any] = {
        "configured": bool(settings.SERPAPI_API_KEY),
        "mode": "live" if isinstance(verification_provider, SerpApiGoogleFlightsProvider) and verification_provider.api_key else "mock",
        "plan_name": None,
        "monthly_limit": None,
        "used_this_month": None,
        "remaining": None,
        "hourly_used": None,
        "hourly_limit": None,
        "per_scan_cap": per_scan_cap,
    }

    if isinstance(verification_provider, SerpApiGoogleFlightsProvider) and verification_provider.api_key:
        account_quota = await verification_provider.get_account_quota(force_refresh=refresh)
        if account_quota:
            google_info.update(account_quota)

    return {
        "google_flights": google_info,
        "ryanair_direct": {
            "enabled": bool(settings.ENABLE_RYANAIR_DIRECT),
            "limit_label": "Unlimited (live direct)",
        },
        "travelpayouts": {
            "configured": bool(settings.TRAVELPAYOUTS_TOKEN),
            "limit_label": "Unlimited (soft rate limit)",
        },
    }


@router.get("/api/settings")
def get_runtime_settings(
    request: Request, db: Session = Depends(get_db_session)
) -> Dict[str, Any]:
    """Return editable local runtime preferences."""
    engine = getattr(request.app.state, "engine", None)
    scheduler = getattr(request.app.state, "scheduler", None)
    notifier = getattr(request.app.state, "notifier", None)

    origin = get_app_setting(db, "origin") or (
        getattr(engine, "origin", settings.DEFAULT_ORIGIN) if engine else settings.DEFAULT_ORIGIN
    )
    adults_raw = get_app_setting(db, "adults")
    adults = (
        int(adults_raw)
        if adults_raw and adults_raw.isdigit()
        else (getattr(engine, "adults", settings.DEFAULT_ADULTS) if engine else settings.DEFAULT_ADULTS)
    )
    interval_raw = get_app_setting(db, "scan_interval_minutes")
    interval_min = (
        int(interval_raw)
        if interval_raw and interval_raw.isdigit()
        else (getattr(scheduler, "interval_minutes", settings.SCAN_INTERVAL_MINUTES) if scheduler else settings.SCAN_INTERVAL_MINUTES)
    )
    cap_raw = get_app_setting(db, "max_verifications_per_scan")
    verif_cap = (
        int(cap_raw)
        if cap_raw and cap_raw.isdigit()
        else (getattr(engine, "max_verifications_per_scan", settings.MAX_VERIFICATIONS_PER_SCAN) if engine else settings.MAX_VERIFICATIONS_PER_SCAN)
    )

    return {
        "origin": origin,
        "origin_label": get_airport_label(origin),
        "adults": adults,
        "currency": settings.DEFAULT_CURRENCY,
        "scan_interval_minutes": interval_min,
        "max_verifications_per_scan": verif_cap,
        "telegram_configured": bool(notifier and notifier.is_configured),
        "travelpayouts_configured": bool(settings.TRAVELPAYOUTS_TOKEN),
        "serpapi_configured": bool(settings.SERPAPI_API_KEY),
    }


@router.patch("/api/settings")
def update_runtime_settings(
    payload: SettingsUpdatePayload,
    request: Request,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Update local origin airport, passenger count, scan interval, and verification cap without restarting."""
    engine = getattr(request.app.state, "engine", None)
    scheduler = getattr(request.app.state, "scheduler", None)

    if payload.origin is not None:
        resolved = resolve_location_input(query=payload.origin)
        if not resolved or resolved.get("kind") == "country":
            raw = payload.origin.strip().upper()
            if len(raw) == 3 and raw.isalpha():
                new_origin = raw
            else:
                raise HTTPException(
                    status_code=400,
                    detail="Origin must be a city or 3-letter airport code (e.g. Budapest, Vienna, BUD, VIE).",
                )
        else:
            airports = resolved.get("airports") or [resolved["destination_code"]]
            new_origin = airports[0]

        set_app_setting(db, "origin", new_origin)
        if engine is not None:
            engine.origin = new_origin

    if payload.adults is not None:
        set_app_setting(db, "adults", str(payload.adults))
        if engine is not None:
            engine.adults = payload.adults

    if payload.scan_interval_minutes is not None:
        set_app_setting(db, "scan_interval_minutes", str(payload.scan_interval_minutes))
        if scheduler is not None:
            scheduler.update_interval(payload.scan_interval_minutes)

    if payload.max_verifications_per_scan is not None:
        set_app_setting(db, "max_verifications_per_scan", str(payload.max_verifications_per_scan))
        if engine is not None:
            engine.max_verifications_per_scan = payload.max_verifications_per_scan

    return get_runtime_settings(request, db)


@router.post("/api/alerts/test")
async def send_test_alert(request: Request) -> Dict[str, Any]:
    """Send a test notification to verify Telegram alert delivery."""
    notifier = getattr(request.app.state, "notifier", None)
    if not notifier or not notifier.is_configured:
        raise HTTPException(
            status_code=400,
            detail="Telegram is not configured. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env.",
        )

    sent = await notifier.send_test_message()
    if not sent:
        raise HTTPException(status_code=502, detail="Failed to deliver Telegram test message.")
    return {"status": "sent", "channel": notifier.channel}


@router.post("/api/scan")
async def trigger_scan(
    request: Request,
    verify: bool = Query(False),
) -> Dict[str, Any]:
    """Trigger an on-demand monitoring scan."""
    engine = getattr(request.app.state, "engine", None)
    if not engine:
        raise HTTPException(status_code=503, detail="MonitoringEngine is not initialized")

    if engine.is_scanning:
        raise HTTPException(status_code=409, detail="A scan is already in progress.")

    should_verify = verify
    if not should_verify:
        try:
            body = await request.json()
            if isinstance(body, dict) and "verify" in body:
                should_verify = bool(body["verify"])
        except Exception:
            pass

    summary = await engine.run_scan(verify=should_verify)
    if summary.get("status") == "already_running":
        raise HTTPException(status_code=409, detail="A scan is already in progress.")

    qualifying = [
        d.model_dump(mode="json") if hasattr(d, "model_dump") else d
        for d in summary.get("new_qualifying_deals", [])
    ]
    all_deals = [
        d.model_dump(mode="json") if hasattr(d, "model_dump") else d
        for d in summary.get("all_deals", [])
    ]

    return {
        "run_id": summary.get("run_id"),
        "status": summary.get("status"),
        "routes_scanned": summary.get("routes_scanned"),
        "deals_found": summary.get("deals_found"),
        "verifications_used": summary.get("verifications_used", 0),
        "alerts_sent": summary.get("alerts_sent", 0),
        "new_qualifying_deals_count": summary.get("new_qualifying_deals_count"),
        "new_qualifying_deals": qualifying,
        "deals": all_deals,
    }

"""FastAPI router providing REST API endpoints and dashboard HTML views."""

from datetime import date, datetime
from typing import Any, Dict, List, Optional
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from roamradar.config import settings
from roamradar.core.models import FlightDeal
from roamradar.db.database import SessionLocal
from roamradar.db.repository import (
    delete_target,
    get_all_targets,
    get_deals,
    get_recent_runs,
    toggle_target_enabled,
    upsert_target,
)
from roamradar.db.schema import DiscoveredDealORM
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
    destination_code: str = Field(..., min_length=2, max_length=10)
    destination_name: str = Field(..., min_length=1, max_length=100)
    max_price: float = Field(..., gt=0)
    min_nights: int = Field(2, ge=0)
    max_nights: int = Field(7, ge=0)
    window_months: int = Field(6, ge=1, le=12)
    enabled: bool = True


def target_to_dict(t) -> Dict[str, Any]:
    return {
        "id": t.id,
        "destination_code": t.destination_code,
        "destination_name": t.destination_name,
        "max_price": t.max_price,
        "min_nights": t.min_nights,
        "max_nights": t.max_nights,
        "window_months": t.window_months,
        "enabled": t.enabled,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }


def deal_to_dict(d) -> Dict[str, Any]:
    google_url = getattr(d, "google_flights_url", None)
    if not google_url:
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
        google_url = (
            f"https://www.google.com/travel/flights?q=Flights%20to%20{d.destination}"
            f"%20from%20{d.origin}%20on%20{dep_str}%20through%20{ret_str}"
        )

    return {
        "id": d.id,
        "target_id": getattr(d, "target_id", None),
        "origin": d.origin,
        "destination": d.destination,
        "departure_date": d.departure_date.isoformat() if isinstance(d.departure_date, (date, datetime)) else str(d.departure_date),
        "return_date": d.return_date.isoformat() if isinstance(d.return_date, (date, datetime)) else str(d.return_date),
        "duration_nights": d.duration_nights,
        "airline": d.airline,
        "flight_number": d.flight_number,
        "price": d.price,
        "currency": d.currency,
        "booking_url": d.booking_url,
        "google_flights_url": google_url,
        "is_verified": d.is_verified,
        "discovered_at": d.discovered_at.isoformat() if d.discovered_at else None,
    }


def run_to_dict(r) -> Dict[str, Any]:
    return {
        "id": r.id,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        "routes_scanned": r.routes_scanned,
        "deals_found": r.deals_found,
        "new_qualifying_deals": r.new_qualifying_deals,
        "status": r.status,
        "error_message": r.error_message,
    }


@router.get("/", response_class=HTMLResponse)
async def dashboard_view(request: Request):
    """Render the primary single-page RoamRadar dashboard."""
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"origin": "BUD"},
    )


@router.get("/api/targets")
def list_targets(db: Session = Depends(get_db_session)) -> List[Dict[str, Any]]:
    """Return all search targets."""
    targets = get_all_targets(db)
    return [target_to_dict(t) for t in targets]


@router.post("/api/targets")
def create_or_update_target(
    payload: TargetPayload, db: Session = Depends(get_db_session)
) -> Dict[str, Any]:
    """Create or update a search target."""
    if payload.max_nights < payload.min_nights:
        raise HTTPException(
            status_code=400,
            detail="max_nights must be greater than or equal to min_nights",
        )
    target = upsert_target(db, payload.model_dump())
    return target_to_dict(target)


@router.delete("/api/targets/{target_id}")
def remove_target(target_id: int, db: Session = Depends(get_db_session)) -> Dict[str, Any]:
    """Delete a search target by ID."""
    deleted = delete_target(db, target_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Target not found")
    return {"status": "success", "deleted_id": target_id}


@router.patch("/api/targets/{target_id}/toggle")
def toggle_target(target_id: int, db: Session = Depends(get_db_session)) -> Dict[str, Any]:
    """Toggle enabled status of a search target."""
    updated = toggle_target_enabled(db, target_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Target not found")
    return target_to_dict(updated)


@router.get("/api/deals")
def list_deals(
    destination: Optional[str] = None,
    verified_only: bool = False,
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """Return recently discovered flight deals with optional filters."""
    deals = get_deals(
        db,
        destination=destination,
        verified_only=verified_only,
        limit=limit,
    )
    return [deal_to_dict(d) for d in deals]


@router.post("/api/deals/{deal_id}/verify")
async def verify_deal_endpoint(
    deal_id: int,
    request: Request,
    db: Session = Depends(get_db_session),
) -> Dict[str, Any]:
    """Verify live price and availability for an individual flight deal."""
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

    # Check if SerpApi provider is active without an API key
    if isinstance(verification_provider, SerpApiGoogleFlightsProvider) and not verification_provider.api_key:
        return {
            "verified": False,
            "message": "No SerpApi key configured in .env. Click 'Google Flights' to view live price in browser.",
            "deal": deal_to_dict(deal_orm),
        }

    flight_deal = FlightDeal(
        origin=deal_orm.origin,
        destination=deal_orm.destination,
        departure_date=deal_orm.departure_date,
        return_date=deal_orm.return_date,
        airline=deal_orm.airline,
        flight_number=deal_orm.flight_number,
        price=deal_orm.price,
        currency=deal_orm.currency,
        booking_url=deal_orm.booking_url,
        is_verified=deal_orm.is_verified,
        discovered_at=deal_orm.discovered_at,
    )

    try:
        old_price = float(deal_orm.price)
        verified_deal = await verification_provider.verify_deal(flight_deal)
        if verified_deal.is_verified:
            live_price = float(verified_deal.price)
            is_within_tolerance = live_price <= (old_price * 1.15)

            deal_orm.price = live_price
            deal_orm.airline = verified_deal.airline
            deal_orm.flight_number = verified_deal.flight_number
            if verified_deal.booking_url:
                deal_orm.booking_url = verified_deal.booking_url

            if is_within_tolerance:
                deal_orm.is_verified = True
                status_label = "verified"
                message = f"Verified Live on Google Flights: €{live_price:.2f}"
            else:
                deal_orm.is_verified = False
                status_label = "price_increased"
                message = f"Price jumped to €{live_price:.2f} (was €{old_price:.2f}). No longer a qualifying deal."

            db.commit()
            db.refresh(deal_orm)

            deal_dict = deal_to_dict(deal_orm)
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
        else:
            return {
                "verified": False,
                "status_label": "unverified",
                "old_price": old_price,
                "live_price": old_price,
                "message": "Could not confirm live price via Google Flights.",
                "deal": deal_to_dict(deal_orm),
            }
    except Exception as exc:
        return {
            "verified": False,
            "status_label": "error",
            "message": f"Verification error: {str(exc)}",
            "deal": deal_to_dict(deal_orm),
        }


@router.get("/api/runs")
def list_runs(
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db_session),
) -> List[Dict[str, Any]]:
    """Return recent check runs."""
    runs = get_recent_runs(db, limit=limit)
    return [run_to_dict(r) for r in runs]


@router.get("/api/status")
def get_status() -> Dict[str, Any]:
    """Return the provider mode status (live vs mock) and origin configuration."""
    return {
        "discovery_mode": "live" if bool(settings.TRAVELPAYOUTS_TOKEN) else "mock",
        "verification_mode": "live" if bool(settings.SERPAPI_API_KEY) else "mock",
        "origin": "BUD",
    }


@router.post("/api/scan")
async def trigger_scan(
    request: Request,
    verify: bool = Query(False),
) -> Dict[str, Any]:
    """Trigger an on-demand monitoring scan."""
    engine = getattr(request.app.state, "engine", None)
    if not engine:
        raise HTTPException(status_code=503, detail="MonitoringEngine is not initialized")

    should_verify = verify
    if not should_verify:
        try:
            body = await request.json()
            if isinstance(body, dict) and "verify" in body:
                should_verify = bool(body["verify"])
        except Exception:
            pass

    summary = await engine.run_scan(verify=should_verify)

    # Convert FlightDeal objects in summary to JSON-serializable dictionaries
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
        "new_qualifying_deals_count": summary.get("new_qualifying_deals_count"),
        "new_qualifying_deals": qualifying,
        "deals": all_deals,
    }

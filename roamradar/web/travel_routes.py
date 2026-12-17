"""Travel Map REST API: personal flight log, country statuses, airport search and passport stats."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from roamradar.core.world_data import countries_catalog, search_airports
from roamradar.db.travel_repository import (
    TravelValidationError,
    build_travel_summary,
    create_flight,
    delete_flight,
    get_flight,
    serialize_flight,
    set_country_status,
    update_flight,
)
from roamradar.web.routes import get_db_session

travel_router = APIRouter(prefix="/api/travel", tags=["travel"])


class FlightPayload(BaseModel):
    origin_iata: str = Field(..., min_length=3, max_length=10)
    destination_iata: str = Field(..., min_length=3, max_length=10)
    flight_date: Optional[date] = None
    return_date: Optional[date] = None
    is_round_trip: bool = False
    airline: Optional[str] = Field(None, max_length=100)
    notes: Optional[str] = Field(None, max_length=2000)


class CountryStatusPayload(BaseModel):
    status: Optional[str] = Field(None, max_length=20)


@travel_router.get("/summary")
def travel_summary(db: Session = Depends(get_db_session)):
    return build_travel_summary(db)


@travel_router.post("/flights", status_code=201)
def log_flight(payload: FlightPayload, db: Session = Depends(get_db_session)):
    try:
        flight = create_flight(db, payload.model_dump())
    except TravelValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"flight": serialize_flight(flight), "summary": build_travel_summary(db)}


@travel_router.get("/flights/{flight_id}")
def read_flight(flight_id: int, db: Session = Depends(get_db_session)):
    flight = get_flight(db, flight_id)
    if flight is None:
        raise HTTPException(status_code=404, detail="Flight not found")
    return serialize_flight(flight)


@travel_router.put("/flights/{flight_id}")
def edit_flight(flight_id: int, payload: FlightPayload, db: Session = Depends(get_db_session)):
    try:
        flight = update_flight(db, flight_id, payload.model_dump())
    except TravelValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if flight is None:
        raise HTTPException(status_code=404, detail="Flight not found")
    return {"flight": serialize_flight(flight), "summary": build_travel_summary(db)}


@travel_router.delete("/flights/{flight_id}")
def remove_flight(flight_id: int, db: Session = Depends(get_db_session)):
    if not delete_flight(db, flight_id):
        raise HTTPException(status_code=404, detail="Flight not found")
    return {"deleted": flight_id, "summary": build_travel_summary(db)}


@travel_router.put("/countries/{country_code}")
def update_country_status(
    country_code: str,
    payload: CountryStatusPayload,
    request: Request,
    db: Session = Depends(get_db_session),
):
    engine = getattr(request.app.state, "engine", None)
    origin = getattr(engine, "origin", None) if engine else None
    try:
        row = set_country_status(db, country_code, payload.status, origin=origin)
    except TravelValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    summary = build_travel_summary(db)
    code = country_code.strip().upper()
    return {
        "country_code": code,
        "status": row.status if row else None,
        "source": row.source if row else None,
        "country": summary["countries"].get(code),
        "summary": summary,
    }


@travel_router.get("/airports/search")
def airport_search(q: str = Query("", max_length=80), limit: int = Query(12, ge=1, le=50)):
    return search_airports(q, limit=limit)


@travel_router.get("/countries/catalog")
def country_catalog():
    return countries_catalog()

"""Travel Map persistence: personal flight log, country statuses, auto-sync rules, and passport stats."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Set

from sqlalchemy.orm import Session

from roamradar.core.world_data import (
    CONTINENTS,
    EARTH_CIRCUMFERENCE_KM,
    KM_PER_MILE,
    TOTAL_UN_COUNTRIES,
    airport_distance_km,
    continent_totals,
    enrich_airport,
    get_airport,
    get_country,
    get_top_airports_for_country,
    load_countries,
)
from roamradar.db.schema import CountryVisitORM, LoggedFlightORM, SearchTargetORM

VALID_STATUSES = {"visited", "lived", "wishlist"}
CLEAR_STATUSES = {"", "none", "null", "clear"}
SOURCE_MANUAL = "manual"
SOURCE_AUTO = "auto_flight"


class TravelValidationError(ValueError):
    """Raised for invalid user input (unknown airports, bad status, etc.)."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _flight_country_codes(flight: LoggedFlightORM) -> Set[str]:
    codes = set()
    for iata in (flight.origin_iata, flight.destination_iata):
        ap = get_airport(iata)
        if ap:
            codes.add(ap["country_code"])
    return codes


def _legs(flight: LoggedFlightORM) -> int:
    return 2 if flight.is_round_trip else 1


def _validate_airport(iata: str, label: str) -> str:
    code = (iata or "").strip().upper()
    if not get_airport(code):
        raise TravelValidationError(f"Unknown {label} airport code: '{iata}'")
    return code


# ---------------------------------------------------------------------------
# Country auto-sync rules
# ---------------------------------------------------------------------------
def sync_countries_for_codes(db: Session, codes: Iterable[str]) -> None:
    """Mark countries touched by a (new/edited) flight as visited without ever downgrading."""
    for code in {c.upper() for c in codes if c}:
        row = db.get(CountryVisitORM, code)
        if row is None:
            db.add(CountryVisitORM(country_code=code, status="visited", source=SOURCE_AUTO, updated_at=_now()))
        elif row.status == "wishlist":
            row.status = "visited"
            row.source = SOURCE_AUTO
            row.updated_at = _now()
        # visited / lived rows (manual or auto) are preserved untouched
    db.flush()


def referenced_country_codes(db: Session) -> Set[str]:
    codes: Set[str] = set()
    for flight in db.query(LoggedFlightORM).all():
        codes |= _flight_country_codes(flight)
    return codes


def prune_orphaned_auto_countries(db: Session) -> List[str]:
    """Delete auto_flight countries no longer referenced by any remaining flight. Manual rows are kept."""
    referenced = referenced_country_codes(db)
    removed = []
    for row in db.query(CountryVisitORM).filter(CountryVisitORM.source == SOURCE_AUTO).all():
        if row.country_code not in referenced:
            removed.append(row.country_code)
            db.delete(row)
    db.flush()
    return removed


# ---------------------------------------------------------------------------
# Wishlist <-> SearchTarget synchronization
# ---------------------------------------------------------------------------
def get_wishlist_country_codes(db: Session) -> Set[str]:
    """Return uppercase ISO alpha-2 country codes currently marked as wishlist on the Travel Map."""
    rows = (
        db.query(CountryVisitORM.country_code)
        .filter(CountryVisitORM.status == "wishlist")
        .all()
    )
    return {r[0].upper() for r in rows if r and r[0]}


def _origin_continent(origin: Optional[str]) -> str:
    if origin:
        ap = get_airport(origin)
        if ap:
            country = get_country(ap.get("country_code"))
            if country and country.get("continent"):
                return country["continent"]
    return "Europe"


def sync_wishlist_targets(
    db: Session, origin: Optional[str] = None, commit: bool = True
) -> Dict[str, List[str]]:
    """Keep category='wishlist' SearchTargetORM rows aligned with Travel Map wishlist countries.

    - Adds a country target (category='wishlist') for each wishlist country that has commercial
      airports and does not already have a target.
    - Removes category='wishlist' targets for countries no longer on the wishlist.
    - Never modifies or deletes user-created category='custom' targets.
    """
    wishlist_codes = get_wishlist_country_codes(db)
    existing_targets = {
        t.destination_code.upper(): t for t in db.query(SearchTargetORM).all()
    }
    home_continent = _origin_continent(origin)

    added: List[str] = []
    removed: List[str] = []

    for code in sorted(wishlist_codes):
        if code in existing_targets:
            continue
        country = get_country(code)
        if not country:
            continue
        if not get_top_airports_for_country(code, limit=3):
            continue
        same_region = country.get("continent") == home_continent
        db.add(
            SearchTargetORM(
                destination_code=code,
                destination_name=country["name"],
                category="wishlist",
                max_price=150.0 if same_region else 650.0,
                min_nights=2 if same_region else 4,
                max_nights=7 if same_region else 14,
                window_months=6,
                adults=1,
                direct_only=same_region,
                enabled=True,
            )
        )
        added.append(code)

    for code, target in existing_targets.items():
        if getattr(target, "category", "custom") == "wishlist" and code not in wishlist_codes:
            db.delete(target)
            removed.append(code)

    db.flush()
    if commit and (added or removed):
        db.commit()
    return {"added": added, "removed": removed}


# ---------------------------------------------------------------------------
# Flight CRUD
# ---------------------------------------------------------------------------
def list_flights(db: Session) -> List[LoggedFlightORM]:
    flights = db.query(LoggedFlightORM).all()
    # Newest first: dated flights by date desc, undated ones after (most recently logged first)
    return sorted(
        flights,
        key=lambda f: (f.flight_date is not None, f.flight_date or date.min, f.id or 0),
        reverse=True,
    )


def get_flight(db: Session, flight_id: int) -> Optional[LoggedFlightORM]:
    return db.get(LoggedFlightORM, flight_id)


def _apply_flight_fields(flight: LoggedFlightORM, data: Dict[str, Any]) -> None:
    origin = _validate_airport(data.get("origin_iata"), "origin")
    destination = _validate_airport(data.get("destination_iata"), "destination")
    if origin == destination:
        raise TravelValidationError("Origin and destination must be different airports")

    is_round_trip = bool(data.get("is_round_trip", False))
    flight_date = data.get("flight_date")
    return_date = data.get("return_date") if is_round_trip else None
    if flight_date and return_date and return_date < flight_date:
        raise TravelValidationError("Return date cannot be before the flight date")

    airline = (data.get("airline") or "").strip() or None
    notes = (data.get("notes") or "").strip() or None

    flight.origin_iata = origin
    flight.destination_iata = destination
    flight.flight_date = flight_date
    flight.return_date = return_date
    flight.is_round_trip = is_round_trip
    flight.airline = airline[:100] if airline else None
    flight.notes = notes
    flight.distance_km = airport_distance_km(origin, destination) or 0.0


def create_flight(db: Session, data: Dict[str, Any]) -> LoggedFlightORM:
    flight = LoggedFlightORM()
    _apply_flight_fields(flight, data)
    db.add(flight)
    db.flush()
    sync_countries_for_codes(db, _flight_country_codes(flight))
    sync_wishlist_targets(db, commit=False)
    db.commit()
    db.refresh(flight)
    return flight


def update_flight(db: Session, flight_id: int, data: Dict[str, Any]) -> Optional[LoggedFlightORM]:
    flight = get_flight(db, flight_id)
    if flight is None:
        return None
    old_route = (flight.origin_iata, flight.destination_iata)
    _apply_flight_fields(flight, data)
    flight.updated_at = _now()
    db.flush()
    if (flight.origin_iata, flight.destination_iata) != old_route:
        # Only re-mark countries when the route changed, so manually cleared countries stay cleared
        sync_countries_for_codes(db, _flight_country_codes(flight))
        prune_orphaned_auto_countries(db)
        sync_wishlist_targets(db, commit=False)
    db.commit()
    db.refresh(flight)
    return flight


def delete_flight(db: Session, flight_id: int) -> bool:
    flight = get_flight(db, flight_id)
    if flight is None:
        return False
    db.delete(flight)
    db.flush()
    prune_orphaned_auto_countries(db)
    db.commit()
    return True


# ---------------------------------------------------------------------------
# Manual country status
# ---------------------------------------------------------------------------
def set_country_status(
    db: Session, country_code: str, status: Optional[str], origin: Optional[str] = None
) -> Optional[CountryVisitORM]:
    code = (country_code or "").strip().upper()
    if not get_country(code):
        raise TravelValidationError(f"Unknown country code: '{country_code}'")
    normalized = (status or "").strip().lower()

    row = db.get(CountryVisitORM, code)
    if normalized in CLEAR_STATUSES:
        if row is not None:
            db.delete(row)
        db.flush()
        sync_wishlist_targets(db, origin=origin, commit=False)
        db.commit()
        return None
    if normalized not in VALID_STATUSES:
        raise TravelValidationError(f"Invalid status '{status}'. Use visited, lived, wishlist or none.")

    if row is None:
        row = CountryVisitORM(country_code=code, status=normalized, source=SOURCE_MANUAL, updated_at=_now())
        db.add(row)
    else:
        row.status = normalized
        row.source = SOURCE_MANUAL
        row.updated_at = _now()
    db.flush()
    sync_wishlist_targets(db, origin=origin, commit=False)
    db.commit()
    db.refresh(row)
    return row


# ---------------------------------------------------------------------------
# Serialization & summary
# ---------------------------------------------------------------------------
def _airport_payload(iata: str) -> Dict[str, Any]:
    ap = get_airport(iata)
    if ap:
        return enrich_airport(ap)
    return {"iata": iata, "name": iata, "city": iata, "country_code": None, "country_name": None,
            "flag": "", "lat": None, "lon": None}


def serialize_flight(flight: LoggedFlightORM) -> Dict[str, Any]:
    distance = round(flight.distance_km or 0.0, 1)
    return {
        "id": flight.id,
        "origin_iata": flight.origin_iata,
        "destination_iata": flight.destination_iata,
        "origin": _airport_payload(flight.origin_iata),
        "destination": _airport_payload(flight.destination_iata),
        "flight_date": flight.flight_date.isoformat() if flight.flight_date else None,
        "return_date": flight.return_date.isoformat() if flight.return_date else None,
        "is_round_trip": bool(flight.is_round_trip),
        "airline": flight.airline,
        "notes": flight.notes,
        "distance_km": distance,
        "total_distance_km": round(distance * _legs(flight), 1),
        "legs": _legs(flight),
        "created_at": flight.created_at.isoformat() if flight.created_at else None,
        "updated_at": flight.updated_at.isoformat() if flight.updated_at else None,
    }


def _pct(part: int, total: int) -> float:
    return round(part / total * 100, 1) if total else 0.0


def build_travel_summary(db: Session) -> Dict[str, Any]:
    """Single payload powering the Travel Map tab: flights, routes, airports, countries and stats."""
    flights = list_flights(db)
    flight_payloads = [serialize_flight(f) for f in flights]
    visits = {row.country_code: row for row in db.query(CountryVisitORM).all()}
    countries_meta = load_countries()

    # --- Aggregations -----------------------------------------------------
    country_legs: Counter = Counter()
    airport_legs: Counter = Counter()
    airport_entries: Counter = Counter()
    airline_legs: Counter = Counter()
    airline_display: Dict[str, str] = {}
    routes: Dict[str, Dict[str, Any]] = {}

    for f, payload in zip(flights, flight_payloads):
        legs = _legs(f)
        for code in _flight_country_codes(f):
            country_legs[code] += legs
        for iata in {f.origin_iata, f.destination_iata}:
            airport_legs[iata] += legs
            airport_entries[iata] += 1
        if f.airline:
            key = f.airline.strip().lower()
            airline_legs[key] += legs
            airline_display.setdefault(key, f.airline.strip())

        a, b = sorted([f.origin_iata, f.destination_iata])
        route_key = f"{a}-{b}"
        route = routes.get(route_key)
        if route is None:
            route = routes[route_key] = {
                "key": route_key,
                "from": _airport_payload(a),
                "to": _airport_payload(b),
                "flight_count": 0,
                "legs": 0,
                "distance_km": payload["distance_km"],
                "total_distance_km": 0.0,
                "airlines": [],
                "dates": [],
                "flight_ids": [],
                "has_round_trip": False,
            }
        route["flight_count"] += 1
        route["legs"] += legs
        route["total_distance_km"] = round(route["total_distance_km"] + payload["total_distance_km"], 1)
        route["flight_ids"].append(f.id)
        route["has_round_trip"] = route["has_round_trip"] or bool(f.is_round_trip)
        if f.airline and f.airline not in route["airlines"]:
            route["airlines"].append(f.airline)
        if f.flight_date:
            route["dates"].append(f.flight_date.isoformat())

    for route in routes.values():
        route["dates"].sort(reverse=True)
        route["label"] = f"{route['from']['iata']} ⇄ {route['to']['iata']}" if (
            route["has_round_trip"] or route["flight_count"] > 1
        ) else f"{route['from']['iata']} → {route['to']['iata']}"

    airports = []
    for iata, legs in airport_legs.items():
        ap = _airport_payload(iata)
        ap["legs"] = legs
        ap["flight_count"] = airport_entries[iata]
        airports.append(ap)
    airports.sort(key=lambda x: (-x["legs"], x["iata"]))

    # --- Countries map ----------------------------------------------------
    countries: Dict[str, Dict[str, Any]] = {}
    for code in set(visits) | set(country_legs):
        meta = countries_meta.get(code, {})
        row = visits.get(code)
        countries[code] = {
            "code": code,
            "name": meta.get("name", code),
            "flag": meta.get("flag", ""),
            "continent": meta.get("continent"),
            "is_un_member": bool(meta.get("is_un_member")),
            "status": row.status if row else None,
            "source": row.source if row else None,
            "flight_count": country_legs.get(code, 0),
        }

    # --- Stats ------------------------------------------------------------
    def is_un(code: str) -> bool:
        return bool(countries_meta.get(code, {}).get("is_un_member"))

    been = {c for c, r in visits.items() if r.status in ("visited", "lived")}
    visited_un = {c for c in been if is_un(c)}
    lived_count = sum(1 for c in visited_un if visits[c].status == "lived")
    wishlist_count = sum(1 for r in visits.values() if r.status == "wishlist")

    totals = continent_totals()
    continent_visited = Counter(countries_meta[c]["continent"] for c in visited_un if c in countries_meta)
    continents = [
        {
            "name": name,
            "visited": continent_visited.get(name, 0),
            "total": totals.get(name, 0),
            "percentage": _pct(continent_visited.get(name, 0), totals.get(name, 0)),
        }
        for name in CONTINENTS
    ]

    total_legs = sum(_legs(f) for f in flights)
    total_distance = round(sum(p["total_distance_km"] for p in flight_payloads), 1)

    top_airports = [
        {**_airport_payload(iata), "legs": legs, "flight_count": airport_entries[iata]}
        for iata, legs in sorted(airport_legs.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    ]
    top_routes = [
        {k: r[k] for k in ("key", "label", "from", "to", "legs", "flight_count", "distance_km", "total_distance_km")}
        for r in sorted(routes.values(), key=lambda r: (-r["legs"], -r["distance_km"], r["key"]))[:5]
    ]
    top_airlines = [
        {"name": airline_display[k], "legs": v}
        for k, v in sorted(airline_legs.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    ]
    longest = max(flight_payloads, key=lambda p: p["distance_km"], default=None)

    stats = {
        "visited_countries_count": len(visited_un),
        "lived_count": lived_count,
        "visited_only_count": len(visited_un) - lived_count,
        "wishlist_count": wishlist_count,
        "territories_count": len(been - visited_un),
        "total_un_countries": TOTAL_UN_COUNTRIES,
        "world_percentage": _pct(len(visited_un), TOTAL_UN_COUNTRIES),
        "continents": continents,
        "total_flights": total_legs,
        "total_entries": len(flights),
        "total_distance_km": total_distance,
        "total_distance_mi": round(total_distance / KM_PER_MILE, 1),
        "earth_circumferences": round(total_distance / EARTH_CIRCUMFERENCE_KM, 2),
        "unique_airports_count": len(airport_legs),
        "unique_routes_count": len(routes),
        "top_airports": top_airports,
        "top_routes": top_routes,
        "top_airlines": top_airlines,
        "longest_flight": longest,
    }

    return {
        "flights": flight_payloads,
        "routes": sorted(routes.values(), key=lambda r: (-r["legs"], r["key"])),
        "airports": airports,
        "countries": countries,
        "stats": stats,
    }

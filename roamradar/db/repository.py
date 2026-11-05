"""Repository layer for database operations on search targets, deals, alerts, and runs."""

from datetime import datetime, timezone
from typing import List, Optional
from sqlalchemy.orm import Session

from roamradar.core.models import FlightDeal, SearchTarget
from roamradar.db.schema import (
    AlertHistoryORM,
    CheckRunORM,
    DiscoveredDealORM,
    SearchTargetORM,
)


def get_active_targets(db: Session) -> List[SearchTarget]:
    """Retrieve all enabled search targets as domain models."""
    records = (
        db.query(SearchTargetORM)
        .filter(SearchTargetORM.enabled.is_(True))
        .order_by(SearchTargetORM.destination_code)
        .all()
    )
    return [
        SearchTarget(
            destination_code=r.destination_code,
            destination_name=r.destination_name,
            max_price=r.max_price,
            min_nights=r.min_nights,
            max_nights=r.max_nights,
            window_months=r.window_months,
            enabled=r.enabled,
        )
        for r in records
    ]


def get_all_targets(db: Session) -> List[SearchTargetORM]:
    """Retrieve all search target ORM records."""
    return db.query(SearchTargetORM).order_by(SearchTargetORM.destination_code).all()


def upsert_target(db: Session, target_data: dict) -> SearchTargetORM:
    """Create or update a search target by destination_code."""
    dest_code = target_data["destination_code"].strip().upper()
    existing = (
        db.query(SearchTargetORM)
        .filter(SearchTargetORM.destination_code == dest_code)
        .first()
    )

    if existing:
        for key, val in target_data.items():
            if hasattr(existing, key):
                setattr(existing, key, val)
        existing.destination_code = dest_code
        existing.updated_at = datetime.now(timezone.utc)
        target = existing
    else:
        target_dict = {**target_data, "destination_code": dest_code}
        target = SearchTargetORM(**target_dict)
        db.add(target)

    db.commit()
    db.refresh(target)
    return target


def toggle_target_enabled(db: Session, target_id: int) -> Optional[SearchTargetORM]:
    """Toggle the enabled status of a search target."""
    target = db.query(SearchTargetORM).filter(SearchTargetORM.id == target_id).first()
    if target:
        target.enabled = not target.enabled
        target.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(target)
        return target
    return None


def delete_target(db: Session, target_id: int) -> bool:
    """Delete a search target by primary key ID."""
    target = db.query(SearchTargetORM).filter(SearchTargetORM.id == target_id).first()
    if target:
        db.delete(target)
        db.commit()
        return True
    return False


def save_deal(
    db: Session, deal: FlightDeal, target_id: Optional[int] = None
) -> DiscoveredDealORM:
    """Persist or update a discovered flight deal, preventing duplicates."""
    orig = deal.origin.upper()
    dest = deal.destination.upper()

    existing = (
        db.query(DiscoveredDealORM)
        .filter(
            DiscoveredDealORM.origin == orig,
            DiscoveredDealORM.destination == dest,
            DiscoveredDealORM.departure_date == deal.departure_date,
            DiscoveredDealORM.return_date == deal.return_date,
        )
        .first()
    )

    now = datetime.now(timezone.utc)
    disc_at = deal.discovered_at or now

    if existing:
        # Update with better/latest deal details
        existing.price = min(existing.price, deal.price)
        existing.airline = deal.airline
        if deal.flight_number:
            existing.flight_number = deal.flight_number
        if deal.booking_url:
            existing.booking_url = deal.booking_url
        existing.is_verified = deal.is_verified or existing.is_verified
        existing.duration_nights = deal.duration_nights
        existing.currency = deal.currency
        existing.discovered_at = disc_at
        if target_id is not None:
            existing.target_id = target_id
        db.commit()
        db.refresh(existing)
        return existing

    deal_orm = DiscoveredDealORM(
        target_id=target_id,
        origin=orig,
        destination=dest,
        departure_date=deal.departure_date,
        return_date=deal.return_date,
        duration_nights=deal.duration_nights,
        airline=deal.airline,
        flight_number=deal.flight_number,
        price=deal.price,
        currency=deal.currency,
        booking_url=deal.booking_url,
        is_verified=deal.is_verified,
        discovered_at=disc_at,
    )
    db.add(deal_orm)
    db.commit()
    db.refresh(deal_orm)
    return deal_orm


def cleanup_duplicate_deals(db: Session) -> int:
    """Find and remove duplicate deals sharing (origin, destination, departure_date, return_date).

    Retains the deal with the lowest price (and highest verification / newest ID)
    and removes duplicate rows. Returns the count of deleted rows.
    """
    all_deals = (
        db.query(DiscoveredDealORM)
        .order_by(
            DiscoveredDealORM.price.asc(),
            DiscoveredDealORM.is_verified.desc(),
            DiscoveredDealORM.id.desc(),
        )
        .all()
    )

    seen = {}
    duplicates = []

    for deal in all_deals:
        key = (deal.origin, deal.destination, deal.departure_date, deal.return_date)
        if key in seen:
            duplicates.append(deal)
        else:
            seen[key] = deal

    deleted_count = len(duplicates)
    if deleted_count > 0:
        for dup in duplicates:
            db.delete(dup)
        db.commit()

    return deleted_count


def get_recent_deals(db: Session, limit: int = 50) -> List[DiscoveredDealORM]:
    """Retrieve the most recently discovered flight deals."""
    return (
        db.query(DiscoveredDealORM)
        .order_by(DiscoveredDealORM.discovered_at.desc(), DiscoveredDealORM.id.desc())
        .limit(limit)
        .all()
    )


def get_deals(
    db: Session,
    destination: Optional[str] = None,
    verified_only: bool = False,
    limit: int = 50,
) -> List[DiscoveredDealORM]:
    """Query discovered deals with optional destination and verification filters."""
    query = db.query(DiscoveredDealORM)
    if destination:
        query = query.filter(DiscoveredDealORM.destination == destination.strip().upper())
    if verified_only:
        query = query.filter(DiscoveredDealORM.is_verified.is_(True))

    return (
        query.order_by(DiscoveredDealORM.discovered_at.desc(), DiscoveredDealORM.id.desc())
        .limit(limit)
        .all()
    )


def compute_deal_fingerprint(deal: FlightDeal) -> str:
    """Generate a unique fingerprint for a route on specific dates."""
    return f"{deal.origin.upper()}-{deal.destination.upper()}:{deal.departure_date.isoformat()}:{deal.return_date.isoformat()}"


def is_deal_alertable(db: Session, deal: FlightDeal) -> bool:
    """Check if a deal has not been alerted yet or if its price dropped significantly (>= €2.00)."""
    fingerprint = compute_deal_fingerprint(deal)
    existing = (
        db.query(AlertHistoryORM)
        .filter(AlertHistoryORM.fingerprint == fingerprint)
        .first()
    )

    if not existing:
        return True

    # Price dropped by at least €2.00 compared to last alert
    if deal.price <= (existing.last_alerted_price - 2.0):
        return True

    return False


def record_alert_sent(
    db: Session, deal: FlightDeal, channel: str = "telegram"
) -> AlertHistoryORM:
    """Record or update alert history for a deal."""
    fingerprint = compute_deal_fingerprint(deal)
    existing = (
        db.query(AlertHistoryORM)
        .filter(AlertHistoryORM.fingerprint == fingerprint)
        .first()
    )

    now = datetime.now(timezone.utc)
    if existing:
        existing.last_alerted_price = deal.price
        existing.last_alerted_at = now
        existing.channel = channel
        alert = existing
    else:
        alert = AlertHistoryORM(
            fingerprint=fingerprint,
            last_alerted_price=deal.price,
            last_alerted_at=now,
            channel=channel,
        )
        db.add(alert)

    db.commit()
    db.refresh(alert)
    return alert


def start_check_run(db: Session) -> CheckRunORM:
    """Log the start of a monitoring scan run."""
    run = CheckRunORM(
        started_at=datetime.now(timezone.utc),
        status="running",
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def finish_check_run(
    db: Session,
    run_id: int,
    routes_scanned: int,
    deals_found: int,
    new_deals: int,
    error: Optional[str] = None,
) -> Optional[CheckRunORM]:
    """Finalize a monitoring run with metrics and status."""
    run = db.query(CheckRunORM).filter(CheckRunORM.id == run_id).first()
    if run:
        run.completed_at = datetime.now(timezone.utc)
        run.routes_scanned = routes_scanned
        run.deals_found = deals_found
        run.new_qualifying_deals = new_deals
        run.status = "failed" if error else "completed"
        run.error_message = error
        db.commit()
        db.refresh(run)
    return run


def get_recent_runs(db: Session, limit: int = 20) -> List[CheckRunORM]:
    """Retrieve recent monitoring check runs."""
    return (
        db.query(CheckRunORM)
        .order_by(CheckRunORM.started_at.desc(), CheckRunORM.id.desc())
        .limit(limit)
        .all()
    )

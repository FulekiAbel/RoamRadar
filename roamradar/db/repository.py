"""Repository layer for database operations on search targets, deals, price history, alerts, and runs."""

from datetime import date, datetime, timedelta, timezone
import statistics
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from roamradar.core.airports import airport_matches_target, is_country_target
from roamradar.core.models import FlightDeal, SearchTarget, is_weekend_trip
from roamradar.db.schema import (
    AlertHistoryORM,
    AppSettingORM,
    CheckRunORM,
    DealPriceHistoryORM,
    DiscoveredDealORM,
    RouteMonthlyBaselineORM,
    SearchTargetORM,
)

# Higher rank = fresher / more authoritative price source
SOURCE_PRIORITY: Dict[str, int] = {
    "google_flights": 3,
    "ryanair_direct": 3,
    "travelpayouts": 1,
    "mock": 1,
    "unknown": 0,
}


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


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
            adults=int(getattr(r, "adults", 1) or 1),
            date_from=getattr(r, "date_from", None),
            date_to=getattr(r, "date_to", None),
            weekends_only=bool(getattr(r, "weekends_only", False)),
            direct_only=bool(getattr(r, "direct_only", True)),
            enabled=r.enabled,
        )
        for r in records
    ]


def get_active_target_records(db: Session) -> List[Tuple[int, SearchTarget]]:
    """Retrieve all enabled search targets paired with their database primary key ID."""
    records = (
        db.query(SearchTargetORM)
        .filter(SearchTargetORM.enabled.is_(True))
        .order_by(SearchTargetORM.destination_code)
        .all()
    )
    return [
        (
            r.id,
            SearchTarget(
                destination_code=r.destination_code,
                destination_name=r.destination_name,
                max_price=r.max_price,
                min_nights=r.min_nights,
                max_nights=r.max_nights,
                window_months=r.window_months,
                adults=int(getattr(r, "adults", 1) or 1),
                date_from=getattr(r, "date_from", None),
                date_to=getattr(r, "date_to", None),
                weekends_only=bool(getattr(r, "weekends_only", False)),
                direct_only=bool(getattr(r, "direct_only", True)),
                enabled=r.enabled,
            ),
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
            if key == "category" and val is None:
                continue
            if hasattr(existing, key):
                setattr(existing, key, val)
        existing.destination_code = dest_code
        existing.updated_at = datetime.now(timezone.utc)
        target = existing
    else:
        target_dict = {
            k: v for k, v in target_data.items() if not (k == "category" and v is None)
        }
        target_dict["destination_code"] = dest_code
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
    """Delete a search target and remove deals no longer covered by any remaining target."""
    target = db.query(SearchTargetORM).filter(SearchTargetORM.id == target_id).first()
    if not target:
        return False

    target_code = target.destination_code
    remaining_targets = (
        db.query(SearchTargetORM).filter(SearchTargetORM.id != target_id).all()
    )

    # Remove or reassign deals that belonged to the deleted target
    all_deals = db.query(DiscoveredDealORM).all()
    for deal in all_deals:
        belongs_to_deleted = deal.target_id == target_id or airport_matches_target(
            deal.destination, deal.destination_airport, target_code
        )
        if not belongs_to_deleted:
            continue

        fallback_target = next(
            (
                rt
                for rt in remaining_targets
                if airport_matches_target(
                    deal.destination, deal.destination_airport, rt.destination_code
                )
            ),
            None,
        )
        if fallback_target is not None:
            deal.target_id = fallback_target.id
            if deal.destination.upper() == target_code.upper():
                deal.destination = fallback_target.destination_code
        else:
            db.delete(deal)

    db.delete(target)
    db.commit()
    return True


def record_price_snapshot(
    db: Session,
    deal_orm: DiscoveredDealORM,
    price: float,
    source: str,
    is_verified: bool,
    force: bool = False,
) -> Optional[DealPriceHistoryORM]:
    """Append a price snapshot to deal_price_history when price changes or enough time elapsed."""
    now = datetime.now(timezone.utc)
    latest = (
        db.query(DealPriceHistoryORM)
        .filter(DealPriceHistoryORM.deal_id == deal_orm.id)
        .order_by(DealPriceHistoryORM.recorded_at.desc(), DealPriceHistoryORM.id.desc())
        .first()
    )

    should_record = force or latest is None
    if latest is not None and not should_record:
        price_changed = abs(float(latest.price) - float(price)) >= 0.01
        verification_upgraded = bool(is_verified) and not bool(latest.is_verified)
        latest_ts = _as_utc(latest.recorded_at) or now
        stale_snapshot = (now - latest_ts) >= timedelta(hours=6)
        should_record = price_changed or verification_upgraded or stale_snapshot

    if not should_record:
        return None

    snap = DealPriceHistoryORM(
        deal_id=deal_orm.id,
        price=float(price),
        currency=deal_orm.currency or "EUR",
        source=source or deal_orm.source or "unknown",
        is_verified=bool(is_verified),
        recorded_at=now,
    )
    db.add(snap)
    db.commit()
    db.refresh(snap)
    return snap


def get_deal_price_history(
    db: Session, deal_id: int, limit: int = 50
) -> List[DealPriceHistoryORM]:
    """Return chronological price snapshots for a deal."""
    rows = (
        db.query(DealPriceHistoryORM)
        .filter(DealPriceHistoryORM.deal_id == deal_id)
        .order_by(DealPriceHistoryORM.recorded_at.asc(), DealPriceHistoryORM.id.asc())
        .limit(limit)
        .all()
    )
    return rows


def save_deal(
    db: Session, deal: FlightDeal, target_id: Optional[int] = None
) -> DiscoveredDealORM:
    """Persist or update a discovered flight deal with current-price accuracy and history tracking."""
    orig = deal.origin.upper()
    dest = deal.destination.upper()
    orig_ap = (deal.origin_airport or orig).upper()
    dest_ap = (deal.destination_airport or dest).upper()
    now = datetime.now(timezone.utc)
    disc_at = deal.discovered_at or now
    incoming_source = deal.source or "unknown"
    incoming_rank = SOURCE_PRIORITY.get(incoming_source, 0)

    # Match existing deal by route, concrete airport, dates, and airline
    existing = (
        db.query(DiscoveredDealORM)
        .filter(
            DiscoveredDealORM.origin == orig,
            DiscoveredDealORM.destination_airport == dest_ap,
            DiscoveredDealORM.departure_date == deal.departure_date,
            DiscoveredDealORM.return_date == deal.return_date,
            DiscoveredDealORM.airline == deal.airline,
        )
        .first()
    )

    # Fallback match for legacy rows where destination_airport wasn't populated yet
    if existing is None and dest_ap == dest:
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

    if existing:
        existing_rank = SOURCE_PRIORITY.get(existing.source or "unknown", 0)
        existing_fresh_ts = _as_utc(existing.verified_at or existing.price_updated_at or existing.discovered_at)
        incoming_adults = max(1, int(getattr(deal, "adults", 1) or 1))
        existing_adults = max(1, int(getattr(existing, "adults", 1) or 1))
        existing_is_recent_live = (
            existing_adults == incoming_adults
            and existing_rank > incoming_rank
            and existing.is_verified
            and existing_fresh_ts is not None
            and (now - existing_fresh_ts) < timedelta(hours=12)
        )

        # Do not let a stale cached OTA price overwrite a recent live airline/Google verified price
        if existing_is_recent_live:
            if target_id is not None and existing.target_id is None:
                existing.target_id = target_id
                db.commit()
                db.refresh(existing)
            return existing

        old_price = float(existing.price)
        new_price = float(deal.price)
        if abs(new_price - old_price) >= 0.01:
            existing.previous_price = old_price

        existing.price = new_price
        existing.lowest_price = min(
            float(existing.lowest_price) if existing.lowest_price is not None else old_price,
            new_price,
        )
        # Preserve an existing concrete city target code when a broader country target also scans this airport
        if not (is_country_target(dest) and existing.destination and not is_country_target(existing.destination)):
            existing.destination = dest
        existing.origin_airport = orig_ap
        existing.destination_airport = dest_ap
        existing.airline = deal.airline
        if deal.flight_number:
            existing.flight_number = deal.flight_number
        if deal.outbound_departure_time:
            existing.outbound_departure_time = deal.outbound_departure_time
        if deal.return_departure_time:
            existing.return_departure_time = deal.return_departure_time
        existing.transfers = deal.transfers
        existing.return_transfers = deal.return_transfers
        existing.adults = max(1, int(getattr(deal, "adults", 1) or 1))
        if deal.booking_url:
            existing.booking_url = deal.booking_url

        # Verification status reflects the authoritative update
        if incoming_rank >= existing_rank or deal.is_verified:
            existing.is_verified = deal.is_verified
            existing.source = incoming_source
            if deal.source_gate:
                existing.source_gate = deal.source_gate
            if deal.is_verified:
                existing.verified_at = now

        existing.status = deal.status if deal.status else ("verified" if existing.is_verified else "active")
        if deal.is_verified and existing.status == "active":
            existing.status = "verified"

        existing.duration_nights = deal.duration_nights
        existing.currency = deal.currency
        existing.price_updated_at = deal.price_updated_at or now
        existing.discovered_at = disc_at
        if target_id is not None:
            existing.target_id = target_id

        db.commit()
        db.refresh(existing)
        record_price_snapshot(
            db,
            existing,
            price=existing.price,
            source=existing.source,
            is_verified=existing.is_verified,
        )
        return existing

    initial_status = deal.status if deal.status != "active" else ("verified" if deal.is_verified else "active")
    deal_orm = DiscoveredDealORM(
        target_id=target_id,
        origin=orig,
        destination=dest,
        origin_airport=orig_ap,
        destination_airport=dest_ap,
        departure_date=deal.departure_date,
        return_date=deal.return_date,
        outbound_departure_time=deal.outbound_departure_time,
        return_departure_time=deal.return_departure_time,
        duration_nights=deal.duration_nights,
        airline=deal.airline,
        flight_number=deal.flight_number,
        transfers=deal.transfers,
        return_transfers=deal.return_transfers,
        adults=max(1, int(getattr(deal, "adults", 1) or 1)),
        price=deal.price,
        previous_price=deal.previous_price,
        lowest_price=deal.lowest_price if deal.lowest_price is not None else deal.price,
        currency=deal.currency,
        booking_url=deal.booking_url,
        is_verified=deal.is_verified,
        source=incoming_source,
        source_gate=deal.source_gate,
        status=initial_status,
        price_updated_at=deal.price_updated_at or now,
        verified_at=now if deal.is_verified else None,
        discovered_at=disc_at,
    )
    db.add(deal_orm)
    db.commit()
    db.refresh(deal_orm)

    record_price_snapshot(
        db,
        deal_orm,
        price=deal_orm.price,
        source=deal_orm.source,
        is_verified=deal_orm.is_verified,
        force=True,
    )
    return deal_orm


def prune_expired_deals(
    db: Session, today: Optional[date] = None, hard_delete_days: int = 14
) -> int:
    """Mark past-departure deals expired and hard-delete old expired / legacy stale rows."""
    cutoff = today or date.today()
    stale_dt = datetime.now(timezone.utc) - timedelta(days=7)
    hard_delete_cutoff = cutoff - timedelta(days=max(1, hard_delete_days))

    expired_rows = (
        db.query(DiscoveredDealORM)
        .filter(
            DiscoveredDealORM.status != "expired",
            (
                (DiscoveredDealORM.departure_date < cutoff)
                | (
                    (DiscoveredDealORM.source == "unknown")
                    & (DiscoveredDealORM.discovered_at < stale_dt)
                )
            ),
        )
        .all()
    )
    count = len(expired_rows)
    if count > 0:
        for row in expired_rows:
            row.status = "expired"
        db.commit()

    # Hard-delete expired rows older than hard_delete_days (or legacy unknown expired rows)
    dead_rows = (
        db.query(DiscoveredDealORM)
        .filter(
            DiscoveredDealORM.status == "expired",
            DiscoveredDealORM.is_pinned.is_(False),
            (
                (DiscoveredDealORM.departure_date < hard_delete_cutoff)
                | (DiscoveredDealORM.source == "unknown")
            ),
        )
        .all()
    )
    if dead_rows:
        for row in dead_rows:
            db.delete(row)
        db.commit()

    return count


def upsert_route_monthly_baseline(
    db: Session,
    origin: str,
    destination_airport: str,
    month: str,
    median_price: float,
    min_price: float,
    sample_count: int,
    p25_price: Optional[float] = None,
    currency: str = "EUR",
    source: str = "ryanair_direct",
) -> RouteMonthlyBaselineORM:
    """Persist or update an unfiltered monthly median round-trip price baseline."""
    orig = origin.strip().upper()
    dest_ap = destination_airport.strip().upper()
    ym = month.strip()[:7]
    now = datetime.now(timezone.utc)

    existing = (
        db.query(RouteMonthlyBaselineORM)
        .filter(
            RouteMonthlyBaselineORM.origin == orig,
            RouteMonthlyBaselineORM.destination_airport == dest_ap,
            RouteMonthlyBaselineORM.month == ym,
        )
        .first()
    )

    if existing:
        existing.median_price = round(float(median_price), 2)
        existing.p25_price = round(float(p25_price), 2) if p25_price is not None else existing.p25_price
        existing.min_price = round(float(min_price), 2)
        existing.sample_count = int(sample_count)
        existing.currency = currency.upper()
        existing.source = source
        existing.updated_at = now
        row = existing
    else:
        row = RouteMonthlyBaselineORM(
            origin=orig,
            destination_airport=dest_ap,
            month=ym,
            median_price=round(float(median_price), 2),
            p25_price=round(float(p25_price), 2) if p25_price is not None else None,
            min_price=round(float(min_price), 2),
            sample_count=int(sample_count),
            currency=currency.upper(),
            source=source,
            updated_at=now,
        )
        db.add(row)

    db.commit()
    db.refresh(row)
    return row


def get_monthly_baselines_map(
    db: Session, origin: Optional[str] = None
) -> Dict[Tuple[str, str], Dict[str, Any]]:
    """Return {(destination_airport, YYYY-MM): baseline_dict} for fast O(1) lookup."""
    query = db.query(RouteMonthlyBaselineORM)
    if origin:
        query = query.filter(RouteMonthlyBaselineORM.origin == origin.strip().upper())

    result: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for row in query.all():
        result[(row.destination_airport.upper(), row.month)] = {
            "origin": row.origin,
            "destination_airport": row.destination_airport,
            "month": row.month,
            "median_price": float(row.median_price),
            "p25_price": float(row.p25_price) if row.p25_price is not None else None,
            "min_price": float(row.min_price),
            "sample_count": int(row.sample_count),
            "currency": row.currency,
            "source": row.source,
        }
    return result


def get_monthly_baselines_for_destination(
    db: Session, destination_code: str, origin: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Return sorted monthly median baselines aggregated across all airports matching destination_code."""
    dest_clean = (destination_code or "").strip().upper()
    query = db.query(RouteMonthlyBaselineORM)
    if origin:
        query = query.filter(RouteMonthlyBaselineORM.origin == origin.strip().upper())

    current_ym = date.today().strftime("%Y-%m")
    by_month: Dict[str, List[RouteMonthlyBaselineORM]] = {}
    for row in query.all():
        if row.month < current_ym:
            continue
        if airport_matches_target(row.destination_airport, row.destination_airport, dest_clean):
            by_month.setdefault(row.month, []).append(row)

    out: List[Dict[str, Any]] = []
    for ym in sorted(by_month.keys()):
        rows = by_month[ym]
        medians = [float(r.median_price) for r in rows]
        mins = [float(r.min_price) for r in rows]
        p25s = [float(r.p25_price) for r in rows if r.p25_price is not None]
        total_samples = sum(int(r.sample_count) for r in rows)
        out.append(
            {
                "month": ym,
                "median_price": round(statistics.median(medians), 2),
                "p25_price": round(min(p25s), 2) if p25s else None,
                "min_price": round(min(mins), 2),
                "sample_count": total_samples,
                "airports": sorted({r.destination_airport for r in rows}),
            }
        )
    return out


def get_route_price_trend(
    db: Session, destination_code: str, days: int = 30, origin: Optional[str] = None
) -> Dict[str, object]:
    """Compute daily best/average price trend, unfiltered monthly medians, and verdict for a destination."""
    dest_clean = (destination_code or "").strip().upper()
    since_dt = datetime.now(timezone.utc) - timedelta(days=max(1, days))
    monthly_baselines = get_monthly_baselines_for_destination(db, dest_clean, origin=origin)
    overall_median = (
        round(statistics.median([b["median_price"] for b in monthly_baselines]), 2)
        if monthly_baselines
        else None
    )

    all_deals = db.query(DiscoveredDealORM).all()
    matching_deal_ids = {
        d.id
        for d in all_deals
        if airport_matches_target(d.destination, d.destination_airport, dest_clean)
    }

    if not matching_deal_ids:
        return {
            "destination_code": dest_clean,
            "days": days,
            "series": [],
            "monthly_baselines": monthly_baselines,
            "typical_median": overall_median,
            "current_best": None,
            "all_time_low": None,
            "avg_price": None,
            "verdict": "No price history yet",
        }

    snapshots = (
        db.query(DealPriceHistoryORM)
        .filter(
            DealPriceHistoryORM.deal_id.in_(matching_deal_ids),
            DealPriceHistoryORM.recorded_at >= since_dt,
        )
        .order_by(DealPriceHistoryORM.recorded_at.asc())
        .all()
    )

    by_day: Dict[str, List[DealPriceHistoryORM]] = {}
    for snap in snapshots:
        day_str = snap.recorded_at.strftime("%Y-%m-%d")
        by_day.setdefault(day_str, []).append(snap)

    series = []
    all_prices: List[float] = []
    for day_str in sorted(by_day.keys()):
        day_snaps = by_day[day_str]
        prices = [float(s.price) for s in day_snaps]
        ver_prices = [float(s.price) for s in day_snaps if s.is_verified]
        all_prices.extend(prices)
        series.append(
            {
                "date": day_str,
                "min_price": round(min(prices), 2),
                "verified_min": round(min(ver_prices), 2) if ver_prices else None,
                "avg_price": round(sum(prices) / len(prices), 2),
                "samples": len(prices),
            }
        )

    active_deals = get_deals(db, destination=dest_clean, limit=200)
    active_prices = [float(d.price) for d in active_deals]
    verified_active = [float(d.price) for d in active_deals if d.is_verified]
    current_best = (
        round(min(verified_active), 2)
        if verified_active
        else (round(min(active_prices), 2) if active_prices else None)
    )
    all_time_low = round(min(all_prices), 2) if all_prices else current_best
    avg_price = round(sum(all_prices) / len(all_prices), 2) if all_prices else current_best

    verdict = "Tracking started"
    if current_best is not None and overall_median is not None and overall_median > 0:
        pct_diff = round(((overall_median - current_best) / overall_median) * 100)
        if pct_diff >= 30:
            verdict = f"Great deal — {pct_diff}% below typical (~€{overall_median:.0f})"
        elif pct_diff >= 15:
            verdict = f"Good price — {pct_diff}% below typical (~€{overall_median:.0f})"
        elif pct_diff <= -10:
            verdict = f"Above typical (~€{overall_median:.0f})"
        else:
            verdict = f"Near typical fare (~€{overall_median:.0f})"
    elif current_best is not None and avg_price is not None and len(all_prices) >= 2:
        if all_time_low is not None and current_best <= all_time_low * 1.05:
            verdict = "Great deal — near lowest seen"
        elif current_best <= avg_price * 0.92:
            verdict = "Good price — below average"
        else:
            verdict = "Typical price for this route"

    return {
        "destination_code": dest_clean,
        "days": days,
        "series": series,
        "monthly_baselines": monthly_baselines,
        "typical_median": overall_median,
        "current_best": current_best,
        "all_time_low": all_time_low,
        "avg_price": avg_price,
        "verdict": verdict,
    }


def cleanup_duplicate_deals(db: Session) -> int:
    """Find and remove duplicate deals sharing (origin, destination_airport, departure_date, return_date, airline).

    Retains the deal with the highest verification / lowest price / newest ID.
    Returns the count of deleted rows.
    """
    all_deals = (
        db.query(DiscoveredDealORM)
        .order_by(
            DiscoveredDealORM.is_verified.desc(),
            DiscoveredDealORM.price.asc(),
            DiscoveredDealORM.id.desc(),
        )
        .all()
    )

    seen = {}
    duplicates = []

    for deal in all_deals:
        dest_key = (deal.destination_airport or deal.destination or "").upper()
        key = (
            deal.origin.upper(),
            dest_key,
            deal.departure_date,
            deal.return_date,
            (deal.airline or "").strip().lower(),
        )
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
    """Retrieve the most recently discovered flight deals (unfiltered)."""
    return (
        db.query(DiscoveredDealORM)
        .order_by(DiscoveredDealORM.discovered_at.desc(), DiscoveredDealORM.id.desc())
        .limit(limit)
        .all()
    )


def toggle_deal_pinned(db: Session, deal_id: int) -> Optional[DiscoveredDealORM]:
    """Toggle whether a specific deal is pinned to the user's watchlist."""
    deal = db.query(DiscoveredDealORM).filter(DiscoveredDealORM.id == deal_id).first()
    if deal:
        deal.is_pinned = not bool(deal.is_pinned)
        db.commit()
        db.refresh(deal)
        return deal
    return None


def get_app_setting(db: Session, key: str, default: Optional[str] = None) -> Optional[str]:
    """Read a persisted runtime preference from app_settings."""
    row = db.query(AppSettingORM).filter(AppSettingORM.key == key).first()
    return row.value if row is not None else default


def set_app_setting(db: Session, key: str, value: str) -> AppSettingORM:
    """Persist or update a runtime preference in app_settings."""
    row = db.query(AppSettingORM).filter(AppSettingORM.key == key).first()
    now = datetime.now(timezone.utc)
    if row:
        row.value = str(value)
        row.updated_at = now
    else:
        row = AppSettingORM(key=key, value=str(value), updated_at=now)
        db.add(row)
    db.commit()
    db.refresh(row)
    return row


def get_target_by_id(db: Session, target_id: int) -> Optional[SearchTargetORM]:
    """Retrieve a single search target ORM record by primary key ID."""
    return db.query(SearchTargetORM).filter(SearchTargetORM.id == target_id).first()


def get_deals(
    db: Session,
    destination: Optional[str] = None,
    verified_only: bool = False,
    direct_only: bool = False,
    pinned_only: bool = False,
    source: Optional[str] = None,
    include_expired: bool = False,
    enforce_target_limits: bool = True,
    limit: int = 200,
) -> List[DiscoveredDealORM]:
    """Query discovered deals with freshness, directness, watchlist, source, and target-ceiling filters."""
    query = db.query(DiscoveredDealORM)

    if verified_only:
        query = query.filter(DiscoveredDealORM.is_verified.is_(True))
    if direct_only:
        query = query.filter(
            DiscoveredDealORM.transfers == 0,
            DiscoveredDealORM.return_transfers == 0,
        )
    if pinned_only:
        query = query.filter(DiscoveredDealORM.is_pinned.is_(True))
    if source:
        query = query.filter(DiscoveredDealORM.source == source.strip().lower())
    if not include_expired and not pinned_only:
        today = date.today()
        query = query.filter(
            DiscoveredDealORM.departure_date >= today,
            DiscoveredDealORM.status.notin_(["expired", "price_increased"]),
        )

    rows = (
        query.order_by(DiscoveredDealORM.price.asc(), DiscoveredDealORM.discovered_at.desc())
        .limit(limit * 2 if destination or enforce_target_limits else limit)
        .all()
    )

    if destination:
        dest_clean = destination.strip().upper()
        rows = [
            r
            for r in rows
            if airport_matches_target(r.destination, r.destination_airport, dest_clean)
        ]

    if enforce_target_limits and not include_expired and not pinned_only:
        targets = get_all_targets(db)
        if not targets:
            return []
        filtered: List[DiscoveredDealORM] = []
        for r in rows:
            matched_targets = [
                t
                for t in targets
                if airport_matches_target(r.destination, r.destination_airport, t.destination_code)
            ]
            if not matched_targets:
                # Drop orphaned deals whose destination target has been deleted
                continue
            if any(
                r.price <= t.max_price
                and t.min_nights <= r.duration_nights <= t.max_nights
                and (not getattr(t, "date_from", None) or r.departure_date >= t.date_from)
                and (not getattr(t, "date_to", None) or r.departure_date <= t.date_to)
                and (not getattr(t, "weekends_only", False) or is_weekend_trip(r.departure_date, r.return_date))
                for t in matched_targets
            ):
                filtered.append(r)
        rows = filtered

    return rows[:limit]


def compute_deal_fingerprint(deal: FlightDeal) -> str:
    """Generate a unique fingerprint for a route on specific dates and airport."""
    orig = (deal.origin_airport or deal.origin).upper()
    dest = (deal.destination_airport or deal.destination).upper()
    return f"{orig}-{dest}:{deal.departure_date.isoformat()}:{deal.return_date.isoformat()}"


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


def get_check_run(db: Session, run_id: int) -> Optional[CheckRunORM]:
    """Retrieve a single check run by ID."""
    return db.query(CheckRunORM).filter(CheckRunORM.id == run_id).first()

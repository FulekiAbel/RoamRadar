"""Monitoring engine orchestrating target retrieval, deal sweeps, verification, persistence, and alerts."""

import asyncio
from datetime import date, datetime, timezone
import logging
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session, sessionmaker

from roamradar.config import settings
from roamradar.core.models import FlightDeal, SearchTarget
from roamradar.db.repository import (
    finish_check_run,
    get_active_target_records,
    get_target_by_id,
    is_deal_alertable,
    prune_expired_deals,
    record_alert_sent,
    save_deal,
    start_check_run,
    upsert_route_monthly_baseline,
)
from roamradar.providers.base import FlightDiscoveryProvider, FlightVerificationProvider

logger = logging.getLogger(__name__)


def compute_month_window(start_dt: datetime, window_months: int) -> tuple[str, str]:
    """Compute YYYY-MM bounds for a given window in months."""
    from_month = start_dt.strftime("%Y-%m")
    year = start_dt.year
    month = start_dt.month + window_months - 1
    while month > 12:
        year += 1
        month -= 12
    to_month = f"{year:04d}-{month:02d}"
    return from_month, to_month


class MonitoringEngine:
    """Core flight deal monitoring orchestrator with quota guardrails and scan locking."""

    def __init__(
        self,
        db_session_factory: sessionmaker[Session],
        discovery_provider: FlightDiscoveryProvider,
        verification_provider: Optional[FlightVerificationProvider] = None,
        notifier: Optional[Any] = None,
        origin: Optional[str] = None,
        adults: Optional[int] = None,
        max_verifications_per_scan: Optional[int] = None,
    ):
        self.session_factory = db_session_factory
        self.discovery_provider = discovery_provider
        self.verification_provider = verification_provider
        self.notifier = notifier
        self.origin = (origin or settings.DEFAULT_ORIGIN or "BUD").upper()
        self.adults = max(1, min(9, int(adults if adults is not None else settings.DEFAULT_ADULTS)))
        self.max_verifications_per_scan = (
            settings.MAX_VERIFICATIONS_PER_SCAN
            if max_verifications_per_scan is None
            else max_verifications_per_scan
        )
        self._scan_lock = asyncio.Lock()

    @property
    def is_scanning(self) -> bool:
        """Return True if a monitoring scan is currently in progress."""
        return self._scan_lock.locked()

    async def run_scan(
        self,
        verify: bool = False,
        target_id_filter: Optional[int] = None,
        target_ids_filter: Optional[List[int]] = None,
    ) -> Dict[str, Any]:
        """Execute a monitoring sweep across all active targets (or a filtered subset)."""
        if self._scan_lock.locked():
            return {
                "run_id": None,
                "status": "already_running",
                "routes_scanned": 0,
                "deals_found": 0,
                "new_qualifying_deals_count": 0,
                "new_qualifying_deals": [],
                "all_deals": [],
            }

        async with self._scan_lock:
            routes_scanned = 0
            deals_found = 0
            verifications_used = 0
            alerts_sent = 0
            new_qualifying_deals: List[FlightDeal] = []
            all_deals: List[FlightDeal] = []

            now = datetime.now(timezone.utc)
            today = date.today()

            with self.session_factory() as db:
                prune_expired_deals(db, today=today)
                run = start_check_run(db)
                run_id = run.id

                try:
                    if target_id_filter is not None:
                        rec = get_target_by_id(db, target_id_filter)
                        target_records = (
                            [
                                (
                                    rec.id,
                                    SearchTarget(
                                        destination_code=rec.destination_code,
                                        destination_name=rec.destination_name,
                                        max_price=rec.max_price,
                                        min_nights=rec.min_nights,
                                        max_nights=rec.max_nights,
                                        window_months=rec.window_months,
                                        adults=int(getattr(rec, "adults", 1) or 1),
                                        date_from=getattr(rec, "date_from", None),
                                        date_to=getattr(rec, "date_to", None),
                                        weekends_only=bool(getattr(rec, "weekends_only", False)),
                                        direct_only=bool(getattr(rec, "direct_only", True)),
                                        enabled=True,
                                    ),
                                )
                            ]
                            if rec is not None
                            else []
                        )
                    elif target_ids_filter is not None:
                        allowed = set(target_ids_filter)
                        target_records = [
                            (tid, t)
                            for tid, t in get_active_target_records(db)
                            if tid in allowed
                        ]
                    else:
                        target_records = get_active_target_records(db)

                    for target_id, target in target_records:
                        if target.date_from and target.date_to:
                            from_month = target.date_from.strftime("%Y-%m")
                            to_month = target.date_to.strftime("%Y-%m")
                        elif target.date_from:
                            from_month, to_month = compute_month_window(
                                datetime(target.date_from.year, target.date_from.month, 1, tzinfo=timezone.utc),
                                target.window_months,
                            )
                        else:
                            from_month, to_month = compute_month_window(now, target.window_months)
                        discovered = await self.discovery_provider.discover_deals(
                            origin=self.origin,
                            target=target,
                            from_month=from_month,
                            to_month=to_month,
                        )
                        routes_scanned += 1

                        # Persist any unfiltered monthly median baselines computed by the provider
                        consume_baselines = getattr(self.discovery_provider, "consume_monthly_baselines", None)
                        if callable(consume_baselines):
                            for b in consume_baselines():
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
                                    source=b.get("source", "ryanair_direct"),
                                )

                        # Filter to future matching deals and inspect cheapest first
                        matching = [
                            d
                            for d in discovered
                            if d.departure_date >= today and target.matches(d)
                        ]
                        matching.sort(key=lambda d: d.price)

                        for deal in matching:
                            if getattr(deal, "adults", 1) != target.adults:
                                deal = deal.model_copy(update={"adults": target.adults})
                            final_deal = deal

                            # Check alertability before optional verification
                            alertable = is_deal_alertable(db, deal)

                            # Only call live verification provider on unverified alertable deals
                            # and respect per-scan quota guardrail
                            if (
                                alertable
                                and verify
                                and not deal.is_verified
                                and self.verification_provider is not None
                                and verifications_used < self.max_verifications_per_scan
                            ):
                                verifications_used += 1
                                old_price = deal.price
                                verified_deal = await self.verification_provider.verify_deal(deal)

                                if verified_deal.is_verified:
                                    within_tolerance = verified_deal.price <= (old_price * 1.15)
                                    if within_tolerance and target.matches(verified_deal):
                                        final_deal = verified_deal
                                    else:
                                        # Price jumped beyond tolerance or target ceiling:
                                        # persist truthful price with status='price_increased'
                                        jumped_deal = verified_deal.model_copy(
                                            update={
                                                "is_verified": False,
                                                "status": "price_increased",
                                                "previous_price": old_price,
                                            }
                                        )
                                        save_deal(db, jumped_deal, target_id=target_id)
                                        continue
                                else:
                                    # Verification failed / not found on Google Flights: save candidate as unverified
                                    save_deal(db, deal, target_id=target_id)
                                    deals_found += 1
                                    all_deals.append(deal)
                                    continue

                            # Persist the final (discovered or verified) deal with target_id & price history
                            save_deal(db, final_deal, target_id=target_id)
                            deals_found += 1
                            all_deals.append(final_deal)

                            if alertable:
                                # If verify=True was requested, only qualify verified deals
                                # (or deals left unverified because verification cap was reached)
                                if not verify or final_deal.is_verified or self.verification_provider is None:
                                    new_qualifying_deals.append(final_deal)
                                    if self.notifier is not None and getattr(self.notifier, "is_configured", False):
                                        try:
                                            sent = await self.notifier.send_deal_alert(final_deal, target)
                                            if sent:
                                                record_alert_sent(
                                                    db,
                                                    final_deal,
                                                    channel=getattr(self.notifier, "channel", "telegram"),
                                                )
                                                alerts_sent += 1
                                        except Exception as notify_err:
                                            logger.warning(f"Failed sending alert for {final_deal.destination}: {notify_err}")

                    finish_check_run(
                        db=db,
                        run_id=run_id,
                        routes_scanned=routes_scanned,
                        deals_found=deals_found,
                        new_deals=len(new_qualifying_deals),
                        error=None,
                    )

                    return {
                        "run_id": run_id,
                        "status": "completed",
                        "routes_scanned": routes_scanned,
                        "deals_found": deals_found,
                        "verifications_used": verifications_used,
                        "alerts_sent": alerts_sent,
                        "new_qualifying_deals_count": len(new_qualifying_deals),
                        "new_qualifying_deals": new_qualifying_deals,
                        "all_deals": all_deals,
                    }

                except Exception as exc:
                    logger.exception(f"Error during monitoring scan: {exc}")
                    finish_check_run(
                        db=db,
                        run_id=run_id,
                        routes_scanned=routes_scanned,
                        deals_found=deals_found,
                        new_deals=0,
                        error=str(exc),
                    )
                    return {
                        "run_id": run_id,
                        "status": "failed",
                        "error": str(exc),
                        "routes_scanned": routes_scanned,
                        "deals_found": deals_found,
                        "verifications_used": verifications_used,
                        "alerts_sent": alerts_sent,
                        "new_qualifying_deals_count": 0,
                        "new_qualifying_deals": [],
                        "all_deals": all_deals,
                    }

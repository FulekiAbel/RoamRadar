"""Monitoring engine orchestrating target retrieval, deal sweeps, verification, and persistence."""

from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session, sessionmaker

from roamradar.core.models import FlightDeal, SearchTarget
from roamradar.db.repository import (
    finish_check_run,
    get_active_targets,
    is_deal_alertable,
    save_deal,
    start_check_run,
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
    """Core flight deal monitoring orchestrator."""

    def __init__(
        self,
        db_session_factory: sessionmaker[Session],
        discovery_provider: FlightDiscoveryProvider,
        verification_provider: Optional[FlightVerificationProvider] = None,
        origin: str = "BUD",
    ):
        self.session_factory = db_session_factory
        self.discovery_provider = discovery_provider
        self.verification_provider = verification_provider
        self.origin = origin.upper()

    async def run_scan(self, verify: bool = True) -> Dict[str, Any]:
        """Execute a full monitoring sweep across all active targets.

        1. Records start of check run in DB.
        2. Retrieves active enabled search targets.
        3. Discovers candidate deals across target date windows.
        4. Filters matching deals and persists them.
        5. Identifies alertable deals (deduplication / significant price drop).
        6. Verifies exact dates with verification provider if enabled.
        7. Finalizes check run metrics and returns scan summary.
        """
        routes_scanned = 0
        deals_found = 0
        new_qualifying_deals: List[FlightDeal] = []
        all_deals: List[FlightDeal] = []

        now = datetime.now(timezone.utc)

        with self.session_factory() as db:
            run = start_check_run(db)
            run_id = run.id

            try:
                targets = get_active_targets(db)

                for target in targets:
                    from_month, to_month = compute_month_window(now, target.window_months)
                    discovered = await self.discovery_provider.discover_deals(
                        origin=self.origin,
                        target=target,
                        from_month=from_month,
                        to_month=to_month,
                    )
                    routes_scanned += 1

                    for deal in discovered:
                        if not target.matches(deal):
                            continue

                        # Persist discovered candidate deal
                        save_deal(db, deal)
                        deals_found += 1
                        all_deals.append(deal)

                        # Check if deal is alertable (not yet alerted or >= €2.00 price drop)
                        if is_deal_alertable(db, deal):
                            if verify and self.verification_provider is not None:
                                verified_deal = await self.verification_provider.verify_deal(deal)
                                if verified_deal.is_verified and target.matches(verified_deal):
                                    new_qualifying_deals.append(verified_deal)
                            else:
                                new_qualifying_deals.append(deal)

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
                    "new_qualifying_deals_count": 0,
                    "new_qualifying_deals": [],
                    "all_deals": all_deals,
                }


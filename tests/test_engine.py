"""Integration tests for the MonitoringEngine orchestrator."""

import asyncio
from datetime import datetime
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from roamradar.core.engine import MonitoringEngine, compute_month_window
from roamradar.core.models import SearchTarget
from roamradar.db.database import init_db
from roamradar.db.repository import get_recent_deals, record_alert_sent
from roamradar.db.schema import CheckRunORM
from roamradar.providers.base import FlightDiscoveryProvider
from roamradar.providers.mock import MockFlightProvider


def test_compute_month_window():
    start = datetime(2026, 11, 15)
    from_m, to_m = compute_month_window(start, 3)
    assert from_m == "2026-11"
    assert to_m == "2027-01"

    from_m, to_m = compute_month_window(start, 1)
    assert from_m == "2026-11"
    assert to_m == "2026-11"


@pytest.fixture
def engine_setup():
    """Set up an in-memory test database with seeded targets and session factory."""
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    init_db(target_engine=test_engine, seed=True)
    Session = sessionmaker(bind=test_engine)
    mock_provider = MockFlightProvider(seed=42)
    monitoring_engine = MonitoringEngine(
        db_session_factory=Session,
        discovery_provider=mock_provider,
        verification_provider=mock_provider,
        origin="BUD",
        max_verifications_per_scan=500,
    )
    return monitoring_engine, Session


def test_monitoring_engine_successful_scan(engine_setup):
    monitoring_engine, Session = engine_setup

    async def _run():
        summary = await monitoring_engine.run_scan(verify=True)

        assert summary["status"] == "completed"
        assert summary["routes_scanned"] == 4
        assert summary["deals_found"] > 0
        assert summary["new_qualifying_deals_count"] > 0
        assert len(summary["new_qualifying_deals"]) == summary["new_qualifying_deals_count"]

        # All qualifying deals should be verified
        for deal in summary["new_qualifying_deals"]:
            assert deal.is_verified is True
            assert deal.price <= 90.0  # Max ceiling among seeded targets

        # Verify database persistence
        with Session() as db:
            saved_deals = get_recent_deals(db, limit=100)
            assert len(saved_deals) > 0

            check_run = (
                db.query(CheckRunORM)
                .filter(CheckRunORM.id == summary["run_id"])
                .first()
            )
            assert check_run is not None
            assert check_run.status == "completed"
            assert check_run.routes_scanned == 4
            assert check_run.deals_found == summary["deals_found"]
            assert check_run.new_qualifying_deals == summary["new_qualifying_deals_count"]

    asyncio.run(_run())


def test_monitoring_engine_deduplication(engine_setup):
    monitoring_engine, Session = engine_setup

    async def _run():
        # First scan: finds deals
        first_scan = await monitoring_engine.run_scan(verify=True)
        assert first_scan["new_qualifying_deals_count"] > 0

        # Simulate alerting all new deals
        with Session() as db:
            for deal in first_scan["new_qualifying_deals"]:
                record_alert_sent(db, deal, channel="telegram")

        # Second scan: all already-alerted deals should be deduplicated
        second_scan = await monitoring_engine.run_scan(verify=True)
        assert second_scan["status"] == "completed"
        assert second_scan["new_qualifying_deals_count"] == 0

    asyncio.run(_run())


def test_monitoring_engine_error_handling(engine_setup):
    _, Session = engine_setup

    class FailingDiscoveryProvider(FlightDiscoveryProvider):
        async def discover_deals(self, origin, target, from_month, to_month):
            raise RuntimeError("Upstream API is unreachable")

    monitoring_engine = MonitoringEngine(
        db_session_factory=Session,
        discovery_provider=FailingDiscoveryProvider(),
        origin="BUD",
    )

    async def _run():
        summary = await monitoring_engine.run_scan(verify=True)
        assert summary["status"] == "failed"
        assert "Upstream API is unreachable" in summary["error"]

        with Session() as db:
            check_run = (
                db.query(CheckRunORM)
                .filter(CheckRunORM.id == summary["run_id"])
                .first()
            )
            assert check_run is not None
            assert check_run.status == "failed"
            assert "Upstream API is unreachable" in check_run.error_message

    asyncio.run(_run())


def test_monitoring_engine_verification_quota_and_notifier(engine_setup):
    _, Session = engine_setup

    class FakeNotifier:
        channel = "telegram"
        is_configured = True

        def __init__(self):
            self.sent = []

        async def send_deal_alert(self, deal, target):
            self.sent.append(deal)
            return True

    mock_provider = MockFlightProvider(seed=42)
    notifier = FakeNotifier()
    capped_engine = MonitoringEngine(
        db_session_factory=Session,
        discovery_provider=mock_provider,
        verification_provider=mock_provider,
        notifier=notifier,
        origin="BUD",
        max_verifications_per_scan=3,
    )

    async def _run():
        summary = await capped_engine.run_scan(verify=True)
        assert summary["status"] == "completed"
        assert summary["verifications_used"] == 3
        assert summary["alerts_sent"] == 3
        assert len(notifier.sent) == 3

        # Verify persisted deals include target_id and verified=True for the verified ones
        from roamradar.db.schema import DiscoveredDealORM

        with Session() as db:
            verified_saved = (
                db.query(DiscoveredDealORM)
                .filter(DiscoveredDealORM.is_verified.is_(True))
                .all()
            )
            assert len(verified_saved) == 3
            assert all(d.target_id is not None for d in verified_saved)

    asyncio.run(_run())


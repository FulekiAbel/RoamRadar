"""Tests for SQLite database schema, initialization, and repository functions."""

from datetime import date
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from roamradar.core.models import FlightDeal
from roamradar.db.database import init_db
from roamradar.db.repository import (
    delete_target,
    finish_check_run,
    get_active_targets,
    get_all_targets,
    get_recent_deals,
    is_deal_alertable,
    record_alert_sent,
    save_deal,
    start_check_run,
    upsert_target,
)
from roamradar.db.schema import CheckRunORM


@pytest.fixture
def memory_db():
    """Create an isolated in-memory SQLite database for testing."""
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    init_db(target_engine=test_engine, seed=True)
    Session = sessionmaker(bind=test_engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


def test_init_db_seeds_default_targets(memory_db):
    targets = get_all_targets(memory_db)
    assert len(targets) == 4
    dest_codes = {t.destination_code for t in targets}
    assert dest_codes == {"LON", "FCO", "PAR", "BRU"}


def test_get_active_targets(memory_db):
    active = get_active_targets(memory_db)
    assert len(active) == 4
    for target in active:
        assert target.enabled is True
        assert target.min_nights >= 2
        assert target.max_nights <= 7


def test_upsert_and_delete_target(memory_db):
    # Insert new target
    new_target = upsert_target(
        memory_db,
        {
            "destination_code": "VCE",
            "destination_name": "Venice, Italy",
            "max_price": 50.0,
            "min_nights": 2,
            "max_nights": 5,
            "window_months": 3,
            "enabled": True,
        },
    )
    assert new_target.id is not None
    assert new_target.destination_code == "VCE"

    # Update existing target
    updated = upsert_target(
        memory_db,
        {
            "destination_code": "VCE",
            "destination_name": "Venice Marco Polo",
            "max_price": 45.0,
        },
    )
    assert updated.id == new_target.id
    assert updated.destination_name == "Venice Marco Polo"
    assert updated.max_price == 45.0

    # Delete target
    deleted = delete_target(memory_db, new_target.id)
    assert deleted is True
    assert delete_target(memory_db, 9999) is False


def test_save_and_retrieve_deals(memory_db):
    deal1 = FlightDeal(
        origin="BUD",
        destination="LON",
        departure_date=date(2026, 12, 1),
        return_date=date(2026, 12, 5),
        airline="Wizz Air",
        flight_number="W6 2201",
        price=38.0,
    )
    deal2 = FlightDeal(
        origin="BUD",
        destination="FCO",
        departure_date=date(2026, 12, 10),
        return_date=date(2026, 12, 14),
        airline="Ryanair",
        flight_number="FR 4371",
        price=42.0,
    )

    save_deal(memory_db, deal1)
    save_deal(memory_db, deal2)

    recent = get_recent_deals(memory_db, limit=10)
    assert len(recent) == 2
    assert {r.destination for r in recent} == {"LON", "FCO"}


def test_deduplication_and_alert_history(memory_db):
    deal = FlightDeal(
        origin="BUD",
        destination="LON",
        departure_date=date(2026, 12, 1),
        return_date=date(2026, 12, 5),
        airline="Wizz Air",
        price=50.0,
    )

    # 1. First time encountered: deal should be alertable
    assert is_deal_alertable(memory_db, deal) is True

    # 2. Record alert sent at €50.00
    record_alert_sent(memory_db, deal, channel="telegram")

    # 3. Same deal, same price: should NOT be alertable
    assert is_deal_alertable(memory_db, deal) is False

    # 4. Same deal, higher price (€55.00): should NOT be alertable
    deal_higher = deal.model_copy(update={"price": 55.0})
    assert is_deal_alertable(memory_db, deal_higher) is False

    # 5. Same deal, marginal price drop (€49.00, only €1 drop < €2 threshold): NOT alertable
    deal_slight_drop = deal.model_copy(update={"price": 49.0})
    assert is_deal_alertable(memory_db, deal_slight_drop) is False

    # 6. Same deal, significant price drop (€47.00, drop of €3 >= €2 threshold): Alertable!
    deal_cheaper = deal.model_copy(update={"price": 47.0})
    assert is_deal_alertable(memory_db, deal_cheaper) is True


def test_check_run_lifecycle(memory_db):
    run = start_check_run(memory_db)
    assert run.id is not None
    assert run.status == "running"
    assert run.completed_at is None

    finished = finish_check_run(
        memory_db,
        run_id=run.id,
        routes_scanned=4,
        deals_found=12,
        new_deals=3,
        error=None,
    )
    assert finished is not None
    assert finished.status == "completed"
    assert finished.routes_scanned == 4
    assert finished.deals_found == 12
    assert finished.new_qualifying_deals == 3
    assert finished.completed_at is not None


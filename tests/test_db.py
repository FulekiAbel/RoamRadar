"""Tests for SQLite database schema, initialization, and repository functions."""

from datetime import date
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from roamradar.core.models import FlightDeal
from roamradar.db.database import init_db
from roamradar.db.repository import (
    cleanup_duplicate_deals,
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

    saved1 = save_deal(memory_db, deal1)
    saved2 = save_deal(memory_db, deal2)

    recent = get_recent_deals(memory_db, limit=10)
    assert len(recent) == 2
    assert {r.destination for r in recent} == {"LON", "FCO"}

    # Upserting deal1 with updated price should NOT create a duplicate row
    deal1_cheaper = deal1.model_copy(update={"price": 32.0, "is_verified": True})
    updated1 = save_deal(memory_db, deal1_cheaper)
    assert updated1.id == saved1.id
    assert updated1.price == 32.0
    assert updated1.is_verified is True

    recent_after = get_recent_deals(memory_db, limit=10)
    assert len(recent_after) == 2


def test_cleanup_duplicate_deals(memory_db):
    from roamradar.db.schema import DiscoveredDealORM
    from datetime import datetime, timezone

    # Force insert duplicate rows directly
    now = datetime.now(timezone.utc)
    dup1 = DiscoveredDealORM(
        origin="BUD",
        destination="PAR",
        departure_date=date(2026, 12, 15),
        return_date=date(2026, 12, 19),
        duration_nights=4,
        airline="Ryanair",
        price=85.0,
        currency="EUR",
        is_verified=False,
        discovered_at=now,
    )
    dup2 = DiscoveredDealORM(
        origin="BUD",
        destination="PAR",
        departure_date=date(2026, 12, 15),
        return_date=date(2026, 12, 19),
        duration_nights=4,
        airline="Ryanair",
        price=65.0,  # Lower price: should be kept
        currency="EUR",
        is_verified=True,
        discovered_at=now,
    )
    dup3 = DiscoveredDealORM(
        origin="BUD",
        destination="PAR",
        departure_date=date(2026, 12, 15),
        return_date=date(2026, 12, 19),
        duration_nights=4,
        airline="Ryanair",
        price=90.0,
        currency="EUR",
        is_verified=False,
        discovered_at=now,
    )
    memory_db.add_all([dup1, dup2, dup3])
    memory_db.commit()

    # Verify 3 duplicate rows exist
    par_deals = memory_db.query(DiscoveredDealORM).filter(DiscoveredDealORM.destination == "PAR").all()
    assert len(par_deals) == 3

    # Cleanup duplicates
    deleted = cleanup_duplicate_deals(memory_db)
    assert deleted == 2

    # Verify only 1 row remains and it has the lowest price
    remaining = memory_db.query(DiscoveredDealORM).filter(DiscoveredDealORM.destination == "PAR").all()
    assert len(remaining) == 1
    assert remaining[0].price == 65.0
    assert remaining[0].is_verified is True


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


def test_price_updates_history_and_source_priority(memory_db):
    from roamradar.db.repository import get_deal_price_history, get_deals, prune_expired_deals
    from datetime import timedelta

    future_dep = date.today() + timedelta(days=30)
    future_ret = future_dep + timedelta(days=3)

    # 1. Initial live Ryanair deal at €40.00
    live_deal = FlightDeal(
        origin="BUD",
        destination="BRU",
        origin_airport="BUD",
        destination_airport="CRL",
        departure_date=future_dep,
        return_date=future_ret,
        airline="Ryanair",
        price=40.0,
        is_verified=True,
        source="ryanair_direct",
    )
    saved = save_deal(memory_db, live_deal)
    assert saved.price == 40.0
    assert saved.lowest_price == 40.0

    # 2. Stale Travelpayouts cache at €25.00 must NOT overwrite recent live Ryanair price
    stale_tp = live_deal.model_copy(
        update={"price": 25.0, "is_verified": False, "source": "travelpayouts"}
    )
    unchanged = save_deal(memory_db, stale_tp)
    assert unchanged.price == 40.0
    assert unchanged.is_verified is True

    # 3. Newer live Ryanair scan shows price rose to €48.00 -> must update price and keep lowest_price=40
    higher_live = live_deal.model_copy(update={"price": 48.0})
    updated = save_deal(memory_db, higher_live)
    assert updated.price == 48.0
    assert updated.previous_price == 40.0
    assert updated.lowest_price == 40.0

    history = get_deal_price_history(memory_db, saved.id)
    assert [h.price for h in history] == [40.0, 48.0]

    # 4. Past-date deal is marked expired and excluded from active get_deals()
    past_deal = FlightDeal(
        origin="BUD",
        destination="LON",
        destination_airport="STN",
        departure_date=date.today() - timedelta(days=5),
        return_date=date.today() - timedelta(days=2),
        airline="Ryanair",
        price=30.0,
        is_verified=True,
        source="ryanair_direct",
    )
    save_deal(memory_db, past_deal)
    pruned = prune_expired_deals(memory_db)
    assert pruned == 1
    active = get_deals(memory_db, include_expired=False)
    assert all(d.departure_date >= date.today() for d in active)


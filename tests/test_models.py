"""Unit tests for RoamRadar core domain models."""

from datetime import date, datetime, timezone
import pytest
from pydantic import ValidationError

from roamradar.core.models import FlightDeal, SearchTarget


def test_flight_deal_duration_nights():
    deal = FlightDeal(
        origin="BUD",
        destination="LON",
        departure_date=date(2026, 12, 1),
        return_date=date(2026, 12, 5),
        airline="Wizz Air",
        flight_number="W6 2201",
        price=45.0,
    )
    assert deal.duration_nights == 4
    assert deal.currency == "EUR"
    assert deal.is_verified is False
    assert isinstance(deal.discovered_at, datetime)


def test_flight_deal_same_day():
    deal = FlightDeal(
        origin="BUD",
        destination="FCO",
        departure_date=date(2026, 12, 1),
        return_date=date(2026, 12, 1),
        airline="Ryanair",
        price=29.0,
    )
    assert deal.duration_nights == 0


def test_flight_deal_invalid_dates():
    with pytest.raises(ValidationError):
        FlightDeal(
            origin="BUD",
            destination="LON",
            departure_date=date(2026, 12, 5),
            return_date=date(2026, 12, 1),
            airline="Wizz Air",
            price=50.0,
        )


def test_search_target_validation():
    # Valid target
    target = SearchTarget(
        destination_code="LON",
        destination_name="London",
        max_price=80.0,
        min_nights=2,
        max_nights=7,
    )
    assert target.min_nights == 2
    assert target.max_nights == 7
    assert target.enabled is True

    # Invalid min_nights > max_nights
    with pytest.raises(ValidationError):
        SearchTarget(
            destination_code="LON",
            destination_name="London",
            max_price=80.0,
            min_nights=5,
            max_nights=3,
        )

    # Invalid negative max_price
    with pytest.raises(ValidationError):
        SearchTarget(
            destination_code="LON",
            destination_name="London",
            max_price=-10.0,
        )

    # Invalid negative min_nights
    with pytest.raises(ValidationError):
        SearchTarget(
            destination_code="LON",
            destination_name="London",
            max_price=50.0,
            min_nights=-1,
        )


def test_search_target_matches():
    target = SearchTarget(
        destination_code="LON",
        destination_name="London",
        max_price=70.0,
        min_nights=2,
        max_nights=5,
    )

    # Perfect match
    qualifying_deal = FlightDeal(
        origin="BUD",
        destination="LON",
        departure_date=date(2026, 12, 1),
        return_date=date(2026, 12, 4),  # 3 nights
        airline="Wizz Air",
        price=65.0,
    )
    assert target.matches(qualifying_deal) is True

    # Price over threshold
    expensive_deal = FlightDeal(
        origin="BUD",
        destination="LON",
        departure_date=date(2026, 12, 1),
        return_date=date(2026, 12, 4),
        airline="British Airways",
        price=85.0,
    )
    assert target.matches(expensive_deal) is False

    # Duration too short (1 night < min 2)
    short_deal = FlightDeal(
        origin="BUD",
        destination="LON",
        departure_date=date(2026, 12, 1),
        return_date=date(2026, 12, 2),  # 1 night
        airline="Wizz Air",
        price=50.0,
    )
    assert target.matches(short_deal) is False

    # Duration too long (6 nights > max 5)
    long_deal = FlightDeal(
        origin="BUD",
        destination="LON",
        departure_date=date(2026, 12, 1),
        return_date=date(2026, 12, 7),  # 6 nights
        airline="Wizz Air",
        price=50.0,
    )
    assert target.matches(long_deal) is False

    # Destination mismatch
    fco_deal = FlightDeal(
        origin="BUD",
        destination="FCO",
        departure_date=date(2026, 12, 1),
        return_date=date(2026, 12, 4),
        airline="Ryanair",
        price=50.0,
    )
    assert target.matches(fco_deal) is False

    # Disabled target
    disabled_target = SearchTarget(
        destination_code="LON",
        destination_name="London",
        max_price=100.0,
        enabled=False,
    )
    assert disabled_target.matches(qualifying_deal) is False


def test_search_target_date_range_and_weekends_only():
    target = SearchTarget(
        destination_code="VLC",
        destination_name="Valencia",
        max_price=60.0,
        min_nights=2,
        max_nights=4,
        date_from=date(2027, 2, 1),
        date_to=date(2027, 2, 28),
        weekends_only=True,
    )

    # Fri Feb 5 -> Sun Feb 7 (2 nights, weekend, inside Feb) -> MATCH
    wk_deal = FlightDeal(
        origin="BUD",
        destination="VLC",
        departure_date=date(2027, 2, 5),
        return_date=date(2027, 2, 7),
        airline="Ryanair",
        price=44.0,
    )
    assert target.matches(wk_deal) is True

    # Tue Feb 2 -> Thu Feb 4 (midweek) -> REJECT
    midweek = wk_deal.model_copy(
        update={"departure_date": date(2027, 2, 2), "return_date": date(2027, 2, 4)}
    )
    assert target.matches(midweek) is False

    # Fri Mar 5 -> Sun Mar 7 (outside date_to) -> REJECT
    out_of_range = wk_deal.model_copy(
        update={"departure_date": date(2027, 3, 5), "return_date": date(2027, 3, 7)}
    )
    assert target.matches(out_of_range) is False


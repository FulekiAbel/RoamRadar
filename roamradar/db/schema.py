"""SQLAlchemy ORM models for RoamRadar database tables."""

from datetime import date, datetime, timezone
from typing import Optional
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base class for SQLAlchemy declarative models."""
    pass


class SearchTargetORM(Base):
    """Search targets defining destinations, price limits, and duration windows."""

    __tablename__ = "search_targets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    destination_code: Mapped[str] = mapped_column(String(10), index=True, unique=True, nullable=False)
    destination_name: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[str] = mapped_column(String(20), default="custom", nullable=False)  # custom | wishlist
    max_price: Mapped[float] = mapped_column(Float, nullable=False)
    min_nights: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    max_nights: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    window_months: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    adults: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    date_from: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    date_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    weekends_only: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    direct_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class DiscoveredDealORM(Base):
    """Stores flight deals discovered during sweeps."""

    __tablename__ = "discovered_deals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("search_targets.id", ondelete="SET NULL"), nullable=True, index=True
    )
    origin: Mapped[str] = mapped_column(String(10), nullable=False)
    destination: Mapped[str] = mapped_column(String(10), index=True, nullable=False)
    origin_airport: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    destination_airport: Mapped[Optional[str]] = mapped_column(String(10), index=True, nullable=True)
    departure_date: Mapped[date] = mapped_column(Date, nullable=False)
    return_date: Mapped[date] = mapped_column(Date, nullable=False)
    outbound_departure_time: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    return_departure_time: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    duration_nights: Mapped[int] = mapped_column(Integer, nullable=False)
    airline: Mapped[str] = mapped_column(String(100), nullable=False)
    flight_number: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    transfers: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    return_transfers: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    adults: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    previous_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    lowest_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="EUR", nullable=False)
    booking_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source: Mapped[str] = mapped_column(String(30), default="unknown", nullable=False)
    source_gate: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    price_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )


class DealPriceHistoryORM(Base):
    """Historical price snapshots for tracking fare changes over time."""

    __tablename__ = "deal_price_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    deal_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("discovered_deals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    price: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="EUR", nullable=False)
    source: Mapped[str] = mapped_column(String(30), default="unknown", nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )


class RouteMonthlyBaselineORM(Base):
    """Unfiltered monthly median round-trip fare baseline per origin/airport/month."""

    __tablename__ = "route_monthly_baselines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    origin: Mapped[str] = mapped_column(String(10), index=True, nullable=False)
    destination_airport: Mapped[str] = mapped_column(String(10), index=True, nullable=False)
    month: Mapped[str] = mapped_column(String(7), index=True, nullable=False)  # YYYY-MM
    median_price: Mapped[float] = mapped_column(Float, nullable=False)
    p25_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    min_price: Mapped[float] = mapped_column(Float, nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="EUR", nullable=False)
    source: Mapped[str] = mapped_column(String(30), default="ryanair_direct", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class AlertHistoryORM(Base):
    """Tracks sent notifications to prevent duplicate alerts unless price drops significantly."""

    __tablename__ = "alert_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fingerprint: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    last_alerted_price: Mapped[float] = mapped_column(Float, nullable=False)
    last_alerted_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(50), default="telegram", nullable=False)


class CheckRunORM(Base):
    """Audit log of monitoring run executions and deal metrics."""

    __tablename__ = "check_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    routes_scanned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deals_found: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    new_qualifying_deals: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="running", nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class LoggedFlightORM(Base):
    """A personal flight the user has taken (Travel Map flight log)."""

    __tablename__ = "logged_flights"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    origin_iata: Mapped[str] = mapped_column(String(10), index=True, nullable=False)
    destination_iata: Mapped[str] = mapped_column(String(10), index=True, nullable=False)
    flight_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    return_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_round_trip: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    airline: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    distance_km: Mapped[float] = mapped_column(Float, nullable=False)  # single leg, Haversine
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class CountryVisitORM(Base):
    """Per-country travel status: visited, lived or wishlist (manual or auto-derived from flights)."""

    __tablename__ = "country_visits"

    country_code: Mapped[str] = mapped_column(String(2), primary_key=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)  # visited | lived | wishlist
    source: Mapped[str] = mapped_column(String(20), default="manual", nullable=False)  # manual | auto_flight
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class AppSettingORM(Base):
    """Lightweight key-value store for user-editable local runtime preferences."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

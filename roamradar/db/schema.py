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
    destination_code: Mapped[str] = mapped_column(String(10), index=True, nullable=False)
    destination_name: Mapped[str] = mapped_column(String(100), nullable=False)
    max_price: Mapped[float] = mapped_column(Float, nullable=False)
    min_nights: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    max_nights: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    window_months: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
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
    departure_date: Mapped[date] = mapped_column(Date, nullable=False)
    return_date: Mapped[date] = mapped_column(Date, nullable=False)
    duration_nights: Mapped[int] = mapped_column(Integer, nullable=False)
    airline: Mapped[str] = mapped_column(String(100), nullable=False)
    flight_number: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="EUR", nullable=False)
    booking_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )


class AlertHistoryORM(Base):
    """Tracks sent notifications to prevent duplicate alerts unless price drops significantly."""

    __tablename__ = "alert_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fingerprint: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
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


"""Core domain models for RoamRadar."""

from datetime import date, datetime, timezone
from typing import Optional
from pydantic import BaseModel, Field, computed_field, model_validator


class FlightDeal(BaseModel):
    """Represents a round-trip flight deal discovered or verified."""

    origin: str
    destination: str
    departure_date: date
    return_date: date
    airline: str
    flight_number: Optional[str] = None
    price: float
    currency: str = "EUR"
    booking_url: Optional[str] = None
    is_verified: bool = False
    discovered_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @computed_field
    @property
    def duration_nights(self) -> int:
        """Number of nights between departure and return."""
        return (self.return_date - self.departure_date).days

    @computed_field
    @property
    def google_flights_url(self) -> str:
        """Direct deep-link to Google Flights search for this specific round trip."""
        return (
            f"https://www.google.com/travel/flights?q=Flights%20to%20{self.destination}"
            f"%20from%20{self.origin}%20on%20{self.departure_date.isoformat()}"
            f"%20through%20{self.return_date.isoformat()}"
        )

    @model_validator(mode="after")
    def validate_dates(self) -> "FlightDeal":
        if self.return_date < self.departure_date:
            raise ValueError("return_date cannot be earlier than departure_date")
        return self


class SearchTarget(BaseModel):
    """Search target criteria for monitoring flight deals."""

    destination_code: str
    destination_name: str
    max_price: float
    min_nights: int = 2
    max_nights: int = 7
    window_months: int = 6
    enabled: bool = True

    @model_validator(mode="after")
    def validate_constraints(self) -> "SearchTarget":
        if self.min_nights < 0:
            raise ValueError("min_nights must be non-negative")
        if self.max_nights < self.min_nights:
            raise ValueError("max_nights must be greater than or equal to min_nights")
        if self.max_price < 0:
            raise ValueError("max_price must be non-negative")
        return self

    def matches(self, deal: FlightDeal) -> bool:
        """Evaluate whether a discovered deal meets this target's criteria."""
        if not self.enabled:
            return False
        if deal.destination.upper() != self.destination_code.upper():
            return False
        if not (self.min_nights <= deal.duration_nights <= self.max_nights):
            return False
        if deal.price > self.max_price:
            return False
        return True


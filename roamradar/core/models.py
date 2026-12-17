"""Core domain models for RoamRadar."""

from datetime import date, datetime, timezone
from typing import Optional
from pydantic import BaseModel, Field, computed_field, model_validator

from roamradar.core.airports import airport_matches_target, get_google_flights_arrival_id


class FlightDeal(BaseModel):
    """Represents a round-trip flight deal discovered or verified."""

    origin: str
    destination: str
    origin_airport: Optional[str] = None
    destination_airport: Optional[str] = None
    departure_date: date
    return_date: date
    outbound_departure_time: Optional[str] = None
    return_departure_time: Optional[str] = None
    airline: str
    flight_number: Optional[str] = None
    transfers: int = 0
    return_transfers: int = 0
    adults: int = 1
    price: float
    currency: str = "EUR"
    booking_url: Optional[str] = None
    is_verified: bool = False
    source: str = "unknown"
    source_gate: Optional[str] = None
    price_updated_at: Optional[datetime] = None
    status: str = "active"
    previous_price: Optional[float] = None
    lowest_price: Optional[float] = None
    discovered_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @computed_field
    @property
    def duration_nights(self) -> int:
        """Number of nights between departure and return."""
        return (self.return_date - self.departure_date).days

    @computed_field
    @property
    def is_direct(self) -> bool:
        """True when both outbound and return legs are nonstop."""
        return self.transfers == 0 and self.return_transfers == 0

    @computed_field
    @property
    def google_flights_url(self) -> str:
        """Direct deep-link to Google Flights search for this exact airport pair, dates, and passengers."""
        orig = (self.origin_airport or self.origin).upper()
        dest_id = get_google_flights_arrival_id(self.destination, self.destination_airport)
        dest_query = dest_id.split(",")[0] if "," in dest_id else dest_id
        pax_suffix = f"%20for%20{self.adults}%20adults" if self.adults > 1 else ""
        return (
            f"https://www.google.com/travel/flights?q=Flights%20to%20{dest_query}"
            f"%20from%20{orig}%20on%20{self.departure_date.isoformat()}"
            f"%20through%20{self.return_date.isoformat()}{pax_suffix}"
        )

    @model_validator(mode="after")
    def validate_and_normalize(self) -> "FlightDeal":
        if self.return_date < self.departure_date:
            raise ValueError("return_date cannot be earlier than departure_date")
        self.origin = self.origin.strip().upper()
        self.destination = self.destination.strip().upper()
        self.origin_airport = (self.origin_airport or self.origin).strip().upper()
        self.destination_airport = (self.destination_airport or self.destination).strip().upper()
        self.currency = self.currency.strip().upper()
        if self.lowest_price is None:
            self.lowest_price = self.price
        return self


def is_weekend_trip(departure_date: date, return_date: date) -> bool:
    """Return True for weekend/long-weekend trips (Thu/Fri/Sat out, Sun/Mon back, 2–4 nights)."""
    nights = (return_date - departure_date).days
    dep_wd = departure_date.weekday()  # Mon=0 .. Thu=3, Fri=4, Sat=5, Sun=6
    ret_wd = return_date.weekday()
    return dep_wd in (3, 4, 5) and ret_wd in (6, 0) and 2 <= nights <= 4


class SearchTarget(BaseModel):
    """Search target criteria for monitoring flight deals."""

    destination_code: str
    destination_name: str
    max_price: float
    min_nights: int = 2
    max_nights: int = 7
    window_months: int = 6
    adults: int = 1
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    weekends_only: bool = False
    direct_only: bool = True
    enabled: bool = True

    @model_validator(mode="after")
    def validate_constraints(self) -> "SearchTarget":
        if self.min_nights < 0:
            raise ValueError("min_nights must be non-negative")
        if self.max_nights < self.min_nights:
            raise ValueError("max_nights must be greater than or equal to min_nights")
        if self.max_price < 0:
            raise ValueError("max_price must be non-negative")
        if not (1 <= self.adults <= 9):
            raise ValueError("adults must be between 1 and 9")
        if self.date_from and self.date_to and self.date_to < self.date_from:
            raise ValueError("date_to cannot be earlier than date_from")
        self.destination_code = self.destination_code.strip().upper()
        return self

    def matches(self, deal: FlightDeal) -> bool:
        """Evaluate whether a discovered deal meets this target's criteria."""
        if not self.enabled:
            return False
        if not airport_matches_target(
            deal.destination, deal.destination_airport, self.destination_code
        ):
            return False
        if not (self.min_nights <= deal.duration_nights <= self.max_nights):
            return False
        if self.date_from and deal.departure_date < self.date_from:
            return False
        if self.date_to and deal.departure_date > self.date_to:
            return False
        if self.weekends_only and not is_weekend_trip(deal.departure_date, deal.return_date):
            return False
        if self.direct_only and not deal.is_direct:
            return False
        if deal.price > self.max_price:
            return False
        return True

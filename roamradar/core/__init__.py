"""RoamRadar core models, airport mappings, and business logic."""

from roamradar.core.airports import (
    airport_matches_target,
    get_airport_label,
    get_airports_for_target,
    get_google_flights_arrival_id,
    get_target_metadata,
    get_travelpayouts_destinations_for_target,
    is_country_target,
    resolve_airline_name,
    resolve_location_input,
    search_locations,
)
from roamradar.core.models import FlightDeal, SearchTarget

__all__ = [
    "FlightDeal",
    "SearchTarget",
    "airport_matches_target",
    "get_airport_label",
    "get_airports_for_target",
    "get_google_flights_arrival_id",
    "get_target_metadata",
    "get_travelpayouts_destinations_for_target",
    "is_country_target",
    "resolve_airline_name",
    "resolve_location_input",
    "search_locations",
]

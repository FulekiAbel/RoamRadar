"""Abstract base classes for RoamRadar flight discovery and verification providers."""

from abc import ABC, abstractmethod
from typing import List
from roamradar.core.models import FlightDeal, SearchTarget


class FlightDiscoveryProvider(ABC):
    """Abstract base provider for discovering candidate flight deals."""

    @abstractmethod
    async def discover_deals(
        self,
        origin: str,
        target: SearchTarget,
        from_month: str,
        to_month: str,
    ) -> List[FlightDeal]:
        """Discover candidate flight deals for origin and target within a month range.

        Args:
            origin: Origin airport/city code (e.g., 'BUD').
            target: SearchTarget containing destination, price limit, duration constraints.
            from_month: Start month formatted as 'YYYY-MM'.
            to_month: End month formatted as 'YYYY-MM'.

        Returns:
            List of candidate FlightDeal objects.
        """
        pass


class FlightVerificationProvider(ABC):
    """Abstract base provider for verifying exact-date flight availability and live price."""

    @abstractmethod
    async def verify_deal(self, deal: FlightDeal) -> FlightDeal:
        """Verify candidate flight deal price and availability on exact dates.

        Args:
            deal: The candidate FlightDeal to verify.

        Returns:
            Updated FlightDeal with `is_verified` set and price/url adjusted if applicable.
        """
        pass


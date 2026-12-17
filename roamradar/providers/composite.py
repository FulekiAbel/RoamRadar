"""Composite discovery provider merging multiple flight sources with live-source priority."""

import asyncio
import logging
from typing import Dict, List, Tuple

from roamradar.core.models import FlightDeal, SearchTarget
from roamradar.db.repository import SOURCE_PRIORITY
from roamradar.providers.base import FlightDiscoveryProvider

logger = logging.getLogger(__name__)


class CompositeDiscoveryProvider(FlightDiscoveryProvider):
    """Queries multiple discovery providers concurrently and merges deals by trust priority."""

    def __init__(self, providers: List[FlightDiscoveryProvider]):
        self.providers = providers

    def consume_monthly_baselines(self) -> List[Dict]:
        """Collect unfiltered monthly baselines produced by any underlying discovery provider."""
        baselines: List[Dict] = []
        for p in self.providers:
            consumer = getattr(p, "consume_monthly_baselines", None)
            if callable(consumer):
                baselines.extend(consumer())
        return baselines

    async def discover_deals(
        self,
        origin: str,
        target: SearchTarget,
        from_month: str,
        to_month: str,
    ) -> List[FlightDeal]:
        if not self.providers:
            return []

        tasks = [
            p.discover_deals(
                origin=origin,
                target=target,
                from_month=from_month,
                to_month=to_month,
            )
            for p in self.providers
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        merged: Dict[Tuple, FlightDeal] = {}
        for provider, res in zip(self.providers, results):
            if isinstance(res, Exception):
                logger.warning(
                    f"Provider {provider.__class__.__name__} failed for {origin}->{target.destination_code}: {res}"
                )
                continue

            for deal in res:
                key = (
                    deal.origin_airport or deal.origin,
                    deal.destination_airport or deal.destination,
                    deal.departure_date,
                    deal.return_date,
                    deal.airline.strip().lower(),
                )
                existing = merged.get(key)
                if existing is None:
                    merged[key] = deal
                else:
                    existing_rank = SOURCE_PRIORITY.get(existing.source, 0)
                    new_rank = SOURCE_PRIORITY.get(deal.source, 0)
                    # Prefer higher-trust source (e.g., Ryanair direct over Travelpayouts cache),
                    # or lower price within the same source trust level
                    if new_rank > existing_rank or (
                        new_rank == existing_rank and deal.price < existing.price
                    ):
                        merged[key] = deal

        return sorted(merged.values(), key=lambda d: (d.price, d.departure_date))

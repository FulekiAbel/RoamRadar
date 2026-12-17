"""Database initialization, models, and repository functions for RoamRadar."""

from roamradar.db.database import (
    DEFAULT_SEARCH_TARGETS,
    SessionLocal,
    engine,
    get_db,
    init_db,
    migrate_sqlite_schema,
)
from roamradar.db.schema import (
    AlertHistoryORM,
    AppSettingORM,
    Base,
    CheckRunORM,
    DealPriceHistoryORM,
    DiscoveredDealORM,
    RouteMonthlyBaselineORM,
    SearchTargetORM,
)

__all__ = [
    "Base",
    "engine",
    "SessionLocal",
    "get_db",
    "init_db",
    "migrate_sqlite_schema",
    "DEFAULT_SEARCH_TARGETS",
    "SearchTargetORM",
    "DiscoveredDealORM",
    "DealPriceHistoryORM",
    "RouteMonthlyBaselineORM",
    "AlertHistoryORM",
    "CheckRunORM",
    "AppSettingORM",
]

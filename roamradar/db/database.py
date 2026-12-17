"""SQLite database engine, session factory, schema upgrades, and initialization routines."""

from contextlib import contextmanager
import logging
from typing import Generator
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from roamradar.config import settings
from roamradar.db.schema import Base, SearchTargetORM

logger = logging.getLogger(__name__)

# Connect args for SQLite to allow multi-threaded access
connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    echo=False,
)


def _configure_sqlite_pragmas(dbapi_connection, _connection_record):
    """Enable foreign keys, WAL mode (for file DBs), and busy timeout on SQLite connections."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        # WAL mode improves concurrent local read/write performance for file-backed DBs
        cursor.execute("PRAGMA journal_mode=WAL")
    except Exception:
        pass
    finally:
        cursor.close()


if settings.DATABASE_URL.startswith("sqlite"):
    event.listen(engine, "connect", _configure_sqlite_pragmas)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

DEFAULT_SEARCH_TARGETS = [
    {
        "destination_code": "LON",
        "destination_name": "London, United Kingdom",
        "max_price": 70.0,
        "min_nights": 2,
        "max_nights": 7,
        "window_months": 6,
        "direct_only": True,
        "enabled": True,
    },
    {
        "destination_code": "FCO",
        "destination_name": "Rome, Italy",
        "max_price": 60.0,
        "min_nights": 2,
        "max_nights": 7,
        "window_months": 6,
        "direct_only": True,
        "enabled": True,
    },
    {
        "destination_code": "PAR",
        "destination_name": "Paris, France",
        "max_price": 90.0,
        "min_nights": 2,
        "max_nights": 7,
        "window_months": 6,
        "direct_only": True,
        "enabled": True,
    },
    {
        "destination_code": "BRU",
        "destination_name": "Brussels, Belgium",
        "max_price": 65.0,
        "min_nights": 2,
        "max_nights": 7,
        "window_months": 6,
        "direct_only": True,
        "enabled": True,
    },
]

# Additive column definitions for seamless in-place SQLite upgrades
_SQLITE_COLUMN_MIGRATIONS = {
    "search_targets": [
        ("category", "VARCHAR(20) NOT NULL DEFAULT 'custom'"),
        ("direct_only", "BOOLEAN NOT NULL DEFAULT 1"),
        ("adults", "INTEGER NOT NULL DEFAULT 1"),
        ("date_from", "DATE"),
        ("date_to", "DATE"),
        ("weekends_only", "BOOLEAN NOT NULL DEFAULT 0"),
    ],
    "discovered_deals": [
        ("origin_airport", "VARCHAR(10)"),
        ("destination_airport", "VARCHAR(10)"),
        ("outbound_departure_time", "VARCHAR(16)"),
        ("return_departure_time", "VARCHAR(16)"),
        ("transfers", "INTEGER NOT NULL DEFAULT 0"),
        ("return_transfers", "INTEGER NOT NULL DEFAULT 0"),
        ("adults", "INTEGER NOT NULL DEFAULT 1"),
        ("previous_price", "FLOAT"),
        ("lowest_price", "FLOAT"),
        ("source", "VARCHAR(30) NOT NULL DEFAULT 'unknown'"),
        ("source_gate", "VARCHAR(100)"),
        ("status", "VARCHAR(20) NOT NULL DEFAULT 'active'"),
        ("is_pinned", "BOOLEAN NOT NULL DEFAULT 0"),
        ("price_updated_at", "DATETIME"),
        ("verified_at", "DATETIME"),
    ],
}


def migrate_sqlite_schema(db_engine) -> None:
    """Safely add missing columns to existing SQLite tables without losing data."""
    if not str(db_engine.url).startswith("sqlite"):
        return

    with db_engine.begin() as conn:
        for table_name, columns in _SQLITE_COLUMN_MIGRATIONS.items():
            res = conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
            if not res:
                continue
            existing_cols = {row[1] for row in res}
            for col_name, col_ddl in columns:
                if col_name not in existing_cols:
                    logger.info(f"Migrating SQLite table {table_name}: adding column {col_name}")
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_ddl}"))

        # Backfill airports & lowest_price on legacy rows if needed
        conn.execute(
            text(
                "UPDATE discovered_deals "
                "SET origin_airport = COALESCE(origin_airport, origin), "
                "    destination_airport = COALESCE(destination_airport, destination), "
                "    lowest_price = COALESCE(lowest_price, price)"
            )
        )


def init_db(target_engine=None, seed: bool = True) -> None:
    """Create all tables, migrate legacy columns, seed defaults, and clean stale/duplicate deals."""
    from roamradar.db.repository import cleanup_duplicate_deals, prune_expired_deals

    db_engine = target_engine or engine
    Base.metadata.create_all(bind=db_engine)
    migrate_sqlite_schema(db_engine)

    session_factory = sessionmaker(bind=db_engine)
    with session_factory() as session:
        if seed:
            count = session.query(SearchTargetORM).count()
            if count == 0:
                for target_data in DEFAULT_SEARCH_TARGETS:
                    target = SearchTargetORM(**target_data)
                    session.add(target)
                session.commit()

        # Clean up any duplicate rows and mark past departures as expired
        cleanup_duplicate_deals(session)
        prune_expired_deals(session)


@contextmanager
def get_db(session_factory=None) -> Generator[Session, None, None]:
    """Provide a transactional database session context."""
    factory = session_factory or SessionLocal
    db = factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

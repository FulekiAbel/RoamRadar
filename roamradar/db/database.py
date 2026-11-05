"""SQLite database engine, session factory, and initialization routines."""

from contextlib import contextmanager
from typing import Generator
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from roamradar.config import settings
from roamradar.db.schema import Base, SearchTargetORM

# Connect args for SQLite to allow multi-threaded access
connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

DEFAULT_SEARCH_TARGETS = [
    {
        "destination_code": "LON",
        "destination_name": "London, United Kingdom",
        "max_price": 70.0,
        "min_nights": 2,
        "max_nights": 7,
        "window_months": 6,
        "enabled": True,
    },
    {
        "destination_code": "FCO",
        "destination_name": "Rome, Italy",
        "max_price": 60.0,
        "min_nights": 2,
        "max_nights": 7,
        "window_months": 6,
        "enabled": True,
    },
    {
        "destination_code": "PAR",
        "destination_name": "Paris, France",
        "max_price": 90.0,
        "min_nights": 2,
        "max_nights": 7,
        "window_months": 6,
        "enabled": True,
    },
    {
        "destination_code": "BRU",
        "destination_name": "Brussels, Belgium",
        "max_price": 65.0,
        "min_nights": 2,
        "max_nights": 7,
        "window_months": 6,
        "enabled": True,
    },
]


def init_db(target_engine=None, seed: bool = True) -> None:
    """Create all tables, seed default targets if the table is empty, and clean up duplicate deals."""
    from roamradar.db.repository import cleanup_duplicate_deals

    db_engine = target_engine or engine
    Base.metadata.create_all(bind=db_engine)

    session_factory = sessionmaker(bind=db_engine)
    with session_factory() as session:
        if seed:
            count = session.query(SearchTargetORM).count()
            if count == 0:
                for target_data in DEFAULT_SEARCH_TARGETS:
                    target = SearchTargetORM(**target_data)
                    session.add(target)
                session.commit()

        # Clean up any existing duplicate deals
        cleanup_duplicate_deals(session)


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


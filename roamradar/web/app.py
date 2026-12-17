"""FastAPI application initialization, provider wiring, and lifespan management."""

from contextlib import asynccontextmanager
import logging
from pathlib import Path
from typing import List
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from roamradar.config import settings
from roamradar.core.engine import MonitoringEngine
from roamradar.core.scheduler import LocalScanScheduler
from roamradar.db.database import SessionLocal, init_db
from roamradar.db.repository import get_app_setting
from roamradar.notifications.telegram import TelegramNotifier
from roamradar.providers.base import FlightDiscoveryProvider
from roamradar.providers.composite import CompositeDiscoveryProvider
from roamradar.providers.mock import MockFlightProvider
from roamradar.providers.ryanair import RyanairDirectProvider
from roamradar.providers.serpapi import SerpApiGoogleFlightsProvider
from roamradar.providers.travelpayouts import TravelpayoutsDataApiProvider
from roamradar.web.routes import router
from roamradar.web.travel_routes import travel_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)


def build_discovery_provider() -> FlightDiscoveryProvider:
    """Assemble the active live discovery pipeline (Ryanair Direct + Travelpayouts) or Mock fallback."""
    providers: List[FlightDiscoveryProvider] = []

    if settings.ENABLE_RYANAIR_DIRECT:
        providers.append(RyanairDirectProvider(currency=settings.DEFAULT_CURRENCY))

    if settings.TRAVELPAYOUTS_TOKEN:
        providers.append(
            TravelpayoutsDataApiProvider(
                token=settings.TRAVELPAYOUTS_TOKEN,
                max_cache_age_days=settings.MAX_CACHE_AGE_DAYS,
                currency=settings.DEFAULT_CURRENCY,
            )
        )

    if not providers:
        return MockFlightProvider()
    if len(providers) == 1:
        return providers[0]
    return CompositeDiscoveryProvider(providers)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan context: initialize DB, engine, notifier, and local scheduler."""
    # 1. Initialize & migrate SQLite database, seed defaults, prune expired deals
    init_db()

    # 2. Configure notifier
    notifier = TelegramNotifier()
    app.state.notifier = notifier

    # 3. Select discovery & verification providers
    discovery_provider = build_discovery_provider()
    if settings.SERPAPI_API_KEY:
        verification_provider = SerpApiGoogleFlightsProvider(api_key=settings.SERPAPI_API_KEY)
    else:
        verification_provider = MockFlightProvider()

    # 4. Load persisted local user preferences (origin, adults, scan interval, verification cap)
    with SessionLocal() as db:
        saved_origin = get_app_setting(db, "origin") or settings.DEFAULT_ORIGIN
        saved_adults_raw = get_app_setting(db, "adults")
        saved_interval_raw = get_app_setting(db, "scan_interval_minutes")
        saved_cap_raw = get_app_setting(db, "max_verifications_per_scan")

    saved_adults = int(saved_adults_raw) if saved_adults_raw and saved_adults_raw.isdigit() else settings.DEFAULT_ADULTS
    scan_interval = int(saved_interval_raw) if saved_interval_raw and saved_interval_raw.isdigit() else settings.SCAN_INTERVAL_MINUTES
    verif_cap = int(saved_cap_raw) if saved_cap_raw and saved_cap_raw.isdigit() else settings.MAX_VERIFICATIONS_PER_SCAN

    # 5. Instantiate MonitoringEngine if not already injected (e.g. by tests)
    if not getattr(app.state, "engine", None):
        app.state.engine = MonitoringEngine(
            db_session_factory=SessionLocal,
            discovery_provider=discovery_provider,
            verification_provider=verification_provider,
            notifier=notifier,
            origin=saved_origin,
            adults=saved_adults,
            max_verifications_per_scan=verif_cap,
        )

    # 6. Start local background scheduler when enabled
    scheduler = None
    if settings.SCHEDULER_ENABLED and scan_interval > 0:
        scheduler = LocalScanScheduler(
            engine=app.state.engine,
            interval_minutes=scan_interval,
            auto_verify=settings.SCAN_AUTO_VERIFY,
        )
        scheduler.start()
    app.state.scheduler = scheduler

    yield

    if scheduler is not None:
        await scheduler.stop()


def create_app() -> FastAPI:
    """FastAPI application factory."""
    app = FastAPI(
        title="RoamRadar",
        description="Local live flight deal discovery and price history tracker",
        version="0.2.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            f"http://127.0.0.1:{settings.PORT}",
            f"http://localhost:{settings.PORT}",
        ],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.include_router(router)
    app.include_router(travel_router)

    return app


app = create_app()

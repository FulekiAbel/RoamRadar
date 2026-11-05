"""FastAPI application initialization and lifespan management."""

from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from roamradar.config import settings
from roamradar.core.engine import MonitoringEngine
from roamradar.db.database import SessionLocal, init_db
from roamradar.providers.mock import MockFlightProvider
from roamradar.providers.serpapi import SerpApiGoogleFlightsProvider
from roamradar.providers.travelpayouts import TravelpayoutsDataApiProvider
from roamradar.web.routes import router

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan context: initialize DB and monitoring engine."""
    # 1. Initialize SQLite database and default targets
    init_db()

    # 2. Select providers based on credentials
    if settings.TRAVELPAYOUTS_TOKEN:
        discovery_provider = TravelpayoutsDataApiProvider(token=settings.TRAVELPAYOUTS_TOKEN)
    else:
        discovery_provider = MockFlightProvider()

    if settings.SERPAPI_API_KEY:
        verification_provider = SerpApiGoogleFlightsProvider(api_key=settings.SERPAPI_API_KEY)
    else:
        verification_provider = MockFlightProvider()

    # 3. Instantiate and attach MonitoringEngine if not already configured
    if not getattr(app.state, "engine", None):
        engine = MonitoringEngine(
            db_session_factory=SessionLocal,
            discovery_provider=discovery_provider,
            verification_provider=verification_provider,
            origin="BUD",
        )
        app.state.engine = engine

    yield

    # Teardown logic if any


def create_app() -> FastAPI:
    """FastAPI application factory."""
    app = FastAPI(
        title="RoamRadar",
        description="Automated flight deal tracking engine and dashboard",
        version="0.1.0",
        lifespan=lifespan,
    )

    # Enable CORS for developer convenience
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Mount static assets
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # Include routes
    app.include_router(router)

    return app


app = create_app()

"""Entrypoint script for RoamRadar local web dashboard and background monitor."""

import uvicorn

from roamradar.config import settings

if __name__ == "__main__":
    uvicorn.run(
        "roamradar.web.app:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=(settings.ROAMRADAR_ENV == "development"),
    )

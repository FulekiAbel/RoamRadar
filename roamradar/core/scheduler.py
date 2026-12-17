"""Lightweight asyncio background scheduler for periodic local flight monitoring."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from typing import Optional

from roamradar.core.engine import MonitoringEngine

logger = logging.getLogger(__name__)


class LocalScanScheduler:
    """Periodically triggers MonitoringEngine.run_scan() while the local server runs."""

    def __init__(
        self,
        engine: MonitoringEngine,
        interval_minutes: int = 360,
        auto_verify: bool = False,
    ):
        self.engine = engine
        self.interval_minutes = max(1, int(interval_minutes))
        self.auto_verify = auto_verify
        self._task: Optional[asyncio.Task] = None
        self._stop_event: Optional[asyncio.Event] = None
        self.next_run_at: Optional[datetime] = None

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def next_run_iso(self) -> Optional[str]:
        return self.next_run_at.isoformat() if self.next_run_at else None

    def update_interval(self, interval_minutes: int) -> None:
        """Update scan interval and reschedule the next run."""
        self.interval_minutes = max(1, int(interval_minutes))
        if self.is_running:
            self.next_run_at = datetime.now(timezone.utc) + timedelta(minutes=self.interval_minutes)

    def start(self) -> None:
        if self.is_running:
            return
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="roamradar-scheduler")
        logger.info(
            f"LocalScanScheduler started (interval={self.interval_minutes}m, auto_verify={self.auto_verify})"
        )

    async def stop(self) -> None:
        if not self._task:
            return
        if self._stop_event:
            self._stop_event.set()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        finally:
            self._task = None
            self.next_run_at = None
            logger.info("LocalScanScheduler stopped.")

    async def _loop(self) -> None:
        assert self._stop_event is not None
        delay_seconds = self.interval_minutes * 60

        while not self._stop_event.is_set():
            self.next_run_at = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=delay_seconds)
                break
            except asyncio.TimeoutError:
                pass

            try:
                logger.info("Running scheduled flight deal scan...")
                summary = await self.engine.run_scan(verify=self.auto_verify)
                logger.info(
                    f"Scheduled scan finished: status={summary.get('status')}, "
                    f"deals_found={summary.get('deals_found')}, "
                    f"new_qualifying={summary.get('new_qualifying_deals_count')}"
                )
            except Exception as exc:
                logger.exception(f"Scheduled scan raised an error: {exc}")

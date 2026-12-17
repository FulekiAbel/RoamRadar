"""Telegram Bot API notifier for real-time RoamRadar flight deal alerts."""

from html import escape
import logging
from typing import Optional
import httpx

from roamradar.config import settings
from roamradar.core.airports import get_airport_label
from roamradar.core.models import FlightDeal, SearchTarget

logger = logging.getLogger(__name__)


class TelegramNotifier:
    """Sends formatted HTML flight deal alerts via the Telegram Bot API."""

    channel = "telegram"

    def __init__(
        self,
        bot_token: Optional[str] = None,
        chat_id: Optional[str] = None,
        client: Optional[httpx.AsyncClient] = None,
    ):
        self.bot_token = settings.TELEGRAM_BOT_TOKEN if bot_token is None else bot_token
        self.chat_id = settings.TELEGRAM_CHAT_ID if chat_id is None else chat_id
        self._client = client

    @property
    def is_configured(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    def format_deal_message(self, deal: FlightDeal, target: SearchTarget) -> str:
        orig_ap = escape(deal.origin_airport or deal.origin)
        dest_ap = escape(deal.destination_airport or deal.destination)
        dest_label = escape(get_airport_label(dest_ap) or target.destination_name)
        airline = escape(deal.airline)
        badge = "Live Airline" if deal.source == "ryanair_direct" else (
            "Verified Live" if deal.is_verified else "Cached Estimate"
        )
        stops = "Direct" if deal.is_direct else f"{max(deal.transfers, deal.return_transfers)} stop"

        lines = [
            f"<b>RoamRadar Deal Alert: {orig_ap} → {dest_ap}</b>",
            f"{dest_label} · <b>€{deal.price:.2f}</b> ({escape(badge)})",
            f"Dates: {deal.departure_date.isoformat()} → {deal.return_date.isoformat()} ({deal.duration_nights} nights)",
            f"Airline: {airline} ({stops})",
        ]
        if deal.booking_url:
            lines.append(f'<a href="{escape(deal.booking_url)}">Book Flight</a>')
        lines.append(f'<a href="{escape(deal.google_flights_url)}">View on Google Flights</a>')
        return "\n".join(lines)

    async def _send_html(self, text: str) -> bool:
        if not self.is_configured:
            return False

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }

        should_close = False
        client = self._client
        if client is None:
            client = httpx.AsyncClient(timeout=15.0)
            should_close = True

        try:
            res = await client.post(url, json=payload)
            if res.status_code != 200:
                logger.warning(f"Telegram API returned {res.status_code}: {res.text}")
                return False
            return True
        except httpx.RequestError as exc:
            logger.warning(f"Telegram network error: {exc}")
            return False
        finally:
            if should_close:
                await client.aclose()

    async def send_deal_alert(self, deal: FlightDeal, target: SearchTarget) -> bool:
        """Send a formatted flight deal notification to Telegram."""
        return await self._send_html(self.format_deal_message(deal, target))

    async def send_test_message(self) -> bool:
        """Send a test ping message to verify Telegram bot configuration."""
        return await self._send_html(
            "<b>RoamRadar</b> is connected and ready to send live flight deal alerts."
        )

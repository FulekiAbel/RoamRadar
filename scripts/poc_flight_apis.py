"""CLI validation harness and proof-of-concept for RoamRadar flight discovery & verification."""

import argparse
import asyncio
from datetime import datetime
import sys
from pathlib import Path
from typing import List

# Ensure UTF-8 output encoding across Windows terminals
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
if hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from roamradar.config import settings
from roamradar.core.models import FlightDeal, SearchTarget
from roamradar.providers.mock import MockFlightProvider
from roamradar.providers.serpapi import SerpApiGoogleFlightsProvider
from roamradar.providers.travelpayouts import TravelpayoutsDataApiProvider

console = Console()

DEFAULT_DESTINATIONS = {
    "LON": {"name": "London, UK", "default_max_price": 75.0},
    "FCO": {"name": "Rome, Italy", "default_max_price": 70.0},
    "PAR": {"name": "Paris, France", "default_max_price": 85.0},
    "BRU": {"name": "Brussels, Belgium", "default_max_price": 65.0},
}


def calculate_month_range(start_date: datetime, count_months: int) -> tuple[str, str]:
    """Calculate from_month and to_month strings (YYYY-MM)."""
    from_month = start_date.strftime("%Y-%m")
    year = start_date.year
    month = start_date.month + count_months - 1
    while month > 12:
        year += 1
        month -= 12
    to_month = f"{year:04d}-{month:02d}"
    return from_month, to_month


async def run_poc(
    origin: str,
    destinations: List[str],
    months_count: int,
    min_nights: int,
    max_nights: int,
    max_price_override: float | None,
    verify: bool,
    force_mock: bool,
) -> None:
    now = datetime.now()
    from_month, to_month = calculate_month_range(now, months_count)

    use_mock_discovery = force_mock or not bool(settings.TRAVELPAYOUTS_TOKEN)
    use_mock_verification = force_mock or not bool(settings.SERPAPI_API_KEY)

    discovery_provider_name = (
        "MockFlightProvider (Offline/Synthetic)"
        if use_mock_discovery
        else "TravelpayoutsDataApiProvider (Live API)"
    )
    verification_provider_name = (
        "MockFlightProvider"
        if use_mock_verification
        else "SerpApiGoogleFlightsProvider (Live Google Flights)"
    )

    console.print(
        Panel.fit(
            f"[bold cyan]RoamRadar Flight Intelligence — Phase 1 PoC[/bold cyan]\n"
            f"[bold]Origin:[/bold] [yellow]{origin}[/yellow]  |  "
            f"[bold]Destinations:[/bold] [yellow]{', '.join(destinations)}[/yellow]  |  "
            f"[bold]Window:[/bold] {from_month} -> {to_month} ({months_count} months)\n"
            f"[bold]Duration:[/bold] {min_nights}–{max_nights} nights  |  "
            f"[bold]Discovery Provider:[/bold] {discovery_provider_name}\n"
            f"[bold]Verify Enabled:[/bold] {'Yes (' + verification_provider_name + ')' if verify else 'No'}",
            border_style="cyan",
            title="🔍 Scanning Configuration",
        )
    )

    discovery_provider = (
        MockFlightProvider()
        if use_mock_discovery
        else TravelpayoutsDataApiProvider()
    )

    verification_provider = (
        MockFlightProvider()
        if use_mock_verification
        else SerpApiGoogleFlightsProvider()
    )

    all_qualifying_deals: List[FlightDeal] = []
    routes_scanned = 0

    with console.status("[bold green]Discovering flight deals across flexible dates...", spinner="dots"):
        for dest in destinations:
            dest_code = dest.strip().upper()
            dest_meta = DEFAULT_DESTINATIONS.get(dest_code, {"name": dest_code, "default_max_price": 80.0})
            price_limit = max_price_override if max_price_override is not None else dest_meta["default_max_price"]

            target = SearchTarget(
                destination_code=dest_code,
                destination_name=dest_meta["name"],
                max_price=price_limit,
                min_nights=min_nights,
                max_nights=max_nights,
                window_months=months_count,
                enabled=True,
            )

            deals = await discovery_provider.discover_deals(
                origin=origin,
                target=target,
                from_month=from_month,
                to_month=to_month,
            )
            all_qualifying_deals.extend(deals)
            routes_scanned += 1

    # Optional verification phase
    verified_deals: List[FlightDeal] = []
    if verify and all_qualifying_deals:
        with console.status("[bold magenta]Verifying candidate flight deals with verification provider...", spinner="earth"):
            for deal in all_qualifying_deals:
                v_deal = await verification_provider.verify_deal(deal)
                verified_deals.append(v_deal)
    else:
        verified_deals = all_qualifying_deals

    # Render results table
    table = Table(
        title=f"✈️ Discovered Flight Deals ({origin} -> {', '.join(destinations)})",
        header_style="bold magenta",
        show_lines=True,
    )
    table.add_column("#", style="dim", justify="right", width=3)
    table.add_column("Route", style="bold cyan", width=12)
    table.add_column("Dates (Out -> In)", style="green", width=25)
    table.add_column("Nights", justify="center", width=8)
    table.add_column("Airline & Flight", style="blue", width=18)
    table.add_column("Price (€)", justify="right", style="bold yellow", width=10)
    table.add_column("Status", justify="center", width=14)
    table.add_column("Booking / Search Link", style="dim", overflow="fold")

    # Sort deals by price ascending
    verified_deals.sort(key=lambda d: d.price)

    for idx, d in enumerate(verified_deals, 1):
        status_text = (
            Text("✔ Verified", style="bold green")
            if d.is_verified
            else Text("Candidate", style="dim yellow")
        )
        flight_str = f"{d.airline} ({d.flight_number or 'N/A'})"
        date_str = f"{d.departure_date.strftime('%Y-%m-%d')} -> {d.return_date.strftime('%Y-%m-%d')}"
        table.add_row(
            str(idx),
            f"{d.origin} -> {d.destination}",
            date_str,
            f"{d.duration_nights} nights",
            flight_str,
            f"€{d.price:.2f}",
            status_text,
            d.booking_url or "—",
        )

    console.print(table)

    # Summary Panel
    verified_count = sum(1 for d in verified_deals if d.is_verified)
    cheapest = min(verified_deals, key=lambda d: d.price) if verified_deals else None
    cheapest_text = (
        f"€{cheapest.price:.2f} ({cheapest.origin}->{cheapest.destination} on {cheapest.departure_date})"
        if cheapest
        else "N/A"
    )

    console.print(
        Panel(
            f"[bold]Routes Scanned:[/bold] {routes_scanned} ({', '.join(destinations)})\n"
            f"[bold]Month Sweep:[/bold] {from_month} through {to_month}\n"
            f"[bold]Qualifying Deals Found:[/bold] [bold green]{len(verified_deals)}[/bold green]\n"
            f"[bold]Verified Deals:[/bold] [bold cyan]{verified_count} / {len(verified_deals)}[/bold cyan]\n"
            f"[bold]Cheapest Deal:[/bold] [bold yellow]{cheapest_text}[/bold yellow]",
            title="📊 Scan Summary",
            border_style="green",
        )
    )


def main():
    parser = argparse.ArgumentParser(
        description="RoamRadar Phase 1 Flight API Proof-of-Concept & Validation Harness"
    )
    parser.add_argument(
        "--origin",
        type=str,
        default="BUD",
        help="Origin airport code (default: BUD)",
    )
    parser.add_argument(
        "--destinations",
        type=str,
        default="LON,FCO,PAR,BRU",
        help="Comma-separated list of destination airport/city codes (default: LON,FCO,PAR,BRU)",
    )
    parser.add_argument(
        "--months",
        type=int,
        default=3,
        help="Number of months to scan ahead (default: 3)",
    )
    parser.add_argument(
        "--min-nights",
        type=int,
        default=2,
        help="Minimum stay duration in nights (default: 2)",
    )
    parser.add_argument(
        "--max-nights",
        type=int,
        default=7,
        help="Maximum stay duration in nights (default: 7)",
    )
    parser.add_argument(
        "--max-price",
        type=float,
        default=None,
        help="Optional ceiling price override in EUR across all destinations",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Run verification step for discovered deals",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Force use of mock provider regardless of environment API keys",
    )

    args = parser.parse_args()
    dest_list = [d.strip().upper() for d in args.destinations.split(",") if d.strip()]

    asyncio.run(
        run_poc(
            origin=args.origin.upper(),
            destinations=dest_list,
            months_count=args.months,
            min_nights=args.min_nights,
            max_nights=args.max_nights,
            max_price_override=args.max_price,
            verify=args.verify,
            force_mock=args.mock,
        )
    )


if __name__ == "__main__":
    main()


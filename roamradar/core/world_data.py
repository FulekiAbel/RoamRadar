"""Worldwide airport & country reference data (local static JSON, cached in memory).

Datasets live in ``roamradar/data/`` and are generated once by ``scripts/build_world_data.py``.
Runtime and tests never call external airport APIs.
"""

from __future__ import annotations

import json
import math
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
AIRPORTS_FILE = DATA_DIR / "world_airports.json"
COUNTRIES_FILE = DATA_DIR / "world_countries.json"

EARTH_RADIUS_KM = 6371.0088
EARTH_CIRCUMFERENCE_KM = 40075.0
KM_PER_MILE = 1.609344
TOTAL_UN_COUNTRIES = 195
CONTINENTS = ["Europe", "Asia", "North America", "South America", "Africa", "Oceania"]


def _norm(text: Optional[str]) -> str:
    """Lowercase, accent-stripped text for forgiving search matching."""
    if not text:
        return ""
    nfkd = unicodedata.normalize("NFKD", str(text))
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower().strip()


@lru_cache(maxsize=1)
def load_airports() -> Dict[str, Dict[str, Any]]:
    """Return a dict of IATA code -> airport record (cached)."""
    with AIRPORTS_FILE.open(encoding="utf-8") as fh:
        data = json.load(fh)
    return {a["iata"].upper(): a for a in data}


@lru_cache(maxsize=1)
def load_countries() -> Dict[str, Dict[str, Any]]:
    """Return a dict of ISO alpha-2 -> country record (cached)."""
    with COUNTRIES_FILE.open(encoding="utf-8") as fh:
        data = json.load(fh)
    return {c["code"].upper(): c for c in data}


@lru_cache(maxsize=1)
def _search_index() -> List[Dict[str, Any]]:
    countries = load_countries()
    index = []
    for a in load_airports().values():
        country = countries.get(a["country_code"], {})
        index.append(
            {
                "airport": a,
                "iata": a["iata"],
                "city": _norm(a.get("city")),
                "name": _norm(a.get("name")),
                "country": _norm(country.get("name")),
            }
        )
    return index


def get_airport(iata: Optional[str]) -> Optional[Dict[str, Any]]:
    if not iata:
        return None
    return load_airports().get(iata.strip().upper())


def get_country(code: Optional[str]) -> Optional[Dict[str, Any]]:
    if not code:
        return None
    return load_countries().get(code.strip().upper())


def get_airport_country_code(iata: Optional[str]) -> Optional[str]:
    airport = get_airport(iata)
    return airport["country_code"] if airport else None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two coordinates in kilometres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))


def airport_distance_km(origin: str, destination: str) -> Optional[float]:
    a, b = get_airport(origin), get_airport(destination)
    if not a or not b:
        return None
    return round(haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]), 1)


def enrich_airport(airport: Dict[str, Any]) -> Dict[str, Any]:
    country = get_country(airport.get("country_code")) or {}
    return {
        "iata": airport["iata"],
        "name": airport.get("name"),
        "city": airport.get("city"),
        "country_code": airport.get("country_code"),
        "country_name": country.get("name", airport.get("country_code")),
        "flag": country.get("flag", ""),
        "lat": airport.get("lat"),
        "lon": airport.get("lon"),
    }


def search_airports(query: str, limit: int = 12) -> List[Dict[str, Any]]:
    """Rank airports: exact IATA, then city prefix/contains, airport name, country."""
    q = _norm(query)
    if not q:
        return []
    q_upper = q.upper()
    airports = load_airports()
    scored: Dict[str, float] = {}

    def bump(iata: str, score: float) -> None:
        if score > scored.get(iata, 0):
            scored[iata] = score

    if len(q_upper) == 3 and q_upper in airports:
        bump(q_upper, 1000)

    # Metro city aliases from the deal catalog (e.g. "tokyo" -> HND, NRT)
    from roamradar.core.airports import CITY_CATALOG

    for code, meta in CITY_CATALOG.items():
        names = [_norm(meta.get("name"))] + [_norm(x) for x in meta.get("aliases", [])]
        if any(n == q or (len(q) >= 3 and n.startswith(q)) for n in names):
            for ap in meta.get("airports", []):
                if ap in airports:
                    bump(ap, 600)

    for entry in _search_index():
        iata = entry["iata"]
        score = 0.0
        if iata.startswith(q_upper) and len(q_upper) >= 2:
            score = max(score, 500)
        if entry["city"] == q:
            score = max(score, 450)
        elif entry["city"].startswith(q):
            score = max(score, 400)
        elif len(q) >= 3 and q in entry["city"]:
            score = max(score, 300)
        if len(q) >= 3 and q in entry["name"]:
            score = max(score, 250 if entry["name"].startswith(q) else 200)
        if len(q) >= 3 and entry["country"].startswith(q):
            score = max(score, 100)
        if score:
            # Prefer major international airports when ties occur
            name = entry["name"]
            if "international" in name:
                score += 20
            if "(all airports)" in name:
                score -= 5
            bump(iata, score)

    ranked = sorted(scored.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return [enrich_airport(airports[iata]) for iata, _ in ranked]


def countries_catalog() -> List[Dict[str, Any]]:
    """Country metadata list (sorted by name) for client map binding & checklist."""
    return sorted(load_countries().values(), key=lambda c: c["name"])


def continent_totals() -> Dict[str, int]:
    totals = {name: 0 for name in CONTINENTS}
    for c in load_countries().values():
        if c.get("is_un_member") and c.get("continent") in totals:
            totals[c["continent"]] += 1
    return totals


def get_top_airports_for_country(country_code: str, limit: int = 3) -> List[str]:
    """Return up to ``limit`` major commercial IATA airports for any country worldwide."""
    code = (country_code or "").strip().upper()
    if not code:
        return []
    from roamradar.core.airports import AIRPORT_NAMES, CITY_CATALOG, COUNTRY_CATALOG, METRO_ONLY_CODES

    if code in COUNTRY_CATALOG:
        out: List[str] = []
        for city_code in COUNTRY_CATALOG[code]["top_cities"]:
            meta = CITY_CATALOG.get(city_code)
            ap = meta["airports"][0] if meta and meta.get("airports") else city_code
            if ap not in out:
                out.append(ap)
        return out[:limit]

    candidates = [
        a
        for a in load_airports().values()
        if a.get("country_code") == code and a["iata"] not in METRO_ONLY_CODES
    ]
    if not candidates:
        return []

    def _score(ap: Dict[str, Any]) -> tuple:
        iata = ap["iata"]
        name_low = (ap.get("name") or "").lower()
        return (
            1 if iata in AIRPORT_NAMES or iata in CITY_CATALOG else 0,
            1 if "international" in name_low else 0,
            1 if "regional" not in name_low and "municipal" not in name_low and "airfield" not in name_low else 0,
            -len(name_low),
            iata,
        )

    candidates.sort(key=_score, reverse=True)
    selected: List[str] = []
    seen_cities = set()
    # First pass: prefer distinct cities so a country target spans its top cities
    for ap in candidates:
        city_key = _norm(ap.get("city"))
        if city_key and city_key in seen_cities:
            continue
        selected.append(ap["iata"])
        if city_key:
            seen_cities.add(city_key)
        if len(selected) >= limit:
            return selected

    # Second pass: fill remaining slots if the country has multiple airports in one city
    for ap in candidates:
        if ap["iata"] not in selected:
            selected.append(ap["iata"])
            if len(selected) >= limit:
                break
    return selected


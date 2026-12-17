"""One-time builder for RoamRadar's committed worldwide airport & country datasets.

Generates:
    roamradar/data/world_airports.json   (~4,000 commercial airports with IATA codes)
    roamradar/data/world_countries.json  (~250 countries & territories, 195 UN members/observers)

Sources (downloaded once at build time; runtime & tests need zero network access):
    * OurAirports  - https://davidmegginson.github.io/ourairports-data/airports.csv (public domain)
    * mledoze/countries - https://raw.githubusercontent.com/mledoze/countries/master/countries.json (ODbL)

Usage:
    python scripts/build_world_data.py                      # download sources
    python scripts/build_world_data.py --airports a.csv --countries c.json   # use local copies
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from roamradar.core.airports import (  # noqa: E402
    AIRPORT_NAMES,
    CITY_CATALOG,
    COUNTRY_CATALOG,
    METRO_ONLY_CODES,
)

DATA_DIR = ROOT / "roamradar" / "data"
AIRPORTS_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
COUNTRIES_URL = "https://raw.githubusercontent.com/mledoze/countries/master/countries.json"

# UN General Assembly non-member observer states (counted in the 195 "countries of the world")
UN_OBSERVERS = {"VA", "PS"}

# Natural Earth / world-atlas display names that differ from the canonical country name.
# Used by the client as a name-based fallback when a TopoJSON feature has a missing/odd numeric id.
MAP_NAME_ALIASES = {
    "US": ["United States of America"],
    "CD": ["Dem. Rep. Congo", "Democratic Republic of the Congo"],
    "CG": ["Congo", "Republic of the Congo"],
    "DO": ["Dominican Rep."],
    "FK": ["Falkland Is."],
    "TF": ["Fr. S. Antarctic Lands"],
    "CI": ["Côte d'Ivoire", "Cote d'Ivoire"],
    "CF": ["Central African Rep."],
    "GQ": ["Eq. Guinea"],
    "SZ": ["eSwatini", "Swaziland"],
    "TR": ["Turkey"],
    "SB": ["Solomon Is."],
    "BA": ["Bosnia and Herz."],
    "MK": ["Macedonia"],
    "SS": ["S. Sudan"],
    "EH": ["W. Sahara"],
    "XK": ["Kosovo"],
    "CY": ["N. Cyprus", "Northern Cyprus"],
    "SO": ["Somaliland"],
    "TW": ["Taiwan"],
    "CZ": ["Czech Rep.", "Czech Republic"],
    "KR": ["Korea", "Republic of Korea"],
    "KP": ["Dem. Rep. Korea", "North Korea"],
    "LA": ["Lao PDR"],
    "FR": ["France"],
    "NO": ["Norway"],
    "PS": ["Palestine"],
    "TL": ["Timor-Leste", "East Timor"],
    "GB": ["United Kingdom"],
    "RU": ["Russia"],
    "MM": ["Myanmar"],
    "VN": ["Vietnam"],
    "BN": ["Brunei"],
}

# Unofficial / missing numeric codes used by some atlases
NUMERIC_OVERRIDES = {"XK": "383"}


def _fetch(url: str) -> bytes:
    print(f"Downloading {url} ...")
    with urllib.request.urlopen(url, timeout=60) as resp:  # noqa: S310 - trusted static sources
        return resp.read()


def _continent(region: str, subregion: str, cca2: str) -> str:
    if cca2 == "AQ":
        return "Antarctica"
    if region == "Americas":
        return "South America" if subregion == "South America" else "North America"
    if region == "Antarctic":
        # Sub-Antarctic territories: attach to nearest inhabited continent for map grouping
        return {"GS": "South America", "BV": "Africa", "TF": "Africa", "HM": "Oceania"}.get(cca2, "Oceania")
    return region


def build_countries(raw: list) -> list:
    countries = []
    for c in raw:
        code = c["cca2"].upper()
        is_un = bool(c.get("unMember")) or code in UN_OBSERVERS
        raw_numeric = c.get("ccn3") or NUMERIC_OVERRIDES.get(code) or ""
        numeric = raw_numeric.zfill(3) if raw_numeric else ""
        entry = {
            "code": code,
            "iso_numeric": numeric,
            "name": c["name"]["common"],
            "flag": c.get("flag", ""),
            "continent": _continent(c.get("region", ""), c.get("subregion", ""), code),
            "is_un_member": is_un,
        }
        aliases = sorted((set(MAP_NAME_ALIASES.get(code, [])) | {c["name"]["official"]}) - {entry["name"]})
        if aliases:
            entry["aliases"] = aliases
        countries.append(entry)
    countries.sort(key=lambda x: x["name"])
    un_count = sum(1 for c in countries if c["is_un_member"])
    print(f"Countries: {len(countries)} total, {un_count} UN members/observers")
    if un_count != 195:
        extra = [c["code"] for c in countries if c["is_un_member"]]
        raise SystemExit(f"Expected 195 UN members/observers, got {un_count}: {extra}")
    return countries


def _referenced_codes() -> set:
    codes = set(AIRPORT_NAMES)
    for key, meta in CITY_CATALOG.items():
        codes.add(key)
        codes.update(meta.get("airports", []))
    for meta in COUNTRY_CATALOG.values():
        codes.update(meta.get("top_cities", []))
    return {c.upper() for c in codes if len(c) == 3}


def build_airports(csv_text: str, country_codes: set) -> list:
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    referenced = _referenced_codes()
    by_iata: dict = {}
    rank = {"large_airport": 3, "medium_airport": 2, "small_airport": 1}

    for r in rows:
        iata = (r.get("iata_code") or "").strip().upper()
        if len(iata) != 3 or not iata.isalpha():
            continue
        typ = r.get("type")
        scheduled = r.get("scheduled_service") == "yes"
        if typ not in rank:
            continue
        if not scheduled and iata not in referenced:
            continue
        cc = (r.get("iso_country") or "").upper()
        if cc not in country_codes:
            continue
        try:
            lat = round(float(r["latitude_deg"]), 4)
            lon = round(float(r["longitude_deg"]), 4)
        except (TypeError, ValueError):
            continue
        entry = {
            "iata": iata,
            "name": r["name"].strip(),
            "city": (r.get("municipality") or "").strip() or r["name"].strip(),
            "country_code": cc,
            "lat": lat,
            "lon": lon,
            "_rank": rank[typ] + (10 if scheduled else 0),
        }
        prev = by_iata.get(iata)
        if prev is None or entry["_rank"] > prev["_rank"]:
            by_iata[iata] = entry

    # Metropolitan city codes referenced by the deal scanner (LON, PAR, NYC...) -> pseudo-airports
    for metro in sorted(METRO_ONLY_CODES | {k for k in CITY_CATALOG if k not in by_iata}):
        meta = CITY_CATALOG.get(metro)
        airports = (meta or {}).get("airports") or (["FCO", "CIA"] if metro == "ROM" else [])
        anchor = next((by_iata[a] for a in airports if a in by_iata), None)
        if metro in by_iata or anchor is None:
            continue
        name = meta["name"] if meta else "Rome"
        by_iata[metro] = {
            "iata": metro,
            "name": f"{name} (all airports)",
            "city": name,
            "country_code": anchor["country_code"],
            "lat": anchor["lat"],
            "lon": anchor["lon"],
            "_rank": 0,
        }

    missing = sorted(c for c in referenced if c not in by_iata)
    if missing:
        raise SystemExit(f"Referenced airports missing from dataset: {missing}")

    out = []
    for a in sorted(by_iata.values(), key=lambda x: x["iata"]):
        a.pop("_rank", None)
        out.append(a)
    print(f"Airports: {len(out)} (all {len(referenced)} catalog codes present)")
    return out


def _write_json_lines(path: Path, items: list) -> None:
    """Write a compact JSON array with one object per line (small & diff-friendly)."""
    lines = [json.dumps(item, ensure_ascii=False, separators=(",", ":")) for item in items]
    path.write_text("[\n" + ",\n".join(lines) + "\n]\n", encoding="utf-8")
    print(f"Wrote {path.relative_to(ROOT)} ({path.stat().st_size // 1024} KB)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--airports", help="Local path to OurAirports airports.csv")
    parser.add_argument("--countries", help="Local path to mledoze countries.json")
    args = parser.parse_args()

    countries_raw = json.loads(
        Path(args.countries).read_text(encoding="utf-8") if args.countries else _fetch(COUNTRIES_URL).decode("utf-8")
    )
    airports_csv = (
        Path(args.airports).read_text(encoding="utf-8") if args.airports else _fetch(AIRPORTS_URL).decode("utf-8")
    )

    countries = build_countries(countries_raw)
    airports = build_airports(airports_csv, {c["code"] for c in countries})

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _write_json_lines(DATA_DIR / "world_countries.json", countries)
    _write_json_lines(DATA_DIR / "world_airports.json", airports)


if __name__ == "__main__":
    main()

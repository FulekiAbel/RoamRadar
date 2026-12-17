"""Airport, city, country (top-3 cities), and airline catalog & resolution utilities for RoamRadar."""

from typing import Any, Dict, List, Optional, Tuple
import unicodedata

# ---------------------------------------------------------------------------
# City Catalog: canonical city/airport code -> metadata & concrete airports
# ---------------------------------------------------------------------------
CITY_CATALOG: Dict[str, Dict[str, Any]] = {
    # United Kingdom & Ireland
    "LON": {"name": "London", "country": "United Kingdom", "country_code": "GB", "flag": "🇬🇧", "airports": ["STN", "LTN", "LGW", "LHR", "LCY"], "aliases": ["londres"]},
    "MAN": {"name": "Manchester", "country": "United Kingdom", "country_code": "GB", "flag": "🇬🇧", "airports": ["MAN"], "aliases": []},
    "EDI": {"name": "Edinburgh", "country": "United Kingdom", "country_code": "GB", "flag": "🇬🇧", "airports": ["EDI"], "aliases": []},
    "BHX": {"name": "Birmingham", "country": "United Kingdom", "country_code": "GB", "flag": "🇬🇧", "airports": ["BHX"], "aliases": []},
    "BRS": {"name": "Bristol", "country": "United Kingdom", "country_code": "GB", "flag": "🇬🇧", "airports": ["BRS"], "aliases": []},
    "LPL": {"name": "Liverpool", "country": "United Kingdom", "country_code": "GB", "flag": "🇬🇧", "airports": ["LPL"], "aliases": []},
    "GLA": {"name": "Glasgow", "country": "United Kingdom", "country_code": "GB", "flag": "🇬🇧", "airports": ["GLA"], "aliases": []},
    "DUB": {"name": "Dublin", "country": "Ireland", "country_code": "IE", "flag": "🇮🇪", "airports": ["DUB"], "aliases": []},
    "ORK": {"name": "Cork", "country": "Ireland", "country_code": "IE", "flag": "🇮🇪", "airports": ["ORK"], "aliases": []},
    "SNN": {"name": "Shannon", "country": "Ireland", "country_code": "IE", "flag": "🇮🇪", "airports": ["SNN"], "aliases": []},

    # Italy
    "FCO": {"name": "Rome", "country": "Italy", "country_code": "IT", "flag": "🇮🇹", "airports": ["FCO", "CIA"], "aliases": ["roma"]},
    "MIL": {"name": "Milan", "country": "Italy", "country_code": "IT", "flag": "🇮🇹", "airports": ["BGY", "MXP", "LIN"], "aliases": ["milano", "bergamo"]},
    "VCE": {"name": "Venice", "country": "Italy", "country_code": "IT", "flag": "🇮🇹", "airports": ["VCE", "TSF"], "aliases": ["venezia", "treviso"]},
    "NAP": {"name": "Naples", "country": "Italy", "country_code": "IT", "flag": "🇮🇹", "airports": ["NAP"], "aliases": ["napoli"]},
    "BLQ": {"name": "Bologna", "country": "Italy", "country_code": "IT", "flag": "🇮🇹", "airports": ["BLQ"], "aliases": []},
    "PSA": {"name": "Pisa", "country": "Italy", "country_code": "IT", "flag": "🇮🇹", "airports": ["PSA"], "aliases": ["florence", "firenze"]},
    "BRI": {"name": "Bari", "country": "Italy", "country_code": "IT", "flag": "🇮🇹", "airports": ["BRI"], "aliases": ["puglia"]},
    "CTA": {"name": "Catania", "country": "Italy", "country_code": "IT", "flag": "🇮🇹", "airports": ["CTA"], "aliases": ["sicily"]},
    "PMO": {"name": "Palermo", "country": "Italy", "country_code": "IT", "flag": "🇮🇹", "airports": ["PMO"], "aliases": ["sicily"]},
    "TRN": {"name": "Turin", "country": "Italy", "country_code": "IT", "flag": "🇮🇹", "airports": ["TRN"], "aliases": ["torino"]},
    "CAG": {"name": "Cagliari", "country": "Italy", "country_code": "IT", "flag": "🇮🇹", "airports": ["CAG"], "aliases": ["sardinia"]},

    # Spain
    "MAD": {"name": "Madrid", "country": "Spain", "country_code": "ES", "flag": "🇪🇸", "airports": ["MAD"], "aliases": []},
    "BCN": {"name": "Barcelona", "country": "Spain", "country_code": "ES", "flag": "🇪🇸", "airports": ["BCN", "GRO", "REU"], "aliases": ["girona"]},
    "AGP": {"name": "Malaga", "country": "Spain", "country_code": "ES", "flag": "🇪🇸", "airports": ["AGP"], "aliases": ["málaga", "costa del sol"]},
    "ALC": {"name": "Alicante", "country": "Spain", "country_code": "ES", "flag": "🇪🇸", "airports": ["ALC"], "aliases": []},
    "PMI": {"name": "Palma de Mallorca", "country": "Spain", "country_code": "ES", "flag": "🇪🇸", "airports": ["PMI"], "aliases": ["mallorca", "majorca"]},
    "VLC": {"name": "Valencia", "country": "Spain", "country_code": "ES", "flag": "🇪🇸", "airports": ["VLC"], "aliases": []},
    "SVQ": {"name": "Seville", "country": "Spain", "country_code": "ES", "flag": "🇪🇸", "airports": ["SVQ"], "aliases": ["sevilla"]},
    "IBZ": {"name": "Ibiza", "country": "Spain", "country_code": "ES", "flag": "🇪🇸", "airports": ["IBZ"], "aliases": []},
    "BIO": {"name": "Bilbao", "country": "Spain", "country_code": "ES", "flag": "🇪🇸", "airports": ["BIO"], "aliases": []},
    "TCI": {"name": "Tenerife", "country": "Spain", "country_code": "ES", "flag": "🇪🇸", "airports": ["TFS", "TFN"], "aliases": ["canary islands"]},
    "LPA": {"name": "Gran Canaria", "country": "Spain", "country_code": "ES", "flag": "🇪🇸", "airports": ["LPA"], "aliases": ["las palmas", "canary islands"]},

    # France
    "PAR": {"name": "Paris", "country": "France", "country_code": "FR", "flag": "🇫🇷", "airports": ["BVA", "ORY", "CDG"], "aliases": ["beauvais"]},
    "NCE": {"name": "Nice", "country": "France", "country_code": "FR", "flag": "🇫🇷", "airports": ["NCE"], "aliases": ["cote d'azur", "riviera"]},
    "LYS": {"name": "Lyon", "country": "France", "country_code": "FR", "flag": "🇫🇷", "airports": ["LYS"], "aliases": []},
    "MRS": {"name": "Marseille", "country": "France", "country_code": "FR", "flag": "🇫🇷", "airports": ["MRS"], "aliases": []},
    "BOD": {"name": "Bordeaux", "country": "France", "country_code": "FR", "flag": "🇫🇷", "airports": ["BOD"], "aliases": []},
    "TLS": {"name": "Toulouse", "country": "France", "country_code": "FR", "flag": "🇫🇷", "airports": ["TLS"], "aliases": []},

    # Germany
    "BER": {"name": "Berlin", "country": "Germany", "country_code": "DE", "flag": "🇩🇪", "airports": ["BER"], "aliases": []},
    "MUC": {"name": "Munich", "country": "Germany", "country_code": "DE", "flag": "🇩🇪", "airports": ["MUC", "FMM"], "aliases": ["münchen", "munchen", "memmingen"]},
    "FRA": {"name": "Frankfurt", "country": "Germany", "country_code": "DE", "flag": "🇩🇪", "airports": ["FRA", "HHN"], "aliases": []},
    "HAM": {"name": "Hamburg", "country": "Germany", "country_code": "DE", "flag": "🇩🇪", "airports": ["HAM"], "aliases": []},
    "CGN": {"name": "Cologne", "country": "Germany", "country_code": "DE", "flag": "🇩🇪", "airports": ["CGN"], "aliases": ["köln", "koln"]},
    "DUS": {"name": "Dusseldorf", "country": "Germany", "country_code": "DE", "flag": "🇩🇪", "airports": ["DUS", "NRN"], "aliases": ["düsseldorf"]},
    "STR": {"name": "Stuttgart", "country": "Germany", "country_code": "DE", "flag": "🇩🇪", "airports": ["STR"], "aliases": []},
    "NUE": {"name": "Nuremberg", "country": "Germany", "country_code": "DE", "flag": "🇩🇪", "airports": ["NUE"], "aliases": ["nürnberg", "nurnberg"]},

    # Benelux
    "BRU": {"name": "Brussels", "country": "Belgium", "country_code": "BE", "flag": "🇧🇪", "airports": ["CRL", "BRU"], "aliases": ["bruxelles", "charleroi"]},
    "ANR": {"name": "Antwerp", "country": "Belgium", "country_code": "BE", "flag": "🇧🇪", "airports": ["ANR"], "aliases": []},
    "OST": {"name": "Ostend-Bruges", "country": "Belgium", "country_code": "BE", "flag": "🇧🇪", "airports": ["OST"], "aliases": ["bruges"]},
    "AMS": {"name": "Amsterdam", "country": "Netherlands", "country_code": "NL", "flag": "🇳🇱", "airports": ["AMS"], "aliases": []},
    "EIN": {"name": "Eindhoven", "country": "Netherlands", "country_code": "NL", "flag": "🇳🇱", "airports": ["EIN"], "aliases": []},
    "RTM": {"name": "Rotterdam", "country": "Netherlands", "country_code": "NL", "flag": "🇳🇱", "airports": ["RTM"], "aliases": ["the hague"]},
    "LUX": {"name": "Luxembourg", "country": "Luxembourg", "country_code": "LU", "flag": "🇱🇺", "airports": ["LUX"], "aliases": []},

    # Portugal
    "LIS": {"name": "Lisbon", "country": "Portugal", "country_code": "PT", "flag": "🇵🇹", "airports": ["LIS"], "aliases": ["lisboa"]},
    "OPO": {"name": "Porto", "country": "Portugal", "country_code": "PT", "flag": "🇵🇹", "airports": ["OPO"], "aliases": []},
    "FAO": {"name": "Faro", "country": "Portugal", "country_code": "PT", "flag": "🇵🇹", "airports": ["FAO"], "aliases": ["algarve"]},
    "FNC": {"name": "Madeira (Funchal)", "country": "Portugal", "country_code": "PT", "flag": "🇵🇹", "airports": ["FNC"], "aliases": ["funchal", "madeira"]},

    # Greece
    "ATH": {"name": "Athens", "country": "Greece", "country_code": "GR", "flag": "🇬🇷", "airports": ["ATH"], "aliases": ["athina"]},
    "SKG": {"name": "Thessaloniki", "country": "Greece", "country_code": "GR", "flag": "🇬🇷", "airports": ["SKG"], "aliases": []},
    "HER": {"name": "Heraklion (Crete)", "country": "Greece", "country_code": "GR", "flag": "🇬🇷", "airports": ["HER"], "aliases": ["crete"]},
    "CHQ": {"name": "Chania (Crete)", "country": "Greece", "country_code": "GR", "flag": "🇬🇷", "airports": ["CHQ"], "aliases": ["crete"]},
    "CFU": {"name": "Corfu", "country": "Greece", "country_code": "GR", "flag": "🇬🇷", "airports": ["CFU"], "aliases": []},
    "RHO": {"name": "Rhodes", "country": "Greece", "country_code": "GR", "flag": "🇬🇷", "airports": ["RHO"], "aliases": []},
    "JTR": {"name": "Santorini", "country": "Greece", "country_code": "GR", "flag": "🇬🇷", "airports": ["JTR"], "aliases": []},
    "ZTH": {"name": "Zakynthos", "country": "Greece", "country_code": "GR", "flag": "🇬🇷", "airports": ["ZTH"], "aliases": ["zante"]},

    # Central & Eastern Europe
    "VIE": {"name": "Vienna", "country": "Austria", "country_code": "AT", "flag": "🇦🇹", "airports": ["VIE"], "aliases": ["wien", "becs"]},
    "SZG": {"name": "Salzburg", "country": "Austria", "country_code": "AT", "flag": "🇦🇹", "airports": ["SZG"], "aliases": []},
    "INN": {"name": "Innsbruck", "country": "Austria", "country_code": "AT", "flag": "🇦🇹", "airports": ["INN"], "aliases": []},
    "ZRH": {"name": "Zurich", "country": "Switzerland", "country_code": "CH", "flag": "🇨🇭", "airports": ["ZRH"], "aliases": ["zürich"]},
    "GVA": {"name": "Geneva", "country": "Switzerland", "country_code": "CH", "flag": "🇨🇭", "airports": ["GVA"], "aliases": ["genève"]},
    "BSL": {"name": "Basel", "country": "Switzerland", "country_code": "CH", "flag": "🇨🇭", "airports": ["BSL"], "aliases": []},
    "PRG": {"name": "Prague", "country": "Czechia", "country_code": "CZ", "flag": "🇨🇿", "airports": ["PRG"], "aliases": ["praha"]},
    "BRQ": {"name": "Brno", "country": "Czechia", "country_code": "CZ", "flag": "🇨🇿", "airports": ["BRQ"], "aliases": []},
    "OSR": {"name": "Ostrava", "country": "Czechia", "country_code": "CZ", "flag": "🇨🇿", "airports": ["OSR"], "aliases": []},
    "WAW": {"name": "Warsaw", "country": "Poland", "country_code": "PL", "flag": "🇵🇱", "airports": ["WAW", "WMI"], "aliases": ["warszawa"]},
    "KRK": {"name": "Krakow", "country": "Poland", "country_code": "PL", "flag": "🇵🇱", "airports": ["KRK"], "aliases": ["kraków"]},
    "GDN": {"name": "Gdansk", "country": "Poland", "country_code": "PL", "flag": "🇵🇱", "airports": ["GDN"], "aliases": ["gdańsk"]},
    "WRO": {"name": "Wroclaw", "country": "Poland", "country_code": "PL", "flag": "🇵🇱", "airports": ["WRO"], "aliases": ["wrocław"]},
    "KTW": {"name": "Katowice", "country": "Poland", "country_code": "PL", "flag": "🇵🇱", "airports": ["KTW"], "aliases": []},
    "POZ": {"name": "Poznan", "country": "Poland", "country_code": "PL", "flag": "🇵🇱", "airports": ["POZ"], "aliases": ["poznań"]},
    "BUD": {"name": "Budapest", "country": "Hungary", "country_code": "HU", "flag": "🇭🇺", "airports": ["BUD"], "aliases": []},
    "DEB": {"name": "Debrecen", "country": "Hungary", "country_code": "HU", "flag": "🇭🇺", "airports": ["DEB"], "aliases": []},

    # Nordics & Baltics
    "STO": {"name": "Stockholm", "country": "Sweden", "country_code": "SE", "flag": "🇸🇪", "airports": ["ARN", "NYO", "BMA"], "aliases": ["arlanda"]},
    "GOT": {"name": "Gothenburg", "country": "Sweden", "country_code": "SE", "flag": "🇸🇪", "airports": ["GOT"], "aliases": ["göteborg"]},
    "MMX": {"name": "Malmo", "country": "Sweden", "country_code": "SE", "flag": "🇸🇪", "airports": ["MMX"], "aliases": ["malmö"]},
    "OSL": {"name": "Oslo", "country": "Norway", "country_code": "NO", "flag": "🇳🇴", "airports": ["OSL", "TRF"], "aliases": ["torp"]},
    "BGO": {"name": "Bergen", "country": "Norway", "country_code": "NO", "flag": "🇳🇴", "airports": ["BGO"], "aliases": []},
    "TRD": {"name": "Trondheim", "country": "Norway", "country_code": "NO", "flag": "🇳🇴", "airports": ["TRD"], "aliases": []},
    "CPH": {"name": "Copenhagen", "country": "Denmark", "country_code": "DK", "flag": "🇩🇰", "airports": ["CPH"], "aliases": ["københavn"]},
    "BLL": {"name": "Billund", "country": "Denmark", "country_code": "DK", "flag": "🇩🇰", "airports": ["BLL"], "aliases": []},
    "AAL": {"name": "Aalborg", "country": "Denmark", "country_code": "DK", "flag": "🇩🇰", "airports": ["AAL"], "aliases": []},
    "HEL": {"name": "Helsinki", "country": "Finland", "country_code": "FI", "flag": "🇫🇮", "airports": ["HEL"], "aliases": []},
    "TMP": {"name": "Tampere", "country": "Finland", "country_code": "FI", "flag": "🇫🇮", "airports": ["TMP"], "aliases": []},
    "TKU": {"name": "Turku", "country": "Finland", "country_code": "FI", "flag": "🇫🇮", "airports": ["TKU"], "aliases": []},
    "KEF": {"name": "Reykjavik", "country": "Iceland", "country_code": "IS", "flag": "🇮🇸", "airports": ["KEF"], "aliases": ["keflavik"]},
    "TLL": {"name": "Tallinn", "country": "Estonia", "country_code": "EE", "flag": "🇪🇪", "airports": ["TLL"], "aliases": []},
    "RIX": {"name": "Riga", "country": "Latvia", "country_code": "LV", "flag": "🇱🇻", "airports": ["RIX"], "aliases": []},
    "VNO": {"name": "Vilnius", "country": "Lithuania", "country_code": "LT", "flag": "🇱🇹", "airports": ["VNO"], "aliases": []},

    # Balkans, Mediterranean & Near Europe
    "ZAG": {"name": "Zagreb", "country": "Croatia", "country_code": "HR", "flag": "🇭🇷", "airports": ["ZAG"], "aliases": []},
    "SPU": {"name": "Split", "country": "Croatia", "country_code": "HR", "flag": "🇭🇷", "airports": ["SPU"], "aliases": []},
    "DBV": {"name": "Dubrovnik", "country": "Croatia", "country_code": "HR", "flag": "🇭🇷", "airports": ["DBV"], "aliases": []},
    "ZAD": {"name": "Zadar", "country": "Croatia", "country_code": "HR", "flag": "🇭🇷", "airports": ["ZAD"], "aliases": []},
    "MLA": {"name": "Malta", "country": "Malta", "country_code": "MT", "flag": "🇲🇹", "airports": ["MLA"], "aliases": ["valletta"]},
    "LCA": {"name": "Larnaca", "country": "Cyprus", "country_code": "CY", "flag": "🇨🇾", "airports": ["LCA"], "aliases": []},
    "PFO": {"name": "Paphos", "country": "Cyprus", "country_code": "CY", "flag": "🇨🇾", "airports": ["PFO"], "aliases": []},
    "IST": {"name": "Istanbul", "country": "Turkey", "country_code": "TR", "flag": "🇹🇷", "airports": ["IST", "SAW"], "aliases": []},
    "AYT": {"name": "Antalya", "country": "Turkey", "country_code": "TR", "flag": "🇹🇷", "airports": ["AYT"], "aliases": []},
    "ADB": {"name": "Izmir", "country": "Turkey", "country_code": "TR", "flag": "🇹🇷", "airports": ["ADB"], "aliases": []},
    "OTP": {"name": "Bucharest", "country": "Romania", "country_code": "RO", "flag": "🇷🇴", "airports": ["OTP"], "aliases": ["bucuresti"]},
    "CLJ": {"name": "Cluj-Napoca", "country": "Romania", "country_code": "RO", "flag": "🇷🇴", "airports": ["CLJ"], "aliases": ["cluj"]},
    "TSR": {"name": "Timisoara", "country": "Romania", "country_code": "RO", "flag": "🇷🇴", "airports": ["TSR"], "aliases": []},
    "SOF": {"name": "Sofia", "country": "Bulgaria", "country_code": "BG", "flag": "🇧🇬", "airports": ["SOF"], "aliases": []},
    "VAR": {"name": "Varna", "country": "Bulgaria", "country_code": "BG", "flag": "🇧🇬", "airports": ["VAR"], "aliases": []},
    "BOJ": {"name": "Burgas", "country": "Bulgaria", "country_code": "BG", "flag": "🇧🇬", "airports": ["BOJ"], "aliases": []},
    "TIA": {"name": "Tirana", "country": "Albania", "country_code": "AL", "flag": "🇦🇱", "airports": ["TIA"], "aliases": []},
    "TGD": {"name": "Podgorica", "country": "Montenegro", "country_code": "ME", "flag": "🇲🇪", "airports": ["TGD"], "aliases": []},
    "TIV": {"name": "Tivat", "country": "Montenegro", "country_code": "ME", "flag": "🇲🇪", "airports": ["TIV"], "aliases": ["kotor"]},
    "BEG": {"name": "Belgrade", "country": "Serbia", "country_code": "RS", "flag": "🇷🇸", "airports": ["BEG"], "aliases": ["beograd"]},
    "LJU": {"name": "Ljubljana", "country": "Slovenia", "country_code": "SI", "flag": "🇸🇮", "airports": ["LJU"], "aliases": []},

    # North Africa, Middle East & Global Hubs
    "RAK": {"name": "Marrakesh", "country": "Morocco", "country_code": "MA", "flag": "🇲🇦", "airports": ["RAK"], "aliases": ["marrakech"]},
    "CMN": {"name": "Casablanca", "country": "Morocco", "country_code": "MA", "flag": "🇲🇦", "airports": ["CMN"], "aliases": []},
    "AGA": {"name": "Agadir", "country": "Morocco", "country_code": "MA", "flag": "🇲🇦", "airports": ["AGA"], "aliases": []},
    "DXB": {"name": "Dubai", "country": "United Arab Emirates", "country_code": "AE", "flag": "🇦🇪", "airports": ["DXB", "DWC"], "aliases": []},
    "AUH": {"name": "Abu Dhabi", "country": "United Arab Emirates", "country_code": "AE", "flag": "🇦🇪", "airports": ["AUH"], "aliases": []},
    "SHJ": {"name": "Sharjah", "country": "United Arab Emirates", "country_code": "AE", "flag": "🇦🇪", "airports": ["SHJ"], "aliases": []},
    "CAI": {"name": "Cairo", "country": "Egypt", "country_code": "EG", "flag": "🇪🇬", "airports": ["CAI"], "aliases": []},
    "HRG": {"name": "Hurghada", "country": "Egypt", "country_code": "EG", "flag": "🇪🇬", "airports": ["HRG"], "aliases": []},
    "SSH": {"name": "Sharm el-Sheikh", "country": "Egypt", "country_code": "EG", "flag": "🇪🇬", "airports": ["SSH"], "aliases": []},
    "TLV": {"name": "Tel Aviv", "country": "Israel", "country_code": "IL", "flag": "🇮🇱", "airports": ["TLV"], "aliases": []},
    "AMM": {"name": "Amman", "country": "Jordan", "country_code": "JO", "flag": "🇯🇴", "airports": ["AMM"], "aliases": []},
    "NYC": {"name": "New York", "country": "United States", "country_code": "US", "flag": "🇺🇸", "airports": ["JFK", "EWR", "LGA"], "aliases": ["manhattan"]},
    "LAX": {"name": "Los Angeles", "country": "United States", "country_code": "US", "flag": "🇺🇸", "airports": ["LAX"], "aliases": []},
    "MIA": {"name": "Miami", "country": "United States", "country_code": "US", "flag": "🇺🇸", "airports": ["MIA"], "aliases": []},
    "TYO": {"name": "Tokyo", "country": "Japan", "country_code": "JP", "flag": "🇯🇵", "airports": ["HND", "NRT"], "aliases": []},
    "OSA": {"name": "Osaka", "country": "Japan", "country_code": "JP", "flag": "🇯🇵", "airports": ["KIX", "ITM"], "aliases": []},
    "FUK": {"name": "Fukuoka", "country": "Japan", "country_code": "JP", "flag": "🇯🇵", "airports": ["FUK"], "aliases": []},
}

# ---------------------------------------------------------------------------
# Country Catalog: ISO-2 country code -> top 3 biggest cities for flight scans
# ---------------------------------------------------------------------------
COUNTRY_CATALOG: Dict[str, Dict[str, Any]] = {
    "IT": {"name": "Italy", "flag": "🇮🇹", "top_cities": ["FCO", "MIL", "VCE"], "aliases": ["italia"]},
    "ES": {"name": "Spain", "flag": "🇪🇸", "top_cities": ["MAD", "BCN", "AGP"], "aliases": ["espana", "españa"]},
    "GB": {"name": "United Kingdom", "flag": "🇬🇧", "top_cities": ["LON", "MAN", "EDI"], "aliases": ["uk", "england", "britain", "great britain", "scotland"]},
    "FR": {"name": "France", "flag": "🇫🇷", "top_cities": ["PAR", "NCE", "LYS"], "aliases": []},
    "DE": {"name": "Germany", "flag": "🇩🇪", "top_cities": ["BER", "MUC", "FRA"], "aliases": ["deutschland"]},
    "PT": {"name": "Portugal", "flag": "🇵🇹", "top_cities": ["LIS", "OPO", "FAO"], "aliases": []},
    "GR": {"name": "Greece", "flag": "🇬🇷", "top_cities": ["ATH", "SKG", "HER"], "aliases": ["hellas"]},
    "NL": {"name": "Netherlands", "flag": "🇳🇱", "top_cities": ["AMS", "EIN", "RTM"], "aliases": ["holland", "dutch"]},
    "BE": {"name": "Belgium", "flag": "🇧🇪", "top_cities": ["BRU", "ANR", "OST"], "aliases": ["belgie", "belgique"]},
    "PL": {"name": "Poland", "flag": "🇵🇱", "top_cities": ["WAW", "KRK", "GDN"], "aliases": ["polska"]},
    "AT": {"name": "Austria", "flag": "🇦🇹", "top_cities": ["VIE", "SZG", "INN"], "aliases": ["osterreich", "österreich"]},
    "CH": {"name": "Switzerland", "flag": "🇨🇭", "top_cities": ["ZRH", "GVA", "BSL"], "aliases": ["schweiz", "suisse"]},
    "IE": {"name": "Ireland", "flag": "🇮🇪", "top_cities": ["DUB", "ORK", "SNN"], "aliases": ["eire"]},
    "SE": {"name": "Sweden", "flag": "🇸🇪", "top_cities": ["STO", "GOT", "MMX"], "aliases": ["sverige"]},
    "NO": {"name": "Norway", "flag": "🇳🇴", "top_cities": ["OSL", "BGO", "TRD"], "aliases": ["norge"]},
    "DK": {"name": "Denmark", "flag": "🇩🇰", "top_cities": ["CPH", "BLL", "AAL"], "aliases": ["danmark"]},
    "FI": {"name": "Finland", "flag": "🇫🇮", "top_cities": ["HEL", "TMP", "TKU"], "aliases": ["suomi"]},
    "CZ": {"name": "Czechia", "flag": "🇨🇿", "top_cities": ["PRG", "BRQ", "OSR"], "aliases": ["czech republic", "cesko"]},
    "HR": {"name": "Croatia", "flag": "🇭🇷", "top_cities": ["ZAG", "SPU", "DBV"], "aliases": ["hrvatska"]},
    "TR": {"name": "Turkey", "flag": "🇹🇷", "top_cities": ["IST", "AYT", "ADB"], "aliases": ["turkiye", "türkiye"]},
    "RO": {"name": "Romania", "flag": "🇷🇴", "top_cities": ["OTP", "CLJ", "TSR"], "aliases": []},
    "BG": {"name": "Bulgaria", "flag": "🇧🇬", "top_cities": ["SOF", "VAR", "BOJ"], "aliases": []},
    "CY": {"name": "Cyprus", "flag": "🇨🇾", "top_cities": ["LCA", "PFO"], "aliases": []},
    "MT": {"name": "Malta", "flag": "🇲🇹", "top_cities": ["MLA"], "aliases": []},
    "IS": {"name": "Iceland", "flag": "🇮🇸", "top_cities": ["KEF"], "aliases": []},
    "MA": {"name": "Morocco", "flag": "🇲🇦", "top_cities": ["RAK", "CMN", "AGA"], "aliases": ["maroc"]},
    "EG": {"name": "Egypt", "flag": "🇪🇬", "top_cities": ["CAI", "HRG", "SSH"], "aliases": []},
    "AE": {"name": "United Arab Emirates", "flag": "🇦🇪", "top_cities": ["DXB", "AUH", "SHJ"], "aliases": ["uae", "emirates"]},
    "US": {"name": "United States", "flag": "🇺🇸", "top_cities": ["NYC", "LAX", "MIA"], "aliases": ["usa", "america", "united states of america"]},
    "JP": {"name": "Japan", "flag": "🇯🇵", "top_cities": ["TYO", "OSA", "FUK"], "aliases": ["nippon"]},
}

# Backwards-compatible CITY_AIRPORTS map derived from CITY_CATALOG + legacy ROM alias
CITY_AIRPORTS: Dict[str, List[str]] = {
    code: list(meta["airports"]) for code, meta in CITY_CATALOG.items()
}
CITY_AIRPORTS["ROM"] = ["FCO", "CIA"]

# Pure metropolitan codes that Google Flights / SerpApi does NOT accept directly as arrival_id
METRO_ONLY_CODES = {"LON", "PAR", "ROM", "MIL", "STO", "NYC", "TYO", "TCI", "OSA"}

# Readable airline names for common European carriers
AIRLINE_NAMES: Dict[str, str] = {
    "FR": "Ryanair",
    "RK": "Ryanair UK",
    "RR": "Buzz (Ryanair)",
    "LW": "Lauda Europe",
    "W6": "Wizz Air",
    "W4": "Wizz Air Malta",
    "W9": "Wizz Air UK",
    "U2": "easyJet",
    "EC": "easyJet Europe",
    "BA": "British Airways",
    "LH": "Lufthansa",
    "AF": "Air France",
    "KL": "KLM",
    "SN": "Brussels Airlines",
    "OS": "Austrian",
    "LX": "SWISS",
    "AZ": "ITA Airways",
    "VY": "Vueling",
    "EW": "Eurowings",
    "IB": "Iberia",
    "I2": "Iberia Express",
    "DY": "Norwegian",
    "D8": "Norwegian",
    "TP": "TAP Air Portugal",
    "SK": "SAS",
    "LO": "LOT Polish Airlines",
    "A3": "Aegean Airlines",
    "HV": "Transavia",
    "TO": "Transavia France",
    "LS": "Jet2",
    "EI": "Aer Lingus",
    "AY": "Finnair",
    "TK": "Turkish Airlines",
    "PC": "Pegasus",
    "BT": "airBaltic",
}

AIRPORT_NAMES: Dict[str, str] = {
    "BUD": "Budapest",
    "STN": "London Stansted",
    "LTN": "London Luton",
    "LGW": "London Gatwick",
    "LHR": "London Heathrow",
    "LCY": "London City",
    "BVA": "Paris Beauvais",
    "ORY": "Paris Orly",
    "CDG": "Paris Charles de Gaulle",
    "CRL": "Brussels Charleroi",
    "BRU": "Brussels Zaventem",
    "FCO": "Rome Fiumicino",
    "CIA": "Rome Ciampino",
    "BGY": "Milan Bergamo",
    "MXP": "Milan Malpensa",
    "LIN": "Milan Linate",
    "VCE": "Venice Marco Polo",
    "TSF": "Venice Treviso",
    "BCN": "Barcelona El Prat",
    "GRO": "Barcelona Girona",
    "REU": "Barcelona Reus",
    "MAD": "Madrid Barajas",
    "AGP": "Malaga",
    "ALC": "Alicante",
    "PMI": "Palma de Mallorca",
    "VLC": "Valencia",
    "SVQ": "Seville",
    "BER": "Berlin Brandenburg",
    "MUC": "Munich",
    "FMM": "Munich Memmingen",
    "FRA": "Frankfurt",
    "HHN": "Frankfurt Hahn",
    "AMS": "Amsterdam Schiphol",
    "EIN": "Eindhoven",
    "RTM": "Rotterdam",
    "NAP": "Naples",
    "BLQ": "Bologna",
    "PSA": "Pisa",
    "BRI": "Bari",
    "CTA": "Catania",
    "PMO": "Palermo",
    "DUB": "Dublin",
    "LIS": "Lisbon",
    "OPO": "Porto",
    "FAO": "Faro",
    "ATH": "Athens",
    "SKG": "Thessaloniki",
    "HER": "Heraklion",
    "ARN": "Stockholm Arlanda",
    "NYO": "Stockholm Skavsta",
    "OSL": "Oslo Gardermoen",
    "TRF": "Oslo Torp",
    "WAW": "Warsaw Chopin",
    "WMI": "Warsaw Modlin",
    "KRK": "Krakow",
    "GDN": "Gdansk",
    "MAN": "Manchester",
    "EDI": "Edinburgh",
    "NCE": "Nice",
    "LYS": "Lyon",
    "ZRH": "Zurich",
    "GVA": "Geneva",
    "VIE": "Vienna",
    "PRG": "Prague",
    "CPH": "Copenhagen",
    "ZAG": "Zagreb",
    "SPU": "Split",
    "DBV": "Dubrovnik",
    "IST": "Istanbul",
    "SAW": "Istanbul Sabiha Gokcen",
    "RAK": "Marrakesh",
    "DXB": "Dubai",
    "JFK": "New York JFK",
    "EWR": "Newark",
    "HND": "Tokyo Haneda",
    "NRT": "Tokyo Narita",
}


def _norm(text: str) -> str:
    """Lowercase and strip accents for forgiving location matching."""
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).strip().lower()


def is_country_target(code: str) -> bool:
    """Return True if the target code represents a country in COUNTRY_CATALOG or world_countries."""
    c = (code or "").strip().upper()
    if c in COUNTRY_CATALOG:
        return True
    if len(c) == 2:
        from roamradar.core.world_data import get_country
        return get_country(c) is not None
    return False


def get_country_top_cities(country_code: str) -> List[str]:
    """Return the top 3 city/airport codes for a country target."""
    code = (country_code or "").strip().upper()
    meta = COUNTRY_CATALOG.get(code)
    if meta:
        return list(meta["top_cities"])
    if len(code) == 2:
        from roamradar.core.world_data import get_top_airports_for_country
        return get_top_airports_for_country(code, limit=3)
    return []


def get_travelpayouts_destinations_for_target(target_code: str) -> List[str]:
    """Return city/airport destination codes suitable for Travelpayouts API queries.

    For a country target (e.g. 'ES'), expands into its top 3 cities (['MAD', 'BCN', 'AGP']).
    For a city/airport target (e.g. 'LON', 'FCO'), returns [target_code].
    """
    code = (target_code or "").strip().upper()
    if is_country_target(code):
        top = get_country_top_cities(code)
        return top if top else [code]
    return [code]


def get_airports_for_target(target_code: str) -> List[str]:
    """Return concrete IATA airport codes for a city, airport, or country target."""
    code = (target_code or "").strip().upper()
    if code in COUNTRY_CATALOG:
        airports: List[str] = []
        for city_code in COUNTRY_CATALOG[code]["top_cities"]:
            for ap in CITY_AIRPORTS.get(city_code, [city_code]):
                if ap not in airports:
                    airports.append(ap)
        return airports
    if len(code) == 2 and is_country_target(code):
        from roamradar.core.world_data import get_top_airports_for_country
        top = get_top_airports_for_country(code, limit=3)
        return top if top else [code]
    if code in CITY_AIRPORTS:
        return list(CITY_AIRPORTS[code])
    return [code]


def get_target_country_code(code: Optional[str]) -> Optional[str]:
    """Resolve any target, city, or airport code to its uppercase ISO alpha-2 country code."""
    c = (code or "").strip().upper()
    if not c:
        return None
    if is_country_target(c):
        return c
    if c in CITY_CATALOG:
        return CITY_CATALOG[c].get("country_code")
    for meta in CITY_CATALOG.values():
        if c in meta.get("airports", []):
            return meta.get("country_code")
    from roamradar.core.world_data import get_airport_country_code
    return get_airport_country_code(c)


def get_target_metadata(target_code: str) -> Dict[str, Any]:
    """Return rich display metadata (kind, flag, cities, airports) for a target code."""
    code = (target_code or "").strip().upper()
    if code in COUNTRY_CATALOG:
        meta = COUNTRY_CATALOG[code]
        top_cities = meta["top_cities"]
        city_labels = [
            f"{CITY_CATALOG[c]['name']} ({'/'.join(CITY_CATALOG[c]['airports'][:2])})"
            if c in CITY_CATALOG
            else c
            for c in top_cities
        ]
        return {
            "kind": "country",
            "code": code,
            "country_code": code,
            "name": meta["name"],
            "flag": meta["flag"],
            "top_cities": top_cities,
            "cities_summary": ", ".join(
                CITY_CATALOG[c]["name"] for c in top_cities if c in CITY_CATALOG
            ),
            "subtitle": f"Top {len(top_cities)} cities: {', '.join(city_labels)}",
            "airports": get_airports_for_target(code),
        }

    if len(code) == 2:
        from roamradar.core.world_data import get_airport, get_country, get_top_airports_for_country
        world_country = get_country(code)
        if world_country:
            top_airports = get_top_airports_for_country(code, limit=3)
            city_names = []
            city_labels = []
            for ap_code in top_airports:
                ap = get_airport(ap_code)
                city_label = (ap.get("city") if ap else None) or ap_code
                if city_label not in city_names:
                    city_names.append(city_label)
                city_labels.append(f"{city_label} ({ap_code})")
            return {
                "kind": "country",
                "code": code,
                "country_code": code,
                "name": world_country["name"],
                "flag": world_country.get("flag", "✈️"),
                "top_cities": top_airports,
                "cities_summary": ", ".join(city_names) if city_names else world_country["name"],
                "subtitle": (
                    f"Top {len(top_airports)} airports: {', '.join(city_labels)}"
                    if city_labels
                    else "No commercial airports"
                ),
                "airports": top_airports,
            }

    if code in CITY_CATALOG:
        meta = CITY_CATALOG[code]
        return {
            "kind": "city",
            "code": code,
            "country_code": meta["country_code"],
            "name": f"{meta['name']}, {meta['country']}",
            "city": meta["name"],
            "country": meta["country"],
            "flag": meta["flag"],
            "top_cities": [code],
            "cities_summary": meta["name"],
            "subtitle": f"Airports: {', '.join(meta['airports'])}",
            "airports": list(meta["airports"]),
        }

    # Check if code is a concrete airport belonging to a known city (e.g. STN, BVA, CRL, BGY)
    for city_code, meta in CITY_CATALOG.items():
        if code in meta["airports"]:
            label = AIRPORT_NAMES.get(code, meta["name"])
            return {
                "kind": "city",
                "code": code,
                "country_code": meta["country_code"],
                "name": f"{label}, {meta['country']}",
                "city": label,
                "country": meta["country"],
                "flag": meta["flag"],
                "top_cities": [code],
                "cities_summary": label,
                "subtitle": f"Airport: {code}",
                "airports": [code],
            }

    from roamradar.core.world_data import get_airport, get_country
    world_ap = get_airport(code)
    if world_ap:
        world_country = get_country(world_ap.get("country_code")) or {}
        city_name = world_ap.get("city") or world_ap.get("name") or code
        country_name = world_country.get("name") or world_ap.get("country_code") or ""
        return {
            "kind": "city",
            "code": code,
            "country_code": world_ap.get("country_code"),
            "name": f"{city_name}, {country_name}" if country_name else city_name,
            "city": city_name,
            "country": country_name,
            "flag": world_country.get("flag", "✈️"),
            "top_cities": [code],
            "cities_summary": city_name,
            "subtitle": f"Airport: {code}",
            "airports": [code],
        }

    return {
        "kind": "city",
        "code": code,
        "country_code": None,
        "name": AIRPORT_NAMES.get(code, code),
        "flag": "✈️",
        "top_cities": [code],
        "cities_summary": AIRPORT_NAMES.get(code, code),
        "subtitle": f"Airport: {code}",
        "airports": [code],
    }


def search_locations(query: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Return ranked city and country autocomplete suggestions for a user search string."""
    q = _norm(query)
    scored: List[Tuple[int, str, Dict[str, Any]]] = []

    # When query is empty, return curated popular cities & countries
    if not q:
        popular_countries = ["IT", "ES", "FR", "GB", "DE", "GR", "PT"]
        popular_cities = ["LON", "FCO", "PAR", "BRU", "BCN", "MIL", "AMS", "BER", "LIS", "ATH"]
        out: List[Dict[str, Any]] = []
        for code in popular_countries[:4]:
            out.append(get_target_metadata(code))
        for code in popular_cities:
            if len(out) >= limit:
                break
            out.append(get_target_metadata(code))
        return out[:limit]

    # 1. Score Countries
    for code, meta in COUNTRY_CATALOG.items():
        name_n = _norm(meta["name"])
        code_n = code.lower()
        aliases_n = [_norm(a) for a in meta.get("aliases", [])]
        score: Optional[int] = None

        if q == name_n or q == code_n or q in aliases_n:
            score = 0
        elif name_n.startswith(q) or any(a.startswith(q) for a in aliases_n):
            score = 1
        elif q in name_n or any(q in a for a in aliases_n):
            score = 3

        if score is not None:
            scored.append((score, meta["name"], get_target_metadata(code)))

    # 2. Score Cities
    for code, meta in CITY_CATALOG.items():
        city_n = _norm(meta["name"])
        country_n = _norm(meta["country"])
        full_n = f"{city_n}, {country_n}"
        code_n = code.lower()
        airports_n = [a.lower() for a in meta["airports"]]
        aliases_n = [_norm(a) for a in meta.get("aliases", [])]
        score = None

        if q == city_n or q == code_n or q in airports_n or q in aliases_n:
            score = 0
        elif city_n.startswith(q) or any(a.startswith(q) for a in aliases_n):
            score = 1
        elif code_n.startswith(q) or any(a.startswith(q) for a in airports_n):
            score = 2
        elif q in city_n or q in full_n or any(q in a for a in aliases_n):
            score = 4
        elif country_n.startswith(q):
            score = 5

        if score is not None:
            scored.append((score, meta["name"], get_target_metadata(code)))

    scored.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in scored[:limit]]


def resolve_location_input(
    destination_code: Optional[str] = None,
    destination_name: Optional[str] = None,
    query: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Resolve user-provided city name, country name, or IATA/country code into a target descriptor.

    Allows creating targets using just a city or country name (no IATA code required),
    while remaining 100% backwards-compatible with explicit destination_code submissions.
    """
    code_clean = (destination_code or "").strip().upper()
    name_clean = (destination_name or "").strip()
    search_text = (query or name_clean or code_clean).strip()

    # If an explicit valid code was provided, honor it directly
    if code_clean:
        meta = get_target_metadata(code_clean)
        display_name = name_clean or meta["name"]
        return {
            "destination_code": code_clean,
            "destination_name": display_name,
            **meta,
            "name": display_name,
        }

    if not search_text:
        return None

    q = _norm(search_text)

    # Exact country match first (e.g. "Italy", "Spain", "UK")
    for c_code, meta in COUNTRY_CATALOG.items():
        if q == _norm(meta["name"]) or q == c_code.lower() or q in [_norm(a) for a in meta.get("aliases", [])]:
            info = get_target_metadata(c_code)
            return {
                "destination_code": c_code,
                "destination_name": info["name"],
                **info,
            }

    # Exact city / airport match (e.g. "Barcelona", "Barcelona, Spain", "Rome", "STN")
    for city_code, meta in CITY_CATALOG.items():
        city_n = _norm(meta["name"])
        full_n = f"{city_n}, {_norm(meta['country'])}"
        aliases_n = [_norm(a) for a in meta.get("aliases", [])]
        if (
            q == city_n
            or q == full_n
            or q == city_code.lower()
            or q in [a.lower() for a in meta["airports"]]
            or q in aliases_n
        ):
            info = get_target_metadata(city_code)
            return {
                "destination_code": city_code,
                "destination_name": info["name"],
                **info,
            }

    # Prefix / best suggestion fallback if unambiguous
    matches = search_locations(search_text, limit=3)
    if matches:
        top = matches[0]
        return {
            "destination_code": top["code"],
            "destination_name": top["name"],
            **top,
        }

    # Fallback: allow a raw 3-letter IATA airport code even if not in catalog
    if len(search_text) == 3 and search_text.isalpha():
        raw_code = search_text.upper()
        info = get_target_metadata(raw_code)
        return {
            "destination_code": raw_code,
            "destination_name": name_clean or info["name"],
            **info,
        }

    return None


def resolve_airline_name(code_or_name: Optional[str]) -> str:
    """Resolve a 2-letter IATA airline code into a human-friendly airline name."""
    if not code_or_name:
        return "Unknown"
    cleaned = code_or_name.strip()
    upper = cleaned.upper()
    if upper in AIRLINE_NAMES:
        return AIRLINE_NAMES[upper]
    return cleaned


def airport_matches_target(
    deal_destination: str,
    deal_destination_airport: Optional[str],
    target_code: str,
) -> bool:
    """Check whether a deal's destination or concrete airport matches a city or country target."""
    target_upper = (target_code or "").strip().upper()
    dest_upper = (deal_destination or "").strip().upper()
    ap_upper = (deal_destination_airport or "").strip().upper()

    if dest_upper == target_upper or (ap_upper and ap_upper == target_upper):
        return True

    target_airports = set(get_airports_for_target(target_upper))
    if ap_upper and ap_upper in target_airports:
        return True
    if dest_upper in target_airports:
        return True

    # Also check city codes inside a country target (e.g. deal.destination == 'MIL' for target 'IT')
    if is_country_target(target_upper):
        if dest_upper in set(get_country_top_cities(target_upper)):
            return True
        if get_target_country_code(ap_upper or dest_upper) == target_upper:
            return True

    return False


def get_google_flights_arrival_id(
    destination: str, destination_airport: Optional[str] = None
) -> str:
    """Return a SerpApi/Google Flights-compatible arrival_id."""
    ap = (destination_airport or "").strip().upper()
    dest = (destination or "").strip().upper()

    if ap and ap not in METRO_ONLY_CODES and not is_country_target(ap):
        return ap

    airports = get_airports_for_target(dest)
    if airports:
        return ",".join(airports[:10])

    return ap or dest


def get_airport_label(code: Optional[str]) -> str:
    """Return a short human-readable airport label if known."""
    if not code:
        return ""
    c = code.strip().upper()
    if c in AIRPORT_NAMES:
        return AIRPORT_NAMES[c]
    if c in CITY_CATALOG:
        return CITY_CATALOG[c]["name"]
    from roamradar.core.world_data import get_airport
    ap = get_airport(c)
    if ap:
        return ap.get("city") or ap.get("name") or c
    return c

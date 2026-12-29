"""Small, offline place knowledge used for matching job locations."""
import re

_ALIASES = {"bangalore": "bengaluru", "gurgaon": "gurugram", "bombay": "mumbai", "madras": "chennai",
            "calcutta": "kolkata", "new delhi": "delhi", "delhi ncr": "delhi", "ncr": "delhi", "trivandrum":
            "thiruvananthapuram", "cochin": "kochi", "poona": "pune", "nyc": "new york", "ny": "new york", "sf": "san francisco", "chi": "chicago", "atl": "atlanta",
            "la": "los angeles", "tor": "toronto", "cdmx": "mexico city", "usa": "united states",
            "us": "united states", "u.s.": "united states", "uk": "united kingdom", "uae": "united arab emirates"}
_CITIES = {
    "india": "bengaluru gurugram mumbai chennai kolkata delhi hyderabad pune noida ahmedabad jaipur kochi indore "
             "chandigarh lucknow thiruvananthapuram coimbatore nagpur mohali bhubaneswar surat vadodara mysuru",
    "united states": "san-francisco new-york seattle chicago boston austin los-angeles denver atlanta dallas miami",
    "united kingdom": "london manchester edinburgh", "ireland": "dublin", "germany": "berlin munich hamburg",
    "france": "paris", "netherlands": "amsterdam", "spain": "madrid barcelona", "canada": "toronto vancouver montreal",
    "australia": "sydney melbourne", "japan": "tokyo", "singapore": "singapore", "united arab emirates": "dubai",
    "brazil": "são-paulo sao-paulo", "mexico": "mexico-city", "poland": "warsaw", "israel": "tel-aviv",
    "sweden": "stockholm", "south korea": "seoul", "china": "shanghai beijing", "romania": "bucharest",
}
_COUNTRY_OF = {c.replace("-", " "): country for country, cities in _CITIES.items() for c in cities.split()}
_COUNTRIES = set(_CITIES) | {"italy", "portugal", "switzerland", "belgium", "austria", "denmark", "norway", "finland",
                             "philippines", "indonesia", "malaysia", "vietnam", "thailand", "nigeria", "kenya",
                             "south africa", "argentina", "colombia", "chile", "new zealand", "pakistan", "egypt",
                             "saudi arabia", "taiwan", "luxembourg", "turkey", "ukraine", "greece", "hungary", "czech republic"}
ISO_COUNTRIES = {
    "IN": "India", "US": "United States", "GB": "United Kingdom", "IE": "Ireland", "DE": "Germany", "FR": "France",
    "NL": "Netherlands", "ES": "Spain", "CA": "Canada", "AU": "Australia", "JP": "Japan", "SG": "Singapore",
    "AE": "United Arab Emirates", "BR": "Brazil", "MX": "Mexico", "PL": "Poland", "IL": "Israel", "SE": "Sweden",
    "KR": "South Korea", "CN": "China", "RO": "Romania", "IT": "Italy", "PT": "Portugal", "CH": "Switzerland",
    "BE": "Belgium", "AT": "Austria", "DK": "Denmark", "NO": "Norway", "FI": "Finland", "PH": "Philippines",
    "ID": "Indonesia", "MY": "Malaysia", "VN": "Vietnam", "TH": "Thailand", "NG": "Nigeria", "KE": "Kenya",
    "ZA": "South Africa", "AR": "Argentina", "CO": "Colombia", "CL": "Chile", "NZ": "New Zealand", "PK": "Pakistan",
    "EG": "Egypt", "SA": "Saudi Arabia", "TW": "Taiwan", "LU": "Luxembourg", "TR": "Turkey", "UA": "Ukraine",
    "GR": "Greece", "HU": "Hungary", "CZ": "Czech Republic"}
_US_STATE = re.compile(r",\s*(A[LKZR]|C[AOT]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKR]|PA|RI|"
                       r"S[CD]|T[NX]|UT|V[AT]|W[AIVY])\b")
_UNKNOWN = {"n/a", "na", "multiple", "multiple locations", "various", "various locations", "any", "anywhere", "global",
            "worldwide", "tbd", "location", "amer", "emea", "apac", "flexible", ""}
_FILLER = re.compile(r"\b(remote|hybrid|on-?site|in-office|office|only|based|work from home|wfh|friendly|"
                     r"in the)\b", re.I)


def canonical(name: str) -> str:
    name = re.sub(r"\s+", " ", name).strip(" -–()").lower()
    return _ALIASES.get(name, name)


def split_location(location: str) -> list[list[str]]:
    """"Remote - Pune, India | London" -> [["pune", "india"], ["london"]]. Unknown places are left out."""
    if canonical(location) in _UNKNOWN:
        return []
    places = []
    location = re.sub(r"\bUS-(?=[A-Z])", "US, ", location)  # "US-NYC"
    for place in re.split(r"\s*[|;/]\s*|\s+or\s+", location, flags=re.I):
        parts = [canonical(p) for p in re.split(r",|\s[-–]\s|[()]", _FILLER.sub(" ", place))]
        parts = [p for p in parts if p not in _UNKNOWN]
        cities = [p for p in parts if p in _COUNTRY_OF and p not in _COUNTRIES]
        if len(set(cities)) > 1:  # "Seattle, New York, Remote in the US, Canada" is a list, not one address
            places += [[p] for p in parts]
            continue
        if parts:
            if _US_STATE.search(place) and country(parts) is None:  # "Pune, IN" is not Indiana
                parts.append("united states")
            places.append(parts)
    return places


def country(parts: list[str]) -> str | None:
    for part in reversed(parts):
        if part in _COUNTRIES:
            return part
    return next((c for part in parts for city, c in _COUNTRY_OF.items()
                 if re.search(rf"\b{re.escape(city)}\b", part)), None)


def place_matches(wanted: list[str], offered: list[str]) -> bool | None:
    """True, False, or None when the country of the job is not clear."""
    want_country, job_country = country(wanted), country(offered)
    if want_country and job_country and want_country != job_country:
        return False
    if wanted[0] in _COUNTRIES and wanted[0] not in _COUNTRY_OF:  # a whole country is acceptable
        return None if job_country is None else True
    if any(re.search(rf"\b{re.escape(wanted[0])}\b", part) for part in offered):
        return True
    if offered[0] in _COUNTRIES and offered[0] not in _COUNTRY_OF:  # open anywhere in the country
        return offered[0] == want_country if want_country else None
    return False


def is_remote(location: str | None, title: str) -> bool | None:
    if re.search(r"\b(remote|work from home|wfh)\b", f"{location or ''} {title}", re.I):
        return True
    return False if location and split_location(location) else None

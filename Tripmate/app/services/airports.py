"""Airport IATA lookup, currency utilities, and heuristic intent parsing."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Optional

from app.schemas import ParsedIntent, TravelRequest

# Common global travel hubs mapped to IATA codes and regional metadata.
CITY_AIRPORTS: dict[str, tuple[str, str, bool]] = {
    # city_key: (Display Name, IATA, is_india_domestic)
    "new york": ("New York", "JFK", False),
    "nyc": ("New York", "JFK", False),
    "los angeles": ("Los Angeles", "LAX", False),
    "san francisco": ("San Francisco", "SFO", False),
    "chicago": ("Chicago", "ORD", False),
    "miami": ("Miami", "MIA", False),
    "boston": ("Boston", "BOS", False),
    "seattle": ("Seattle", "SEA", False),
    "london": ("London", "LHR", False),
    "paris": ("Paris", "CDG", False),
    "tokyo": ("Tokyo", "HND", False),
    "osaka": ("Osaka", "KIX", False),
    "kyoto": ("Kyoto", "KIX", False),
    "rome": ("Rome", "FCO", False),
    "barcelona": ("Barcelona", "BCN", False),
    "madrid": ("Madrid", "MAD", False),
    "amsterdam": ("Amsterdam", "AMS", False),
    "zurich": ("Zurich", "ZRH", False),
    "prague": ("Prague", "PRG", False),
    "vienna": ("Vienna", "VIE", False),
    "athens": ("Athens", "ATH", False),
    "santorini": ("Santorini", "JTR", False),
    "istanbul": ("Istanbul", "IST", False),
    "dubai": ("Dubai", "DXB", False),
    "abu dhabi": ("Abu Dhabi", "AUH", False),
    "singapore": ("Singapore", "SIN", False),
    "bangkok": ("Bangkok", "BKK", False),
    "phuket": ("Phuket", "HKT", False),
    "bali": ("Bali", "DPS", False),
    "kuala lumpur": ("Kuala Lumpur", "KUL", False),
    "seoul": ("Seoul", "ICN", False),
    "sydney": ("Sydney", "SYD", False),
    "melbourne": ("Melbourne", "MEL", False),
    "toronto": ("Toronto", "YYZ", False),
    "vancouver": ("Vancouver", "YVR", False),
    "mumbai": ("Mumbai", "BOM", True),
    "bombay": ("Mumbai", "BOM", True),
    "delhi": ("Delhi", "DEL", True),
    "new delhi": ("New Delhi", "DEL", True),
    "bengaluru": ("Bengaluru", "BLR", True),
    "bangalore": ("Bengaluru", "BLR", True),
    "hyderabad": ("Hyderabad", "HYD", True),
    "chennai": ("Chennai", "MAA", True),
    "kolkata": ("Kolkata", "CCU", True),
    "pune": ("Pune", "PNQ", True),
    "ahmedabad": ("Ahmedabad", "AMD", True),
    "goa": ("Goa", "GOI", True),
    "jaipur": ("Jaipur", "JAI", True),
    "udaipur": ("Udaipur", "UDR", True),
    "kochi": ("Kochi", "COK", True),
    "kerala": ("Kochi", "COK", True),
    "varanasi": ("Varanasi", "VNS", True),
    "agra": ("Agra", "AGR", True),
    "amritsar": ("Amritsar", "ATQ", True),
    "srinagar": ("Srinagar", "SXR", True),
    "leh": ("Leh", "IXL", True),
    "manali": ("Manali", "KUU", True),
    "shimla": ("Shimla", "SLV", True),
    "rishikesh": ("Rishikesh", "DED", True),
    "dehradun": ("Dehradun", "DED", True),
    "darjeeling": ("Darjeeling", "IXB", True),
    "andaman": ("Port Blair", "IXZ", True),
    "port blair": ("Port Blair", "IXZ", True),
    "torangallu": ("Toranagallu", "VDY", True),
    "toranagallu": ("Toranagallu", "VDY", True),
    "hampi": ("Hampi (Toranagallu)", "VDY", True),
    "hospet": ("Hospet (Toranagallu)", "VDY", True),
    "tirupati": ("Tirupati", "TIR", True),
    "tirupathi": ("Tirupati", "TIR", True),
    "vijayawada": ("Vijayawada", "VGA", True),
    "visakhapatnam": ("Visakhapatnam", "VTZ", True),
    "vizag": ("Visakhapatnam", "VTZ", True),
    "mysore": ("Mysuru", "MYQ", True),
    "mysuru": ("Mysuru", "MYQ", True),
    "mangalore": ("Mangaluru", "IXE", True),
    "mangaluru": ("Mangaluru", "IXE", True),
    "hubli": ("Hubballi", "HBX", True),
    "hubballi": ("Hubballi", "HBX", True),
    "belgaum": ("Belagavi", "IXG", True),
    "belagavi": ("Belagavi", "IXG", True),
    "coimbatore": ("Coimbatore", "CJB", True),
    "madurai": ("Madurai", "IXM", True),
    "trivandrum": ("Thiruvananthapuram", "TRV", True),
    "thiruvananthapuram": ("Thiruvananthapuram", "TRV", True),
    "calicut": ("Kozhikode", "CCJ", True),
    "kozhikode": ("Kozhikode", "CCJ", True),
    "shirdi": ("Shirdi", "SAG", True),
    "ayodhya": ("Ayodhya", "AYJ", True),
    "lucknow": ("Lucknow", "LKO", True),
    "indore": ("Indore", "IDR", True),
    "bhopal": ("Bhopal", "BHO", True),
    "nagpur": ("Nagpur", "NAG", True),
    "surat": ("Surat", "STV", True),
    "chandigarh": ("Chandigarh", "IXC", True),
    "guwahati": ("Guwahati", "GAU", True),
    "bhubaneswar": ("Bhubaneswar", "BBI", True),
    "patna": ("Patna", "PAT", True),
    "karnataka": ("Bengaluru (Karnataka)", "BLR", True),
    "jammu and kashmir": ("Srinagar (Jammu & Kashmir)", "SXR", True),
    "jammu & kashmir": ("Srinagar (Jammu & Kashmir)", "SXR", True),
    "jammu kashmir": ("Srinagar (Jammu & Kashmir)", "SXR", True),
    "kashmir": ("Srinagar (Kashmir)", "SXR", True),
    "jammu": ("Jammu", "IXJ", True),
    "tamil nadu": ("Chennai (Tamil Nadu)", "MAA", True),
    "maharashtra": ("Mumbai (Maharashtra)", "BOM", True),
    "rajasthan": ("Jaipur (Rajasthan)", "JAI", True),
    "gujarat": ("Ahmedabad (Gujarat)", "AMD", True),
    "west bengal": ("Kolkata (West Bengal)", "CCU", True),
    "telangana": ("Hyderabad (Telangana)", "HYD", True),
    "andhra pradesh": ("Visakhapatnam (Andhra Pradesh)", "VTZ", True),
    "uttar pradesh": ("Lucknow (Uttar Pradesh)", "LKO", True),
    "uttarakhand": ("Dehradun (Uttarakhand)", "DED", True),
    "himachal pradesh": ("Kullu (Himachal Pradesh)", "KUU", True),
    "himachal": ("Kullu (Himachal Pradesh)", "KUU", True),
    "punjab": ("Amritsar (Punjab)", "ATQ", True),
    "assam": ("Guwahati (Assam)", "GAU", True),
    "odisha": ("Bhubaneswar (Odisha)", "BBI", True),
    "madhya pradesh": ("Indore (Madhya Pradesh)", "IDR", True),
    "bihar": ("Patna (Bihar)", "PAT", True),
    "sikkim": ("Bagdogra (Sikkim)", "IXB", True),
    "meghalaya": ("Guwahati (Meghalaya)", "GAU", True),
    "maldives": ("Malé", "MLE", False),
    "male": ("Malé", "MLE", False),
    "lisbon": ("Lisbon", "LIS", False),
    "berlin": ("Berlin", "BER", False),
    "munich": ("Munich", "MUC", False),
    "venice": ("Venice", "VCE", False),
    "florence": ("Florence", "FLR", False),
    "milan": ("Milan", "MXP", False),
    "cairo": ("Cairo", "CAI", False),
    "cape town": ("Cape Town", "CPT", False),
}

# Approximate FX rates relative to 1 USD (used only for baseline cost estimation).
USD_RATES: dict[str, float] = {
    "USD": 1.0,
    "INR": 84.0,
    "EUR": 0.92,
    "GBP": 0.79,
    "JPY": 152.0,
    "AED": 3.67,
    "SGD": 1.34,
    "THB": 35.0,
    "CAD": 1.38,
    "AUD": 1.53,
}

CURRENCY_SYMBOLS: dict[str, str] = {
    "USD": "$",
    "INR": "₹",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
    "AED": "AED ",
    "SGD": "S$",
    "THB": "฿",
    "CAD": "C$",
    "AUD": "A$",
}

INTEREST_KEYWORDS = [
    "beach", "beaches", "seafood", "food", "culinary", "street food", "nightlife",
    "culture", "history", "heritage", "museums", "art", "architecture", "adventure",
    "hiking", "trekking", "water sports", "shopping", "wellness", "spa", "yoga",
    "nature", "wildlife", "family", "kids", "romantic", "honeymoon", "luxury",
    "budget", "backpacking", "photography", "temples", "cafes", "local markets",
]

FOLLOW_UP_MARKERS = (
    "swap", "change", "replace", "instead", "reduce", "lower", "cheaper",
    "upgrade", "add ", "remove ", "skip ", "make day", "adjust", "modify",
    "update", "more ", "less ", "shorten", "extend", "cheaper hotel",
)

STOP_CITY_WORDS = {
    "a", "an", "the", "for", "with", "under", "below", "budget", "next", "this",
    "in", "on", "at", "and", "or", "days", "day", "night", "nights", "week",
    "people", "person", "travelers", "adults", "who", "love", "likes", "trip",
}


def resolve_city_iata(city: Optional[str], fallback_city: str = "Paris", fallback_iata: str = "CDG") -> tuple[str, str]:
    """Resolve a city name to a normalized display name and 3-letter IATA code."""
    if not city:
        return fallback_city, fallback_iata

    cleaned = re.sub(r"[^a-zA-Z\s-]", "", city).strip()
    if not cleaned:
        return fallback_city, fallback_iata

    key = cleaned.lower()
    if key in CITY_AIRPORTS:
        display, iata, _ = CITY_AIRPORTS[key]
        return display, iata

    if len(cleaned) == 3 and cleaned.isalpha():
        return cleaned.upper(), cleaned.upper()

    for city_key, (display, iata, _) in CITY_AIRPORTS.items():
        if city_key in key or key in city_key:
            return display, iata

    title = cleaned.title()
    code = "".join(ch for ch in cleaned.upper() if ch.isalpha())[:3].ljust(3, "X")
    return title, code


def is_indian_domestic(origin_iata: str, dest_iata: str) -> bool:
    """Return True if both origin and destination airports are domestic Indian hubs."""
    india_codes = {iata for _, iata, is_in in CITY_AIRPORTS.values() if is_in}
    return origin_iata.upper() in india_codes and dest_iata.upper() in india_codes


def from_usd(amount_usd: float, currency: str) -> float:
    """Convert an approximate USD cost estimate into the requested currency."""
    rate = USD_RATES.get(currency.upper(), 1.0)
    converted = amount_usd * rate
    if currency.upper() in {"INR", "JPY", "THB"}:
        return float(round(converted / 50.0) * 50.0) if converted >= 500 else float(round(converted))
    return float(round(converted, 2))


def format_currency(amount: float, currency: str) -> str:
    """Format a monetary amount with the appropriate currency symbol."""
    symbol = CURRENCY_SYMBOLS.get(currency.upper(), f"{currency.upper()} ")
    if currency.upper() in {"INR", "JPY", "THB"}:
        return f"{symbol}{amount:,.0f}"
    return f"{symbol}{amount:,.2f}"


def _clean_extracted_city(raw: str) -> Optional[str]:
    words = [w for w in raw.strip().split() if w.lower() not in STOP_CITY_WORDS]
    cleaned = " ".join(words[:3]).strip(" ,.-")
    if len(cleaned) < 2:
        return None
    return cleaned.title()


def _detect_currency_and_budget(text: str, default_currency: str) -> tuple[Optional[float], str]:
    lower = text.lower()
    currency = default_currency.upper()

    if "₹" in text or re.search(r"\b(inr|rs\.?|rupees?)\b", lower):
        currency = "INR"
    elif "€" in text or re.search(r"\b(eur|euros?)\b", lower):
        currency = "EUR"
    elif "£" in text or re.search(r"\b(gbp|pounds?)\b", lower):
        currency = "GBP"
    elif "¥" in text or re.search(r"\b(jpy|yen)\b", lower):
        currency = "JPY"
    elif re.search(r"\b(aed|dirhams?)\b", lower):
        currency = "AED"
    elif re.search(r"\b(sgd)\b", lower):
        currency = "SGD"
    elif re.search(r"\b(thb|baht)\b", lower):
        currency = "THB"
    elif "$" in text or re.search(r"\b(usd|dollars?)\b", lower):
        currency = "USD"

    patterns = [
        r"(?:under|below|budget(?:\s+of)?|max(?:imum)?|around|within|up\s+to)\s*(?:[$₹€£¥]|inr|rs\.?|usd|eur|gbp|aed|sgd|thb|jpy)?\s*([\d,]+(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?",
        r"(?:[$₹€£¥]|inr|rs\.?|usd|eur|gbp|aed|sgd|thb|jpy)\s*([\d,]+(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?",
    ]
    for pattern in patterns:
        match = re.search(pattern, lower)
        if match:
            value = float(match.group(1).replace(",", ""))
            multiplier = match.group(2)
            if multiplier in {"k", "thousand"}:
                value *= 1_000
            elif multiplier in {"lakh", "lakhs"}:
                value *= 100_000
            if value >= 100:
                return round(value, 2), currency

    return None, currency


def _detect_duration(text: str) -> Optional[int]:
    lower = text.lower()
    m = re.search(r"\b(\d{1,2})\s*[-\s]?\s*(?:day|days|d)\b", lower)
    if m:
        return max(1, min(21, int(m.group(1))))
    m = re.search(r"\b(\d{1,2})\s*[-\s]?\s*(?:night|nights)\b", lower)
    if m:
        return max(1, min(21, int(m.group(1)) + 1))
    if "weekend" in lower:
        return 3
    if "week" in lower:
        return 7
    return None


def _detect_travelers(text: str) -> Optional[int]:
    lower = text.lower()
    if any(word in lower for word in ("solo", "alone", "by myself", "just me")):
        return 1
    if any(word in lower for word in ("couple", "honeymoon", "two of us", "partner")):
        return 2
    m = re.search(r"\b(\d{1,2})\s*(?:people|persons?|travelers?|travellers?|adults?|friends?|guests?|members?)\b", lower)
    if m:
        return max(1, min(12, int(m.group(1))))
    return None


def _detect_style(text: str) -> Optional[str]:
    lower = text.lower()
    if any(w in lower for w in ("luxury", "5-star", "five star", "resort", "upscale", "premium")):
        return "luxury"
    if any(w in lower for w in ("boutique", "heritage", "charming", "aesthetic")):
        return "boutique"
    if any(w in lower for w in ("budget", "cheap", "cheaper", "affordable", "backpack", "hostel", "economical", "low cost")):
        return "budget"
    return None


def _detect_preferences(text: str) -> list[str]:
    lower = text.lower()
    found: list[str] = []
    for kw in INTEREST_KEYWORDS:
        if kw in lower and kw not in found:
            # Avoid duplicates like "beach" + "beaches"
            if kw == "beaches" and "beach" in found:
                continue
            if kw == "beach" and "beaches" in found:
                continue
            found.append(kw)
    return found[:8]


def _detect_route(text: str) -> tuple[Optional[str], Optional[str]]:
    lower = text.lower()
    # Match "from X to Y" and common phrasing "for X to Y" (e.g. "trip for torangallu to tirupathi")
    m = re.search(
        r"\b(?:from|for)\s+([a-zA-Z\s]{2,25}?)\s+to\s+([a-zA-Z\s]{2,25}?)(?:\s+(?:for|in|on|next|this|with|under|below|starting|during|who|by|via)\b|[,.!?]|$)",
        lower,
    )
    if m:
        orig = _clean_extracted_city(m.group(1))
        dest = _clean_extracted_city(m.group(2))
        if orig and dest and not re.search(r"\b(?:people|person|travelers?|adults?|friends?|days?|nights?)\b", orig.lower()):
            return orig, dest

    m = re.search(
        r"\btrip\s+to\s+([a-zA-Z\s]{2,25}?)(?:\s+(?:from|for|in|on|next|this|with|under|below|starting|during|who)\b|[,.!?]|$)",
        lower,
    )
    if m:
        dest = _clean_extracted_city(m.group(1))
        m_from = re.search(
            r"\bfrom\s+([a-zA-Z\s]{2,25}?)(?:\s+(?:for|in|on|next|this|with|under|below)\b|[,.!?]|$)",
            lower,
        )
        orig = _clean_extracted_city(m_from.group(1)) if m_from else None
        return orig, dest

    # Match simple "X to Y" anywhere in text (e.g. "2 day trip Torangallu to Tirupathi")
    m = re.search(
        r"\b([a-zA-Z]{3,25}(?:\s+[a-zA-Z]{2,20})?)\s+to\s+([a-zA-Z]{3,25}(?:\s+[a-zA-Z]{2,20})?)(?:\s+(?:for|in|on|next|this|with|under|below|starting|during|who|by|via)\b|[,.!?]|$)",
        lower,
    )
    if m:
        orig = _clean_extracted_city(m.group(1))
        dest = _clean_extracted_city(m.group(2))
        non_cities = {"plan", "trip", "travel", "want", "like", "going", "need", "help", "me", "go", "fly", "visit"}
        if orig and dest and orig.split()[0].lower() not in non_cities and dest.split()[0].lower() not in non_cities:
            return orig, dest

    # Fallback: match known city names in order of appearance
    matches: list[tuple[int, str]] = []
    for city_key, (display, _, _) in CITY_AIRPORTS.items():
        pos = lower.find(city_key)
        if pos != -1:
            if not any(d == display for _, d in matches):
                matches.append((pos, display))
    matches.sort(key=lambda item: item[0])
    if len(matches) >= 2:
        return matches[0][1], matches[1][1]
    if len(matches) == 1:
        return None, matches[0][1]
    return None, None


def heuristic_parse_intent(
    request: TravelRequest,
    default_currency: str = "INR",
    previous_intent: Optional[ParsedIntent] = None,
) -> ParsedIntent:
    """Parse natural-language travel request deterministically with optional session carryover."""
    text = request.query
    lower = text.lower()
    is_follow_up = bool(previous_intent) and any(marker in lower for marker in FOLLOW_UP_MARKERS)

    raw_origin, raw_dest = _detect_route(text)
    duration = request.duration_days or _detect_duration(text)
    travelers = request.travelers or _detect_travelers(text)
    parsed_budget, parsed_currency = _detect_currency_and_budget(text, request.currency or default_currency)
    budget = request.budget if request.budget is not None else parsed_budget
    currency = (request.currency or parsed_currency or (previous_intent.currency if previous_intent else default_currency)).upper()
    detected_style = request.accommodation_style or _detect_style(text)
    detected_prefs = _detect_preferences(text)
    merged_prefs = list(dict.fromkeys([*request.preferences, *detected_prefs]))

    if previous_intent:
        origin_name = request.origin or raw_origin or previous_intent.origin
        dest_name = request.destination or raw_dest or previous_intent.destination
        duration = duration or previous_intent.duration_days
        travelers = travelers or previous_intent.travelers
        budget = budget if budget is not None else previous_intent.budget
        if not request.preferences and not detected_prefs:
            merged_prefs = list(previous_intent.preferences)
        elif is_follow_up:
            merged_prefs = list(dict.fromkeys([*previous_intent.preferences, *merged_prefs]))[:10]
        style = detected_style or previous_intent.accommodation_style
        cabin = request.cabin_class or previous_intent.cabin_class
        start_str = request.start_date.isoformat() if request.start_date else previous_intent.start_date
        end_str = request.end_date.isoformat() if request.end_date else previous_intent.end_date
    else:
        origin_name = request.origin or raw_origin or ("Mumbai" if currency == "INR" else "New York")
        dest_name = request.destination or raw_dest or ("Goa" if currency == "INR" else "Paris")
        duration = duration or 4
        travelers = travelers or 2
        style = detected_style or "mid-range"
        cabin = request.cabin_class or "economy"
        if request.start_date:
            start_dt = request.start_date
        else:
            start_dt = date.today() + timedelta(days=30)
        end_dt = request.end_date or (start_dt + timedelta(days=duration - 1))
        start_str = start_dt.isoformat()
        end_str = end_dt.isoformat()

    origin_display, origin_iata = resolve_city_iata(origin_name, "New York", "JFK")
    dest_display, dest_iata = resolve_city_iata(dest_name, "Paris", "CDG")

    # Auto-switch currency to INR when both resolved airports are Indian domestic hubs and no currency was specified
    if request.currency is None and currency == "USD" and is_indian_domestic(origin_iata, dest_iata):
        currency = "INR"

    if not merged_prefs:
        merged_prefs = ["sightseeing", "local food", "culture"]

    return ParsedIntent(
        origin=origin_display,
        origin_iata=origin_iata,
        destination=dest_display,
        destination_iata=dest_iata,
        start_date=start_str,
        end_date=end_str,
        duration_days=max(1, min(21, int(duration))),
        travelers=max(1, min(12, int(travelers))),
        budget=budget,
        currency=currency,
        preferences=merged_prefs,
        cabin_class=cabin,
        accommodation_style=style,  # type: ignore[arg-type]
        is_follow_up=is_follow_up,
        follow_up_instruction=text if is_follow_up else None,
        parser_source="heuristic",
        notes="Extracted via structured NLP rules." if not previous_intent else "Updated from prior session context.",
    )

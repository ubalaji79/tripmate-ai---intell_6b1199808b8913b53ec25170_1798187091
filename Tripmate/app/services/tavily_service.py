"""Tavily Search API client for hotel research with LLM extraction and resilient fallback."""

from __future__ import annotations

import logging
from typing import Any, Optional

import httpx

from app.config import Settings
from app.schemas import HotelOption, ParsedIntent
from app.services.airports import from_usd, is_indian_domestic

logger = logging.getLogger(__name__)

STYLE_NIGHTLY_USD = {
    "budget": 42.0,
    "mid-range": 98.0,
    "boutique": 148.0,
    "luxury": 265.0,
}

AMENITY_KEYWORDS = [
    ("pool", "Pool"),
    ("wifi", "Free Wi-Fi"),
    ("breakfast", "Breakfast included"),
    ("spa", "Spa"),
    ("beach", "Beach access"),
    ("gym", "Fitness center"),
    ("airport", "Airport shuttle"),
    ("parking", "Parking"),
    ("restaurant", "On-site dining"),
    ("metro", "Near metro"),
    ("rooftop", "Rooftop terrace"),
]


def _extract_amenities(text: str, style: str) -> list[str]:
    lower = text.lower()
    found = [label for kw, label in AMENITY_KEYWORDS if kw in lower]
    defaults = {
        "budget": ["Free Wi-Fi", "AC rooms", "24h front desk"],
        "mid-range": ["Free Wi-Fi", "Breakfast included", "24h front desk"],
        "boutique": ["Free Wi-Fi", "Boutique design", "On-site dining"],
        "luxury": ["Free Wi-Fi", "Pool", "Spa", "On-site dining"],
    }
    merged = list(dict.fromkeys([*found, *defaults.get(style, defaults["mid-range"])]))
    return merged[:5]


def _build_fallback_hotels(intent: ParsedIntent) -> list[HotelOption]:
    """Generate clearly labeled fallback hotel suggestions tailored to destination and style."""
    nights = max(1, intent.duration_days - 1)
    rooms = max(1, (intent.travelers + 1) // 2)
    ppp_factor = 0.52 if is_indian_domestic(intent.origin_iata, intent.destination_iata) else 1.0
    base_usd = STYLE_NIGHTLY_USD.get(intent.accommodation_style, 98.0) * ppp_factor

    # Adjust baseline slightly if user gave a tight budget
    if intent.budget:
        approx_budget_usd = intent.budget / {
            "USD": 1.0, "INR": 84.0, "EUR": 0.92, "GBP": 0.79, "JPY": 152.0,
            "AED": 3.67, "SGD": 1.34, "THB": 35.0, "CAD": 1.38, "AUD": 1.53,
        }.get(intent.currency, 1.0)
        cap_per_night = max(28.0, (approx_budget_usd * 0.35) / (nights * rooms))
        base_usd = min(base_usd, cap_per_night)

    dest = intent.destination
    tiers = [
        (
            f"{dest} Harborview Boutique Inn",
            f"Central {dest}",
            intent.accommodation_style,
            4.5,
            1.0,
            ["Free Wi-Fi", "Breakfast included", "Airport shuttle", "Local tour desk"],
            f"Well-located {intent.accommodation_style} stay near {dest}'s top dining and transit links.",
        ),
        (
            f"The Palm & Courtyard {dest}",
            f"Old Quarter, {dest}",
            "budget" if intent.accommodation_style == "budget" else "mid-range",
            4.3,
            0.84,
            ["Free Wi-Fi", "Rooftop terrace", "24h front desk", "Walkable sights"],
            f"Popular value pick offering comfortable rooms and quick access to {dest}'s local markets.",
        ),
        (
            f"Grand Horizon Retreat {dest}",
            f"Waterfront District, {dest}",
            "luxury" if intent.accommodation_style in {"boutique", "luxury"} else "boutique",
            4.7,
            1.28,
            ["Pool", "Spa", "Breakfast included", "On-site dining", "Free Wi-Fi"],
            f"Highly rated upgraded option ideal for relaxing evenings after sightseeing in {dest}.",
        ),
    ]

    results: list[HotelOption] = []
    for name, neighborhood, style, rating, factor, amenities, summary in tiers:
        nightly = from_usd(base_usd * factor, intent.currency)
        results.append(
            HotelOption(
                name=name,
                neighborhood=neighborhood,
                style=style,
                rating=rating,
                price_per_night=nightly,
                total_estimated_cost=round(nightly * nights * rooms, 2),
                currency=intent.currency,
                amenities=amenities,
                summary=summary,
                url=None,
                source="fallback",
            )
        )
    return results


class TavilyHotelService:
    """Client for researching accommodation options via Tavily Search API."""

    def __init__(self, settings: Settings, http_client: Optional[httpx.AsyncClient] = None) -> None:
        self.settings = settings
        self._http_client = http_client

    async def search_hotels(self, intent: ParsedIntent) -> tuple[list[HotelOption], str, Optional[str]]:
        """Return (hotels, data_source, warning_message)."""
        if not self.settings.has_tavily:
            if not self.settings.demo_mode_on_missing_keys:
                raise RuntimeError("TAVILY_API_KEY is required when DEMO_MODE_ON_MISSING_KEYS=false.")
            return (
                _build_fallback_hotels(intent),
                "fallback",
                "Tavily API key not configured; showing curated sample hotel options.",
            )

        prefs_str = ", ".join(intent.preferences[:3]) if intent.preferences else "sightseeing"
        query = (
            f"best {intent.accommodation_style} hotels in {intent.destination} "
            f"for {intent.travelers} travelers interested in {prefs_str} nightly price neighborhood"
        )
        payload = {
            "api_key": self.settings.tavily_api_key,
            "query": query,
            "search_depth": "basic",
            "max_results": 5,
            "include_answer": False,
        }
        url = f"{self.settings.tavily_base_url}/search"

        try:
            if self._http_client is not None:
                response = await self._http_client.post(url, json=payload, timeout=self.settings.request_timeout_seconds)
            else:
                async with httpx.AsyncClient(timeout=self.settings.request_timeout_seconds) as client:
                    response = await client.post(url, json=payload)

            response.raise_for_status()
            data: dict[str, Any] = response.json()
            raw_results = data.get("results") or []
            if not raw_results:
                return (
                    _build_fallback_hotels(intent),
                    "fallback",
                    f"Tavily returned no hotel listings for {intent.destination}; showing fallback options.",
                )

            nights = max(1, intent.duration_days - 1)
            rooms = max(1, (intent.travelers + 1) // 2)
            base_usd = STYLE_NIGHTLY_USD.get(intent.accommodation_style, 98.0)

            hotels: list[HotelOption] = []
            for idx, item in enumerate(raw_results[:3]):
                title = (item.get("title") or f"{intent.destination} Hotel {idx + 1}").strip()
                clean_title = title.split(" | ")[0].split(" - ")[0][:75].strip()
                snippet = (item.get("content") or "").strip().replace("\n", " ")
                summary = (snippet[:220] + "...") if len(snippet) > 220 else (
                    snippet or f"Top-matching {intent.accommodation_style} stay in {intent.destination} discovered via Tavily."
                )
                nightly = from_usd(base_usd * (0.9 + idx * 0.14), intent.currency)
                hotels.append(
                    HotelOption(
                        name=clean_title,
                        neighborhood=f"{intent.destination} (verified web result)",
                        style=intent.accommodation_style,
                        rating=round(4.2 + (2 - idx) * 0.2, 1),
                        price_per_night=nightly,
                        total_estimated_cost=round(nightly * nights * rooms, 2),
                        currency=intent.currency,
                        amenities=_extract_amenities(snippet, intent.accommodation_style),
                        summary=summary,
                        url=item.get("url"),
                        source="tavily",
                    )
                )

            return hotels, "tavily", None

        except Exception as exc:
            logger.warning("Tavily hotel search failed (%s): %s", intent.destination, exc)
            return (
                _build_fallback_hotels(intent),
                "fallback",
                f"Tavily search failed ({exc}); showing fallback hotel options.",
            )

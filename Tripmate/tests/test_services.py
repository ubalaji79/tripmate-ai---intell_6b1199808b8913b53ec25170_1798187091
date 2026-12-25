"""Unit tests for Groq LLM, AviationStack, Tavily, and Budget services."""

from __future__ import annotations

import httpx
import pytest

from app.config import Settings
from app.schemas import FlightOption, HotelOption, ItineraryDay, ParsedIntent
from app.services.aviationstack import AviationStackService
from app.services.budget import estimate_budget
from app.services.llm import GroqLLMService, _extract_json_payload
from app.services.tavily_service import TavilyHotelService
from tests.conftest import FakeLLMClient


def _sample_intent(currency: str = "USD", budget: float | None = 2000.0) -> ParsedIntent:
    return ParsedIntent(
        origin="New York",
        origin_iata="JFK",
        destination="Paris",
        destination_iata="CDG",
        start_date="2026-06-01",
        end_date="2026-06-04",
        duration_days=4,
        travelers=2,
        budget=budget,
        currency=currency,
        preferences=["art", "cafes"],
        accommodation_style="mid-range",
    )


def test_extract_json_payload_handles_fences() -> None:
    raw = 'Here is your plan:\n```json\n{"destination": "Paris", "days": 4}\n```'
    assert _extract_json_payload(raw) == {"destination": "Paris", "days": 4}


@pytest.mark.asyncio
async def test_groq_llm_service_with_fake_client() -> None:
    settings = Settings(groq_api_key="test-key")
    service = GroqLLMService(settings, client=FakeLLMClient())
    parsed, err = await service.generate_json(
        "You are TripMate AI's travel request parser.",
        "Plan a 4-day trip from Mumbai to Goa",
    )
    assert err is None
    assert parsed is not None
    assert parsed["destination"] == "Goa"


@pytest.mark.asyncio
async def test_aviationstack_live_response_normalized() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "airline": {"name": "Air France"},
                        "flight": {"iata": "AF007"},
                        "flight_status": "scheduled",
                        "departure": {"airport": "JFK", "iata": "JFK", "scheduled": "2026-06-01T18:00:00+00:00"},
                        "arrival": {"airport": "CDG", "iata": "CDG", "scheduled": "2026-06-02T01:30:00+00:00"},
                    }
                ]
            },
        )

    settings = Settings(aviationstack_api_key="test-av-key")
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        svc = AviationStackService(settings, http_client=client)
        flights, source, warning = await svc.search_flights(_sample_intent())

    assert source == "aviationstack"
    assert warning is None
    assert len(flights) == 1
    assert flights[0].airline == "Air France"
    assert flights[0].flight_number == "AF007"
    assert flights[0].duration == "7h 30m"


@pytest.mark.asyncio
async def test_aviationstack_error_falls_back_cleanly() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Invalid access key"}})

    settings = Settings(aviationstack_api_key="bad-key", demo_mode_on_missing_keys=True)
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        svc = AviationStackService(settings, http_client=client)
        flights, source, warning = await svc.search_flights(_sample_intent())

    assert source == "fallback"
    assert warning is not None
    assert len(flights) >= 1


@pytest.mark.asyncio
async def test_aviationstack_strict_mode_raises_without_key() -> None:
    settings = Settings(aviationstack_api_key=None, demo_mode_on_missing_keys=False)
    svc = AviationStackService(settings)
    with pytest.raises(RuntimeError, match="AVIATIONSTACK_API_KEY"):
        await svc.search_flights(_sample_intent())


@pytest.mark.asyncio
async def test_tavily_live_response_normalized() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Hotel Le Marais Boutique | Official Site",
                        "content": "Charming boutique stay with free wifi, breakfast included, and metro access.",
                        "url": "https://example.com/le-marais",
                    }
                ]
            },
        )

    settings = Settings(tavily_api_key="test-tv-key")
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        svc = TavilyHotelService(settings, http_client=client)
        hotels, source, warning = await svc.search_hotels(_sample_intent())

    assert source == "tavily"
    assert warning is None
    assert hotels[0].name == "Hotel Le Marais Boutique"
    assert "Free Wi-Fi" in hotels[0].amenities
    assert hotels[0].url == "https://example.com/le-marais"


def test_budget_estimator_within_and_over_budget() -> None:
    flight = FlightOption(
        airline="Test Air",
        flight_number="TA-1",
        origin="New York",
        origin_iata="JFK",
        destination="Paris",
        destination_iata="CDG",
        departure_time="2026-06-01 09:00",
        arrival_time="2026-06-01 16:00",
        duration="7h 00m",
        estimated_price=400.0,
        total_price_all_travelers=800.0,
        currency="USD",
    )
    hotel = HotelOption(
        name="Stay Paris",
        neighborhood="Center",
        price_per_night=120.0,
        total_estimated_cost=360.0,
        currency="USD",
        summary="Nice stay",
    )
    days = [
        ItineraryDay(day_number=1, date_label="Day 1", theme="Art", summary="Museums", estimated_day_cost=80.0),
        ItineraryDay(day_number=2, date_label="Day 2", theme="Cafes", summary="Food", estimated_day_cost=70.0),
    ]

    ok_budget = estimate_budget(_sample_intent(budget=3000.0), flight, hotel, days)
    assert ok_budget.within_budget is True
    assert ok_budget.status_label == "Within Budget"
    assert ok_budget.per_person_cost == pytest.approx(ok_budget.total_estimated_cost / 2, rel=1e-2)

    tight_budget = estimate_budget(_sample_intent(budget=500.0), flight, hotel, days)
    assert tight_budget.within_budget is False
    assert tight_budget.status_label == "Over Budget"

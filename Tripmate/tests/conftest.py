"""Shared pytest fixtures for TripMate AI tests."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


class FakeLLMClient:
    """Deterministic fake LangChain ChatModel returning valid JSON payloads."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def ainvoke(self, messages: list[Any]) -> Any:
        system = str(messages[0].content)
        user = str(messages[1].content)
        self.calls.append(system[:40])

        class _Resp:
            def __init__(self, content: str) -> None:
                self.content = content

        if "travel request parser" in system.lower():
            return _Resp(
                json.dumps(
                    {
                        "origin": "Mumbai",
                        "origin_iata": "BOM",
                        "destination": "Goa",
                        "destination_iata": "GOI",
                        "start_date": "2026-03-10",
                        "end_date": "2026-03-13",
                        "duration_days": 4,
                        "travelers": 2,
                        "budget": 45000,
                        "currency": "INR",
                        "preferences": ["beach", "seafood", "sunset"],
                        "cabin_class": "economy",
                        "accommodation_style": "boutique",
                        "is_follow_up": "previous_intent" in user and '"previous_intent": null' not in user,
                        "follow_up_instruction": None,
                        "notes": "Parsed by fake Groq client.",
                    }
                )
            )

        if "itinerary generation agent" in system.lower():
            return _Resp(
                json.dumps(
                    {
                        "days": [
                            {
                                "day_number": i,
                                "date_label": f"Day {i}",
                                "theme": f"Goa Coastal Highlights {i}",
                                "summary": f"Curated day {i} beach and seafood plan.",
                                "activities": [
                                    {
                                        "time_of_day": "Morning",
                                        "title": f"Beach Walk {i}",
                                        "description": "Morning stroll along the shoreline.",
                                        "location": "North Goa",
                                        "duration": "2 hours",
                                        "estimated_cost": 500,
                                        "tip": "Arrive before 8 AM.",
                                    },
                                    {
                                        "time_of_day": "Evening",
                                        "title": f"Seafood Dinner {i}",
                                        "description": "Fresh coastal grill by the sea.",
                                        "location": "Candolim",
                                        "duration": "2 hours",
                                        "estimated_cost": 1800,
                                        "tip": "Try local Goan curry.",
                                    },
                                ],
                                "estimated_day_cost": 2300,
                                "transport_tip": "Rent a scooter or use app cabs.",
                            }
                            for i in range(1, 5)
                        ]
                    }
                )
            )

        return _Resp(
            json.dumps(
                {
                    "executive_summary": "A balanced 4-day boutique beach and seafood getaway from Mumbai to Goa.",
                    "recommendations": ["Book morning IndiGo flights.", "Dine early for sunset views."],
                    "packing_tips": ["Reef-safe sunscreen", "Light cotton clothes"],
                    "local_tips": ["Rent scooters only with a valid license."],
                    "money_saving_tips": ["Eat lunch away from main beach shacks."],
                }
            )
        )


@pytest.fixture
def demo_settings() -> Settings:
    return Settings(
        app_env="test",
        groq_api_key=None,
        aviationstack_api_key=None,
        tavily_api_key=None,
        database_url=None,
        use_postgres_checkpointer=False,
        demo_mode_on_missing_keys=True,
    )


@pytest.fixture
def test_client(demo_settings: Settings) -> TestClient:
    app = create_app(settings_override=demo_settings)
    with TestClient(app) as client:
        yield client

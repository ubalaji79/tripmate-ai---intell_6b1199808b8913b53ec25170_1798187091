"""Input validation and NLP parsing unit tests."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from app.schemas import TravelRequest
from app.services.airports import heuristic_parse_intent, resolve_city_iata


def test_valid_travel_request_normalizes_fields() -> None:
    req = TravelRequest(
        query="   Plan a   4-day trip from Mumbai to Goa   ",
        currency="inr",
        preferences="beach, seafood,  sunset ",
        start_date=date(2026, 5, 1),
        end_date=date(2026, 5, 4),
    )
    assert req.query == "Plan a 4-day trip from Mumbai to Goa"
    assert req.currency == "INR"
    assert req.preferences == ["beach", "seafood", "sunset"]
    assert req.duration_days == 4


def test_short_query_rejected() -> None:
    with pytest.raises(ValidationError):
        TravelRequest(query="Goa")


def test_invalid_date_range_rejected() -> None:
    with pytest.raises(ValidationError, match="end_date cannot be earlier"):
        TravelRequest(
            query="Trip from Delhi to Jaipur for 3 days",
            start_date=date(2026, 6, 10),
            end_date=date(2026, 6, 5),
        )


def test_invalid_thread_id_rejected() -> None:
    with pytest.raises(ValidationError):
        TravelRequest(query="Trip to Paris for 4 days", thread_id="../bad id!")


def test_invalid_currency_rejected() -> None:
    with pytest.raises(ValidationError):
        TravelRequest(query="Trip to Paris for 4 days", currency="US")


def test_heuristic_parser_extracts_indian_budget_trip() -> None:
    req = TravelRequest(
        query="Plan a 5-day beach and seafood trip from Mumbai to Goa for 2 people under INR 45000."
    )
    intent = heuristic_parse_intent(req)
    assert intent.origin == "Mumbai"
    assert intent.origin_iata == "BOM"
    assert intent.destination == "Goa"
    assert intent.destination_iata == "GOI"
    assert intent.duration_days == 5
    assert intent.travelers == 2
    assert intent.currency == "INR"
    assert intent.budget == 45000.0
    assert "beach" in intent.preferences
    assert "seafood" in intent.preferences


def test_heuristic_parser_carryover_on_follow_up() -> None:
    first = heuristic_parse_intent(
        TravelRequest(query="Plan a 4-day trip from Mumbai to Goa for 2 people under INR 40000")
    )
    second = heuristic_parse_intent(
        TravelRequest(query="Swap day 3 for water sports and make it cheaper budget stay"),
        previous_intent=first,
    )
    assert second.origin == "Mumbai"
    assert second.destination == "Goa"
    assert second.duration_days == 4
    assert second.accommodation_style == "budget"
    assert second.is_follow_up is True


def test_resolve_city_iata_known_and_custom() -> None:
    assert resolve_city_iata("Tokyo") == ("Tokyo", "HND")
    assert resolve_city_iata("Bengaluru") == ("Bengaluru", "BLR")
    name, code = resolve_city_iata("Savannah")
    assert name == "Savannah"
    assert len(code) == 3


def test_heuristic_parser_handles_for_x_to_y_and_indian_towns() -> None:
    req = TravelRequest(query="plan a 2 days trip for torangallu to tirupathi")
    intent = heuristic_parse_intent(req)
    assert intent.origin == "Toranagallu"
    assert intent.origin_iata == "VDY"
    assert intent.destination == "Tirupati"
    assert intent.destination_iata == "TIR"
    assert intent.duration_days == 2
    assert intent.currency == "INR"


def test_heuristic_parser_maps_indian_states_to_hub_airports() -> None:
    req = TravelRequest(query="Plan a 2 days trip from Karnataka to Jammu Kashmir")
    intent = heuristic_parse_intent(req)
    assert intent.origin_iata == "BLR"
    assert intent.destination_iata == "SXR"
    assert intent.currency == "INR"

"""Integration tests for FastAPI REST endpoints, Jinja2 UI, and CLI."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.cli import build_parser, _render_plan
from app.schemas import TravelPlanResponse


def test_index_serves_html(test_client: TestClient) -> None:
    res = test_client.get("/")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "TripMate AI" in res.text
    assert "Flight Research Agent" in res.text


def test_health_endpoint(test_client: TestClient) -> None:
    res = test_client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["checkpoint_backend"] == "memory"
    assert len(data["services"]) == 4


def test_agents_endpoint(test_client: TestClient) -> None:
    res = test_client.get("/api/agents")
    assert res.status_code == 200
    agents = res.json()
    assert len(agents) == 4
    assert {a["id"] for a in agents} == {
        "flight_agent",
        "hotel_agent",
        "itinerary_agent",
        "final_response_agent",
    }


def test_plan_validation_error_returns_structured_422(test_client: TestClient) -> None:
    res = test_client.post("/api/plan", json={"query": "Hi"})
    assert res.status_code == 422
    body = res.json()
    assert body["error"] == "Validation Error"
    assert body["status_code"] == 422


def test_end_to_end_plan_and_session_lifecycle(test_client: TestClient) -> None:
    # 1. Create initial plan
    res = test_client.post(
        "/api/plan",
        json={
            "query": "Plan a 4-day beach and seafood trip from Mumbai to Goa for 2 people under INR 45000.",
            "thread_id": "test-trip-101",
        },
    )
    assert res.status_code == 200
    plan = res.json()
    assert plan["thread_id"] == "test-trip-101"
    assert plan["revision"] == 1
    assert len(plan["itinerary"]) == 4

    # 2. Verify CLI renderer works on real API payload
    rendered = _render_plan(TravelPlanResponse.model_validate(plan))
    assert "TRIPMATE AI TRAVEL PLAN" in rendered
    assert "GOI" in rendered

    # 3. Continue same thread
    res2 = test_client.post(
        "/api/plan",
        json={
            "query": "Swap day 3 for water sports and use a budget hotel.",
            "thread_id": "test-trip-101",
        },
    )
    assert res2.status_code == 200
    plan2 = res2.json()
    assert plan2["revision"] == 2
    assert plan2["intent"]["accommodation_style"] == "budget"

    # 4. List & retrieve session
    list_res = test_client.get("/api/sessions")
    assert list_res.status_code == 200
    assert any(s["thread_id"] == "test-trip-101" for s in list_res.json())

    detail_res = test_client.get("/api/sessions/test-trip-101")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["revisions"] == 2
    assert len(detail["messages"]) == 4

    # 5. Delete session & verify 404
    del_res = test_client.delete("/api/sessions/test-trip-101")
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True

    missing = test_client.get("/api/sessions/test-trip-101")
    assert missing.status_code == 404


def test_cli_argument_parser() -> None:
    parser = build_parser()
    args = parser.parse_args(["Trip to Goa", "--days", "5", "--travelers", "2", "--currency", "INR", "--json"])
    assert args.query == "Trip to Goa"
    assert args.days == 5
    assert args.travelers == 2
    assert args.currency == "INR"
    assert args.json is True

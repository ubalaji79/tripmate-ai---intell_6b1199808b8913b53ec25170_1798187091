"""Pydantic v2 request, domain, workflow, and API response schemas."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

SUPPORTED_CURRENCIES = {"USD", "INR", "EUR", "GBP", "JPY", "AED", "SGD", "THB", "CAD", "AUD"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class TravelRequest(BaseModel):
    """Natural-language travel request with optional structured overrides."""

    query: str = Field(
        ...,
        min_length=5,
        max_length=1500,
        description="Natural-language description of the desired trip or follow-up adjustment.",
        examples=[
            "Plan a 5-day beach and food trip from Mumbai to Goa for 2 people under INR 45000."
        ],
    )
    thread_id: Optional[str] = Field(
        default=None,
        max_length=80,
        pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$",
        description="Optional session identifier to continue an existing travel planning thread.",
    )
    origin: Optional[str] = Field(default=None, max_length=80)
    destination: Optional[str] = Field(default=None, max_length=80)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    duration_days: Optional[int] = Field(default=None, ge=1, le=21)
    travelers: Optional[int] = Field(default=None, ge=1, le=12)
    budget: Optional[float] = Field(default=None, gt=0, le=10_000_000)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    preferences: list[str] = Field(default_factory=list, max_length=12)
    cabin_class: Literal["economy", "premium_economy", "business", "first"] = "economy"
    accommodation_style: Optional[Literal["budget", "mid-range", "boutique", "luxury"]] = None

    @field_validator("query", "origin", "destination", mode="before")
    @classmethod
    def clean_text(cls, value: Optional[str]) -> Optional[str]:
        if isinstance(value, str):
            cleaned = " ".join(value.split())
            return cleaned or None
        return value

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: Optional[str]) -> Optional[str]:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        code = value.strip().upper()
        if len(code) != 3 or not code.isalpha():
            raise ValueError("Currency must be a 3-letter ISO code (e.g. USD, INR, EUR).")
        return code

    @field_validator("preferences", mode="before")
    @classmethod
    def clean_preferences(cls, value: object) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()][:12]
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()][:12]
        return []

    @model_validator(mode="after")
    def validate_dates(self) -> "TravelRequest":
        if self.start_date and self.end_date:
            if self.end_date < self.start_date:
                raise ValueError("end_date cannot be earlier than start_date.")
            computed_days = (self.end_date - self.start_date).days + 1
            if computed_days > 21:
                raise ValueError("Trip duration cannot exceed 21 days.")
            self.duration_days = computed_days
        return self


class ParsedIntent(BaseModel):
    """Structured travel intent extracted from natural language and overrides."""

    origin: str = "New York"
    origin_iata: str = "JFK"
    destination: str = "Paris"
    destination_iata: str = "CDG"
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    duration_days: int = Field(default=4, ge=1, le=21)
    travelers: int = Field(default=2, ge=1, le=12)
    budget: Optional[float] = None
    currency: str = "INR"
    preferences: list[str] = Field(default_factory=list)
    cabin_class: Literal["economy", "premium_economy", "business", "first"] = "economy"
    accommodation_style: Literal["budget", "mid-range", "boutique", "luxury"] = "mid-range"
    is_follow_up: bool = False
    follow_up_instruction: Optional[str] = None
    parser_source: Literal["groq", "heuristic"] = "heuristic"
    notes: Optional[str] = None


class FlightOption(BaseModel):
    """Normalized flight option returned by the Flight Research Agent."""

    airline: str
    flight_number: str
    origin: str
    origin_iata: str
    destination: str
    destination_iata: str
    departure_time: str
    arrival_time: str
    duration: str
    stops: int = 0
    cabin_class: str = "economy"
    status: str = "scheduled"
    estimated_price: float = Field(ge=0, description="Estimated round-trip fare per traveler.")
    total_price_all_travelers: float = Field(ge=0, description="Estimated round-trip fare for all travelers.")
    currency: str = "INR"
    source: Literal["aviationstack", "fallback"] = "fallback"
    booking_tip: Optional[str] = None


class HotelOption(BaseModel):
    """Normalized accommodation option returned by the Hotel Research Agent."""

    name: str
    neighborhood: str
    style: str = "mid-range"
    rating: float = Field(default=4.2, ge=1.0, le=5.0)
    price_per_night: float = Field(ge=0)
    total_estimated_cost: float = Field(ge=0)
    currency: str = "INR"
    amenities: list[str] = Field(default_factory=list)
    summary: str
    url: Optional[str] = None
    source: Literal["tavily", "fallback"] = "fallback"


class ActivityItem(BaseModel):
    """Single activity or meal slot within an itinerary day."""

    time_of_day: str
    title: str
    description: str
    location: str
    duration: str = "2 hours"
    estimated_cost: float = Field(default=0.0, ge=0)
    tip: Optional[str] = None


class ItineraryDay(BaseModel):
    """Structured day-by-day itinerary plan."""

    day_number: int = Field(ge=1)
    date_label: str
    theme: str
    summary: str
    activities: list[ActivityItem] = Field(default_factory=list)
    estimated_day_cost: float = Field(default=0.0, ge=0)
    transport_tip: str = "Use metro/public transit or pre-booked cabs for predictable fares."


class BudgetBreakdown(BaseModel):
    """Deterministic trip expense estimation and budget variance summary."""

    currency: str
    target_budget: Optional[float] = None
    flights_cost: float = Field(ge=0)
    accommodation_cost: float = Field(ge=0)
    food_cost: float = Field(ge=0)
    activities_cost: float = Field(ge=0)
    local_transport_cost: float = Field(ge=0)
    contingency_cost: float = Field(ge=0)
    total_estimated_cost: float = Field(ge=0)
    per_person_cost: float = Field(ge=0)
    difference_from_budget: Optional[float] = None
    within_budget: Optional[bool] = None
    status_label: str = "Estimated"
    notes: list[str] = Field(default_factory=list)


class AgentExecutionTrace(BaseModel):
    """Telemetry entry for each agent node run in the LangGraph workflow."""

    agent: str
    role: str
    status: Literal["completed", "fallback", "error", "skipped"]
    data_source: str
    duration_ms: float = Field(ge=0)
    summary: str


class TravelPlanResponse(BaseModel):
    """Complete structured travel plan returned to API, web UI, and CLI."""

    thread_id: str
    checkpoint_backend: str
    revision: int = Field(default=1, ge=1)
    query: str
    intent: ParsedIntent
    executive_summary: str
    flights: list[FlightOption] = Field(default_factory=list)
    selected_flight: Optional[FlightOption] = None
    hotels: list[HotelOption] = Field(default_factory=list)
    selected_hotel: Optional[HotelOption] = None
    itinerary: list[ItineraryDay] = Field(default_factory=list)
    budget: BudgetBreakdown
    recommendations: list[str] = Field(default_factory=list)
    packing_tips: list[str] = Field(default_factory=list)
    local_tips: list[str] = Field(default_factory=list)
    money_saving_tips: list[str] = Field(default_factory=list)
    agent_traces: list[AgentExecutionTrace] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    llm_mode: Literal["groq", "fallback"] = "fallback"
    generated_at: str = Field(default_factory=utc_now_iso)


class SessionMessage(BaseModel):
    """Compact conversation turn stored in a session history."""

    role: Literal["user", "assistant"]
    content: str
    revision: int = 1
    timestamp: str = Field(default_factory=utc_now_iso)


class SessionSummary(BaseModel):
    """Summary row for listing saved travel planning sessions."""

    thread_id: str
    title: str
    origin: str
    destination: str
    duration_days: int
    travelers: int
    total_estimated_cost: float
    currency: str
    revisions: int
    updated_at: str


class SessionDetail(BaseModel):
    """Full persisted travel session including latest plan and history."""

    thread_id: str
    checkpoint_backend: str
    title: str
    messages: list[SessionMessage] = Field(default_factory=list)
    latest_plan: Optional[TravelPlanResponse] = None
    revisions: int = 0
    created_at: str
    updated_at: str


class ServiceStatus(BaseModel):
    """Status of an individual integration/dependency."""

    name: str
    configured: bool
    mode: str
    healthy: bool
    detail: str


class HealthResponse(BaseModel):
    """System health check payload."""

    status: Literal["ok", "degraded"]
    app_name: str
    version: str
    environment: str
    timestamp: str = Field(default_factory=utc_now_iso)
    checkpoint_backend: str
    services: list[ServiceStatus]


class AgentInfo(BaseModel):
    """Descriptor for a specialized agent in the TripMate AI workflow."""

    id: str
    name: str
    role: str
    tools: list[str]
    inputs: list[str]
    outputs: list[str]


class ErrorResponse(BaseModel):
    """Standardized API error payload."""

    error: str
    detail: str
    status_code: int
    timestamp: str = Field(default_factory=utc_now_iso)

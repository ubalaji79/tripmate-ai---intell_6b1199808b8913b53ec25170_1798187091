"""AviationStack API client for flight research with resilient fallback."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

import httpx

from app.config import Settings
from app.schemas import FlightOption, ParsedIntent
from app.services.airports import from_usd, is_indian_domestic

logger = logging.getLogger(__name__)

CABIN_MULTIPLIER = {
    "economy": 1.0,
    "premium_economy": 1.45,
    "business": 2.6,
    "first": 4.2,
}


def _estimate_roundtrip_fare_usd(origin_iata: str, dest_iata: str, cabin_class: str, variant_offset: float = 0.0) -> float:
    """Produce a sensible baseline round-trip fare estimate per traveler in USD."""
    if origin_iata.upper() == dest_iata.upper():
        base_usd = 110.0
    elif is_indian_domestic(origin_iata, dest_iata):
        base_usd = 92.0
    else:
        base_usd = 460.0
    multiplier = CABIN_MULTIPLIER.get(cabin_class, 1.0)
    return max(55.0, (base_usd + variant_offset) * multiplier)


def _format_iso_time(raw: Optional[str], fallback: str) -> str:
    if not raw:
        return fallback
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return raw


def _compute_duration(dep_raw: Optional[str], arr_raw: Optional[str], fallback: str) -> str:
    if not dep_raw or not arr_raw:
        return fallback
    try:
        dep_dt = datetime.fromisoformat(dep_raw.replace("Z", "+00:00"))
        arr_dt = datetime.fromisoformat(arr_raw.replace("Z", "+00:00"))
        minutes = int((arr_dt - dep_dt).total_seconds() // 60)
        if minutes <= 0:
            return fallback
        return f"{minutes // 60}h {minutes % 60:02d}m"
    except ValueError:
        return fallback


def _build_fallback_flights(intent: ParsedIntent) -> list[FlightOption]:
    """Generate clearly labeled fallback flight options when AviationStack is unavailable."""
    domestic = is_indian_domestic(intent.origin_iata, intent.destination_iata)
    if domestic:
        templates = [
            ("IndiGo", "6E-512", "07:15", "08:40", "1h 25m", 0, -10.0, "Lowest non-stop morning fare."),
            ("Air India", "AI-663", "11:30", "13:00", "1h 30m", 0, 12.0, "Includes standard cabin and check-in baggage."),
            ("Akasa Air", "QP-1305", "16:20", "17:50", "1h 30m", 0, 4.0, "Reliable afternoon departure for easy hotel check-in."),
        ]
    else:
        templates = [
            ("SkyLink Express", "SL-204", "08:45", "14:20", "5h 35m", 0, -35.0, "Best value direct option for maximizing day one."),
            ("Global Airways", "GA-718", "13:10", "19:05", "5h 55m", 0, 45.0, "Flexible change policy and full meal service."),
            ("Meridian Air", "MA-412", "21:30", "04:40+1", "7h 10m", 1, -75.0, "Budget-friendly overnight flight with one short layover."),
        ]

    date_prefix = intent.start_date or "2026-02-15"
    options: list[FlightOption] = []
    for airline, flight_no, dep_t, arr_t, dur, stops, offset, tip in templates:
        per_person_usd = _estimate_roundtrip_fare_usd(
            intent.origin_iata, intent.destination_iata, intent.cabin_class, offset
        )
        per_person = from_usd(per_person_usd, intent.currency)
        options.append(
            FlightOption(
                airline=airline,
                flight_number=flight_no,
                origin=intent.origin,
                origin_iata=intent.origin_iata,
                destination=intent.destination,
                destination_iata=intent.destination_iata,
                departure_time=f"{date_prefix} {dep_t}",
                arrival_time=f"{date_prefix} {arr_t}",
                duration=dur,
                stops=stops,
                cabin_class=intent.cabin_class,
                status="scheduled (sample)",
                estimated_price=per_person,
                total_price_all_travelers=round(per_person * intent.travelers, 2),
                currency=intent.currency,
                source="fallback",
                booking_tip=tip,
            )
        )
    return options


class AviationStackService:
    """Client for querying AviationStack flight schedules."""

    def __init__(self, settings: Settings, http_client: Optional[httpx.AsyncClient] = None) -> None:
        self.settings = settings
        self._http_client = http_client

    async def search_flights(self, intent: ParsedIntent) -> tuple[list[FlightOption], str, Optional[str]]:
        """Return (flights, data_source, warning_message)."""
        if not self.settings.has_aviationstack:
            if not self.settings.demo_mode_on_missing_keys:
                raise RuntimeError("AVIATIONSTACK_API_KEY is required when DEMO_MODE_ON_MISSING_KEYS=false.")
            return (
                _build_fallback_flights(intent),
                "fallback",
                "AviationStack API key not configured; showing estimated sample flight options.",
            )

        params = {
            "access_key": self.settings.aviationstack_api_key,
            "dep_iata": intent.origin_iata,
            "arr_iata": intent.destination_iata,
            "limit": 6,
        }
        url = f"{self.settings.aviationstack_base_url}/flights"

        try:
            if self._http_client is not None:
                response = await self._http_client.get(url, params=params, timeout=self.settings.request_timeout_seconds)
            else:
                async with httpx.AsyncClient(timeout=self.settings.request_timeout_seconds) as client:
                    response = await client.get(url, params=params)

            response.raise_for_status()
            payload = response.json()

            if isinstance(payload, dict) and payload.get("error"):
                api_err = payload["error"].get("message", "Unknown AviationStack API error")
                raise ValueError(api_err)

            rows = payload.get("data", []) if isinstance(payload, dict) else []
            flights: list[FlightOption] = []
            for idx, item in enumerate(rows[:4]):
                airline_info = item.get("airline") or {}
                flight_info = item.get("flight") or {}
                dep_info = item.get("departure") or {}
                arr_info = item.get("arrival") or {}

                dep_sched = dep_info.get("scheduled")
                arr_sched = arr_info.get("scheduled")
                per_person_usd = _estimate_roundtrip_fare_usd(
                    intent.origin_iata,
                    intent.destination_iata,
                    intent.cabin_class,
                    variant_offset=(idx - 1) * 18.0,
                )
                per_person = from_usd(per_person_usd, intent.currency)

                flights.append(
                    FlightOption(
                        airline=airline_info.get("name") or "Scheduled Carrier",
                        flight_number=flight_info.get("iata") or flight_info.get("icao") or f"FL-{100 + idx}",
                        origin=dep_info.get("airport") or intent.origin,
                        origin_iata=(dep_info.get("iata") or intent.origin_iata).upper(),
                        destination=arr_info.get("airport") or intent.destination,
                        destination_iata=(arr_info.get("iata") or intent.destination_iata).upper(),
                        departure_time=_format_iso_time(dep_sched, f"{intent.start_date or 'TBD'} 09:00"),
                        arrival_time=_format_iso_time(arr_sched, f"{intent.start_date or 'TBD'} 12:30"),
                        duration=_compute_duration(dep_sched, arr_sched, "3h 30m"),
                        stops=0,
                        cabin_class=intent.cabin_class,
                        status=item.get("flight_status") or "scheduled",
                        estimated_price=per_person,
                        total_price_all_travelers=round(per_person * intent.travelers, 2),
                        currency=intent.currency,
                        source="aviationstack",
                        booking_tip="Schedule retrieved live from AviationStack; fares are estimated baseline round-trip prices.",
                    )
                )

            if not flights:
                return (
                    _build_fallback_flights(intent),
                    "fallback",
                    f"No live flights returned by AviationStack for {intent.origin_iata}->{intent.destination_iata}; showing fallback estimates.",
                )

            return flights, "aviationstack", None

        except Exception as exc:
            logger.warning("AviationStack lookup failed (%s -> %s): %s", intent.origin_iata, intent.destination_iata, exc)
            return (
                _build_fallback_flights(intent),
                "fallback",
                f"AviationStack request failed ({exc}); showing fallback flight estimates.",
            )

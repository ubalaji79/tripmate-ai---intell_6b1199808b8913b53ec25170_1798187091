"""Specialized LangGraph agent nodes for TripMate AI.

Agents:
  0. Intent Parser Node       - Normalizes NL query + prior checkpoint state.
  1. Flight Research Agent    - Queries AviationStack API & selects best option.
  2. Hotel Research Agent     - Queries Tavily API & selects best accommodation.
  3. Itinerary Agent          - Generates day-by-day itinerary via Groq LLM (or smart fallback).
  4. Final Response Agent     - Computes budget breakdown & synthesizes final recommendations.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import date, timedelta
from typing import Any

from app.agents.prompts import (
    FINAL_RESPONSE_SYSTEM_PROMPT,
    INTENT_PARSER_SYSTEM_PROMPT,
    ITINERARY_SYSTEM_PROMPT,
)
from app.agents.state import TravelWorkflowState
from app.config import Settings
from app.schemas import (
    ActivityItem,
    AgentExecutionTrace,
    FlightOption,
    HotelOption,
    ItineraryDay,
    ParsedIntent,
    TravelPlanResponse,
    TravelRequest,
    utc_now_iso,
)
from app.services.airports import (
    format_currency,
    from_usd,
    heuristic_parse_intent,
    is_indian_domestic,
    resolve_city_iata,
)
from app.services.aviationstack import AviationStackService
from app.services.budget import estimate_budget
from app.services.llm import GroqLLMService
from app.services.tavily_service import TavilyHotelService

logger = logging.getLogger(__name__)


def _trace(
    agent: str,
    role: str,
    status: str,
    data_source: str,
    start_perf: float,
    summary: str,
) -> dict[str, Any]:
    elapsed_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
    return AgentExecutionTrace(
        agent=agent,
        role=role,
        status=status,  # type: ignore[arg-type]
        data_source=data_source,
        duration_ms=elapsed_ms,
        summary=summary,
    ).model_dump()


def _day_date_label(start_date_str: str | None, day_number: int) -> str:
    if start_date_str:
        try:
            dt = date.fromisoformat(start_date_str) + timedelta(days=day_number - 1)
            return f"Day {day_number} · {dt.strftime('%b %d, %Y')}"
        except ValueError:
            pass
    return f"Day {day_number}"


def _build_fallback_itinerary(intent: ParsedIntent, selected_hotel: HotelOption | None) -> list[ItineraryDay]:
    """Generate a structured, preference-aware fallback itinerary when Groq LLM is unavailable."""
    dest = intent.destination
    prefs = [p.lower() for p in intent.preferences] or ["sightseeing", "local food", "culture"]
    hotel_area = selected_hotel.neighborhood if selected_hotel else f"Central {dest}"
    currency = intent.currency
    travelers = intent.travelers

    has_beach = any(k in " ".join(prefs) for k in ("beach", "water", "coast", "island"))
    has_food = any(k in " ".join(prefs) for k in ("food", "seafood", "culinary", "cafe", "dining"))
    has_nature = any(k in " ".join(prefs) for k in ("nature", "hike", "hiking", "trek", "wildlife", "adventure"))
    has_culture = any(k in " ".join(prefs) for k in ("culture", "history", "heritage", "museum", "art", "temple"))

    day_templates = [
        (
            f"Arrival & First Taste of {dest}",
            f"Settle in around {hotel_area}, take a relaxed orientation walk, and enjoy classic local flavors.",
            [
                ("Morning", f"Arrive & Check-in at {hotel_area}", f"Drop bags, freshen up, and grab a quick orientation map from reception.", hotel_area, "2 hours", 0.0, "Ask for early bag drop if your flight lands before check-in."),
                ("Afternoon", f"Historic Walk Through {dest}", f"Explore iconic landmarks, bustling lanes, and waterfront viewpoints near central {dest}.", f"Central {dest}", "3 hours", 14.0, "Wear comfortable walking shoes and carry water."),
                ("Evening", f"Welcome {'Seafood ' if has_food and has_beach else ''}Dinner", f"Unwind with regional specialties at a well-reviewed local spot.", f"Old Quarter, {dest}", "2 hours", 26.0, "Reserve ahead on weekends for prime seating."),
            ],
        ),
        (
            f"{'Coastal Leisure & Water Experiences' if has_beach else 'Signature Landmarks & Culture'}",
            f"Spend your full day discovering what makes {dest} famous, tailored around {', '.join(prefs[:2])}.",
            [
                ("Morning", f"{'Morning Beachfront Walk & Swim' if has_beach else f'{dest} Iconic Heritage District'}", f"Start early to beat crowds and enjoy softer light for photos.", f"{'Coastline' if has_beach else 'Heritage Zone'}, {dest}", "3 hours", 12.0, "Arrive before 9:00 AM for quieter viewpoints."),
                ("Afternoon", f"{'Optional Water Sports / Boat Cruise' if has_beach else 'Curated Museum & Artisan Quarter'}", f"Dive deeper into local life with a guided experience matching your interests.", f"{dest} Waterfront", "3 hours", 28.0 if has_beach else 18.0, "Confirm safety inclusions and operator reviews before booking."),
                ("Evening", f"{'Sunset Promenade & Night Market' if has_beach else 'Scenic Viewpoint & Street Food Tour'}", f"Watch golden hour and sample favorite snacks and desserts.", f"{dest} Promenade", "2.5 hours", 20.0, "Keep small bills handy for street stalls and local crafts."),
            ],
        ),
        (
            f"{'Hidden Gems & Nature Escape' if has_nature else 'Local Markets, Flavors & Craft'}",
            f"Balance marquee sights with slower neighborhoods, local artisans, and authentic dining.",
            [
                ("Morning", f"{'Scenic Trail & Panoramic Lookout' if has_nature else 'Artisan Markets & Coffee Stop'}", f"Experience a calmer side of {dest} alongside locals.", f"Outer {dest}", "3 hours", 16.0, "Book transport early if heading slightly outside downtown."),
                ("Afternoon", f"Food Tasting & Neighborhood Discovery", f"Explore independent cafes, heritage architecture, and specialty shops.", f"Arts District, {dest}", "3 hours", 22.0, "Look for lunch menus packed with locals for top value."),
                ("Evening", f"Relaxed Evening & Cultural Show", f"Enjoy live music, a sunset terrace, or a leisurely final big night out.", hotel_area, "2 hours", 24.0, "Check return transit timings before leaving late."),
            ],
        ),
        (
            f"Final Highlights & Departure from {dest}",
            f"Pick up keepsakes, revisit a favorite corner, and transfer comfortably to {intent.destination_iata}.",
            [
                ("Morning", f"{'Local Temple / Cultural Stop' if has_culture else 'Relaxed Breakfast & Souvenir Stroll'}", f"Collect regional treats or handmade souvenirs before packing up.", hotel_area, "2 hours", 10.0, "Check airline baggage limits for liquids and fragile goods."),
                ("Afternoon", f"Final Lunch & Airport Transfer", f"Enjoy one last local meal and leave generous buffer to reach {intent.destination_iata}.", f"En route to {intent.destination_iata}", "2.5 hours", 18.0, "Leave 2.5–3 hours before international flights."),
            ],
        ),
    ]

    days: list[ItineraryDay] = []
    ppp_factor = 0.32 if is_indian_domestic(intent.origin_iata, intent.destination_iata) else 1.0
    for day_num in range(1, intent.duration_days + 1):
        if day_num == 1:
            tpl = day_templates[0]
        elif day_num == intent.duration_days and intent.duration_days > 1:
            tpl = day_templates[3]
        else:
            tpl = day_templates[1 + ((day_num - 2) % 2)]

        theme, summary, raw_acts = tpl
        activities: list[ActivityItem] = []
        total_day_cost = 0.0
        for tod, title, desc, loc, dur, usd_pp, tip in raw_acts:
            # Exclude dining-only slots from activity cost since Food & Dining is budgeted separately
            is_meal_only = any(w in title.lower() for w in ("dinner", "lunch", "breakfast"))
            cost = 0.0 if (usd_pp <= 0 or is_meal_only) else from_usd(usd_pp * travelers * ppp_factor, currency)
            total_day_cost += cost
            activities.append(
                ActivityItem(
                    time_of_day=tod,
                    title=title,
                    description=desc,
                    location=loc,
                    duration=dur,
                    estimated_cost=round(cost, 2),
                    tip=tip,
                )
            )
        if intent.follow_up_instruction and day_num == min(3, intent.duration_days):
            summary = f"{summary} (Adjusted for request: {intent.follow_up_instruction})"

        days.append(
            ItineraryDay(
                day_number=day_num,
                date_label=_day_date_label(intent.start_date, day_num),
                theme=theme,
                summary=summary,
                activities=activities,
                estimated_day_cost=round(total_day_cost, 2),
                transport_tip="Use ride-hailing apps or metro day passes; group nearby stops to minimize transit time.",
            )
        )
    return days


class WorkflowNodes:
    """Container holding dependency-injected services for all LangGraph nodes."""

    def __init__(
        self,
        settings: Settings,
        llm_service: GroqLLMService,
        flight_service: AviationStackService,
        hotel_service: TavilyHotelService,
    ) -> None:
        self.settings = settings
        self.llm = llm_service
        self.flights = flight_service
        self.hotels = hotel_service

    async def parse_intent_node(self, state: TravelWorkflowState) -> dict[str, Any]:
        """Node 0: Parse natural-language request and merge with checkpointed session context."""
        t0 = time.perf_counter()
        request = TravelRequest.model_validate(state["request"])
        prev_intent_raw = state.get("intent")
        prev_intent = ParsedIntent.model_validate(prev_intent_raw) if prev_intent_raw else None
        warnings: list[str] = []
        revision = int(state.get("revision") or 0) + 1

        # Always compute reliable heuristic baseline first
        intent = heuristic_parse_intent(
            request=request,
            default_currency=self.settings.default_currency,
            previous_intent=prev_intent,
        )

        # Enhance with Groq LLM when configured
        if self.llm.is_available:
            user_prompt = json.dumps(
                {
                    "user_request": request.query,
                    "explicit_overrides": request.model_dump(mode="json", exclude_none=True),
                    "previous_intent": prev_intent.model_dump() if prev_intent else None,
                    "default_currency": self.settings.default_currency,
                    "today": date.today().isoformat(),
                },
                indent=2,
            )
            parsed, err = await self.llm.generate_json(INTENT_PARSER_SYSTEM_PROMPT, user_prompt)
            if parsed:
                try:
                    orig_name, orig_iata = resolve_city_iata(
                        request.origin or parsed.get("origin") or intent.origin,
                        intent.origin,
                        intent.origin_iata,
                    )
                    dest_name, dest_iata = resolve_city_iata(
                        request.destination or parsed.get("destination") or intent.destination,
                        intent.destination,
                        intent.destination_iata,
                    )
                    duration = request.duration_days or int(parsed.get("duration_days") or intent.duration_days)
                    travelers = request.travelers or int(parsed.get("travelers") or intent.travelers)
                    budget = request.budget if request.budget is not None else (
                        float(parsed["budget"]) if parsed.get("budget") is not None else intent.budget
                    )
                    currency = (request.currency or parsed.get("currency") or intent.currency).upper()
                    if len(currency) != 3 or not currency.isalpha():
                        currency = intent.currency
                    llm_prefs = [str(p).strip() for p in (parsed.get("preferences") or []) if str(p).strip()]
                    prefs = list(dict.fromkeys([*request.preferences, *llm_prefs]))[:10] or intent.preferences
                    style = request.accommodation_style or parsed.get("accommodation_style") or intent.accommodation_style
                    if style not in {"budget", "mid-range", "boutique", "luxury"}:
                        style = intent.accommodation_style
                    cabin = request.cabin_class or parsed.get("cabin_class") or intent.cabin_class
                    if cabin not in {"economy", "premium_economy", "business", "first"}:
                        cabin = intent.cabin_class

                    intent = ParsedIntent(
                        origin=orig_name,
                        origin_iata=orig_iata,
                        destination=dest_name,
                        destination_iata=dest_iata,
                        start_date=(request.start_date.isoformat() if request.start_date else parsed.get("start_date")) or intent.start_date,
                        end_date=(request.end_date.isoformat() if request.end_date else parsed.get("end_date")) or intent.end_date,
                        duration_days=max(1, min(21, duration)),
                        travelers=max(1, min(12, travelers)),
                        budget=budget,
                        currency=currency,
                        preferences=prefs,
                        cabin_class=cabin,  # type: ignore[arg-type]
                        accommodation_style=style,  # type: ignore[arg-type]
                        is_follow_up=bool(parsed.get("is_follow_up", intent.is_follow_up)) and bool(prev_intent),
                        follow_up_instruction=parsed.get("follow_up_instruction") or intent.follow_up_instruction,
                        parser_source="groq",
                        notes=parsed.get("notes") or "Parsed via Groq LLM.",
                    )
                except Exception as exc:
                    warnings.append(f"LLM intent normalization fell back to heuristic parser ({exc}).")
            elif err:
                warnings.append(f"Groq intent parsing unavailable ({err}); used built-in NLP parser.")

        messages = list(state.get("messages") or [])
        messages.append(
            {
                "role": "user",
                "content": request.query,
                "revision": revision,
                "timestamp": utc_now_iso(),
            }
        )

        trace = _trace(
            agent="intent_parser",
            role="Natural-Language Request Parser",
            status="completed" if intent.parser_source == "groq" else "fallback",
            data_source=intent.parser_source,
            start_perf=t0,
            summary=(
                f"{intent.origin} ({intent.origin_iata}) → {intent.destination} ({intent.destination_iata}), "
                f"{intent.duration_days}d, {intent.travelers} traveler(s), style={intent.accommodation_style}."
            ),
        )

        return {
            "revision": revision,
            "intent": intent.model_dump(),
            "messages": messages,
            "agent_traces": [trace],
            "warnings": warnings,
            "llm_mode": "groq" if intent.parser_source == "groq" else "fallback",
        }

    async def flight_research_node(self, state: TravelWorkflowState) -> dict[str, Any]:
        """Agent 1: Retrieve flight options via AviationStack and choose the best-value flight."""
        t0 = time.perf_counter()
        intent = ParsedIntent.model_validate(state["intent"])
        warnings = list(state.get("warnings") or [])
        traces = list(state.get("agent_traces") or [])

        flights, source, warning = await self.flights.search_flights(intent)
        if warning:
            warnings.append(warning)

        selected = min(flights, key=lambda f: f.total_price_all_travelers) if flights else None
        status = "completed" if source == "aviationstack" else "fallback"
        summary = (
            f"Found {len(flights)} flight option(s); best pick: "
            f"{selected.airline} {selected.flight_number} "
            f"({format_currency(selected.total_price_all_travelers, intent.currency)} total)."
            if selected
            else "No flights found."
        )
        traces.append(
            _trace(
                agent="flight_agent",
                role="Flight Research Agent",
                status=status,
                data_source=source,
                start_perf=t0,
                summary=summary,
            )
        )

        return {
            "flights": [f.model_dump() for f in flights],
            "selected_flight": selected.model_dump() if selected else None,
            "agent_traces": traces,
            "warnings": warnings,
        }

    async def hotel_research_node(self, state: TravelWorkflowState) -> dict[str, Any]:
        """Agent 2: Research accommodation options via Tavily and choose the best match."""
        t0 = time.perf_counter()
        intent = ParsedIntent.model_validate(state["intent"])
        warnings = list(state.get("warnings") or [])
        traces = list(state.get("agent_traces") or [])

        hotels, source, warning = await self.hotels.search_hotels(intent)
        if warning:
            warnings.append(warning)

        if hotels:
            if intent.accommodation_style == "budget":
                selected = min(hotels, key=lambda h: h.price_per_night)
            elif intent.budget is not None:
                # Prefer highest-rated option whose stay fits within ~38% of the total budget
                affordable = [h for h in hotels if h.total_estimated_cost <= intent.budget * 0.38]
                pool = affordable if affordable else hotels
                selected = (
                    max(pool, key=lambda h: (h.rating, -h.price_per_night))
                    if affordable
                    else min(pool, key=lambda h: h.price_per_night)
                )
            else:
                selected = max(hotels, key=lambda h: (h.rating, -h.price_per_night))
        else:
            selected = None

        status = "completed" if source == "tavily" else "fallback"
        summary = (
            f"Found {len(hotels)} hotel option(s); top pick: "
            f"{selected.name} ({format_currency(selected.price_per_night, intent.currency)}/night)."
            if selected
            else "No hotels found."
        )
        traces.append(
            _trace(
                agent="hotel_agent",
                role="Hotel Research Agent",
                status=status,
                data_source=source,
                start_perf=t0,
                summary=summary,
            )
        )

        return {
            "hotels": [h.model_dump() for h in hotels],
            "selected_hotel": selected.model_dump() if selected else None,
            "agent_traces": traces,
            "warnings": warnings,
        }

    async def itinerary_generation_node(self, state: TravelWorkflowState) -> dict[str, Any]:
        """Agent 3: Build a personalized day-by-day itinerary via Groq LLM or smart fallback."""
        t0 = time.perf_counter()
        intent = ParsedIntent.model_validate(state["intent"])
        selected_flight = FlightOption.model_validate(state["selected_flight"]) if state.get("selected_flight") else None
        selected_hotel = HotelOption.model_validate(state["selected_hotel"]) if state.get("selected_hotel") else None
        warnings = list(state.get("warnings") or [])
        traces = list(state.get("agent_traces") or [])
        llm_mode = state.get("llm_mode", "fallback")

        itinerary: list[ItineraryDay] = []
        source = "fallback"

        if self.llm.is_available:
            prompt_payload = {
                "intent": intent.model_dump(),
                "selected_flight": selected_flight.model_dump() if selected_flight else None,
                "selected_hotel": selected_hotel.model_dump() if selected_hotel else None,
                "follow_up_instruction": intent.follow_up_instruction,
                "previous_itinerary": state.get("itinerary") if intent.is_follow_up else None,
            }
            data, err = await self.llm.generate_json(
                ITINERARY_SYSTEM_PROMPT,
                f"Generate a {intent.duration_days}-day itinerary for:\n{json.dumps(prompt_payload, indent=2)}",
            )
            if data and isinstance(data.get("days"), list):
                try:
                    parsed_days: list[ItineraryDay] = []
                    for idx, raw_day in enumerate(data["days"][: intent.duration_days], start=1):
                        acts = [
                            ActivityItem(
                                time_of_day=str(a.get("time_of_day") or "Activity"),
                                title=str(a.get("title") or f"Explore {intent.destination}"),
                                description=str(a.get("description") or "Enjoy this curated experience."),
                                location=str(a.get("location") or intent.destination),
                                duration=str(a.get("duration") or "2 hours"),
                                estimated_cost=max(0.0, float(a.get("estimated_cost") or 0.0)),
                                tip=a.get("tip"),
                            )
                            for a in (raw_day.get("activities") or [])
                        ]
                        day_cost = float(
                            raw_day.get("estimated_day_cost")
                            if raw_day.get("estimated_day_cost") is not None
                            else sum(a.estimated_cost for a in acts)
                        )
                        parsed_days.append(
                            ItineraryDay(
                                day_number=int(raw_day.get("day_number") or idx),
                                date_label=str(raw_day.get("date_label") or _day_date_label(intent.start_date, idx)),
                                theme=str(raw_day.get("theme") or f"Discover {intent.destination}"),
                                summary=str(raw_day.get("summary") or f"Curated experiences across {intent.destination}."),
                                activities=acts,
                                estimated_day_cost=max(0.0, round(day_cost, 2)),
                                transport_tip=str(
                                    raw_day.get("transport_tip")
                                    or "Use metro, buses, or pre-booked cabs for smooth transit."
                                ),
                            )
                        )
                    if parsed_days:
                        itinerary = parsed_days
                        source = "groq"
                        llm_mode = "groq"
                except Exception as exc:
                    warnings.append(f"Could not validate LLM itinerary output ({exc}); using structured fallback.")
            elif err:
                warnings.append(f"Groq itinerary generation unavailable ({err}); using curated fallback itinerary.")

        if not itinerary:
            itinerary = _build_fallback_itinerary(intent, selected_hotel)

        traces.append(
            _trace(
                agent="itinerary_agent",
                role="Itinerary Generation Agent",
                status="completed" if source == "groq" else "fallback",
                data_source=source,
                start_perf=t0,
                summary=f"Created {len(itinerary)}-day itinerary for {intent.destination} via {source}.",
            )
        )

        return {
            "itinerary": [d.model_dump() for d in itinerary],
            "agent_traces": traces,
            "warnings": warnings,
            "llm_mode": llm_mode,
        }

    async def final_response_node(self, state: TravelWorkflowState) -> dict[str, Any]:
        """Agent 4: Calculate budget breakdown and synthesize final personalized travel plan."""
        t0 = time.perf_counter()
        request = TravelRequest.model_validate(state["request"])
        intent = ParsedIntent.model_validate(state["intent"])
        flights = [FlightOption.model_validate(f) for f in state.get("flights") or []]
        selected_flight = FlightOption.model_validate(state["selected_flight"]) if state.get("selected_flight") else None
        hotels = [HotelOption.model_validate(h) for h in state.get("hotels") or []]
        selected_hotel = HotelOption.model_validate(state["selected_hotel"]) if state.get("selected_hotel") else None
        itinerary = [ItineraryDay.model_validate(d) for d in state.get("itinerary") or []]
        warnings = list(state.get("warnings") or [])
        traces = list(state.get("agent_traces") or [])
        llm_mode = state.get("llm_mode", "fallback")

        budget = estimate_budget(intent, selected_flight, selected_hotel, itinerary)

        # Default personalized synthesis
        prefs_label = ", ".join(intent.preferences[:3])
        budget_sentence = (
            f"Estimated total spend is {format_currency(budget.total_estimated_cost, budget.currency)} "
            f"({format_currency(budget.per_person_cost, budget.currency)} per person), which is "
            f"{budget.status_label.lower()}."
        )
        exec_summary = (
            f"Your {intent.duration_days}-day {intent.accommodation_style} trip from {intent.origin} to "
            f"{intent.destination} for {intent.travelers} traveler(s) blends {prefs_label}. "
            f"{budget_sentence}"
        )
        recommendations = [
            f"Book {selected_flight.airline} ({selected_flight.flight_number}) early to lock in morning arrival flexibility."
            if selected_flight
            else f"Monitor direct flights to {intent.destination_iata} 4–6 weeks ahead for lowest fares.",
            f"Stay at {selected_hotel.name} in {selected_hotel.neighborhood} for easy access to key stops."
            if selected_hotel
            else f"Choose central accommodation in {intent.destination} to cut daily commute time.",
            f"Pair paid headline attractions with free walks, markets, and viewpoints matching {prefs_label}.",
            "Keep a buffer on Day 1 and departure day to absorb flight or traffic delays comfortably.",
        ]
        packing_tips = [
            "Breathable walking shoes and layered clothing for indoor AC vs. outdoor sightseeing.",
            "Universal power adapter, portable phone charger, and reusable water bottle.",
            "Digital and printed copies of IDs, hotel confirmations, and travel insurance.",
        ]
        local_tips = [
            f"Download offline maps for {intent.destination} before landing at {intent.destination_iata}.",
            "Use official airport taxis or trusted ride-hailing apps rather than unmarked rides.",
            "Carry a small amount of local cash for markets, street food stalls, and tips.",
        ]
        money_saving_tips = [
            "Book lunch specials at top-rated restaurants where prices are often 25–35% lower than dinner.",
            "Combine nearby attractions on the same day to reduce cab/transit expenses.",
            "Compare refundable hotel rates weekly and rebook if prices drop before departure.",
        ]

        synth_source = "fallback"
        if self.llm.is_available:
            synth_input = {
                "intent": intent.model_dump(),
                "selected_flight": selected_flight.model_dump() if selected_flight else None,
                "selected_hotel": selected_hotel.model_dump() if selected_hotel else None,
                "itinerary_themes": [f"Day {d.day_number}: {d.theme}" for d in itinerary],
                "budget": budget.model_dump(),
            }
            data, err = await self.llm.generate_json(
                FINAL_RESPONSE_SYSTEM_PROMPT,
                f"Synthesize the final travel plan:\n{json.dumps(synth_input, indent=2)}",
            )
            if data:
                exec_summary = str(data.get("executive_summary") or exec_summary)
                recommendations = [str(x) for x in (data.get("recommendations") or recommendations)[:6]]
                packing_tips = [str(x) for x in (data.get("packing_tips") or packing_tips)[:5]]
                local_tips = [str(x) for x in (data.get("local_tips") or local_tips)[:5]]
                money_saving_tips = [str(x) for x in (data.get("money_saving_tips") or money_saving_tips)[:5]]
                synth_source = "groq"
                llm_mode = "groq"
            elif err:
                warnings.append(f"Groq final summary unavailable ({err}); used structured recommendation template.")

        traces.append(
            _trace(
                agent="final_response_agent",
                role="Final Response & Budget Agent",
                status="completed" if synth_source == "groq" else "fallback",
                data_source=f"budget_engine+{synth_source}",
                start_perf=t0,
                summary=(
                    f"Budget total: {format_currency(budget.total_estimated_cost, budget.currency)} "
                    f"({budget.status_label}). Prepared final recommendations."
                ),
            )
        )

        # Deduplicate warnings while preserving order
        unique_warnings = list(dict.fromkeys(warnings))

        messages = list(state.get("messages") or [])
        messages.append(
            {
                "role": "assistant",
                "content": exec_summary,
                "revision": int(state.get("revision") or 1),
                "timestamp": utc_now_iso(),
            }
        )

        final_plan = TravelPlanResponse(
            thread_id=state["thread_id"],
            checkpoint_backend=state.get("checkpoint_backend", "memory"),
            revision=int(state.get("revision") or 1),
            query=request.query,
            intent=intent,
            executive_summary=exec_summary,
            flights=flights,
            selected_flight=selected_flight,
            hotels=hotels,
            selected_hotel=selected_hotel,
            itinerary=itinerary,
            budget=budget,
            recommendations=recommendations,
            packing_tips=packing_tips,
            local_tips=local_tips,
            money_saving_tips=money_saving_tips,
            agent_traces=[AgentExecutionTrace.model_validate(t) for t in traces],
            warnings=unique_warnings,
            llm_mode=llm_mode,  # type: ignore[arg-type]
        )

        return {
            "budget": budget.model_dump(),
            "executive_summary": exec_summary,
            "recommendations": recommendations,
            "packing_tips": packing_tips,
            "local_tips": local_tips,
            "money_saving_tips": money_saving_tips,
            "agent_traces": traces,
            "warnings": unique_warnings,
            "messages": messages,
            "llm_mode": llm_mode,
            "final_plan": final_plan.model_dump(),
        }

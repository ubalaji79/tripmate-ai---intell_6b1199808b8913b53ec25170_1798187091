"""Deterministic trip expense calculator and budget advisor."""

from __future__ import annotations

from typing import Optional

from app.schemas import BudgetBreakdown, FlightOption, HotelOption, ItineraryDay, ParsedIntent
from app.services.airports import format_currency, from_usd, is_indian_domestic


def estimate_budget(
    intent: ParsedIntent,
    selected_flight: Optional[FlightOption],
    selected_hotel: Optional[HotelOption],
    itinerary: list[ItineraryDay],
) -> BudgetBreakdown:
    """Calculate total estimated expenses and compare against the user's target budget."""
    travelers = max(1, intent.travelers)
    days = max(1, intent.duration_days)
    nights = max(1, days - 1)
    rooms = max(1, (travelers + 1) // 2)
    ppp_factor = 0.42 if is_indian_domestic(intent.origin_iata, intent.destination_iata) else 1.0

    flights_cost = (
        selected_flight.total_price_all_travelers
        if selected_flight
        else from_usd(160.0 * travelers * ppp_factor, intent.currency)
    )
    accommodation_cost = (
        selected_hotel.total_estimated_cost
        if selected_hotel
        else from_usd(90.0 * nights * rooms * ppp_factor, intent.currency)
    )

    daily_food_usd = {"budget": 18.0, "mid-range": 34.0, "boutique": 48.0, "luxury": 78.0}.get(
        intent.accommodation_style, 34.0
    )
    food_cost = from_usd(daily_food_usd * travelers * days * ppp_factor, intent.currency)

    itinerary_activity_sum = sum(day.estimated_day_cost for day in itinerary)
    if itinerary_activity_sum > 0:
        activities_cost = round(itinerary_activity_sum, 2)
    else:
        activities_cost = from_usd(26.0 * travelers * days * ppp_factor, intent.currency)

    local_transport_cost = from_usd(14.0 * days * rooms * ppp_factor, intent.currency)

    subtotal = flights_cost + accommodation_cost + food_cost + activities_cost + local_transport_cost
    contingency_cost = round(subtotal * 0.08, 2)
    total = round(subtotal + contingency_cost, 2)
    per_person = round(total / travelers, 2)

    notes: list[str] = [
        f"Accommodation assumes {rooms} room(s) for {nights} night(s) at {intent.accommodation_style} tier.",
        "Includes an 8% contingency buffer for tips, local taxes, and unexpected expenses.",
    ]

    target = intent.budget
    difference: Optional[float] = None
    within_budget: Optional[bool] = None
    status_label = "No Target Budget Set"

    if target is not None and target > 0:
        difference = round(target - total, 2)
        within_budget = total <= target
        if within_budget:
            status_label = "Within Budget"
            notes.append(
                f"Estimated spend stays {format_currency(difference, intent.currency)} below your target budget."
            )
        else:
            overage = abs(difference)
            status_label = "Over Budget"
            notes.append(
                f"Estimated spend exceeds your target by {format_currency(overage, intent.currency)}. "
                "Try asking to switch to budget stays, off-peak flights, or free attractions."
            )

    return BudgetBreakdown(
        currency=intent.currency,
        target_budget=target,
        flights_cost=round(flights_cost, 2),
        accommodation_cost=round(accommodation_cost, 2),
        food_cost=round(food_cost, 2),
        activities_cost=round(activities_cost, 2),
        local_transport_cost=round(local_transport_cost, 2),
        contingency_cost=round(contingency_cost, 2),
        total_estimated_cost=total,
        per_person_cost=per_person,
        difference_from_budget=difference,
        within_budget=within_budget,
        status_label=status_label,
        notes=notes,
    )

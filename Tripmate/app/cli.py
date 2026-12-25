"""Command-line interface for running TripMate AI end-to-end."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Optional

from app.agents.graph import TripMateWorkflow
from app.config import get_settings
from app.db.checkpointer import init_checkpointer
from app.db.sessions import SessionStore
from app.logging_config import configure_logging
from app.schemas import TravelPlanResponse, TravelRequest
from app.services.airports import format_currency


def _render_plan(plan: TravelPlanResponse) -> str:
    lines: list[str] = []
    cur = plan.budget.currency
    lines.append("=" * 72)
    lines.append(f"  TRIPMATE AI TRAVEL PLAN  |  Thread: {plan.thread_id} (rev {plan.revision})")
    lines.append("=" * 72)
    lines.append(
        f"Route:     {plan.intent.origin} ({plan.intent.origin_iata}) -> "
        f"{plan.intent.destination} ({plan.intent.destination_iata})"
    )
    lines.append(
        f"Trip:      {plan.intent.duration_days} days | {plan.intent.travelers} traveler(s) | "
        f"Style: {plan.intent.accommodation_style} | Backend: {plan.checkpoint_backend}"
    )
    lines.append(f"Summary:   {plan.executive_summary}")
    lines.append("")

    if plan.selected_flight:
        f = plan.selected_flight
        lines.append(f"[FLIGHT PICK - {f.source}] {f.airline} {f.flight_number}")
        lines.append(
            f"  {f.origin_iata} {f.departure_time} -> {f.destination_iata} {f.arrival_time} "
            f"({f.duration}, {f.stops} stop) | Est. total: {format_currency(f.total_price_all_travelers, cur)}"
        )

    if plan.selected_hotel:
        h = plan.selected_hotel
        lines.append(f"[HOTEL PICK  - {h.source}] {h.name} ({h.neighborhood}, {h.rating:.1f}★)")
        lines.append(
            f"  {format_currency(h.price_per_night, cur)}/night | "
            f"Est. stay total: {format_currency(h.total_estimated_cost, cur)}"
        )

    lines.append("")
    lines.append("[DAY-BY-DAY ITINERARY]")
    for day in plan.itinerary:
        lines.append(f"  {day.date_label}: {day.theme} (est. {format_currency(day.estimated_day_cost, cur)})")
        for act in day.activities:
            lines.append(f"    - {act.time_of_day}: {act.title} ({act.location}, {act.duration})")

    b = plan.budget
    lines.append("")
    lines.append("[BUDGET BREAKDOWN]")
    lines.append(f"  Flights:        {format_currency(b.flights_cost, cur)}")
    lines.append(f"  Accommodation:  {format_currency(b.accommodation_cost, cur)}")
    lines.append(f"  Food & Dining:  {format_currency(b.food_cost, cur)}")
    lines.append(f"  Activities:     {format_currency(b.activities_cost, cur)}")
    lines.append(f"  Local Transit:  {format_currency(b.local_transport_cost, cur)}")
    lines.append(f"  Contingency:    {format_currency(b.contingency_cost, cur)}")
    lines.append(f"  TOTAL:          {format_currency(b.total_estimated_cost, cur)} ({b.status_label})")
    lines.append(f"  Per Person:     {format_currency(b.per_person_cost, cur)}")

    lines.append("")
    lines.append("[TOP RECOMMENDATIONS]")
    for rec in plan.recommendations:
        lines.append(f"  * {rec}")

    if plan.warnings:
        lines.append("")
        lines.append("[NOTICES]")
        for warn in plan.warnings:
            lines.append(f"  ! {warn}")

    lines.append("=" * 72)
    return "\n".join(lines)


async def _run_cli(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging("WARNING" if args.json else settings.log_level)
    cp_handle = await init_checkpointer(settings)
    workflow = TripMateWorkflow(
        settings=settings,
        checkpointer=cp_handle.checkpointer,
        checkpoint_backend=cp_handle.backend,
    )
    session_store = SessionStore(pool=cp_handle.pool, backend=cp_handle.backend)

    try:
        if args.interactive:
            thread_id: Optional[str] = args.thread_id
            print("TripMate AI Interactive CLI (type 'exit' to quit)")
            while True:
                prompt = input("\nTrip request > ").strip()
                if prompt.lower() in {"exit", "quit", "q"}:
                    break
                if len(prompt) < 5:
                    print("Please enter at least 5 characters.")
                    continue
                req = TravelRequest(
                    query=prompt,
                    thread_id=thread_id,
                    currency=args.currency,
                    travelers=args.travelers,
                    duration_days=args.days,
                    budget=args.budget,
                )
                plan = await workflow.run(req)
                thread_id = plan.thread_id
                state = await workflow.get_thread_state(plan.thread_id)
                await session_store.save_plan(plan, list((state or {}).get("messages") or []))
                print(_render_plan(plan))
            return 0

        if not args.query:
            print("Provide a travel query or pass --interactive.", file=sys.stderr)
            return 2

        req = TravelRequest(
            query=args.query,
            thread_id=args.thread_id,
            origin=args.origin,
            destination=args.destination,
            duration_days=args.days,
            travelers=args.travelers,
            budget=args.budget,
            currency=args.currency,
        )
        plan = await workflow.run(req)
        state = await workflow.get_thread_state(plan.thread_id)
        await session_store.save_plan(plan, list((state or {}).get("messages") or []))

        if args.json:
            print(json.dumps(plan.model_dump(), indent=2))
        else:
            print(_render_plan(plan))
        return 0
    finally:
        await cp_handle.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tripmate",
        description="TripMate AI – Multi-Agent Travel Planning CLI",
    )
    parser.add_argument("query", nargs="?", help="Natural-language travel request.")
    parser.add_argument("--thread-id", help="Continue an existing travel planning session.")
    parser.add_argument("--origin", help="Override departure city.")
    parser.add_argument("--destination", help="Override destination city.")
    parser.add_argument("--days", type=int, help="Trip duration in days (1-21).")
    parser.add_argument("--travelers", type=int, help="Number of travelers (1-12).")
    parser.add_argument("--budget", type=float, help="Target total budget.")
    parser.add_argument("--currency", help="3-letter ISO currency code (e.g. USD, INR, EUR).")
    parser.add_argument("--json", action="store_true", help="Print structured JSON output.")
    parser.add_argument("--interactive", action="store_true", help="Run interactive multi-turn CLI session.")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return asyncio.run(_run_cli(args))


if __name__ == "__main__":
    raise SystemExit(main())

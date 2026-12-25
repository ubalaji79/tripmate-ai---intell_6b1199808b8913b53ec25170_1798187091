"""Session metadata and conversation history store (PostgreSQL + in-memory fallback)."""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from app.schemas import SessionDetail, SessionMessage, SessionSummary, TravelPlanResponse, utc_now_iso

logger = logging.getLogger(__name__)


class SessionStore:
    """Persists travel planning session summaries and message history."""

    def __init__(self, pool: Optional[Any] = None, backend: str = "memory") -> None:
        self.pool = pool
        self.backend = backend
        self._memory: dict[str, dict[str, Any]] = {}

    async def save_plan(
        self,
        plan: TravelPlanResponse,
        messages: list[dict[str, Any]],
    ) -> None:
        """Upsert a session entry with its latest generated travel plan."""
        now = utc_now_iso()
        title = f"{plan.intent.origin} → {plan.intent.destination} ({plan.intent.duration_days}d)"

        if self.pool is not None and self.backend == "postgresql":
            async with self.pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        INSERT INTO tripmate_sessions (
                            thread_id, title, origin, destination, duration_days, travelers,
                            total_estimated_cost, currency, revisions, messages_json,
                            latest_plan_json, created_at, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, NOW(), NOW())
                        ON CONFLICT (thread_id) DO UPDATE SET
                            title = EXCLUDED.title,
                            origin = EXCLUDED.origin,
                            destination = EXCLUDED.destination,
                            duration_days = EXCLUDED.duration_days,
                            travelers = EXCLUDED.travelers,
                            total_estimated_cost = EXCLUDED.total_estimated_cost,
                            currency = EXCLUDED.currency,
                            revisions = EXCLUDED.revisions,
                            messages_json = EXCLUDED.messages_json,
                            latest_plan_json = EXCLUDED.latest_plan_json,
                            updated_at = NOW();
                        """,
                        (
                            plan.thread_id,
                            title,
                            plan.intent.origin,
                            plan.intent.destination,
                            plan.intent.duration_days,
                            plan.intent.travelers,
                            plan.budget.total_estimated_cost,
                            plan.budget.currency,
                            plan.revision,
                            json.dumps(messages),
                            json.dumps(plan.model_dump()),
                        ),
                    )
            return

        existing = self._memory.get(plan.thread_id)
        self._memory[plan.thread_id] = {
            "thread_id": plan.thread_id,
            "title": title,
            "origin": plan.intent.origin,
            "destination": plan.intent.destination,
            "duration_days": plan.intent.duration_days,
            "travelers": plan.intent.travelers,
            "total_estimated_cost": plan.budget.total_estimated_cost,
            "currency": plan.budget.currency,
            "revisions": plan.revision,
            "messages": messages,
            "latest_plan": plan.model_dump(),
            "created_at": existing["created_at"] if existing else now,
            "updated_at": now,
        }

    async def list_sessions(self, limit: int = 25) -> list[SessionSummary]:
        """List saved travel planning sessions ordered by most recently updated."""
        if self.pool is not None and self.backend == "postgresql":
            async with self.pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT thread_id, title, origin, destination, duration_days, travelers,
                               total_estimated_cost, currency, revisions, updated_at
                        FROM tripmate_sessions
                        ORDER BY updated_at DESC
                        LIMIT %s;
                        """,
                        (limit,),
                    )
                    rows = await cur.fetchall()
            return [
                SessionSummary(
                    thread_id=r[0],
                    title=r[1],
                    origin=r[2],
                    destination=r[3],
                    duration_days=r[4],
                    travelers=r[5],
                    total_estimated_cost=r[6],
                    currency=r[7],
                    revisions=r[8],
                    updated_at=r[9].isoformat() if hasattr(r[9], "isoformat") else str(r[9]),
                )
                for r in rows
            ]

        ordered = sorted(self._memory.values(), key=lambda x: x["updated_at"], reverse=True)[:limit]
        return [
            SessionSummary(
                thread_id=item["thread_id"],
                title=item["title"],
                origin=item["origin"],
                destination=item["destination"],
                duration_days=item["duration_days"],
                travelers=item["travelers"],
                total_estimated_cost=item["total_estimated_cost"],
                currency=item["currency"],
                revisions=item["revisions"],
                updated_at=item["updated_at"],
            )
            for item in ordered
        ]

    async def get_session(self, thread_id: str) -> Optional[SessionDetail]:
        """Fetch full session detail including messages and latest plan."""
        if self.pool is not None and self.backend == "postgresql":
            async with self.pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT thread_id, title, messages_json, latest_plan_json,
                               revisions, created_at, updated_at
                        FROM tripmate_sessions
                        WHERE thread_id = %s;
                        """,
                        (thread_id,),
                    )
                    row = await cur.fetchone()
            if not row:
                return None
            msgs = row[2] if isinstance(row[2], list) else json.loads(row[2] or "[]")
            plan_data = row[3] if isinstance(row[3], dict) else (json.loads(row[3]) if row[3] else None)
            return SessionDetail(
                thread_id=row[0],
                checkpoint_backend="postgresql",
                title=row[1],
                messages=[SessionMessage.model_validate(m) for m in msgs],
                latest_plan=TravelPlanResponse.model_validate(plan_data) if plan_data else None,
                revisions=row[4],
                created_at=row[5].isoformat() if hasattr(row[5], "isoformat") else str(row[5]),
                updated_at=row[6].isoformat() if hasattr(row[6], "isoformat") else str(row[6]),
            )

        item = self._memory.get(thread_id)
        if not item:
            return None
        return SessionDetail(
            thread_id=item["thread_id"],
            checkpoint_backend=self.backend,
            title=item["title"],
            messages=[SessionMessage.model_validate(m) for m in item["messages"]],
            latest_plan=TravelPlanResponse.model_validate(item["latest_plan"]) if item.get("latest_plan") else None,
            revisions=item["revisions"],
            created_at=item["created_at"],
            updated_at=item["updated_at"],
        )

    async def delete_session(self, thread_id: str) -> bool:
        """Delete a saved session record by thread_id."""
        if self.pool is not None and self.backend == "postgresql":
            async with self.pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute("DELETE FROM tripmate_sessions WHERE thread_id = %s;", (thread_id,))
                    return cur.rowcount > 0
        return self._memory.pop(thread_id, None) is not None

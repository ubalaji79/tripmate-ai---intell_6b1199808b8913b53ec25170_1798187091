"""PostgreSQL LangGraph checkpointer lifecycle with graceful MemorySaver fallback."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Optional

from langgraph.checkpoint.memory import MemorySaver

from app.config import Settings

logger = logging.getLogger(__name__)


@dataclass
class CheckpointerHandle:
    """Active LangGraph checkpointer plus metadata and cleanup resources."""

    checkpointer: Any
    backend: str  # "postgresql" or "memory"
    healthy: bool
    detail: str
    pool: Optional[Any] = None

    async def close(self) -> None:
        if self.pool is not None:
            try:
                await self.pool.close()
                logger.info("Closed PostgreSQL connection pool.")
            except Exception as exc:  # pragma: no cover - defensive shutdown
                logger.warning("Error closing PostgreSQL pool: %s", exc)


async def init_checkpointer(settings: Settings) -> CheckpointerHandle:
    """Initialize AsyncPostgresSaver when configured and reachable; otherwise use MemorySaver."""
    if not settings.use_postgres_checkpointer or not settings.database_url:
        reason = (
            "USE_POSTGRES_CHECKPOINTER=false; using in-memory checkpointer."
            if not settings.use_postgres_checkpointer
            else "DATABASE_URL not configured; using in-memory checkpointer."
        )
        logger.info(reason)
        return CheckpointerHandle(
            checkpointer=MemorySaver(),
            backend="memory",
            healthy=True,
            detail=reason,
        )

    pool = None
    try:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from psycopg_pool import AsyncConnectionPool

        pool = AsyncConnectionPool(
            conninfo=settings.database_url,
            max_size=10,
            open=False,
            kwargs={"autocommit": True, "prepare_threshold": 0},
        )
        await pool.open(wait=True, timeout=5.0)

        saver = AsyncPostgresSaver(pool)
        await saver.setup()

        # Create lightweight session metadata table for fast listing/retrieval in UI
        async with pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tripmate_sessions (
                        thread_id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        origin TEXT NOT NULL,
                        destination TEXT NOT NULL,
                        duration_days INTEGER NOT NULL,
                        travelers INTEGER NOT NULL,
                        total_estimated_cost DOUBLE PRECISION NOT NULL,
                        currency TEXT NOT NULL,
                        revisions INTEGER NOT NULL DEFAULT 1,
                        messages_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                        latest_plan_json JSONB,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """
                )

        logger.info("Connected to PostgreSQL checkpointer successfully.")
        return CheckpointerHandle(
            checkpointer=saver,
            backend="postgresql",
            healthy=True,
            detail="Connected to PostgreSQL with LangGraph AsyncPostgresSaver.",
            pool=pool,
        )

    except Exception as exc:
        if pool is not None:
            try:
                await pool.close()
            except Exception:
                pass
        logger.warning(
            "PostgreSQL unavailable (%s). Falling back to in-memory MemorySaver checkpointer.",
            exc,
        )
        return CheckpointerHandle(
            checkpointer=MemorySaver(),
            backend="memory",
            healthy=True,
            detail=f"PostgreSQL unavailable ({exc}); active fallback: in-memory checkpointer.",
        )

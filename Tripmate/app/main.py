"""FastAPI application entrypoint for TripMate AI."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Optional

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.agents.graph import AGENT_CATALOG, TripMateWorkflow
from app.api.routes import router as api_router
from app.config import Settings, get_settings
from app.db.checkpointer import init_checkpointer
from app.db.sessions import SessionStore
from app.logging_config import configure_logging
from app.schemas import ErrorResponse
from app.services.aviationstack import AviationStackService
from app.services.llm import GroqLLMService
from app.services.tavily_service import TavilyHotelService

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

logger = logging.getLogger(__name__)


def create_app(
    settings_override: Optional[Settings] = None,
    llm_service: Optional[GroqLLMService] = None,
    flight_service: Optional[AviationStackService] = None,
    hotel_service: Optional[TavilyHotelService] = None,
) -> FastAPI:
    """Create and configure the TripMate AI FastAPI application."""
    settings = settings_override or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        cp_handle = await init_checkpointer(settings)
        workflow = TripMateWorkflow(
            settings=settings,
            checkpointer=cp_handle.checkpointer,
            checkpoint_backend=cp_handle.backend,
            llm_service=llm_service,
            flight_service=flight_service,
            hotel_service=hotel_service,
        )
        session_store = SessionStore(pool=cp_handle.pool, backend=cp_handle.backend)

        app.state.settings = settings
        app.state.checkpointer_handle = cp_handle
        app.state.workflow = workflow
        app.state.session_store = session_store
        logger.info(
            "TripMate AI started (env=%s, checkpointer=%s, groq=%s, aviationstack=%s, tavily=%s)",
            settings.app_env,
            cp_handle.backend,
            settings.has_groq,
            settings.has_aviationstack,
            settings.has_tavily,
        )
        try:
            yield
        finally:
            await cp_handle.close()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Intelligent Multi-Agent Travel Planning and Recommendation System "
            "powered by FastAPI, LangGraph, LangChain, Groq LLM, AviationStack, Tavily, and PostgreSQL."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    app.state.templates = templates

    # Standardized exception handlers
    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        messages = []
        for err in exc.errors():
            loc = ".".join(str(x) for x in err.get("loc", []) if x != "body")
            msg = err.get("msg", "Invalid input")
            messages.append(f"{loc}: {msg}" if loc else msg)
        http_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)
        payload = ErrorResponse(
            error="Validation Error",
            detail="; ".join(messages) or "Invalid request payload.",
            status_code=http_422,
        )
        return JSONResponse(status_code=http_422, content=payload.model_dump())

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
        payload = ErrorResponse(
            error="Request Error",
            detail=str(exc.detail),
            status_code=exc.status_code,
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server exception: %s", exc)
        payload = ErrorResponse(
            error="Internal Server Error",
            detail="An unexpected server error occurred.",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
        return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=payload.model_dump())

    app.include_router(api_router)

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def index(request: Request) -> Any:
        cp_handle = getattr(request.app.state, "checkpointer_handle", None)
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "app_name": settings.app_name,
                "version": settings.app_version,
                "agents": [a.model_dump() for a in AGENT_CATALOG],
                "checkpoint_backend": cp_handle.backend if cp_handle else "memory",
                "has_groq": settings.has_groq,
                "has_aviationstack": settings.has_aviationstack,
                "has_tavily": settings.has_tavily,
                "default_currency": settings.default_currency,
            },
        )

    return app


app = create_app()

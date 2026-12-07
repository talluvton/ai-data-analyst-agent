"""FastAPI application factory: settings, logging, CORS, error envelope, lifespan cleanup."""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.chat import router as chat_router
from app.api.workspaces import router as workspaces_router
from app.config import REPO_ROOT, Settings, load_settings
from app.errors import AppError
from app.logging_config import configure_logging
from app.workspaces import WorkspaceStore

log = logging.getLogger(__name__)


def _error(
    status: int, code: str, message: str, details: list[object] | None = None
) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "details": details or []}},
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    if settings is None:
        if not os.environ.get("DAA_DISABLE_DOTENV"):
            from dotenv import load_dotenv

            # Read-only: values already in the environment win; the file is never written.
            load_dotenv(REPO_ROOT / ".env", override=False)
            load_dotenv(REPO_ROOT / "backend" / ".env", override=False)
        settings = load_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.store.start()
        log.info(
            "Started (model=%s, agent configured=%s)",
            settings.model,
            "yes" if settings.anthropic_api_key else "no",
        )
        try:
            yield
        finally:
            await app.state.store.shutdown()
            log.info("Shut down; all workspaces released")

    app = FastAPI(title="AI Data Analyst Agent", version="1.0.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.store = WorkspaceStore(settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.cors_origin],
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
    )

    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError) -> JSONResponse:
        return _error(exc.status, exc.code, exc.message, list(exc.details))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(p) for p in first.get("loc", ())[1:]) or "request"
        return _error(422, "invalid_request", f"Invalid {field}: {first.get('msg', 'invalid')}.")

    @app.exception_handler(Exception)
    async def unexpected(_: Request, exc: Exception) -> JSONResponse:
        log.exception("Unhandled error (%s)", type(exc).__name__)
        return _error(500, "internal_error", "Something went wrong on the server. Try again.")

    @app.get("/api/health")
    async def health() -> dict[str, object]:
        return {"status": "ok", "agent_configured": settings.anthropic_api_key is not None}

    app.include_router(workspaces_router)
    app.include_router(chat_router)
    return app


app = create_app()

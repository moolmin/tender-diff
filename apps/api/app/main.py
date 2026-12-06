from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from threading import BoundedSemaphore
from typing import Literal

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse

from app.api.analysis import create_analysis_router
from app.api.config import DocumentAPISettings
from app.api.evaluations import create_evaluation_router
from app.api.reconciliation import create_reconciliation_router
from app.api.router import APIError, create_document_router
from app.api.security import DocumentAPIBoundary
from app.api.tenders import create_tender_router
from app.db.session import dispose_database_engine


class HealthResponse(BaseModel):
    status: Literal["ok"]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    if getattr(app.state, "session_factory", None) is None:
        dispose_database_engine()


def create_app(
    settings: DocumentAPISettings | None = None,
    *,
    session_factory=None,
    storage=None,
    extraction_provider=None,
) -> FastAPI:
    api_settings = settings or DocumentAPISettings()
    app = FastAPI(
        title="TenderDiff API",
        version="0.0.0",
        lifespan=lifespan,
        description=(
            "Document processing endpoints are trusted-local development tools. "
            "They do not provide authentication or tender-level authorization."
        ),
    )
    app.state.session_factory = session_factory

    @app.exception_handler(APIError)
    async def handle_api_error(_, exc: APIError):
        return JSONResponse(
            {"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_, exc: RequestValidationError):
        return JSONResponse(
            {"error": {"code": "validation_error", "message": "Request is invalid"}},
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_, exc: StarletteHTTPException):
        status = 413 if exc.status_code == 413 else exc.status_code
        code = "request_too_large" if status == 413 else "http_error"
        message = (
            "Request body exceeds the configured limit" if status == 413 else "Request was rejected"
        )
        return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_, exc: Exception):
        import logging

        logging.getLogger(__name__).exception("Unhandled API failure", exc_info=exc)
        return JSONResponse(
            {"error": {"code": "internal_error", "message": "Request failed"}},
            status_code=500,
        )

    @app.get("/api/health", response_model=HealthResponse, tags=["health"])
    def health() -> HealthResponse:
        return HealthResponse(status="ok")

    if api_settings.enabled:
        app.add_middleware(
            DocumentAPIBoundary,
            capacity=BoundedSemaphore(api_settings.max_concurrent_operations),
        )
        app.include_router(
            create_document_router(
                api_settings,
                session_factory=session_factory,
                storage=storage,
                extraction_provider=extraction_provider,
            )
        )
        app.include_router(create_tender_router(api_settings, session_factory=session_factory))
        app.include_router(
            create_reconciliation_router(
                api_settings, session_factory=session_factory, storage=storage
            )
        )
        app.include_router(create_analysis_router(api_settings, session_factory=session_factory))
        app.include_router(create_evaluation_router(api_settings, session_factory=session_factory))
    return app


app = create_app()

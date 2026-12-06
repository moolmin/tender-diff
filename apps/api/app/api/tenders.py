from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import Response

from app.api.config import DocumentAPISettings
from app.api.router import APIError, _error
from app.api.schemas import ErrorResponse
from app.db.repositories import TenderRepository
from app.db.session import get_session_factory
from app.domain.models import Tender, TenderStage


class TenderCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    title: str = Field(min_length=1, max_length=500)
    buyer: str | None = Field(default=None, max_length=500)
    solicitation_number: str | None = Field(default=None, max_length=200)

    @field_validator("title", "buyer", "solicitation_number")
    @classmethod
    def reject_whitespace_only(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Value must not be whitespace-only")
        return value


class TenderResponse(BaseModel):
    id: UUID
    title: str
    buyer: str | None
    solicitation_number: str | None
    created_at: datetime


class TenderListItem(TenderResponse):
    # Derived for list scanning only; detail reads keep using the authoritative records.
    stage: TenderStage


async def _strict_tender_body(request: Request) -> TenderCreateRequest:
    content = await request.body()
    try:
        return TenderCreateRequest.model_validate_json(content, strict=True)
    except ValidationError as exc:
        errors = [{**error, "loc": ("body", *error["loc"])} for error in exc.errors()]
        raise RequestValidationError(errors, body=content) from exc


_TENDER_BODY = Depends(_strict_tender_body)


def _response(tender: Tender) -> TenderResponse:
    return TenderResponse.model_validate(tender.model_dump())


def create_tender_router(settings: DocumentAPISettings, *, session_factory=None) -> APIRouter:
    def factory():
        return session_factory if session_factory is not None else get_session_factory()

    router = APIRouter(prefix="/api/tenders", tags=["tenders"])

    @router.post(
        "",
        status_code=201,
        response_model=TenderResponse,
        responses={422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {"schema": TenderCreateRequest.model_json_schema()}
                },
            }
        },
    )
    def create_tender(
        body: Annotated[TenderCreateRequest, _TENDER_BODY],
    ) -> TenderResponse:
        tender = Tender(
            id=uuid4(),
            title=body.title,
            buyer=body.buyer,
            solicitation_number=body.solicitation_number,
            created_at=datetime.now(UTC),
        )
        try:
            with factory()() as session, session.begin():
                TenderRepository(session).add(tender)
        except SQLAlchemyError as exc:
            raise APIError(503, "persistence_unavailable", "Could not create tender") from exc
        return _response(tender)

    @router.get(
        "",
        response_model=list[TenderListItem],
        responses={422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
    )
    def list_tenders(
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[TenderListItem]:
        try:
            with factory()() as session:
                tenders = TenderRepository(session).list(limit, offset)
        except SQLAlchemyError as exc:
            raise APIError(503, "persistence_unavailable", "Could not list tenders") from exc
        return [
            TenderListItem.model_validate(tender.model_dump() | {"stage": stage})
            for tender, stage in tenders
        ]

    @router.get(
        "/{tender_id}",
        response_model=TenderResponse,
        responses={
            404: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
    )
    def get_tender(tender_id: UUID) -> TenderResponse | Response:
        try:
            with factory()() as session:
                tender = TenderRepository(session).get(tender_id)
        except SQLAlchemyError as exc:
            raise APIError(503, "persistence_unavailable", "Could not retrieve tender") from exc
        if tender is None:
            return _error(404, "tender_not_found", "Tender does not exist")
        return _response(tender)

    return router

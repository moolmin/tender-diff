from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import SourceDocumentRecord, TenderRecord
from app.db.repositories import SourceDocumentRepository, TenderStateRepository
from app.domain.models import DocumentKind, SourceDocument


class AmendmentOrderError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def confirm_amendment_order(
    session: Session, *, tender_id: UUID, document_id: UUID, amendment_order: int
) -> SourceDocument:
    try:
        with session.begin():
            tender_id_locked = session.scalar(
                select(TenderRecord.id).where(TenderRecord.id == tender_id).with_for_update()
            )
            if tender_id_locked is None:
                raise AmendmentOrderError("tender_not_found")

            documents = SourceDocumentRepository(session)
            document = documents.get(tender_id, document_id)
            if document is None:
                raise AmendmentOrderError("document_not_found")
            if document.kind == DocumentKind.ORIGINAL:
                raise AmendmentOrderError("document_not_amendment")
            if document.amendment_order is not None:
                if document.amendment_order == amendment_order:
                    return document
                raise AmendmentOrderError("amendment_order_already_confirmed")

            state = TenderStateRepository(session).get(tender_id)
            if amendment_order <= (state.as_of_order if state is not None else 0):
                raise AmendmentOrderError("amendment_order_precedes_applied_history")
            if (
                session.scalar(
                    select(SourceDocumentRecord.id).where(
                        SourceDocumentRecord.tender_id == tender_id,
                        SourceDocumentRecord.kind == DocumentKind.AMENDMENT.value,
                        SourceDocumentRecord.amendment_order == amendment_order,
                    )
                )
                is not None
            ):
                raise AmendmentOrderError("amendment_order_taken")
            return documents.confirm_amendment_order(tender_id, document_id, amendment_order)
    except IntegrityError as exc:
        if (
            getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            == "uq_source_documents_amendment_order"
        ):
            raise AmendmentOrderError("amendment_order_taken") from exc
        raise

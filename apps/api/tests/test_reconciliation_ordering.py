from contextlib import nullcontext
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.domain.models import DocumentKind, SourceDocument
from app.reconciliation import ordering


@pytest.mark.parametrize(
    ("constraint_name", "maps_to_domain_error"),
    [("uq_source_documents_amendment_order", True), ("some_other_constraint", False)],
)
def test_confirm_amendment_order_maps_only_unique_order_integrity_error(
    monkeypatch, constraint_name, maps_to_domain_error
):
    tender_id, document_id = uuid4(), uuid4()
    document = SourceDocument(
        id=document_id,
        tender_id=tender_id,
        kind=DocumentKind.AMENDMENT,
        filename="amendment.pdf",
        content_sha256="a" * 64,
        published_at=date(2026, 1, 1),
    )
    error = IntegrityError(
        "UPDATE source_documents",
        {},
        SimpleNamespace(diag=SimpleNamespace(constraint_name=constraint_name)),
    )

    class FakeSession:
        def __init__(self):
            self.scalar_calls = 0

        def begin(self):
            return nullcontext()

        def scalar(self, _statement):
            self.scalar_calls += 1
            return tender_id if self.scalar_calls == 1 else None

    class FakeDocumentRepository:
        def __init__(self, _session):
            pass

        def get(self, _tender_id, _document_id):
            return document

        def confirm_amendment_order(self, *_args):
            raise error

    class FakeTenderStateRepository:
        def __init__(self, _session):
            pass

        def get(self, _tender_id):
            return None

    monkeypatch.setattr(ordering, "SourceDocumentRepository", FakeDocumentRepository)
    monkeypatch.setattr(ordering, "TenderStateRepository", FakeTenderStateRepository)
    session = FakeSession()

    if maps_to_domain_error:
        with pytest.raises(ordering.AmendmentOrderError, match="amendment_order_taken"):
            ordering.confirm_amendment_order(
                session, tender_id=tender_id, document_id=document_id, amendment_order=1
            )
    else:
        with pytest.raises(IntegrityError) as raised:
            ordering.confirm_amendment_order(
                session, tender_id=tender_id, document_id=document_id, amendment_order=1
            )
        assert raised.value is error

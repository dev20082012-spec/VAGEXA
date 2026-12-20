"""Complaints, copilot, reports, reviews, annotations, and CSV export."""

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from vagexa.api.deps import DB, request_id_of, require_principal
from vagexa.application import (
    complaint_service,
    copilot_service,
    export_service,
    report_service,
    review_service,
)

router = APIRouter(prefix="/api/v1", tags=["workspace"])


class ComplaintIn(BaseModel):
    external_reference: str = Field(min_length=1, max_length=64)
    narrative: str = Field(min_length=1, max_length=8000)
    reported_at: str | None = None
    amount: str | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)


class CopilotIn(BaseModel):
    tool: str = Field(min_length=1, max_length=64)
    question: str | None = Field(default=None, max_length=2000)
    mode: str = "deterministic"
    evidence_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)


class ReviewIn(BaseModel):
    decision: str
    note: str = Field(min_length=1, max_length=2000)


class AnnotationIn(BaseModel):
    target_kind: str
    target_id: uuid.UUID
    body: str = Field(min_length=1, max_length=2000)


@router.post("/cases/{case_id}/complaints", status_code=201)
def post_complaint(
    case_id: uuid.UUID, body: ComplaintIn, request: Request, db: Session = DB
) -> dict[str, object]:
    principal = require_principal(request, db)
    return complaint_service.add_complaint(
        db,
        principal,
        case_id=case_id,
        external_reference=body.external_reference,
        narrative=body.narrative,
        reported_at=body.reported_at,
        amount=body.amount,
        currency=body.currency,
        request_id=request_id_of(request),
    )


@router.get("/cases/{case_id}/seed-candidates")
def get_seed_candidates(case_id: uuid.UUID, request: Request, db: Session = DB) -> dict[str, object]:
    principal = require_principal(request, db)
    return complaint_service.seed_candidates(db, principal, case_id)


class SeedConfirmIn(BaseModel):
    complaint_id: uuid.UUID
    transaction_id: uuid.UUID


@router.post("/cases/{case_id}/complaint-seeds", status_code=201)
def post_complaint_seed(
    case_id: uuid.UUID, body: SeedConfirmIn, request: Request, db: Session = DB
) -> dict[str, object]:
    principal = require_principal(request, db)
    return complaint_service.confirm_seed(
        db,
        principal,
        case_id=case_id,
        complaint_id=body.complaint_id,
        transaction_id=body.transaction_id,
        request_id=request_id_of(request),
    )


@router.get("/cases/{case_id}/complaint-seeds")
def get_complaint_seeds(case_id: uuid.UUID, request: Request, db: Session = DB) -> dict[str, object]:
    principal = require_principal(request, db)
    return complaint_service.list_confirmed_seeds(db, principal, case_id)


@router.get("/cases/{case_id}/complaints")
def get_complaints(case_id: uuid.UUID, request: Request, db: Session = DB) -> dict[str, object]:
    principal = require_principal(request, db)
    return complaint_service.list_complaints(db, principal, case_id)


@router.post("/cases/{case_id}/copilot/queries")
def post_copilot(
    case_id: uuid.UUID, body: CopilotIn, request: Request, db: Session = DB
) -> dict[str, object]:
    principal = require_principal(request, db)
    return copilot_service.ask(
        db,
        principal,
        case_id=case_id,
        tool=body.tool,
        question=body.question,
        mode=body.mode,
        evidence_ids=body.evidence_ids,
        request_id=request_id_of(request),
    )


@router.get("/cases/{case_id}/copilot/queries")
def get_copilot(case_id: uuid.UUID, request: Request, db: Session = DB) -> dict[str, object]:
    principal = require_principal(request, db)
    return copilot_service.list_queries(db, principal, case_id)


@router.post("/cases/{case_id}/reports")
def post_report(case_id: uuid.UUID, request: Request, db: Session = DB) -> Response:
    principal = require_principal(request, db)
    document, digest = report_service.build_report(
        db, principal, case_id, request_id_of(request), request.app.state.settings
    )
    return HTMLResponse(document, headers={"ETag": digest})


@router.get("/cases/{case_id}/transactions.csv")
def get_transactions_csv(case_id: uuid.UUID, request: Request, db: Session = DB) -> PlainTextResponse:
    principal = require_principal(request, db)
    payload = export_service.export_transactions(db, principal, case_id, request_id_of(request))
    return PlainTextResponse(
        payload,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=transactions.csv"},
    )


@router.post("/findings/{finding_id}/review", status_code=201)
def post_review(
    finding_id: uuid.UUID, body: ReviewIn, request: Request, db: Session = DB
) -> dict[str, object]:
    principal = require_principal(request, db)
    return review_service.review_finding(
        db,
        principal,
        finding_id=finding_id,
        decision=body.decision,
        note=body.note,
        request_id=request_id_of(request),
    )


@router.post("/cases/{case_id}/annotations", status_code=201)
def post_annotation(
    case_id: uuid.UUID, body: AnnotationIn, request: Request, db: Session = DB
) -> dict[str, object]:
    principal = require_principal(request, db)
    return review_service.add_annotation(
        db,
        principal,
        case_id=case_id,
        target_kind=body.target_kind,
        target_id=body.target_id,
        body=body.body,
        request_id=request_id_of(request),
    )


@router.get("/cases/{case_id}/annotations")
def get_annotations(case_id: uuid.UUID, request: Request, db: Session = DB) -> dict[str, object]:
    principal = require_principal(request, db)
    return review_service.list_annotations(db, principal, case_id)

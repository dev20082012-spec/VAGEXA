"""Store and list complaints. Narrative stays on the case row."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from vagexa.adapters.persistence.audit import append_audit
from vagexa.adapters.persistence.models import (
    Case,
    CaseAssignment,
    Complaint,
    ComplaintSeed,
    ProvenanceRecord,
    Statement,
    Transaction,
)
from vagexa.api.errors import Problem
from vagexa.application.auth_service import Principal
from vagexa.application.case_guard import require_open
from vagexa.application.statement_query import superseded_statement_ids
from vagexa.domain.authorization import case_role_allows


def _case(
    db: Session, principal: Principal, case_id: uuid.UUID, *, write: bool, request_id: str | None
) -> Case:
    case = db.get(Case, case_id)
    assignment = db.get(CaseAssignment, (case_id, principal.id))
    permission = "cases.mutate" if write else "cases.read"
    if case is None or assignment is None or not case_role_allows(assignment.case_role, permission):
        append_audit(
            db,
            action="complaint.write" if write else "complaint.read",
            outcome="denied",
            object_kind="case",
            actor_id=principal.id,
            case_id=case.id if case and assignment else None,
            object_id=str(case_id),
            request_id=request_id,
        )
        if case is None or assignment is None:
            raise Problem(404, "not-found", "Not available", "This case is not available.")
        raise Problem(403, "forbidden", "Not allowed", "You cannot change complaints on this case.")
    if write:
        require_open(case)
    return case


def _body(row: Complaint) -> dict[str, object]:
    return {
        "id": str(row.id),
        "external_reference": row.external_reference,
        "reported_at": row.reported_at.isoformat() if row.reported_at else None,
        "narrative": row.narrative,
        "amount": f"{row.amount:.4f}" if row.amount is not None else None,
        "currency": row.currency,
        "data_classification": row.data_classification,
        "provenance_id": str(row.provenance_id),
        "created_at": row.created_at.isoformat(),
    }


def add_complaint(
    db: Session,
    principal: Principal,
    *,
    case_id: uuid.UUID,
    external_reference: str,
    narrative: str,
    reported_at: str | None,
    amount: str | None,
    currency: str | None,
    request_id: str | None,
) -> dict[str, object]:
    case = _case(db, principal, case_id, write=True, request_id=request_id)
    reference = external_reference.strip()
    text = narrative.strip()
    if not reference or not text:
        raise Problem(422, "invalid", "Invalid complaint", "A complaint needs a reference and a narrative.")
    existing = db.scalar(
        select(Complaint).where(Complaint.case_id == case.id, Complaint.external_reference == reference)
    )
    if existing is not None:
        return _body(existing)
    when = None
    if reported_at:
        try:
            parsed = datetime.fromisoformat(reported_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise Problem(422, "invalid", "Invalid time", "reported_at must be an ISO timestamp.") from exc
        if parsed.tzinfo is None:
            raise Problem(422, "invalid", "Invalid time", "reported_at needs a time zone.")
        when = parsed.astimezone(UTC)
    parsed_amount = None
    parsed_currency = None
    if amount or currency:
        if not amount or not currency:
            raise Problem(
                422,
                "invalid",
                "Invalid complaint",
                "Amount and currency must be stored together.",
            )
        try:
            parsed_amount = Decimal(amount)
        except InvalidOperation as exc:
            raise Problem(422, "invalid", "Invalid amount", "The complaint amount is not a decimal.") from exc
        exponent = parsed_amount.as_tuple().exponent
        if parsed_amount <= 0 or not isinstance(exponent, int) or exponent < -4:
            raise Problem(
                422,
                "invalid",
                "Invalid amount",
                "The complaint amount must be positive with at most four decimals.",
            )
        parsed_currency = currency.strip().upper()
        if len(parsed_currency) != 3 or not parsed_currency.isalpha():
            raise Problem(422, "invalid", "Invalid currency", "Currency must be a three-letter code.")
    provenance = ProvenanceRecord(
        data_classification=case.data_classification,
        source_system="investigator_entry",
        source_reference=f"complaint:{reference}",
        collected_at=datetime.now(UTC),
        collected_by=str(principal.id),
        method_name="complaint.v1",
        raw_hash=None,
    )
    db.add(provenance)
    db.flush()
    row = Complaint(
        case_id=case.id,
        external_reference=reference,
        reported_at=when,
        narrative=text,
        amount=parsed_amount,
        currency=parsed_currency,
        data_classification=case.data_classification,
        provenance_id=provenance.id,
    )
    db.add(row)
    db.flush()
    append_audit(
        db,
        action="complaint.create",
        outcome="success",
        object_kind="complaint",
        actor_id=principal.id,
        case_id=case.id,
        object_id=str(row.id),
        request_id=request_id,
        detail={"external_reference": reference},
    )
    return _body(row)


def list_complaints(db: Session, principal: Principal, case_id: uuid.UUID) -> dict[str, object]:
    case = _case(db, principal, case_id, write=False, request_id=None)
    rows = list(
        db.scalars(
            select(Complaint).where(Complaint.case_id == case.id).order_by(Complaint.created_at, Complaint.id)
        )
    )
    return {"items": [_body(row) for row in rows], "next_cursor": None}


SEED_LIMITATION = (
    "Exact amount and currency match against a stored complaint. "
    "The investigator still chooses the seed. A match is not a confirmed seed."
)


def seed_candidates(db: Session, principal: Principal, case_id: uuid.UUID) -> dict[str, object]:
    case = _case(db, principal, case_id, write=False, request_id=None)
    complaints = list(
        db.scalars(
            select(Complaint).where(
                Complaint.case_id == case.id,
                Complaint.amount.is_not(None),
                Complaint.currency.is_not(None),
            )
        )
    )
    items: list[dict[str, object]] = []
    for complaint in complaints:
        rows = list(
            db.scalars(
                select(Transaction)
                .join(Statement, Statement.id == Transaction.statement_id)
                .where(
                    Transaction.case_id == case.id,
                    Transaction.direction == "debit",
                    Transaction.amount == complaint.amount,
                    Transaction.currency == complaint.currency,
                    Statement.id.not_in(superseded_statement_ids()),
                )
                .order_by(Transaction.booking_date, Transaction.line_number)
                .limit(50)
            )
        )
        for row in rows:
            items.append(
                {
                    "complaint_id": str(complaint.id),
                    "external_reference": complaint.external_reference,
                    "transaction_id": str(row.id),
                    "amount": f"{row.amount:.4f}",
                    "currency": row.currency,
                    "booking_date": row.booking_date.isoformat(),
                    "assertion_kind": "hypothesis",
                    "limitation": SEED_LIMITATION,
                }
            )
    confirmed = {
        (str(row.complaint_id), str(row.transaction_id))
        for row in db.scalars(select(ComplaintSeed).where(ComplaintSeed.case_id == case.id))
    }
    for item in items:
        item["confirmed"] = (str(item["complaint_id"]), str(item["transaction_id"])) in confirmed
    return {"items": items, "limitation": SEED_LIMITATION}


def confirm_seed(
    db: Session,
    principal: Principal,
    *,
    case_id: uuid.UUID,
    complaint_id: uuid.UUID,
    transaction_id: uuid.UUID,
    request_id: str | None,
) -> dict[str, object]:
    case = _case(db, principal, case_id, write=True, request_id=request_id)
    complaint = db.get(Complaint, complaint_id)
    if complaint is None or complaint.case_id != case.id:
        raise Problem(404, "not-found", "Not available", "This complaint is not available.")
    tx = db.get(Transaction, transaction_id)
    if tx is None or tx.case_id != case.id:
        raise Problem(404, "not-found", "Not available", "This transaction is not available.")
    if tx.direction != "debit":
        raise Problem(422, "invalid", "Seed refused", "A seed must be an outgoing payment.")
    superseded = set(db.scalars(superseded_statement_ids()).all())
    if tx.statement_id in superseded:
        raise Problem(409, "conflict", "Superseded statement", "A seed must come from a current statement.")
    existing = db.scalar(
        select(ComplaintSeed).where(
            ComplaintSeed.complaint_id == complaint.id,
            ComplaintSeed.transaction_id == tx.id,
        )
    )
    if existing is not None:
        return _seed_body(existing)
    row = ComplaintSeed(
        case_id=case.id,
        complaint_id=complaint.id,
        transaction_id=tx.id,
        confirmed_by=principal.id,
    )
    db.add(row)
    db.flush()
    append_audit(
        db,
        action="complaint.seed_confirm",
        outcome="success",
        object_kind="complaint_seed",
        actor_id=principal.id,
        case_id=case.id,
        object_id=str(row.id),
        request_id=request_id,
        detail={"complaint_id": str(complaint.id), "transaction_id": str(tx.id)},
    )
    return _seed_body(row)


def list_confirmed_seeds(db: Session, principal: Principal, case_id: uuid.UUID) -> dict[str, object]:
    case = _case(db, principal, case_id, write=False, request_id=None)
    rows = list(
        db.scalars(
            select(ComplaintSeed)
            .where(ComplaintSeed.case_id == case.id)
            .order_by(ComplaintSeed.created_at, ComplaintSeed.id)
        )
    )
    return {"items": [_seed_body(row) for row in rows], "next_cursor": None}


def confirmed_complaint_for(
    db: Session, case_id: uuid.UUID, transaction_id: uuid.UUID, complaint_id: uuid.UUID
) -> ComplaintSeed | None:
    return db.scalar(
        select(ComplaintSeed).where(
            ComplaintSeed.case_id == case_id,
            ComplaintSeed.transaction_id == transaction_id,
            ComplaintSeed.complaint_id == complaint_id,
        )
    )


def _seed_body(row: ComplaintSeed) -> dict[str, object]:
    return {
        "id": str(row.id),
        "complaint_id": str(row.complaint_id),
        "transaction_id": str(row.transaction_id),
        "confirmed_by": str(row.confirmed_by),
        "created_at": row.created_at.isoformat(),
    }

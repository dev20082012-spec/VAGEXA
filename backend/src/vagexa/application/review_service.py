"""Append finding reviews and annotations. Findings themselves stay unchanged."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from vagexa.adapters.persistence.audit import append_audit
from vagexa.adapters.persistence.models import (
    AccountObservation,
    Annotation,
    Case,
    CaseAssignment,
    Complaint,
    DnsObservation,
    Finding,
    FindingReview,
    Relationship,
    Statement,
    Transaction,
)
from vagexa.api.errors import Problem
from vagexa.application.auth_service import Principal
from vagexa.application.case_guard import require_open
from vagexa.domain.authorization import case_role_allows

TARGET_KINDS = {"account", "transaction", "finding", "domain", "relationship", "complaint"}


def _mutate(db: Session, principal: Principal, case_id: uuid.UUID, request_id: str | None) -> Case:
    case = db.get(Case, case_id)
    assignment = db.get(CaseAssignment, (case_id, principal.id))
    if case is None or assignment is None or not case_role_allows(assignment.case_role, "cases.mutate"):
        if case is None or assignment is None:
            raise Problem(404, "not-found", "Not available", "This case is not available.")
        raise Problem(403, "forbidden", "Not allowed", "You cannot record a review on this case.")
    require_open(case)
    return case


def review_finding(
    db: Session,
    principal: Principal,
    *,
    finding_id: uuid.UUID,
    decision: str,
    note: str,
    request_id: str | None,
) -> dict[str, object]:
    finding = db.get(Finding, finding_id)
    if finding is None:
        raise Problem(404, "not-found", "Not available", "This finding is not available.")
    case = _mutate(db, principal, finding.case_id, request_id)
    if decision not in {"investigate_further", "dismiss"}:
        raise Problem(422, "invalid", "Invalid decision", "Decision is investigate_further or dismiss.")
    text = note.strip()
    if not text:
        raise Problem(422, "invalid", "Note required", "A review stores a note with the decision.")
    row = FindingReview(
        finding_id=finding.id,
        case_id=case.id,
        decision=decision,
        note=text,
        decided_by=principal.id,
    )
    db.add(row)
    db.flush()
    append_audit(
        db,
        action="finding.review",
        outcome="success",
        object_kind="finding",
        actor_id=principal.id,
        case_id=case.id,
        object_id=str(finding.id),
        request_id=request_id,
        detail={"decision": decision},
    )
    return {
        "id": str(row.id),
        "finding_id": str(finding.id),
        "decision": row.decision,
        "note": row.note,
        "created_at": row.created_at.isoformat(),
    }


def latest_reviews(db: Session, case_id: uuid.UUID) -> dict[str, dict[str, str]]:
    rows = list(
        db.scalars(
            select(FindingReview)
            .where(FindingReview.case_id == case_id)
            .order_by(FindingReview.created_at, FindingReview.id)
        )
    )
    latest: dict[str, dict[str, str]] = {}
    for row in rows:
        latest[str(row.finding_id)] = {
            "decision": row.decision,
            "note": row.note,
            "created_at": row.created_at.isoformat(),
        }
    return latest


def add_annotation(
    db: Session,
    principal: Principal,
    *,
    case_id: uuid.UUID,
    target_kind: str,
    target_id: uuid.UUID,
    body: str,
    request_id: str | None,
) -> dict[str, object]:
    case = _mutate(db, principal, case_id, request_id)
    if target_kind not in TARGET_KINDS:
        raise Problem(422, "invalid", "Unknown target", "That annotation target is not allowed.")
    if not _target_on_case(db, case.id, target_kind, target_id):
        raise Problem(404, "not-found", "Not available", "That annotation target is not on this case.")
    text = body.strip()
    if not text:
        raise Problem(422, "invalid", "Empty annotation", "An annotation needs text.")
    row = Annotation(
        case_id=case.id,
        target_kind=target_kind,
        target_id=target_id,
        body=text,
        created_by=principal.id,
    )
    db.add(row)
    db.flush()
    append_audit(
        db,
        action="annotation.create",
        outcome="success",
        object_kind="annotation",
        actor_id=principal.id,
        case_id=case.id,
        object_id=str(row.id),
        request_id=request_id,
        detail={"target_kind": target_kind},
    )
    return {
        "id": str(row.id),
        "target_kind": row.target_kind,
        "target_id": str(row.target_id),
        "body": row.body,
        "created_at": row.created_at.isoformat(),
    }


def _target_on_case(db: Session, case_id: uuid.UUID, target_kind: str, target_id: uuid.UUID) -> bool:
    if target_kind == "transaction":
        transaction = db.get(Transaction, target_id)
        return transaction is not None and transaction.case_id == case_id
    if target_kind == "finding":
        finding = db.get(Finding, target_id)
        return finding is not None and finding.case_id == case_id
    if target_kind == "relationship":
        relationship = db.get(Relationship, target_id)
        return relationship is not None and relationship.case_id == case_id
    if target_kind == "complaint":
        complaint = db.get(Complaint, target_id)
        return complaint is not None and complaint.case_id == case_id
    if target_kind == "account":
        observed = db.scalar(
            select(AccountObservation.id).where(
                AccountObservation.case_id == case_id, AccountObservation.account_id == target_id
            )
        )
        if observed is not None:
            return True
        subject = db.scalar(
            select(Statement.id).where(Statement.case_id == case_id, Statement.account_id == target_id)
        )
        if subject is not None:
            return True
        cited = db.scalar(
            select(Transaction.id).where(
                Transaction.case_id == case_id,
                Transaction.counterparty_account_id == target_id,
            )
        )
        return cited is not None
    if target_kind == "domain":
        observed = db.scalar(
            select(DnsObservation.id).where(
                DnsObservation.case_id == case_id, DnsObservation.domain_id == target_id
            )
        )
        if observed is not None:
            return True
        linked = db.scalar(
            select(Relationship.id).where(
                Relationship.case_id == case_id,
                ((Relationship.from_kind == "domain") & (Relationship.from_id == target_id))
                | ((Relationship.to_kind == "domain") & (Relationship.to_id == target_id)),
            )
        )
        return linked is not None
    return False


def list_annotations(db: Session, principal: Principal, case_id: uuid.UUID) -> dict[str, object]:
    case = db.get(Case, case_id)
    assignment = db.get(CaseAssignment, (case_id, principal.id))
    if case is None or assignment is None or not case_role_allows(assignment.case_role, "cases.read"):
        raise Problem(404, "not-found", "Not available", "This case is not available.")
    rows = list(
        db.scalars(select(Annotation).where(Annotation.case_id == case.id).order_by(Annotation.created_at))
    )
    return {
        "items": [
            {
                "id": str(row.id),
                "target_kind": row.target_kind,
                "target_id": str(row.target_id),
                "body": row.body,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ]
    }

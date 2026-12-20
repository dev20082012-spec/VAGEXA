"""Current evidence rows and append-only corrections. Source objects are not edited."""

from __future__ import annotations

import hashlib
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from vagexa.adapters.persistence.audit import append_audit
from vagexa.adapters.persistence.models import (
    Case,
    CaseAssignment,
    EvidenceRecord,
    SourceFile,
    Transaction,
)
from vagexa.api.errors import Problem
from vagexa.application.auth_service import Principal
from vagexa.application.case_guard import require_open
from vagexa.domain.authorization import case_role_allows

FOUR = Decimal("0.0001")


def current_evidence(
    db: Session, case_id: uuid.UUID, kind: str, object_id: uuid.UUID
) -> EvidenceRecord | None:
    superseded = select(EvidenceRecord.supersedes_id).where(
        EvidenceRecord.case_id == case_id,
        EvidenceRecord.supersedes_id.is_not(None),
    )
    return db.scalar(
        select(EvidenceRecord)
        .where(
            EvidenceRecord.case_id == case_id,
            EvidenceRecord.kind == kind,
            EvidenceRecord.object_id == object_id,
            EvidenceRecord.id.not_in(superseded),
        )
        .order_by(EvidenceRecord.created_at.desc(), EvidenceRecord.id.desc())
        .limit(1)
    )


def canonical_hash(db: Session, row: EvidenceRecord) -> str:
    """Recompute sha256 of the stored object's canonical form. Source rows are not edited."""
    if row.kind == "transaction":
        tx = db.get(Transaction, row.object_id)
        if tx is None or tx.case_id != row.case_id:
            raise Problem(409, "conflict", "Source missing", "The cited transaction is not available.")
        canonical = (
            f"{tx.id}|{Decimal(str(tx.amount)).quantize(FOUR):.4f}|"
            f"{str(tx.currency).strip()}|{tx.direction}|{tx.booking_date.isoformat()}"
        )
        return hashlib.sha256(canonical.encode()).hexdigest()
    if row.kind == "source_file":
        source = db.get(SourceFile, row.object_id)
        if source is None or source.case_id != row.case_id:
            raise Problem(409, "conflict", "Source missing", "The cited source file is not available.")
        return source.sha256
    return hashlib.sha256(f"{row.kind}|{row.object_id}".encode()).hexdigest()


def supersede(
    db: Session,
    principal: Principal,
    *,
    case_id: uuid.UUID,
    evidence_id: uuid.UUID,
    reason: str,
    request_id: str | None,
) -> dict[str, object]:
    case = db.get(Case, case_id)
    assignment = db.get(CaseAssignment, (case_id, principal.id))
    if case is None or assignment is None or not case_role_allows(assignment.case_role, "cases.read"):
        raise Problem(404, "not-found", "Not available", "This case is not available.")
    if not case_role_allows(assignment.case_role, "cases.mutate"):
        append_audit(
            db,
            action="evidence.supersede",
            outcome="denied",
            object_kind="evidence",
            actor_id=principal.id,
            case_id=case.id,
            object_id=str(evidence_id),
            request_id=request_id,
        )
        raise Problem(403, "forbidden", "Not allowed", "You cannot correct evidence on this case.")
    require_open(case)
    cleaned = reason.strip()
    if not cleaned or len(cleaned) > 500:
        raise Problem(422, "invalid", "Invalid reason", "A correction needs a reason of 1 to 500 characters.")
    previous = db.get(EvidenceRecord, evidence_id)
    if previous is None or previous.case_id != case.id:
        raise Problem(404, "not-found", "Not available", "This evidence record is not available.")
    already = db.scalar(select(EvidenceRecord.id).where(EvidenceRecord.supersedes_id == previous.id))
    if already is not None:
        raise Problem(409, "conflict", "Already superseded", "This evidence record already has a correction.")
    current = current_evidence(db, case.id, previous.kind, previous.object_id)
    if current is None or current.id != previous.id:
        raise Problem(409, "conflict", "Not current", "Only the newest record in the chain can be corrected.")
    digest = canonical_hash(db, previous)
    row = EvidenceRecord(
        case_id=case.id,
        provenance_id=previous.provenance_id,
        kind=previous.kind,
        object_id=previous.object_id,
        content_hash=digest,
        supersedes_id=previous.id,
        correction_reason=cleaned,
    )
    db.add(row)
    db.flush()
    append_audit(
        db,
        action="evidence.supersede",
        outcome="success",
        object_kind="evidence",
        actor_id=principal.id,
        case_id=case.id,
        object_id=str(row.id),
        request_id=request_id,
        detail={
            "supersedes_id": str(previous.id),
            "kind": previous.kind,
            "reason_length": len(cleaned),
        },
    )
    return {
        "id": str(row.id),
        "kind": row.kind,
        "object_id": str(row.object_id),
        "content_hash": row.content_hash,
        "supersedes_id": str(previous.id),
        "provenance_id": str(row.provenance_id),
        "correction_reason": row.correction_reason,
    }

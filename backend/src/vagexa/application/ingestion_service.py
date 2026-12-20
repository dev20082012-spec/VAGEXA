"""Store original bytes, then persist canonical legs. Invalid rows stay as issues."""

import hashlib
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vagexa.adapters.persistence.audit import append_audit
from vagexa.adapters.persistence.models import (
    Account,
    AccountObservation,
    AnalyticalRun,
    Case,
    CaseAssignment,
    EvidenceRecord,
    Finding,
    FindingSupport,
    IngestionIssue,
    Job,
    ProvenanceRecord,
    SourceFile,
    Statement,
    Transaction,
)
from vagexa.api.errors import Problem
from vagexa.application.auth_service import Principal
from vagexa.application.case_guard import require_open
from vagexa.application.evidence_service import current_evidence
from vagexa.application.job_queue import mark_running
from vagexa.application.statement_query import superseded_statement_ids
from vagexa.config import Settings
from vagexa.domain.authorization import case_role_allows
from vagexa.intelligence.financial.canonical import PARSER_VERSION, CanonicalLeg, RowIssue
from vagexa.intelligence.financial.narration_extractor import METHOD_VERSION as EXTRACTOR_VERSION
from vagexa.intelligence.financial.narration_extractor import extract_narration
from vagexa.intelligence.financial.parsers import parse_dataset
from vagexa.logging_config import get_logger

logger = get_logger("vagexa.parse")

BALANCE_METHOD = "balance_continuity.v1"
BALANCE_LIMITATION = (
    "Checked against supplied balance_after values on this statement only. "
    "A missing balance is not treated as a break. This is a data-quality note, not an offence indicator."
)


def _require_mutate(db: Session, principal: Principal, case_id: uuid.UUID, request_id: str | None) -> Case:
    case = db.get(Case, case_id)
    assignment = db.get(CaseAssignment, (case_id, principal.id))
    if case is None or assignment is None or not case_role_allows(assignment.case_role, "cases.mutate"):
        append_audit(
            db,
            action="statement.upload",
            outcome="denied",
            object_kind="case",
            actor_id=principal.id,
            case_id=case.id if case and assignment else None,
            object_id=str(case_id),
            request_id=request_id,
        )
        if case is None or assignment is None:
            raise Problem(404, "not-found", "Not available", "This case is not available.")
        raise Problem(403, "forbidden", "Not allowed", "You cannot upload statements for this case.")
    require_open(case)
    return case


def _storage_path(settings: Settings, key: str) -> Path:
    root = Path(settings.storage_dir).resolve()
    path = (root / key).resolve()
    if root not in path.parents and path != root:
        raise Problem(422, "invalid", "Invalid storage key", "The file could not be stored.")
    return path


def _account(db: Session, number: str | None, ifsc: str | None, vpa: str | None) -> Account:
    if vpa:
        found = db.scalar(select(Account).where(Account.vpa_norm == vpa))
        if found:
            return found
        row = Account(kind="vpa", vpa_norm=vpa)
    else:
        found = db.scalar(
            select(Account).where(Account.account_number_norm == number, Account.ifsc_norm == ifsc)
        )
        if found:
            return found
        row = Account(kind="bank", account_number_norm=number, ifsc_norm=ifsc)
    db.add(row)
    db.flush()
    return row


def resolve_account(db: Session, number: str | None, ifsc: str | None, vpa: str | None) -> Account:
    """Exact instrument key. The same normalised number and IFSC, or the same VPA, is one row."""
    return _account(db, number, ifsc, vpa)


def ingest_file(
    db: Session,
    settings: Settings,
    principal: Principal,
    *,
    case_id: uuid.UUID,
    filename: str,
    payload: bytes,
    subject_account: str | None,
    subject_ifsc: str | None,
    subject_vpa: str | None,
    request_id: str | None,
) -> Job:
    case = _require_mutate(db, principal, case_id, request_id)
    if len(payload) > settings.upload_max_bytes:
        raise Problem(413, "payload-too-large", "File too large", "The upload exceeds the size limit.")
    if not payload:
        raise Problem(422, "invalid", "Empty upload", "The file is empty.")
    if _statement_needs_subject(payload, subject_account, subject_vpa):
        raise Problem(
            422,
            "invalid",
            "Subject required",
            "A statement file needs the subject account.",
        )
    digest = hashlib.sha256(payload).hexdigest()
    existing = db.scalar(select(SourceFile).where(SourceFile.case_id == case_id, SourceFile.sha256 == digest))
    if existing and existing.job_id:
        job = db.get(Job, existing.job_id)
        if job is not None:
            payload_copy = dict(job.payload)
            payload_copy["idempotent_replay"] = True
            job.payload = payload_copy
            return job
    safe_name = Path(filename).name or "upload"
    key = f"{case_id}/{uuid.uuid4().hex}"
    path = _storage_path(settings, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    now = datetime.now(UTC)
    provenance = ProvenanceRecord(
        data_classification=case.data_classification,
        source_system="upload",
        source_reference=digest,
        collected_at=now,
        collected_by=str(principal.id),
        method_name=PARSER_VERSION,
        raw_hash=digest,
    )
    db.add(provenance)
    db.flush()
    job = Job(
        kind="parse_statement",
        case_id=case_id,
        payload={
            "idempotent_replay": False,
            "actor_id": str(principal.id),
            "request_id": request_id,
        },
        status="queued",
        attempts=0,
    )
    db.add(job)
    db.flush()
    source = SourceFile(
        case_id=case_id,
        job_id=job.id,
        sha256=digest,
        byte_size=len(payload),
        original_filename=safe_name[:200],
        media_type="application/octet-stream",
        storage_key=key,
        status="stored",
        data_classification=case.data_classification,
        uploaded_by=principal.id,
        provenance_id=provenance.id,
        subject_account=subject_account,
        subject_ifsc=subject_ifsc,
        subject_vpa=subject_vpa,
    )
    db.add(source)
    db.flush()
    job.payload = {**job.payload, "source_file_id": str(source.id)}
    if settings.worker_inline:
        mark_running(job, "api")
        return process_job(db, settings, job, locked_by="api")
    return job


def _audit_job(db: Session, job: Job) -> None:
    actor_raw = job.payload.get("actor_id") if isinstance(job.payload, dict) else None
    actor_id = None
    if actor_raw:
        try:
            actor_id = uuid.UUID(str(actor_raw))
        except ValueError:
            actor_id = None
    succeeded = job.status in {"succeeded", "succeeded_with_errors"}
    append_audit(
        db,
        action="job.status",
        outcome="success" if succeeded else "failure",
        object_kind="job",
        actor_id=actor_id,
        case_id=job.case_id,
        object_id=str(job.id),
        request_id=(
            str(job.payload.get("request_id") or "") or None if isinstance(job.payload, dict) else None
        ),
        detail={"status": job.status, "error_code": job.error_code, "kind": job.kind},
    )


def process_job(db: Session, settings: Settings, job: Job, *, locked_by: str) -> Job:
    if job.status != "running":
        return job
    job.locked_by = locked_by
    db.flush()
    finished = _run_claimed(db, settings, job)
    _audit_job(db, finished)
    return finished


def _run_claimed(db: Session, settings: Settings, job: Job) -> Job:
    if job.kind == "reprocess_statement":
        return _finish_reprocess(db, settings, job)
    if job.kind != "parse_statement":
        job.status = "failed"
        job.error_code = "unknown_kind"
        job.finished_at = datetime.now(UTC)
        return job
    source_id = job.payload.get("source_file_id")
    source = db.get(SourceFile, uuid.UUID(str(source_id))) if source_id else None
    case = db.get(Case, job.case_id)
    if source is None or case is None:
        job.status = "failed"
        job.error_code = "missing_source"
        job.finished_at = datetime.now(UTC)
        return job
    if case.status != "open":
        job.status = "failed"
        job.error_code = "case_closed"
        job.finished_at = datetime.now(UTC)
        return job
    path = _storage_path(settings, source.storage_key)
    payload = path.read_bytes()
    provenance = db.get(ProvenanceRecord, source.provenance_id)
    if provenance is None:
        job.status = "failed"
        job.error_code = "missing_provenance"
        job.finished_at = datetime.now(UTC)
        return job
    actor_id = uuid.UUID(str(job.payload.get("actor_id") or source.uploaded_by))
    principal = Principal(actor_id, "worker", "Worker", [])
    parsed = parse_dataset(
        payload,
        subject_account=source.subject_account,
        subject_ifsc=source.subject_ifsc,
        subject_vpa=source.subject_vpa,
    )
    issues = list(parsed.file_issues)
    inserted = 0
    duplicates = 0
    invalid = 0
    potential = 0
    seen_keys: set[str] = set()
    seen_source_ids: set[str] = set()
    statements: dict[tuple[str, str | None], Statement] = {}
    if not parsed.file_issues:
        for leg in parsed.legs:
            decision = _classify_duplicate(db, case.id, leg, seen_keys, seen_source_ids, None)
            if decision == "exact" or decision == "source_id":
                duplicates += 1
                issues.append(
                    RowIssue(
                        leg.line_number,
                        "source_transaction_id" if decision == "source_id" else "record",
                        "duplicate_source_id" if decision == "source_id" else "exact_duplicate",
                        "This record was not inserted again.",
                        "Keep the original row. A repeated upload of the same bytes is also ignored.",
                    )
                )
                continue
            if decision == "potential":
                potential += 1
                issues.append(
                    RowIssue(
                        leg.line_number,
                        "record",
                        "potential_duplicate",
                        "A similar posted leg already exists. This row was kept.",
                        "Compare the source identifiers. Similar amount and accounts are not merged.",
                        blocks_insert=False,
                    )
                )
            _insert_leg(db, case, source, provenance, parsed.parser_name, leg, statements)
            inserted += 1
            seen_keys.add(leg.content_key)
            if leg.source_transaction_id:
                seen_source_ids.add(leg.source_transaction_id)
        for issue in parsed.row_issues:
            if issue.blocks_insert:
                invalid += 1
            issues.append(issue)
        _record_balance_findings(db, case, principal, statements)
        _log_statements(db, statements)
    for issue in issues:
        db.add(
            IngestionIssue(
                job_id=job.id,
                case_id=case.id,
                line_number=issue.line_number,
                field_name=issue.field_name,
                category=issue.category,
                message=issue.message,
                suggestion=issue.suggestion,
                blocks_insert=issue.blocks_insert,
            )
        )
    file_failed = bool(parsed.file_issues)
    source.status = "rejected" if file_failed else "parsed"
    if file_failed:
        job.status = "failed"
        job.error_code = parsed.file_issues[0].category
    elif issues:
        job.status = "succeeded_with_errors"
    else:
        job.status = "succeeded"
    job.finished_at = datetime.now(UTC)
    job.payload = {
        "source_file_id": str(source.id),
        "sha256": source.sha256,
        "original_filename": source.original_filename,
        "byte_size": len(payload),
        "parser_name": parsed.parser_name,
        "parser_version": PARSER_VERSION,
        "unexpected_columns": parsed.unexpected_columns,
        "records_total": inserted + invalid + duplicates,
        "records_valid": inserted,
        "records_invalid": invalid,
        "records_duplicate": duplicates,
        "records_potential_duplicate": potential,
        "idempotent_replay": False,
        "data_classification": case.data_classification,
        "actor_id": str(actor_id),
        "request_id": job.payload.get("request_id"),
    }
    append_audit(
        db,
        action="statement.upload",
        outcome="success" if job.status != "failed" else "failure",
        object_kind="source_file",
        actor_id=actor_id,
        case_id=case.id,
        object_id=str(source.id),
        request_id=str(job.payload.get("request_id") or "") or None,
        detail={"sha256": source.sha256, "status": job.status},
    )
    append_audit(
        db,
        action="source_file.status",
        outcome="success" if source.status == "parsed" else "failure",
        object_kind="source_file",
        actor_id=actor_id,
        case_id=case.id,
        object_id=str(source.id),
        request_id=str(job.payload.get("request_id") or "") or None,
        detail={"sha256": source.sha256, "status": source.status},
    )
    return job


def _classify_duplicate(
    db: Session,
    case_id: uuid.UUID,
    leg: CanonicalLeg,
    seen_keys: set[str],
    seen_source_ids: set[str],
    ignore_statement_id: uuid.UUID | None,
) -> str | None:
    if leg.content_key in seen_keys:
        return "exact"
    if leg.source_transaction_id and leg.source_transaction_id in seen_source_ids:
        return "source_id"
    if leg.source_transaction_id:
        query = (
            select(Transaction.id)
            .join(Statement, Statement.id == Transaction.statement_id)
            .where(
                Transaction.case_id == case_id,
                Transaction.source_transaction_id == leg.source_transaction_id,
                Statement.id.not_in(superseded_statement_ids()),
            )
        )
        if ignore_statement_id is not None:
            query = query.where(Statement.id != ignore_statement_id)
        existing_id = db.scalar(query)
        if existing_id is not None:
            return "source_id"
    subject = db.scalar(
        select(Account.id).where(
            Account.account_number_norm == leg.subject_account,
            Account.ifsc_norm == leg.subject_ifsc,
        )
    )
    if subject is None or not leg.counterparty_account:
        return None
    similar_query = (
        select(func.count())
        .select_from(Transaction)
        .join(Statement, Statement.id == Transaction.statement_id)
        .join(Account, Account.id == Transaction.counterparty_account_id)
        .where(
            Transaction.case_id == case_id,
            Statement.id.not_in(superseded_statement_ids()),
            Statement.account_id == subject,
            Account.account_number_norm == leg.counterparty_account,
            Transaction.amount == leg.amount,
            Transaction.currency == leg.currency,
            Transaction.booking_date == leg.booking_date,
            Transaction.source_transaction_id.is_distinct_from(leg.source_transaction_id),
        )
    )
    if ignore_statement_id is not None:
        similar_query = similar_query.where(Statement.id != ignore_statement_id)
    similar = db.scalar(similar_query)
    if similar:
        return "potential"
    return None


def _leg_belongs(leg: CanonicalLeg, account: Account) -> bool:
    if account.kind == "vpa":
        return bool(account.vpa_norm) and leg.subject_vpa == account.vpa_norm
    return leg.subject_account == (account.account_number_norm or "") and (
        (leg.subject_ifsc or None) == (account.ifsc_norm or None)
    )


def _statement_needs_subject(payload: bytes, subject_account: str | None, subject_vpa: str | None) -> bool:
    if (subject_account or "").strip() or (subject_vpa or "").strip():
        return False
    head = payload[:400].decode("utf-8", errors="ignore").lower()
    transfer = "source_account" in head and "destination_account" in head
    statement = "line_number" in head and "booking_date" in head
    return statement and not transfer


def _log_statements(db: Session, statements: dict[tuple[str, str | None], Statement]) -> None:
    for statement in statements.values():
        account = db.get(Account, statement.account_id)
        number = account.account_number_norm if account is not None else None
        logger.info(
            "parse.statement",
            statement_id=str(statement.id),
            account_suffix=number[-4:] if number else None,
        )


def _raw_text(original: dict[str, str], *keys: str) -> str | None:
    for key in keys:
        value = (original.get(key) or "").strip()
        if value:
            return value[:200]
    return None


def _insert_leg(
    db: Session,
    case: Case,
    source: SourceFile,
    provenance: ProvenanceRecord,
    parser_name: str,
    leg: CanonicalLeg,
    statements: dict[tuple[str, str | None], Statement],
    supersedes_statement_id: uuid.UUID | None = None,
) -> None:
    subject = _account(db, leg.subject_account or None, leg.subject_ifsc, leg.subject_vpa)
    key = (leg.subject_account, leg.subject_ifsc)
    statement = statements.get(key)
    if statement is None:
        statement = Statement(
            case_id=case.id,
            source_file_id=source.id,
            account_id=subject.id,
            parser_name=parser_name,
            parser_version=PARSER_VERSION,
            currency=leg.currency,
            data_classification=case.data_classification,
            provenance_id=provenance.id,
            supersedes_statement_id=supersedes_statement_id,
        )
        db.add(statement)
        db.flush()
        statements[key] = statement
        db.add(
            AccountObservation(
                account_id=subject.id,
                case_id=case.id,
                statement_id=statement.id,
                account_number_raw=leg.original.get("source_account") or leg.original.get("subject_account"),
                holder_name_raw=_raw_text(leg.original, "holder_name"),
                bank_name_raw=_raw_text(leg.original, "bank_name"),
                data_classification=case.data_classification,
                provenance_id=provenance.id,
            )
        )
    extracted = extract_narration(leg.narration)
    counterparty_id = None
    resolution = "unresolved"
    if leg.counterparty_account and leg.counterparty_ifsc:
        counterparty_id = _account(db, leg.counterparty_account, leg.counterparty_ifsc, None).id
        resolution = "structured_field"
    elif leg.counterparty_vpa:
        counterparty_id = _account(db, None, None, leg.counterparty_vpa).id
        resolution = "structured_field"
    elif extracted.vpa:
        counterparty_id = _account(db, None, None, extracted.vpa).id
        resolution = "narration_pattern"
    db.add(
        Transaction(
            statement_id=statement.id,
            case_id=case.id,
            line_number=leg.line_number,
            booking_date=leg.booking_date,
            booking_time=leg.booking_time,
            time_precision=leg.time_precision,
            direction=leg.direction,
            amount=leg.amount,
            currency=leg.currency,
            balance_after=leg.balance_after,
            rail=leg.rail,
            narration_raw=leg.narration,
            extracted_vpa=extracted.vpa,
            extracted_utr=extracted.utr,
            extractor_version=EXTRACTOR_VERSION,
            counterparty_account_id=counterparty_id,
            counterparty_resolution=resolution,
            reference_raw=leg.reference,
            source_transaction_id=leg.source_transaction_id,
            original_record=leg.original,
            data_classification=case.data_classification,
            provenance_id=provenance.id,
        )
    )


def job_for_case(db: Session, principal: Principal, job_id: uuid.UUID) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise Problem(404, "not-found", "Not available", "This job is not available.")
    assignment = db.get(CaseAssignment, (job.case_id, principal.id))
    if assignment is None or not case_role_allows(assignment.case_role, "cases.read"):
        raise Problem(404, "not-found", "Not available", "This job is not available.")
    return job


def cancel_job(db: Session, principal: Principal, job_id: uuid.UUID, request_id: str | None) -> Job:
    job = job_for_case(db, principal, job_id)
    assignment = db.get(CaseAssignment, (job.case_id, principal.id))
    if assignment is None or not case_role_allows(assignment.case_role, "cases.mutate"):
        raise Problem(403, "forbidden", "Not allowed", "You cannot cancel this job.")
    case = db.get(Case, job.case_id)
    if case is None:
        raise Problem(404, "not-found", "Not available", "This case is not available.")
    require_open(case)
    if job.status != "queued":
        raise Problem(409, "conflict", "Job is not queued", "Only a queued job can be cancelled.")
    job.status = "cancelled"
    job.finished_at = datetime.now(UTC)
    append_audit(
        db,
        action="statement.upload",
        outcome="success",
        object_kind="job",
        actor_id=principal.id,
        case_id=job.case_id,
        object_id=str(job.id),
        request_id=request_id,
        detail={"status": "cancelled"},
    )
    return job


def _readable_case(db: Session, principal: Principal, case_id: uuid.UUID) -> Case:
    case = db.get(Case, case_id)
    assignment = db.get(CaseAssignment, (case_id, principal.id))
    if case is None or assignment is None or not case_role_allows(assignment.case_role, "cases.read"):
        raise Problem(404, "not-found", "Not available", "This case is not available.")
    return case


def list_statements(
    db: Session, principal: Principal, case_id: uuid.UUID, include_superseded: bool
) -> dict[str, object]:
    _readable_case(db, principal, case_id)
    superseded = set(db.scalars(superseded_statement_ids()).all())
    rows = list(db.scalars(select(Statement).where(Statement.case_id == case_id).order_by(Statement.id)))
    items = []
    for row in rows:
        current = row.id not in superseded
        if not include_superseded and not current:
            continue
        account = db.get(Account, row.account_id)
        source = db.get(SourceFile, row.source_file_id)
        key = ""
        if account is not None:
            key = account.account_number_norm or account.vpa_norm or ""
        items.append(
            {
                "id": str(row.id),
                "account_id": str(row.account_id),
                "account_masked": f"****{key[-4:]}" if key else None,
                "parser_name": row.parser_name,
                "parser_version": row.parser_version,
                "currency": row.currency.strip(),
                "current": current,
                "supersedes_statement_id": str(row.supersedes_statement_id)
                if row.supersedes_statement_id
                else None,
                "source_file_id": str(row.source_file_id),
                "original_filename": source.original_filename if source else None,
                "sha256": source.sha256 if source else None,
                "data_classification": row.data_classification,
            }
        )
    return {"items": items}


def list_case_accounts(db: Session, principal: Principal, case_id: uuid.UUID) -> dict[str, object]:
    _readable_case(db, principal, case_id)
    superseded = superseded_statement_ids()
    subject_ids = set(
        db.scalars(
            select(Statement.account_id).where(Statement.case_id == case_id, Statement.id.not_in(superseded))
        ).all()
    )
    counterparty_ids = set(
        db.scalars(
            select(Transaction.counterparty_account_id)
            .join(Statement, Statement.id == Transaction.statement_id)
            .where(
                Transaction.case_id == case_id,
                Statement.id.not_in(superseded),
                Transaction.counterparty_account_id.is_not(None),
            )
        ).all()
    )
    ids = subject_ids | {item for item in counterparty_ids if item is not None}
    accounts = list(db.scalars(select(Account).where(Account.id.in_(ids)))) if ids else []
    items = []
    for account in accounts:
        key = account.account_number_norm or account.vpa_norm or ""
        observations = list(
            db.scalars(
                select(AccountObservation).where(
                    AccountObservation.case_id == case_id, AccountObservation.account_id == account.id
                )
            )
        )
        items.append(
            {
                "id": str(account.id),
                "kind": account.kind,
                "masked": f"****{key[-4:]}" if key else None,
                "observations": [
                    {
                        "id": str(row.id),
                        "holder_name_raw": row.holder_name_raw,
                        "bank_name_raw": row.bank_name_raw,
                        "statement_id": str(row.statement_id) if row.statement_id else None,
                    }
                    for row in observations
                ],
            }
        )
    return {"items": items}


def account_detail(
    db: Session, principal: Principal, account_id: uuid.UUID, request_id: str | None = None
) -> dict[str, object]:
    account = db.get(Account, account_id)
    if account is None:
        raise Problem(404, "not-found", "Not available", "This account is not available.")
    cited_cases = set(db.scalars(select(Statement.case_id).where(Statement.account_id == account_id)).all())
    cited_cases |= set(
        db.scalars(select(Transaction.case_id).where(Transaction.counterparty_account_id == account_id)).all()
    )
    allowed: list[uuid.UUID] = []
    for case_id in cited_cases:
        assignment = db.get(CaseAssignment, (case_id, principal.id))
        if assignment is not None and case_role_allows(assignment.case_role, "cases.read"):
            allowed.append(case_id)
    if not allowed:
        append_audit(
            db,
            action="account.reveal",
            outcome="denied",
            object_kind="account",
            actor_id=principal.id,
            object_id=str(account_id),
            request_id=request_id,
        )
        raise Problem(404, "not-found", "Not available", "This account is not available.")
    observations = list(
        db.scalars(
            select(AccountObservation).where(
                AccountObservation.account_id == account_id, AccountObservation.case_id.in_(allowed)
            )
        )
    )
    key = account.account_number_norm or account.vpa_norm or ""
    append_audit(
        db,
        action="account.reveal",
        outcome="success",
        object_kind="account",
        actor_id=principal.id,
        case_id=allowed[0],
        object_id=str(account_id),
        request_id=request_id,
        detail={"suffix": key[-4:] if key else None},
    )
    return {
        "id": str(account.id),
        "kind": account.kind,
        "account_number": account.account_number_norm,
        "ifsc": account.ifsc_norm,
        "vpa": account.vpa_norm,
        "observations": [
            {
                "id": str(row.id),
                "case_id": str(row.case_id),
                "holder_name_raw": row.holder_name_raw,
                "bank_name_raw": row.bank_name_raw,
                "statement_id": str(row.statement_id) if row.statement_id else None,
                "data_classification": row.data_classification,
            }
            for row in observations
        ],
    }


def statement_source_bytes(
    db: Session, settings: Settings, principal: Principal, statement_id: uuid.UUID
) -> tuple[bytes, str, str]:
    statement = db.get(Statement, statement_id)
    if statement is None:
        raise Problem(404, "not-found", "Not available", "This statement is not available.")
    _readable_case(db, principal, statement.case_id)
    source = db.get(SourceFile, statement.source_file_id)
    if source is None:
        raise Problem(404, "not-found", "Not available", "This statement is not available.")
    path = _storage_path(settings, source.storage_key)
    if not path.is_file():
        raise Problem(404, "not-found", "Not available", "The original bytes are not available.")
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != source.sha256:
        raise Problem(409, "conflict", "Hash mismatch", "The stored bytes do not match the recorded hash.")
    safe_name = Path(source.original_filename).name.replace('"', "") or "statement.bin"
    return payload, safe_name, source.media_type


def reprocess_statement(
    db: Session,
    settings: Settings,
    principal: Principal,
    statement_id: uuid.UUID,
    request_id: str | None,
) -> Job:
    statement = db.get(Statement, statement_id)
    if statement is None:
        raise Problem(404, "not-found", "Not available", "This statement is not available.")
    case = _require_mutate(db, principal, statement.case_id, request_id)
    already = db.scalar(select(Statement.id).where(Statement.supersedes_statement_id == statement.id))
    if already is not None:
        raise Problem(
            409,
            "conflict",
            "Already superseded",
            "A later parse already supersedes this statement.",
        )
    source = db.get(SourceFile, statement.source_file_id)
    account = db.get(Account, statement.account_id)
    if source is None or account is None:
        raise Problem(404, "not-found", "Not available", "This statement is not available.")
    path = _storage_path(settings, source.storage_key)
    if not path.is_file():
        raise Problem(409, "conflict", "Bytes missing", "The original bytes are not available to reprocess.")
    payload = path.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    if digest != source.sha256:
        raise Problem(409, "conflict", "Hash mismatch", "The stored bytes do not match the recorded hash.")
    now = datetime.now(UTC)
    provenance = ProvenanceRecord(
        data_classification=case.data_classification,
        source_system="reprocess",
        source_reference=digest,
        collected_at=now,
        collected_by=str(principal.id),
        method_name=PARSER_VERSION,
        raw_hash=digest,
    )
    db.add(provenance)
    db.flush()
    job = Job(
        kind="reprocess_statement",
        case_id=case.id,
        payload={
            "idempotent_replay": False,
            "statement_id": str(statement.id),
            "provenance_id": str(provenance.id),
            "actor_id": str(principal.id),
            "request_id": request_id,
        },
        status="queued",
        attempts=0,
    )
    db.add(job)
    db.flush()
    if settings.worker_inline:
        mark_running(job, "api")
        return process_job(db, settings, job, locked_by="api")
    return job


def _finish_reprocess(db: Session, settings: Settings, job: Job) -> Job:
    statement_id = uuid.UUID(str(job.payload.get("statement_id")))
    statement = db.get(Statement, statement_id)
    case = db.get(Case, job.case_id)
    if statement is None or case is None:
        job.status = "failed"
        job.error_code = "missing_statement"
        job.finished_at = datetime.now(UTC)
        return job
    if case.status != "open":
        job.status = "failed"
        job.error_code = "case_closed"
        job.finished_at = datetime.now(UTC)
        return job
    source = db.get(SourceFile, statement.source_file_id)
    account = db.get(Account, statement.account_id)
    provenance = db.get(ProvenanceRecord, uuid.UUID(str(job.payload.get("provenance_id"))))
    if source is None or account is None or provenance is None:
        job.status = "failed"
        job.error_code = "missing_source"
        job.finished_at = datetime.now(UTC)
        return job
    path = _storage_path(settings, source.storage_key)
    payload = path.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    actor_id = uuid.UUID(str(job.payload.get("actor_id") or source.uploaded_by))
    principal = Principal(actor_id, "worker", "Worker", [])
    request_id = str(job.payload.get("request_id") or "") or None
    parsed = parse_dataset(
        payload,
        subject_account=account.account_number_norm,
        subject_ifsc=account.ifsc_norm,
        subject_vpa=account.vpa_norm,
    )
    issues = list(parsed.file_issues)
    inserted = 0
    duplicates = 0
    invalid = 0
    potential = 0
    seen_keys: set[str] = set()
    seen_source_ids: set[str] = set()
    statements: dict[tuple[str, str | None], Statement] = {}
    if not parsed.file_issues:
        for leg in parsed.legs:
            if not _leg_belongs(leg, account):
                continue
            decision = _classify_duplicate(db, case.id, leg, seen_keys, seen_source_ids, statement.id)
            if decision == "exact" or decision == "source_id":
                duplicates += 1
                issues.append(
                    RowIssue(
                        leg.line_number,
                        "source_transaction_id" if decision == "source_id" else "record",
                        "duplicate_source_id" if decision == "source_id" else "exact_duplicate",
                        "This record was not inserted again.",
                        "Keep the original row. A repeated upload of the same bytes is also ignored.",
                    )
                )
                continue
            if decision == "potential":
                potential += 1
                issues.append(
                    RowIssue(
                        leg.line_number,
                        "record",
                        "potential_duplicate",
                        "A similar posted leg already exists. This row was kept.",
                        "Compare the source identifiers. Similar amount and accounts are not merged.",
                        blocks_insert=False,
                    )
                )
            _insert_leg(
                db,
                case,
                source,
                provenance,
                parsed.parser_name,
                leg,
                statements,
                supersedes_statement_id=statement.id,
            )
            inserted += 1
            seen_keys.add(leg.content_key)
            if leg.source_transaction_id:
                seen_source_ids.add(leg.source_transaction_id)
        for issue in parsed.row_issues:
            if issue.blocks_insert:
                invalid += 1
            issues.append(issue)
        if inserted == 0:
            parsed.file_issues.append(
                RowIssue(
                    0,
                    "file",
                    "reprocess_empty",
                    "The stored file produced no rows for this statement subject.",
                    "Check the subject account on the original upload.",
                )
            )
            issues.extend(parsed.file_issues)
        else:
            _record_balance_findings(db, case, principal, statements)
            _log_statements(db, statements)
    for issue in issues:
        db.add(
            IngestionIssue(
                job_id=job.id,
                case_id=case.id,
                line_number=issue.line_number,
                field_name=issue.field_name,
                category=issue.category,
                message=issue.message,
                suggestion=issue.suggestion,
                blocks_insert=issue.blocks_insert,
            )
        )
    file_failed = bool(parsed.file_issues)
    if file_failed:
        job.status = "failed"
        job.error_code = parsed.file_issues[0].category
    elif issues:
        job.status = "succeeded_with_errors"
    else:
        job.status = "succeeded"
    job.finished_at = datetime.now(UTC)
    job.payload = {
        "source_file_id": str(source.id),
        "superseded_statement_id": str(statement.id),
        "sha256": digest,
        "original_filename": source.original_filename,
        "byte_size": len(payload),
        "parser_name": parsed.parser_name,
        "parser_version": PARSER_VERSION,
        "unexpected_columns": parsed.unexpected_columns,
        "records_total": inserted + invalid + duplicates,
        "records_valid": inserted,
        "records_invalid": invalid,
        "records_duplicate": duplicates,
        "records_potential_duplicate": potential,
        "idempotent_replay": False,
        "data_classification": case.data_classification,
        "actor_id": str(principal.id),
        "request_id": request_id,
    }
    append_audit(
        db,
        action="statement.reprocess",
        outcome="success" if job.status != "failed" else "failure",
        object_kind="statement",
        actor_id=principal.id,
        case_id=case.id,
        object_id=str(statement.id),
        request_id=request_id,
        detail={"sha256": digest, "status": job.status},
    )
    return job


def _record_balance_findings(
    db: Session,
    case: Case,
    principal: Principal,
    statements: dict[tuple[str, str | None], Statement],
) -> None:
    for statement in statements.values():
        rows = list(
            db.scalars(
                select(Transaction)
                .where(Transaction.statement_id == statement.id)
                .order_by(Transaction.line_number)
            )
        )
        breaks: list[Transaction] = []
        previous = None
        for row in rows:
            if previous is not None and previous.balance_after is not None and row.balance_after is not None:
                amount = Decimal(str(row.amount))
                previous_balance = Decimal(str(previous.balance_after))
                current_balance = Decimal(str(row.balance_after))
                delta = amount if row.direction == "credit" else -amount
                expected = previous_balance + delta
                if expected != current_balance:
                    breaks.extend([previous, row])
            previous = row
        if not breaks:
            continue
        run = AnalyticalRun(
            case_id=case.id,
            run_kind="data_quality",
            method_name="balance_continuity",
            method_version=BALANCE_METHOD,
            parameters={"statement_id": str(statement.id)},
            input_hash=hashlib.sha256(str(statement.id).encode()).hexdigest(),
            output_hash=None,
            status="succeeded",
            requested_by=principal.id,
        )
        db.add(run)
        db.flush()
        finding = Finding(
            analytical_run_id=run.id,
            case_id=case.id,
            finding_kind="data_quality",
            summary="Running balances on this statement do not continue from one posted row to the next.",
            assertion_kind="inferred",
            limitations=BALANCE_LIMITATION,
            method_name="balance_continuity",
            method_version=BALANCE_METHOD,
        )
        db.add(finding)
        db.flush()
        seen: set[uuid.UUID] = set()
        for tx in breaks:
            digest = hashlib.sha256(f"transaction|{tx.id}".encode()).hexdigest()
            evidence = current_evidence(db, case.id, "transaction", tx.id)
            if evidence is None:
                evidence = EvidenceRecord(
                    case_id=case.id,
                    provenance_id=tx.provenance_id,
                    kind="transaction",
                    object_id=tx.id,
                    content_hash=digest,
                )
                db.add(evidence)
                db.flush()
            if evidence.id in seen:
                continue
            seen.add(evidence.id)
            db.add(FindingSupport(finding_id=finding.id, evidence_id=evidence.id))

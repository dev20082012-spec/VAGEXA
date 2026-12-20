"""PostgreSQL job claims. Payloads stay identifiers; the worker owns retries."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from vagexa.adapters.persistence.audit import append_audit
from vagexa.adapters.persistence.models import Job

MAX_ATTEMPTS = 3
LOCK_TIMEOUT = timedelta(minutes=5)
CLAIMABLE = ("parse_statement", "reprocess_statement")


def recover_stale(db: Session) -> int:
    cutoff = datetime.now(UTC) - LOCK_TIMEOUT
    rows = list(
        db.scalars(
            select(Job)
            .where(Job.status == "running", Job.locked_at.is_not(None), Job.locked_at < cutoff)
            .with_for_update(skip_locked=True)
        )
    )
    recovered = 0
    now = datetime.now(UTC)
    for job in rows:
        if int(job.attempts or 0) >= MAX_ATTEMPTS:
            job.status = "failed"
            job.error_code = "lock_timeout"
            job.finished_at = now
        else:
            job.status = "queued"
            job.locked_at = None
            job.locked_by = None
        append_audit(
            db,
            action="job.status",
            outcome="failure" if job.status == "failed" else "success",
            object_kind="job",
            case_id=job.case_id,
            object_id=str(job.id),
            detail={"status": job.status, "error_code": job.error_code, "kind": job.kind},
        )
        recovered += 1
    return recovered


def claim_next(db: Session, locked_by: str) -> Job | None:
    job = db.scalar(
        select(Job)
        .where(Job.status == "queued", Job.kind.in_(CLAIMABLE))
        .order_by(Job.created_at, Job.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        return None
    mark_running(job, locked_by)
    return job


def mark_running(job: Job, locked_by: str) -> None:
    job.status = "running"
    job.attempts = int(job.attempts or 0) + 1
    job.locked_at = datetime.now(UTC)
    job.locked_by = locked_by


def fail_or_retry(db: Session, job: Job, error_code: str) -> None:
    now = datetime.now(UTC)
    if int(job.attempts or 0) >= MAX_ATTEMPTS:
        job.status = "failed"
        job.error_code = error_code
        job.finished_at = now
        job.locked_at = None
        job.locked_by = None
    else:
        job.status = "queued"
        job.error_code = error_code
        job.locked_at = None
        job.locked_by = None
        job.finished_at = None
    append_audit(
        db,
        action="job.status",
        outcome="failure",
        object_kind="job",
        case_id=job.case_id,
        object_id=str(job.id),
        detail={"status": job.status, "error_code": job.error_code, "kind": job.kind},
    )

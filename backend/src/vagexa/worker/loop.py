"""Claim queued parse jobs and run them. Logs never include payload fields."""

from __future__ import annotations

import os
import socket
import time
import uuid

from vagexa.adapters.persistence.models import Job
from vagexa.adapters.persistence.session import dispose_engine, init_engine, open_session
from vagexa.application import ingestion_service, job_queue
from vagexa.config import Settings, load_settings
from vagexa.logging_config import configure_logging, get_logger

POLL_SECONDS = 1.0


def worker_name() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def run_once(settings: Settings, *, locked_by: str | None = None) -> bool:
    owner = locked_by or worker_name()
    db = open_session()
    job_id: uuid.UUID | None = None
    try:
        job_queue.recover_stale(db)
        claimed = job_queue.claim_next(db, owner)
        db.commit()
        if claimed is None:
            return False
        job_id = claimed.id
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    db = open_session()
    try:
        job = db.get(Job, job_id)
        if job is None:
            return True
        ingestion_service.process_job(db, settings, job, locked_by=owner)
        db.commit()
    except Exception:
        db.rollback()
        if job_id is not None:
            _retry(job_id)
            get_logger("vagexa.worker").error("job_failed", job_id=str(job_id), error_code="worker_error")
        return True
    finally:
        db.close()
    return True


def _retry(job_id: uuid.UUID) -> None:
    db = open_session()
    try:
        job = db.get(Job, job_id)
        if job is not None and job.status == "running":
            job_queue.fail_or_retry(db, job, "worker_error")
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def main() -> None:
    settings = load_settings()
    configure_logging(settings.log_level)
    init_engine(settings)
    log = get_logger("vagexa.worker")
    log.info("worker_started")
    try:
        while True:
            worked = run_once(settings)
            if not worked:
                time.sleep(POLL_SECONDS)
    finally:
        dispose_engine()

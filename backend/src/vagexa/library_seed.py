"""Load the synthetic practice library. Safe to run again: existing rows are reused.

Usage: python -m vagexa.library_seed --username investigator
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from vagexa.adapters.persistence.models import (
    AnalyticalRun,
    Case,
    CaseAssignment,
    SyntheticBatch,
    Transaction,
)
from vagexa.adapters.persistence.session import init_engine, open_session
from vagexa.application import (
    analysis_service,
    case_service,
    complaint_service,
    correlation_service,
    infrastructure_service,
    ingestion_service,
)
from vagexa.application.auth_service import Principal
from vagexa.application.correlation_service import correlation_input_hash
from vagexa.config import Settings, load_settings
from vagexa.demo_seed import REQUEST_ID, _dns_exists, _has_run, _hosting_exists, _principal
from vagexa.synthetic.datasets import IFSC
from vagexa.synthetic.library import GENERATOR_VERSION, LibraryCase, cases, ground_truth, statements_for


def _case(db: Session, settings: Settings, principal: Principal, spec: LibraryCase) -> Case:
    case = db.scalar(select(Case).where(Case.reference == spec.reference))
    if case is None:
        truth = json.dumps({"reference": spec.reference, **ground_truth()}, sort_keys=True).encode()
        batch = SyntheticBatch(
            scenario_key=spec.scenario_key,
            generator_version=GENERATOR_VERSION,
            ground_truth_sha256=hashlib.sha256(truth).hexdigest(),
        )
        db.add(batch)
        db.flush()
        case = case_service.create_case(
            db,
            principal,
            reference=spec.reference,
            title=spec.title,
            opened_on=date.fromisoformat(spec.opened_on),
            data_classification="synthetic",
            data_mode=settings.data_mode,
            synthetic_batch_id=batch.id,
            request_id=REQUEST_ID,
        )
    if db.get(CaseAssignment, (case.id, principal.id)) is None:
        db.add(
            CaseAssignment(case_id=case.id, user_id=principal.id, case_role="lead", assigned_by=principal.id)
        )
        db.flush()
    return case


def seed_case(db: Session, settings: Settings, username: str, spec: LibraryCase) -> dict[str, str]:
    if settings.data_mode != "synthetic":
        raise SystemExit("The practice library is synthetic. Refusing to load it in operational mode.")
    principal = _principal(db, username)
    case = _case(db, settings, principal, spec)
    complaint_service.add_complaint(
        db,
        principal,
        case_id=case.id,
        external_reference=spec.complaint_reference,
        narrative=spec.complaint_narrative,
        reported_at=f"{spec.opened_on}T08:00:00+00:00",
        amount=spec.complaint_amount,
        currency="INR",
        request_id=REQUEST_ID,
    )
    for subject, filename, payload in statements_for(spec):
        job = ingestion_service.ingest_file(
            db,
            settings,
            principal,
            case_id=case.id,
            filename=filename,
            payload=payload,
            subject_account=subject,
            subject_ifsc=IFSC,
            subject_vpa=None,
            request_id=REQUEST_ID,
        )
        if job.status not in {"succeeded", "succeeded_with_errors"}:
            raise SystemExit(f"{spec.reference} statement {filename} did not load: {job.status}")
    for item in spec.dns:
        if not _dns_exists(db, case.id, item):
            infrastructure_service.add_dns(
                db,
                principal,
                case_id=case.id,
                domain=item["domain"],
                rrtype=item["rrtype"],
                rdata=item["rdata"],
                observed_at=item["observed_at"],
                request_id=REQUEST_ID,
                resolver="synthetic_fixture",
            )
    for item in spec.hosting:
        if not _hosting_exists(db, case.id, item):
            infrastructure_service.add_hosting(
                db,
                principal,
                case_id=case.id,
                ip=item["ip"],
                provider_name=item["provider_name"],
                source_note=item["source_note"],
                observed_at=item["observed_at"],
                request_id=REQUEST_ID,
            )
    db.flush()
    if not _has_run(db, case.id, "trace"):
        seed = db.scalar(
            select(Transaction).where(
                Transaction.case_id == case.id, Transaction.source_transaction_id == spec.seed_source_id
            )
        )
        if seed is None:
            raise SystemExit(f"{spec.reference} is missing seed {spec.seed_source_id}.")
        analysis_service.run_trace(
            db,
            principal,
            case_id=case.id,
            seed_transaction_ids=[seed.id],
            max_layer=3,
            currency="INR",
            request_id=REQUEST_ID,
        )
    if not _has_run(db, case.id, "indicators"):
        analysis_service.run_indicators(
            db,
            principal,
            case_id=case.id,
            window_start=spec.window_start,
            window_end=spec.window_end,
            fan_in_min=3,
            fan_out_min=3,
            pass_through_ratio=analysis_service.parse_amount("0.85"),
            pass_through_dwell_hours=analysis_service.parse_amount("24"),
            amount_floor=analysis_service.parse_amount("1000.0000"),
            currency="INR",
            request_id=REQUEST_ID,
        )
    latest_hash = db.scalar(
        select(AnalyticalRun.input_hash)
        .where(
            AnalyticalRun.case_id == case.id,
            AnalyticalRun.run_kind == "correlation",
            AnalyticalRun.status == "succeeded",
        )
        .order_by(AnalyticalRun.created_at.desc())
    )
    if latest_hash != correlation_input_hash(db, case.id):
        correlation_service.run_correlation(db, principal, case.id, REQUEST_ID)
    db.flush()
    return {"case_id": str(case.id), "reference": case.reference}


def seed_library(db: Session, settings: Settings, username: str) -> list[dict[str, str]]:
    return [seed_case(db, settings, username, spec) for spec in cases()]


def main() -> None:
    parser = argparse.ArgumentParser(description="Load the synthetic practice library.")
    parser.add_argument("--username", required=True, help="Existing investigator who becomes the case lead.")
    args = parser.parse_args()
    settings = load_settings()
    init_engine(settings)
    db = open_session()
    try:
        result = seed_library(db, settings, args.username)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
    for item in result:
        print(f"{item['reference']} {item['case_id']}")


if __name__ == "__main__":
    main()

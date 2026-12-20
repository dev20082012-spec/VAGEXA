"""Load bounded cases from a public IBM synthetic AML slice.

Usage: python -m vagexa.ibm_seed --username investigator
The slice is stored under var/ibm-aml and is not committed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from datetime import date
from pathlib import Path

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
    ingestion_service,
)
from vagexa.application.auth_service import Principal
from vagexa.application.correlation_service import correlation_input_hash
from vagexa.config import Settings, load_settings
from vagexa.demo_seed import REQUEST_ID, _has_run, _principal
from vagexa.synthetic.ibm_aml import (
    GENERATOR_VERSION,
    SOURCE_LICENCE,
    SOURCE_NAME,
    IbmCase,
    cases_from_slice,
    default_slice_path,
    statements_for,
)

SLICE_URL = "https://huggingface.co/datasets/OsamaMIT/IBM-AML-HI/resolve/main/HI-Small_Trans.csv"
SLICE_BYTES = 4_194_304
CASE_COUNT = 8


def ensure_slice(path: Path | None = None) -> Path:
    target = path or default_slice_path()
    if target.exists() and target.stat().st_size >= SLICE_BYTES:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(SLICE_URL, headers={"Range": f"bytes=0-{SLICE_BYTES - 1}"})
    with urllib.request.urlopen(request, timeout=120) as response:
        payload = response.read(SLICE_BYTES)
    if not payload:
        raise SystemExit("The public IBM sample slice was empty.")
    target.write_bytes(payload)
    return target


def _case(db: Session, settings: Settings, principal: Principal, spec: IbmCase) -> Case:
    case = db.scalar(select(Case).where(Case.reference == spec.reference))
    if case is None:
        truth = json.dumps(
            {
                "reference": spec.reference,
                "source": SOURCE_NAME,
                "licence": SOURCE_LICENCE,
                "laundering_label_stored": False,
                "data_classification": "synthetic",
            },
            sort_keys=True,
        ).encode()
        batch = SyntheticBatch(
            scenario_key=spec.reference.lower(),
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


def seed_case(db: Session, settings: Settings, username: str, spec: IbmCase) -> dict[str, str]:
    if settings.data_mode != "synthetic":
        raise SystemExit("IBM sample cases are synthetic. Refusing to load them in operational mode.")
    principal = _principal(db, username)
    case = _case(db, settings, principal, spec)
    complaint_service.add_complaint(
        db,
        principal,
        case_id=case.id,
        external_reference=spec.complaint_reference,
        narrative=spec.complaint_narrative,
        reported_at=f"{spec.opened_on}T00:00:00+00:00",
        amount=None,
        currency=None,
        request_id=REQUEST_ID,
    )
    for subject, ifsc, filename, payload in statements_for(spec):
        job = ingestion_service.ingest_file(
            db,
            settings,
            principal,
            case_id=case.id,
            filename=filename,
            payload=payload,
            subject_account=subject,
            subject_ifsc=ifsc,
            subject_vpa=None,
            request_id=REQUEST_ID,
        )
        if job.status not in {"succeeded", "succeeded_with_errors"}:
            raise SystemExit(f"{spec.reference} statement {filename} did not load: {job.status}")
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
            currency="USD",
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
            amount_floor=analysis_service.parse_amount("1.0000"),
            currency="USD",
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


def seed_ibm(db: Session, settings: Settings, username: str) -> list[dict[str, str]]:
    path = ensure_slice()
    specs = cases_from_slice(path, count=CASE_COUNT, min_transfers=6, min_accounts=4)
    if len(specs) < CASE_COUNT:
        raise SystemExit(f"The IBM slice produced {len(specs)} bounded cases, not {CASE_COUNT}.")
    return [seed_case(db, settings, username, spec) for spec in specs]


def main() -> None:
    parser = argparse.ArgumentParser(description="Load bounded IBM synthetic sample cases.")
    parser.add_argument("--username", required=True, help="Existing investigator who becomes the case lead.")
    args = parser.parse_args()
    settings = load_settings()
    init_engine(settings)
    db = open_session()
    try:
        result = seed_ibm(db, settings, args.username)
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

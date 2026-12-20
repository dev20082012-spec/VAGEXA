"""HTML report assembled from stored case rows. Narration is escaped."""

from __future__ import annotations

import hashlib
import html
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from vagexa.adapters.persistence.audit import append_audit
from vagexa.adapters.persistence.models import (
    AnalyticalRun,
    Case,
    CaseAssignment,
    Complaint,
    EvidenceRecord,
    ProvenanceRecord,
    TraceSeed,
)
from vagexa.api.errors import Problem
from vagexa.application import (
    analysis_service,
    bridge_service,
    correlation_service,
    infrastructure_service,
    ingestion_service,
    investigation_service,
    review_service,
)
from vagexa.application.auth_service import Principal
from vagexa.config import Settings
from vagexa.domain.authorization import case_role_allows

NON_GUILT = (
    "This report lists stored records and named analytical methods. "
    "It is not a finding of guilt, ownership, or identity."
)
PAGE = 200
MAX_PAGES = 50


def _e(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _require_limitation(value: object, label: str) -> str:
    text = "" if value is None else str(value).strip()
    if not text:
        raise Problem(409, "conflict", "Limitation required", f"The {label} has an empty limitation.")
    return text


def _collect(fetch: Callable[[str | None], dict[str, object]]) -> list[dict[str, object]]:
    items: list[dict[str, object]] = []
    cursor: str | None = None
    for _ in range(MAX_PAGES):
        page = fetch(cursor)
        raw = page.get("items")
        if isinstance(raw, list):
            items.extend(item for item in raw if isinstance(item, dict))
        nxt = page.get("next_cursor")
        if not nxt:
            return items
        cursor = str(nxt)
    raise Problem(409, "conflict", "Report too large", "The report could not include every stored row.")


def _storage_path(settings: Settings, key: str) -> Path:
    root = Path(settings.storage_dir).resolve()
    path = (root / key).resolve()
    if root not in path.parents and path != root:
        raise Problem(422, "invalid", "Invalid storage key", "The report could not be stored.")
    return path


def build_report(
    db: Session,
    principal: Principal,
    case_id: uuid.UUID,
    request_id: str | None,
    settings: Settings,
) -> tuple[str, str]:
    case = db.get(Case, case_id)
    assignment = db.get(CaseAssignment, (case_id, principal.id))
    if case is None or assignment is None or not case_role_allows(assignment.case_role, "cases.read"):
        raise Problem(404, "not-found", "Not available", "This case is not available.")
    if assignment.case_role == "auditor":
        raise Problem(403, "forbidden", "Not allowed", "An auditor does not export a report.")
    run = db.scalar(
        select(AnalyticalRun)
        .where(
            AnalyticalRun.case_id == case.id,
            AnalyticalRun.run_kind == "trace",
            AnalyticalRun.status == "succeeded",
        )
        .order_by(AnalyticalRun.created_at.desc())
    )
    if run is None:
        raise Problem(409, "conflict", "Trace required", "A report needs a succeeded trace.")
    summary = investigation_service.summary(db, principal, case.id)
    trace = analysis_service.get_trace(db, principal, run.id)
    indicators = analysis_service.list_indicators(db, principal, case.id)
    observations = infrastructure_service.list_observations(db, principal, case.id)
    relationships = _collect(
        lambda cursor: correlation_service.list_relationships(
            db, principal, case.id, limit=PAGE, cursor=cursor
        )
    )
    findings = _collect(
        lambda cursor: analysis_service.list_findings(db, principal, case.id, limit=PAGE, cursor=cursor)
    )
    complaints = list(db.scalars(select(Complaint).where(Complaint.case_id == case.id)))
    statements = ingestion_service.list_statements(db, principal, case.id, False)
    accounts = ingestion_service.list_case_accounts(db, principal, case.id)
    gateways = bridge_service.list_gateway_records(db, principal, case.id)
    annotations = review_service.list_annotations(db, principal, case.id)
    seeds = list(db.scalars(select(TraceSeed.transaction_id).where(TraceSeed.analytical_run_id == run.id)))
    exported_at = datetime.now(UTC).isoformat()
    summary_limitation = _require_limitation(summary.get("limitations"), "summary")
    trace_limitation = _require_limitation(trace.get("limitations"), "trace")
    parts = [
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>",
        _e(case.reference),
        " report</title></head><body>",
        f"<h1>{_e(case.reference)} — {_e(case.title)}</h1>",
        f"<p>Classification {_e(case.data_classification)}. {_e(NON_GUILT)}</p>",
        f"<p>Exported by {_e(principal.display_name)} at {_e(exported_at)}.</p>",
        "<h2>Complaints</h2><ul>",
    ]
    if not complaints:
        parts.append("<li>No complaint is stored.</li>")
    for row in complaints:
        parts.append(
            f"<li>{_e(row.external_reference)}: {_e(row.narrative)} ({_e(row.data_classification)})</li>"
        )
    parts.append("</ul><h2>Statements</h2><ul>")
    raw_statements = statements.get("items")
    statement_items = raw_statements if isinstance(raw_statements, list) else []
    if not statement_items:
        parts.append("<li>No current statement is stored.</li>")
    for item in statement_items:
        if not isinstance(item, dict):
            continue
        parts.append(
            f"<li>{_e(item.get('account_masked'))} parser {_e(item.get('parser_name'))} "
            f"{_e(item.get('parser_version'))}. File hash {_e(item.get('sha256'))}.</li>"
        )
    parts.append("</ul><h2>Printed holder names</h2><ul>")
    raw_accounts = accounts.get("items")
    account_items = raw_accounts if isinstance(raw_accounts, list) else []
    holder_lines = 0
    for item in account_items:
        if not isinstance(item, dict):
            continue
        raw_observations = item.get("observations")
        observations_for_account = raw_observations if isinstance(raw_observations, list) else []
        for observation in observations_for_account:
            if not isinstance(observation, dict):
                continue
            holder = observation.get("holder_name_raw")
            bank = observation.get("bank_name_raw")
            if not holder and not bank:
                continue
            holder_lines += 1
            parts.append(
                f"<li>{_e(item.get('masked'))}: {_e(holder)} / {_e(bank)}. "
                "A printed name is not a finding of identity.</li>"
            )
    if holder_lines == 0:
        parts.append("<li>No holder name is stored.</li>")
    parts.append("</ul><h2>Fund flow</h2><p>")
    parts.append(
        f"{_e(trace.get('method_version'))}, horizon {_e(trace.get('max_layer'))}, "
        f"currency {_e(trace.get('currency'))}. "
        f"Seeds {', '.join(_e(item) for item in seeds) or 'none'}. "
        f"{_e(trace_limitation)}</p><ul>"
    )
    raw_flows = trace.get("flows")
    flows = raw_flows if isinstance(raw_flows, list) else []
    for flow in flows:
        if not isinstance(flow, dict):
            continue
        parts.append(
            "<li>Layer "
            f"{_e(flow.get('layer_to'))}: {_e(flow.get('from_account_masked'))} to "
            f"{_e(flow.get('to_account_masked') or flow.get('exit_kind'))} "
            f"{_e(flow.get('amount'))} {_e(flow.get('currency'))}. "
            f"Assertion {_e(flow.get('assertion_kind'))}. "
            f"Source transaction {_e(flow.get('source_transaction_id'))}.</li>"
        )
    raw_residuals = trace.get("residuals")
    residuals = raw_residuals if isinstance(raw_residuals, list) else []
    for residual in residuals:
        if not isinstance(residual, dict):
            continue
        parts.append(
            "<li>Residual "
            f"{_e(residual.get('amount'))} {_e(residual.get('currency'))} on "
            f"{_e(residual.get('account_masked'))}: {_e(residual.get('reason'))}. "
            "Not an attributed beneficiary.</li>"
        )
    parts.append("</ul><h2>Gaps</h2><ul>")
    gap_count = 0
    for residual in residuals:
        if not isinstance(residual, dict):
            continue
        reason = str(residual.get("reason") or "")
        if reason not in {"outside_horizon", "no_onward_record", "unallocated"}:
            continue
        gap_count += 1
        parts.append(
            "<li>"
            f"{_e(reason)}: {_e(residual.get('amount'))} {_e(residual.get('currency'))} "
            f"held on {_e(residual.get('account_masked'))}. "
            "This gap is not an attributed beneficiary.</li>"
        )
    if gap_count == 0:
        parts.append("<li>No residual gap is stored for the latest trace.</li>")
    parts.append("</ul><h2>Indicators</h2><p>")
    parts.append(f"Parameters {_e(indicators.get('parameters'))}.</p><ul>")
    raw_indicators = indicators.get("items")
    indicator_items = raw_indicators if isinstance(raw_indicators, list) else []
    for item in indicator_items:
        if not isinstance(item, dict):
            continue
        raw_support = item.get("support_transaction_ids")
        support = raw_support if isinstance(raw_support, list) else []
        cited = ", ".join(_e(value) for value in support) or "none"
        limitation = _require_limitation(item.get("limitations"), "indicator")
        parts.append(
            f"<li>{_e(item.get('code'))} on {_e(item.get('account_masked'))}. "
            f"Support {cited}. {_e(limitation)}</li>"
        )
    if not indicator_items:
        parts.append("<li>No indicator rule matched.</li>")
    parts.append("</ul><h2>Infrastructure</h2><ul>")
    raw_hosting = observations.get("hosting")
    hosting_rows = raw_hosting if isinstance(raw_hosting, list) else []
    for row in hosting_rows:
        if not isinstance(row, dict):
            continue
        parts.append(
            f"<li>Hosting {_e(row.get('ip'))} {_e(row.get('provider_name'))} "
            f"at {_e(row.get('observed_at'))}. {_e(row.get('source_note'))}</li>"
        )
    raw_dns = observations.get("dns")
    dns_rows = raw_dns if isinstance(raw_dns, list) else []
    for row in dns_rows:
        if not isinstance(row, dict):
            continue
        parts.append(
            f"<li>{_e(row.get('domain'))} {_e(row.get('rrtype'))} {_e(row.get('rdata'))} "
            f"at {_e(row.get('observed_at'))} from {_e(row.get('resolver'))}</li>"
        )
    raw_registration = observations.get("registration")
    registration_rows = raw_registration if isinstance(raw_registration, list) else []
    for row in registration_rows:
        if not isinstance(row, dict):
            continue
        parts.append(
            f"<li>Registration {_e(row.get('domain'))} nameservers {_e(row.get('nameservers'))} "
            f"at {_e(row.get('observed_at'))}. {_e(row.get('limitation'))}</li>"
        )
    raw_certificates = observations.get("certificates")
    certificate_rows = raw_certificates if isinstance(raw_certificates, list) else []
    for row in certificate_rows:
        if not isinstance(row, dict):
            continue
        parts.append(
            f"<li>Certificate {_e(row.get('domain'))} fingerprint {_e(row.get('fingerprint'))} "
            f"at {_e(row.get('observed_at'))}.</li>"
        )
    raw_asn = observations.get("asn")
    asn_rows = raw_asn if isinstance(raw_asn, list) else []
    for row in asn_rows:
        if not isinstance(row, dict):
            continue
        parts.append(
            f"<li>ASN {_e(row.get('asn'))} for {_e(row.get('ip'))} at {_e(row.get('observed_at'))}.</li>"
        )
    parts.append("</ul><h2>Gateway records</h2><ul>")
    raw_gateways = gateways.get("items")
    gateway_items = raw_gateways if isinstance(raw_gateways, list) else []
    if not gateway_items:
        parts.append("<li>No gateway record is stored.</li>")
    for item in gateway_items:
        if not isinstance(item, dict):
            continue
        record = item.get("record")
        body = record if isinstance(record, dict) else item
        parts.append(
            f"<li>{_e(body.get('payment_reference'))} {_e(body.get('merchant_domain'))} "
            f"{_e(body.get('amount'))} {_e(body.get('currency'))}.</li>"
        )
    parts.append(f"</ul><p>{_e(observations.get('limitation'))}</p>")
    grouped: dict[str, list[dict[str, object]]] = {"confirmed": [], "proposed": [], "rejected": []}
    for item in relationships:
        if item.get("rel_type") == "same_payment":
            continue
        status = str(item.get("status") or "proposed")
        grouped.setdefault(status, []).append(item)
    for status in ("confirmed", "proposed", "rejected"):
        parts.append(f"<h2>Relationships {status}</h2><ul>")
        rows = grouped.get(status) or []
        if not rows:
            parts.append(f"<li>No {status} relationship is stored.</li>")
        for item in rows:
            limitation = _require_limitation(item.get("limitation"), "relationship")
            parts.append(
                f"<li>{_e(item.get('rel_type'))} {_e(item.get('from_label'))} to "
                f"{_e(item.get('to_label'))}: {_e(item.get('classification'))}, "
                f"status {_e(item.get('status'))}. {_e(limitation)}</li>"
            )
        parts.append("</ul>")
    parts.append("<h2>Findings</h2><ul>")
    if not findings:
        parts.append("<li>No finding is stored.</li>")
    for item in findings:
        limitation = _require_limitation(item.get("limitations"), "finding")
        raw_ids = item.get("evidence_ids")
        evidence_ids = raw_ids if isinstance(raw_ids, list) else []
        cited = ", ".join(_e(value) for value in evidence_ids) or "none"
        parts.append(
            f"<li>{_e(item.get('finding_kind'))}: {_e(item.get('summary'))} "
            f"Assertion {_e(item.get('assertion_kind'))}. "
            f"Method {_e(item.get('method_version'))}. "
            f"Evidence {cited}. {_e(limitation)}</li>"
        )
        review = item.get("review")
        if isinstance(review, dict):
            parts.append(f"<li>Review {_e(review.get('decision'))}: {_e(review.get('note'))}</li>")
    parts.append("</ul><h2>Annotations</h2><ul>")
    raw_annotations = annotations.get("items")
    annotation_items = raw_annotations if isinstance(raw_annotations, list) else []
    if not annotation_items:
        parts.append("<li>No annotation is stored.</li>")
    for item in annotation_items:
        if not isinstance(item, dict):
            continue
        parts.append(
            f"<li>{_e(item.get('target_kind'))} {_e(item.get('target_id'))}: {_e(item.get('body'))}</li>"
        )
    parts.append("</ul><h2>Limitations</h2><p>")
    parts.append(_e(summary_limitation))
    parts.append("</p></body></html>")
    document = "".join(parts)
    digest = hashlib.sha256(document.encode("utf-8")).hexdigest()
    report_id = uuid.uuid4()
    key = f"reports/{case.id}/{report_id}.html"
    path = _storage_path(settings, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(document, encoding="utf-8")
    provenance = ProvenanceRecord(
        data_classification=case.data_classification,
        source_system="report_export",
        source_reference=digest,
        collected_at=datetime.now(UTC),
        collected_by=str(principal.id),
        method_name="report.v1",
        raw_hash=digest,
    )
    db.add(provenance)
    db.flush()
    evidence = EvidenceRecord(
        id=report_id,
        case_id=case.id,
        provenance_id=provenance.id,
        kind="report",
        object_id=report_id,
        content_hash=digest,
    )
    db.add(evidence)
    db.flush()
    append_audit(
        db,
        action="report.export",
        outcome="success",
        object_kind="evidence",
        actor_id=principal.id,
        case_id=case.id,
        object_id=str(evidence.id),
        request_id=request_id,
        detail={"content_hash": digest},
    )
    return document, digest

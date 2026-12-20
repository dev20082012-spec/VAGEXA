"""Deterministic answers assembled from stored case rows."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vagexa.adapters.persistence.models import (
    Account,
    Complaint,
    DnsObservation,
    DomainName,
    EvidenceRecord,
    Statement,
    Transaction,
)
from vagexa.application import analysis_service, infrastructure_service, investigation_service
from vagexa.application.auth_service import Principal
from vagexa.application.statement_query import superseded_statement_ids

TOOLS = (
    "summarize_case",
    "trace_summary",
    "list_indicators",
    "common_beneficiaries",
    "infrastructure_for_case",
    "list_evidence",
)

LIMITATION = "This answer repeats stored tool output. It is not a finding of guilt, ownership, or identity."


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def bundle_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def cite_ok(statements: list[dict[str, Any]], allowed: set[str]) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for item in statements:
        ids = [str(value) for value in item.get("evidence_ids") or []]
        if ids and set(ids) <= allowed:
            kept.append(item)
        elif not ids:
            kept.append(item)
    return kept


def run_tool(
    db: Session,
    principal: Principal,
    case_id: uuid.UUID,
    tool: str,
    evidence_ids: list[uuid.UUID] | None = None,
) -> dict[str, Any]:
    if tool == "summarize_case":
        return _summarize(db, principal, case_id)
    if tool == "trace_summary":
        return _trace(db, principal, case_id)
    if tool == "list_indicators":
        return _indicators(db, principal, case_id)
    if tool == "common_beneficiaries":
        return _shared(db, principal, case_id)
    if tool == "infrastructure_for_case":
        return _infrastructure(db, principal, case_id)
    if tool == "list_evidence":
        return _evidence(db, principal, case_id, evidence_ids or [])
    raise ValueError(tool)


def _evidence_ids(db: Session, case_id: uuid.UUID, object_ids: list[uuid.UUID]) -> list[str]:
    if not object_ids:
        return []
    rows = db.scalars(
        select(EvidenceRecord.id).where(
            EvidenceRecord.case_id == case_id, EvidenceRecord.object_id.in_(object_ids)
        )
    )
    return [str(item) for item in rows]


def _statement(text: str, assertion: str, evidence_ids: list[str], limitation: str) -> dict[str, Any]:
    return {
        "text": text,
        "assertion_kind": assertion,
        "evidence_ids": evidence_ids,
        "limitations": limitation,
    }


def _summarize(db: Session, principal: Principal, case_id: uuid.UUID) -> dict[str, Any]:
    summary = investigation_service.summary(db, principal, case_id)
    counts = _as_dict(summary["counts"])
    evidence = [
        str(item)
        for item in db.scalars(select(EvidenceRecord.id).where(EvidenceRecord.case_id == case_id).limit(20))
    ]
    statements = [
        _statement(
            (
                f"The case holds {counts.get('statements')} statements, "
                f"{counts.get('transactions')} transactions, "
                f"{counts.get('findings')} findings, and {counts.get('relationships')} relationships."
            ),
            "verified",
            evidence,
            str(summary["limitations"]),
        )
    ]
    return {"tool": "summarize_case", "payload": summary, "statements": statements, "evidence_ids": evidence}


def _trace(db: Session, principal: Principal, case_id: uuid.UUID) -> dict[str, Any]:
    summary = investigation_service.summary(db, principal, case_id)
    latest = summary.get("latest_trace")
    if not isinstance(latest, dict) or not latest.get("id"):
        statements = [
            _statement(
                "No successful trace is stored for this case.",
                "verified",
                [],
                "A missing trace is a gap, not a finding that funds stopped.",
            )
        ]
        return {
            "tool": "trace_summary",
            "payload": {"reason": "no_successful_trace"},
            "statements": statements,
            "evidence_ids": [],
        }
    trace = analysis_service.get_trace(db, principal, uuid.UUID(str(latest["id"])))
    hop_statements: list[dict[str, Any]] = []
    evidence: list[str] = []
    for raw in _as_list(trace.get("flows")):
        flow = _as_dict(raw)
        source_id = flow.get("source_transaction_id")
        ids = _evidence_ids(db, case_id, [uuid.UUID(str(source_id))]) if source_id else []
        evidence.extend(ids)
        dest = flow.get("to_account_masked") or flow.get("exit_kind")
        hop_statements.append(
            _statement(
                (
                    f"{trace['method_version']} attributed {flow.get('amount')} {flow.get('currency')} "
                    f"from {flow.get('from_account_masked')} to {dest} "
                    f"at layer {flow.get('layer_to')}."
                ),
                str(flow.get("assertion_kind") or "inferred"),
                ids,
                str(trace.get("limitations") or LIMITATION),
            )
        )
    for raw in _as_list(trace.get("residuals")):
        residual = _as_dict(raw)
        hop_statements.append(
            _statement(
                (
                    f"{residual.get('amount')} {residual.get('currency')} remains on "
                    f"{residual.get('account_masked')} as {residual.get('reason')}. "
                    "That residual is not an attributed beneficiary."
                ),
                "inferred",
                evidence[:1],
                str(trace.get("limitations") or LIMITATION),
            )
        )
    if not hop_statements:
        hop_statements.append(
            _statement("The stored trace has no allocated hops.", "inferred", [], LIMITATION)
        )
    return {
        "tool": "trace_summary",
        "payload": trace,
        "statements": hop_statements,
        "evidence_ids": evidence,
    }


def _indicators(db: Session, principal: Principal, case_id: uuid.UUID) -> dict[str, Any]:
    body = analysis_service.list_indicators(db, principal, case_id)
    statements: list[dict[str, Any]] = []
    evidence: list[str] = []
    for raw in _as_list(body.get("items")):
        item = _as_dict(raw)
        support = [uuid.UUID(str(value)) for value in _as_list(item.get("support_transaction_ids"))]
        ids = _evidence_ids(db, case_id, support)
        evidence.extend(ids)
        statements.append(
            _statement(
                (
                    f"Indicator {item.get('code')} matched on {item.get('account_masked')} "
                    f"with {len(support)} support rows under {item.get('method_version')}."
                ),
                str(item.get("assertion_kind") or "inferred"),
                ids,
                str(item.get("limitations") or LIMITATION),
            )
        )
    if not statements:
        statements.append(
            _statement("No indicator rule matched in the latest run.", "verified", [], LIMITATION)
        )
    return {"tool": "list_indicators", "payload": body, "statements": statements, "evidence_ids": evidence}


def _shared(db: Session, principal: Principal, case_id: uuid.UUID) -> dict[str, Any]:
    investigation_service.summary(db, principal, case_id)
    statements_by_account: dict[uuid.UUID, set[uuid.UUID]] = {}
    for statement in db.scalars(
        select(Statement).where(Statement.case_id == case_id, Statement.id.not_in(superseded_statement_ids()))
    ):
        statements_by_account.setdefault(statement.account_id, set()).add(statement.id)
    complaints = list(db.scalars(select(Complaint).where(Complaint.case_id == case_id)))
    items: list[dict[str, Any]] = []
    statements: list[dict[str, Any]] = []
    evidence: list[str] = []
    for account_id, statement_ids in statements_by_account.items():
        if len(statement_ids) < 2:
            continue
        account = db.get(Account, account_id)
        masked = investigation_service._mask(account)
        tx_ids = [
            row.id
            for row in db.scalars(
                select(Transaction)
                .where(Transaction.case_id == case_id, Transaction.statement_id.in_(statement_ids))
                .limit(20)
            )
        ]
        ids = _evidence_ids(db, case_id, tx_ids)
        evidence.extend(ids)
        item = {
            "account_masked": masked,
            "statement_count": len(statement_ids),
            "complaint_references": [row.external_reference for row in complaints],
        }
        items.append(item)
        statements.append(
            _statement(
                (
                    f"The instrument ending {masked[-4:] if masked else '????'} is the subject of "
                    f"{len(statement_ids)} statements in this case."
                ),
                "verified",
                ids,
                "Same printed identifier. This is not a finding that the holders are the same person.",
            )
        )
    if not statements:
        statements.append(
            _statement(
                "No account is the subject of more than one statement in this case.",
                "verified",
                [],
                "Shared identifiers across complaints are listed only when the stored statements show them.",
            )
        )
    payload = {"items": items, "complaint_count": len(complaints)}
    return {
        "tool": "common_beneficiaries",
        "payload": payload,
        "statements": statements,
        "evidence_ids": evidence,
    }


def _infrastructure(db: Session, principal: Principal, case_id: uuid.UUID) -> dict[str, Any]:
    body = infrastructure_service.list_observations(db, principal, case_id)
    dns_rows = [_as_dict(row) for row in _as_list(body.get("dns"))]
    evidence = [str(row.get("id")) for row in dns_rows]
    statements = [
        _statement(
            (
                f"{len(dns_rows)} DNS observations, "
                f"{len(_as_list(body.get('registration')))} registration notes, "
                f"{len(_as_list(body.get('certificates')))} certificate notes, and "
                f"{len(_as_list(body.get('asn')))} ASN notes are stored."
            ),
            "verified",
            evidence[:20],
            str(body.get("limitation") or LIMITATION),
        )
    ]
    for row in dns_rows[:10]:
        statements.append(
            _statement(
                (
                    f"DNS {row.get('rrtype')} for {row.get('domain')} answered "
                    f"{row.get('rdata')} at {row.get('observed_at')}."
                ),
                "verified",
                [str(row.get("id"))],
                "An observation is not a finding of ownership.",
            )
        )
    return {
        "tool": "infrastructure_for_case",
        "payload": body,
        "statements": statements,
        "evidence_ids": evidence[:20],
    }


def _evidence(
    db: Session, principal: Principal, case_id: uuid.UUID, evidence_ids: list[uuid.UUID]
) -> dict[str, Any]:
    investigation_service.summary(db, principal, case_id)
    if not evidence_ids:
        rows = list(db.scalars(select(EvidenceRecord).where(EvidenceRecord.case_id == case_id).limit(20)))
    else:
        rows = list(
            db.scalars(
                select(EvidenceRecord).where(
                    EvidenceRecord.case_id == case_id, EvidenceRecord.id.in_(evidence_ids)
                )
            )
        )
    ids = [str(row.id) for row in rows]
    statements = [
        _statement(
            f"Evidence {row.kind} {row.id} has content hash {row.content_hash[:16]}.",
            "verified",
            [str(row.id)],
            "The hash identifies the stored record. It does not prove a legal conclusion.",
        )
        for row in rows
    ]
    if not statements:
        statements.append(_statement("No matching evidence records are stored.", "verified", [], LIMITATION))
    payload = {
        "items": [
            {
                "id": str(row.id),
                "kind": row.kind,
                "object_id": str(row.object_id),
                "content_hash": row.content_hash,
            }
            for row in rows
        ]
    }
    return {"tool": "list_evidence", "payload": payload, "statements": statements, "evidence_ids": ids}


def known_domains(db: Session, case_id: uuid.UUID) -> set[str]:
    rows = db.execute(
        select(DomainName.name_norm)
        .join(DnsObservation, DnsObservation.domain_id == DomainName.id)
        .where(DnsObservation.case_id == case_id)
    )
    return {str(name) for name in rows.scalars()}

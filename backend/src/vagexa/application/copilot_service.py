"""Authorise, run one allow-listed tool, and store the query."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from vagexa.adapters.persistence.audit import append_audit
from vagexa.adapters.persistence.models import Case, CaseAssignment, CopilotQuery
from vagexa.api.errors import Problem
from vagexa.application.auth_service import Principal
from vagexa.application.case_guard import require_open
from vagexa.domain.authorization import case_role_allows
from vagexa.intelligence.copilot.tools import TOOLS, bundle_hash, cite_ok, run_tool


def _case(
    db: Session, principal: Principal, case_id: uuid.UUID, *, analyse: bool, request_id: str | None
) -> Case:
    case = db.get(Case, case_id)
    assignment = db.get(CaseAssignment, (case_id, principal.id))
    permission = "analysis.run" if analyse else "cases.read"
    if case is None or assignment is None or not case_role_allows(assignment.case_role, permission):
        append_audit(
            db,
            action="copilot.query",
            outcome="denied",
            object_kind="case",
            actor_id=principal.id,
            case_id=case.id if case and assignment else None,
            object_id=str(case_id),
            request_id=request_id,
        )
        if case is None or assignment is None:
            raise Problem(404, "not-found", "Not available", "This case is not available.")
        raise Problem(403, "forbidden", "Not allowed", "You cannot query the copilot on this case.")
    return case


def ask(
    db: Session,
    principal: Principal,
    *,
    case_id: uuid.UUID,
    tool: str,
    question: str | None,
    mode: str,
    evidence_ids: list[uuid.UUID] | None,
    request_id: str | None,
) -> dict[str, object]:
    case = _case(db, principal, case_id, analyse=True, request_id=request_id)
    require_open(case)
    if tool not in TOOLS:
        raise Problem(422, "invalid", "Unknown tool", "The copilot accepts only the allow-listed tools.")
    if mode not in {"deterministic", "assisted"}:
        raise Problem(422, "invalid", "Unknown mode", "Mode is deterministic or assisted.")
    result = run_tool(db, principal, case.id, tool, evidence_ids)
    allowed = set(str(item) for item in result["evidence_ids"])
    statements = cite_ok(list(result["statements"]), allowed)
    digest = bundle_hash({"tool": tool, "payload": result["payload"], "statements": statements})
    response = {
        "mode_requested": mode,
        "mode_used": "deterministic",
        "model_id": None,
        "tools": [tool],
        "statements": statements,
        "evidence_bundle_hash": digest,
        "note": (
            "Assisted narration was not used. The answer is the tool bundle."
            if mode == "assisted"
            else "Deterministic tool output. No model was contacted."
        ),
    }
    row = CopilotQuery(
        case_id=case.id,
        actor_id=principal.id,
        mode=mode,
        question_text=question,
        tool_trace={"tool": tool, "evidence_ids": result["evidence_ids"]},
        evidence_bundle_hash=digest,
        response=response,
        model_id=None,
    )
    db.add(row)
    db.flush()
    append_audit(
        db,
        action="copilot.query",
        outcome="success",
        object_kind="copilot_query",
        actor_id=principal.id,
        case_id=case.id,
        object_id=str(row.id),
        request_id=request_id,
        detail={"tool": tool, "bundle_hash": digest, "mode": "deterministic"},
    )
    payload: dict[str, object] = dict(response)
    payload["id"] = str(row.id)
    return payload


def list_queries(db: Session, principal: Principal, case_id: uuid.UUID) -> dict[str, object]:
    case = _case(db, principal, case_id, analyse=False, request_id=None)
    rows = list(
        db.scalars(
            select(CopilotQuery)
            .where(CopilotQuery.case_id == case.id)
            .order_by(CopilotQuery.created_at.desc())
            .limit(20)
        )
    )
    return {
        "items": [
            {
                "id": str(row.id),
                "mode_used": row.response.get("mode_used"),
                "tools": row.response.get("tools"),
                "created_at": row.created_at.isoformat(),
                "statements": row.response.get("statements"),
            }
            for row in rows
        ]
    }

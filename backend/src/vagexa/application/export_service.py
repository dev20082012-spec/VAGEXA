"""CSV export of stored transactions. Formula prefixes are neutralised."""

from __future__ import annotations

import csv
import io
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from vagexa.adapters.persistence.audit import append_audit
from vagexa.adapters.persistence.models import Account, Case, CaseAssignment, Statement, Transaction
from vagexa.api.errors import Problem
from vagexa.application.auth_service import Principal
from vagexa.application.statement_query import superseded_statement_ids
from vagexa.domain.authorization import case_role_allows
from vagexa.domain.csv_export import csv_cell


def export_transactions(db: Session, principal: Principal, case_id: uuid.UUID, request_id: str | None) -> str:
    case = db.get(Case, case_id)
    assignment = db.get(CaseAssignment, (case_id, principal.id))
    if case is None or assignment is None or not case_role_allows(assignment.case_role, "cases.read"):
        raise Problem(404, "not-found", "Not available", "This case is not available.")
    rows = list(
        db.scalars(
            select(Transaction)
            .join(Statement, Statement.id == Transaction.statement_id)
            .where(
                Transaction.case_id == case.id,
                Statement.id.not_in(superseded_statement_ids()),
            )
            .order_by(Transaction.booking_date, Transaction.line_number)
            .limit(5000)
        )
    )
    statements = (
        {
            row.id: row
            for row in db.scalars(
                select(Statement).where(Statement.id.in_({item.statement_id for item in rows}))
            )
        }
        if rows
        else {}
    )
    account_ids = {item.account_id for item in statements.values()}
    account_ids |= {item.counterparty_account_id for item in rows if item.counterparty_account_id}
    accounts = (
        {row.id: row for row in db.scalars(select(Account).where(Account.id.in_(account_ids)))}
        if account_ids
        else {}
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "transaction_id",
            "booking_date",
            "direction",
            "amount",
            "currency",
            "account_masked",
            "counterparty_masked",
            "reference",
            "source_transaction_id",
        ]
    )
    for row in rows:
        statement = statements.get(row.statement_id)
        account = accounts.get(statement.account_id) if statement else None
        counterparty = accounts.get(row.counterparty_account_id) if row.counterparty_account_id else None
        own = account.account_number_norm or account.vpa_norm if account else ""
        other = (counterparty.account_number_norm or counterparty.vpa_norm) if counterparty else ""
        writer.writerow(
            [
                csv_cell(row.id),
                csv_cell(row.booking_date.isoformat()),
                csv_cell(row.direction),
                csv_cell(f"{Decimal(str(row.amount)):.4f}"),
                csv_cell(str(row.currency).strip()),
                csv_cell(f"****{own[-4:]}" if own else ""),
                csv_cell(f"****{other[-4:]}" if other else ""),
                csv_cell(row.reference_raw or ""),
                csv_cell(row.source_transaction_id or ""),
            ]
        )
    append_audit(
        db,
        action="transactions.export",
        outcome="success",
        object_kind="case",
        actor_id=principal.id,
        case_id=case.id,
        object_id=str(case.id),
        request_id=request_id,
        detail={"row_count": len(rows)},
    )
    return buffer.getvalue()

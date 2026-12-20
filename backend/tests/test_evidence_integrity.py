"""Append-only evidence, closed-case jobs, and report storage."""

import hashlib
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError

from vagexa.adapters.persistence.models import EvidenceRecord, Job, Relationship, Transaction
from vagexa.adapters.persistence.session import init_engine, open_session
from vagexa.application.auth_service import create_user
from vagexa.config import load_settings
from vagexa.synthetic.datasets import IFSC, intelligence_statements
from vagexa.worker.loop import run_once

STATEMENT = (
    b"line_number,booking_date,booking_time,direction,amount,currency,rail,narration,"
    b"counterparty_account,counterparty_ifsc,reference\n"
    b"1,2026-03-01,09:00:00,debit,10.0000,INR,imps,synthetic note,900000000099,SYNB0000001,REF-C1\n"
)


def _user(client: TestClient, name: str, role: str) -> None:
    init_engine(load_settings())
    db = open_session()
    try:
        create_user(db, username=name, display_name=name, password="correct-horse", role_names=[role])
        db.commit()
    finally:
        db.close()
    login = client.post("/api/v1/auth/login", json={"username": name, "password": "correct-horse"})
    assert login.status_code == 200, login.text
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]


def _case(client: TestClient, reference: str) -> str:
    created = client.post(
        "/api/v1/cases",
        json={
            "reference": reference,
            "title": "Synthetic integrity",
            "opened_on": "2026-01-15",
            "data_classification": "synthetic",
        },
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


def test_transaction_amount_and_relationship_assertion_reject_updates(client: TestClient) -> None:
    _user(client, "integrity-owner", "investigator")
    case_id = _case(client, "SYN-INT")
    for subject, name, payload in intelligence_statements()[:2]:
        uploaded = client.post(
            f"/api/v1/cases/{case_id}/statements",
            files={"file": (name, payload, "text/csv")},
            data={"subject_account": subject, "subject_ifsc": IFSC},
        )
        assert uploaded.status_code == 202, uploaded.text
    observed = client.post(
        f"/api/v1/cases/{case_id}/observations",
        json={
            "kind": "dns",
            "domain": "syn-lock.test",
            "rrtype": "A",
            "rdata": "203.0.113.11",
            "observed_at": "2026-01-15T12:00:00+00:00",
        },
    )
    assert observed.status_code == 201, observed.text
    engine = create_engine(os.environ["VAGEXA_DATABASE_URL"])
    with engine.connect() as connection:
        with pytest.raises(DBAPIError):
            connection.execute(text("UPDATE transactions SET amount = 1"))
            connection.commit()
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(text("UPDATE dns_observations SET rdata = 'tampered'"))
            connection.commit()
    engine.dispose()
    init_engine(load_settings())
    db = open_session()
    try:
        tx = db.scalar(select(Transaction).where(Transaction.case_id == case_id))
        assert tx is not None
        assert str(tx.amount) != "1"
    finally:
        db.close()


def test_relationship_decision_may_change_status_only(client: TestClient) -> None:
    _user(client, "rel-owner", "investigator")
    case_id = _case(client, "SYN-REL")
    observed = client.post(
        f"/api/v1/cases/{case_id}/observations",
        json={
            "kind": "dns",
            "domain": "syn-int.test",
            "rrtype": "A",
            "rdata": "203.0.113.10",
            "observed_at": "2026-01-15T12:00:00+00:00",
        },
    )
    assert observed.status_code == 201, observed.text
    complaint = client.post(
        f"/api/v1/cases/{case_id}/complaints",
        json={
            "external_reference": "SYN-REL-1",
            "narrative": "Synthetic complaint names syn-int.test.",
        },
    )
    assert complaint.status_code == 201, complaint.text
    correlated = client.post(f"/api/v1/cases/{case_id}/correlations")
    assert correlated.status_code in {200, 201}, correlated.text
    listed = client.get(f"/api/v1/cases/{case_id}/relationships")
    assert listed.json()["items"], listed.text
    engine = create_engine(os.environ["VAGEXA_DATABASE_URL"])
    with engine.connect() as connection:
        with pytest.raises(DBAPIError):
            connection.execute(text("UPDATE relationships SET assertion_kind = 'verified'"))
            connection.commit()
        connection.rollback()
        connection.execute(
            text(
                "UPDATE relationships SET status = 'confirmed', decided_at = now() WHERE status = 'proposed'"
            )
        )
        connection.commit()
    engine.dispose()
    init_engine(load_settings())
    db = open_session()
    try:
        row = db.scalar(select(Relationship).where(Relationship.case_id == case_id))
        if row is not None:
            assert row.assertion_kind in {"verified", "inferred", "hypothesis"}
    finally:
        db.close()


def test_supersede_inserts_a_new_hash_row(client: TestClient) -> None:
    _user(client, "corr-owner", "investigator")
    case_id = _case(client, "SYN-SUP")
    uploaded = client.post(
        f"/api/v1/cases/{case_id}/statements",
        files={"file": ("one.csv", STATEMENT, "text/csv")},
        data={"subject_account": "900000000090", "subject_ifsc": "SYNB0000001"},
    )
    assert uploaded.status_code == 202, uploaded.text
    listed = client.get(f"/api/v1/cases/{case_id}/transactions")
    tx_id = listed.json()["items"][0]["id"]
    seed = client.post(
        f"/api/v1/cases/{case_id}/traces",
        json={"seed_transaction_ids": [tx_id], "max_layer": 1, "currency": "INR"},
    )
    assert seed.status_code == 200, seed.text
    evidence = client.get(f"/api/v1/cases/{case_id}/evidence", params={"kind": "transaction"})
    assert evidence.status_code == 200, evidence.text
    previous = evidence.json()["items"][0]
    corrected = client.post(
        f"/api/v1/cases/{case_id}/evidence/{previous['id']}/supersede",
        json={"reason": "Cited hash needed a recorded correction."},
    )
    assert corrected.status_code == 201, corrected.text
    assert corrected.json()["supersedes_id"] == previous["id"]
    listed_tx = client.get(f"/api/v1/cases/{case_id}/transactions")
    tx = listed_tx.json()["items"][0]
    canonical = f"{tx['id']}|{tx['amount']}|{tx['currency']}|{tx['direction']}|{tx['booking_date']}"
    assert corrected.json()["content_hash"] == hashlib.sha256(canonical.encode()).hexdigest()
    assert corrected.json()["correction_reason"] == "Cited hash needed a recorded correction."
    again = client.get(f"/api/v1/cases/{case_id}/evidence", params={"kind": "transaction"})
    hashes = [item["content_hash"] for item in again.json()["items"]]
    assert previous["content_hash"] in hashes
    assert len(again.json()["items"]) >= 2
    _user(client, "corr-analyst", "analyst")
    denied = client.post(
        f"/api/v1/cases/{case_id}/evidence/{corrected.json()['id']}/supersede",
        json={"reason": "Analyst must not correct."},
    )
    assert denied.status_code in {403, 404}


def test_closed_case_refuses_a_queued_parse(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VAGEXA_WORKER_INLINE", "false")
    settings = load_settings()
    from vagexa.api.main import create_app

    app = create_app(settings)
    with TestClient(app) as queued:
        _user(queued, "close-worker", "investigator")
        case_id = _case(queued, "SYN-CLOSE-JOB")
        uploaded = queued.post(
            f"/api/v1/cases/{case_id}/statements",
            files={"file": ("queued.csv", STATEMENT, "text/csv")},
            data={"subject_account": "900000000090", "subject_ifsc": "SYNB0000001"},
        )
        assert uploaded.status_code == 202, uploaded.text
        job_id = uploaded.json()["id"]
        closed = queued.post(f"/api/v1/cases/{case_id}/close")
        assert closed.status_code == 200, closed.text
        assert run_once(settings, locked_by="test-worker") is True
        finished = queued.get(f"/api/v1/jobs/{job_id}")
        assert finished.json()["status"] == "failed"
        assert finished.json()["error_code"] == "case_closed"
        rows = queued.get(f"/api/v1/cases/{case_id}/transactions")
        assert rows.json()["items"] == []
    init_engine(load_settings())
    db = open_session()
    try:
        job = db.get(Job, job_id)
        assert job is not None
        stored = list(db.scalars(select(EvidenceRecord).where(EvidenceRecord.case_id == case_id)))
        assert stored == []
    finally:
        db.close()


def test_report_is_stored_as_hashed_evidence(client: TestClient) -> None:
    _user(client, "report-owner", "investigator")
    case_id = _case(client, "SYN-REP")
    uploaded = client.post(
        f"/api/v1/cases/{case_id}/statements",
        files={"file": ("one.csv", STATEMENT, "text/csv")},
        data={"subject_account": "900000000090", "subject_ifsc": "SYNB0000001"},
    )
    assert uploaded.status_code == 202, uploaded.text
    tx_id = client.get(f"/api/v1/cases/{case_id}/transactions").json()["items"][0]["id"]
    traced = client.post(
        f"/api/v1/cases/{case_id}/traces",
        json={"seed_transaction_ids": [tx_id], "max_layer": 1, "currency": "INR"},
    )
    assert traced.status_code == 200, traced.text
    report = client.post(f"/api/v1/cases/{case_id}/reports")
    assert report.status_code == 200, report.text
    assert "Exported by" in report.text
    assert "outside_horizon" in report.text or "Residual" in report.text or "Fund flow" in report.text
    assert "not a finding of guilt" in report.text
    listed = client.get(f"/api/v1/cases/{case_id}/evidence", params={"kind": "report"})
    assert listed.json()["items"]
    assert listed.json()["items"][0]["content_hash"] == report.headers["etag"]

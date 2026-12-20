"""PostgreSQL worker claims queued parse jobs. Payloads stay identifiers."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select

from vagexa.adapters.persistence.models import Job, SourceFile
from vagexa.adapters.persistence.session import init_engine, open_session
from vagexa.api.main import create_app
from vagexa.application.auth_service import create_user
from vagexa.config import load_settings
from vagexa.worker.loop import run_once

STATEMENT = (
    b"line_number,booking_date,booking_time,direction,amount,currency,rail,narration,"
    b"counterparty_account,counterparty_ifsc,reference\n"
    b"1,2026-03-01,09:00:00,debit,10.0000,INR,imps,synthetic note,900000000099,SYNB0000001,REF-W1\n"
)


def _login(client: TestClient, name: str) -> None:
    init_engine(load_settings())
    db = open_session()
    try:
        create_user(
            db,
            username=name,
            display_name=name,
            password="correct-horse",
            role_names=["investigator"],
        )
        db.commit()
    finally:
        db.close()
    login = client.post("/api/v1/auth/login", json={"username": name, "password": "correct-horse"})
    assert login.status_code == 200, login.text
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]


def test_queued_upload_is_claimed_without_account_numbers_in_the_payload(monkeypatch) -> None:
    monkeypatch.setenv("VAGEXA_WORKER_INLINE", "false")
    settings = load_settings()
    assert settings.worker_inline is False
    app = create_app(settings)
    with TestClient(app) as client:
        _login(client, "worker-user")
        created = client.post(
            "/api/v1/cases",
            json={
                "reference": "SYN-WORKER",
                "title": "Synthetic worker",
                "opened_on": "2026-01-15",
                "data_classification": "synthetic",
            },
        )
        assert created.status_code == 201, created.text
        case_id = created.json()["id"]
        uploaded = client.post(
            f"/api/v1/cases/{case_id}/statements",
            files={"file": ("worker.csv", STATEMENT, "text/csv")},
            data={"subject_account": "900000000090", "subject_ifsc": "SYNB0000001"},
        )
        assert uploaded.status_code == 202, uploaded.text
        body = uploaded.json()
        assert body["status"] == "queued"
        job_id = body["id"]
        db = open_session()
        try:
            job = db.get(Job, uuid.UUID(job_id))
            source = db.scalar(select(SourceFile).where(SourceFile.job_id == uuid.UUID(job_id)))
            assert job is not None
            assert source is not None
            payload_text = str(job.payload)
            assert "900000000090" not in payload_text
            assert "subject_account" not in job.payload
            assert source.subject_account == "900000000090"
        finally:
            db.close()
        listed = client.get(f"/api/v1/cases/{case_id}/transactions")
        assert listed.json()["items"] == []
        assert run_once(settings, locked_by="test-worker") is True
        finished = client.get(f"/api/v1/jobs/{job_id}")
        assert finished.status_code == 200, finished.text
        assert finished.json()["status"] == "succeeded"
        rows = client.get(f"/api/v1/cases/{case_id}/transactions")
        assert len(rows.json()["items"]) == 1
        assert "900000000090" not in finished.text

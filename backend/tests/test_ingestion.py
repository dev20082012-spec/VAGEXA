import json
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import DBAPIError

from vagexa.adapters.persistence.models import Transaction
from vagexa.adapters.persistence.session import init_engine, open_session
from vagexa.application.auth_service import create_user
from vagexa.config import load_settings
from vagexa.synthetic.datasets import ground_truth, scenario_bundle

STATEMENT = (
    "line_number,booking_date,booking_time,direction,amount,currency,rail,narration,"
    "counterparty_account,counterparty_ifsc,reference\n"
    "1,2026-03-01,09:00:00,debit,1000.5000,INR,imps,synthetic note,900000000099,SYNB0000001,REF-S1\n"
    "2,2026-03-01,,credit,not-a-number,INR,imps,,900000000098,SYNB0000001,\n"
    "3,2026-03-02,,debit,20.0000,ZZ,imps,,900000000097,SYNB0000001,\n"
)


def _investigator(client: TestClient, name: str = "ingestor") -> None:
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


def _case(client: TestClient, reference: str = "SYN-INGEST") -> str:
    created = client.post(
        "/api/v1/cases",
        json={
            "reference": reference,
            "title": "Synthetic ingestion",
            "opened_on": "2026-01-15",
            "data_classification": "synthetic",
        },
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _upload(client: TestClient, case_id: str, name: str, payload: bytes, **fields: str) -> dict:
    response = client.post(
        f"/api/v1/cases/{case_id}/statements",
        files={"file": (name, payload, "application/octet-stream")},
        data=fields,
    )
    assert response.status_code in {200, 202}, response.text
    return response.json()


def _count(case_id: str) -> int:
    init_engine(load_settings())
    db = open_session()
    try:
        return int(
            db.scalar(select(func.count()).select_from(Transaction).where(Transaction.case_id == case_id))
            or 0
        )
    finally:
        db.close()


def test_statement_csv_keeps_invalid_rows_visible(client: TestClient) -> None:
    _investigator(client)
    case_id = _case(client)
    job = _upload(
        client,
        case_id,
        "statement.csv",
        STATEMENT.encode("utf-8"),
        subject_account="900000000090",
        subject_ifsc="SYNB0000001",
    )
    assert job["status"] == "succeeded_with_errors"
    assert job["summary"]["records_valid"] == 1
    assert job["summary"]["records_invalid"] == 2
    issues = client.get(f"/api/v1/jobs/{job['id']}/issues")
    categories = {item["category"] for item in issues.json()["items"]}
    assert "invalid_amount" in categories
    assert "invalid_currency" in categories
    detail = client.get(f"/api/v1/cases/{case_id}/transactions")
    assert detail.json()["items"][0]["amount"] == "1000.5000"


def test_same_bytes_do_not_double_the_transaction_count(client: TestClient) -> None:
    _investigator(client, "replay")
    case_id = _case(client, "SYN-REPLAY")
    payload = scenario_bundle()["normal.csv"]
    first = _upload(client, case_id, "normal.csv", payload)
    second = _upload(client, case_id, "..\\..\\evil.csv", payload)
    assert second["id"] == first["id"]
    assert second["summary"]["idempotent_replay"] is True
    assert _count(case_id) == 2
    listed = client.get(f"/api/v1/cases/{case_id}/transactions")
    assert len(listed.json()["items"]) == 2


def test_duplicate_source_id_is_explained(client: TestClient) -> None:
    _investigator(client, "dups")
    case_id = _case(client, "SYN-DUP")
    job = _upload(client, case_id, "duplicate.csv", scenario_bundle()["duplicate.csv"])
    assert job["summary"]["records_valid"] == 1
    assert job["summary"]["records_duplicate"] == 1
    issues = client.get(f"/api/v1/jobs/{job['id']}/issues").json()["items"]
    assert issues[0]["category"] == "exact_duplicate"
    changed = (
        "source_transaction_id,source_account,source_ifsc,destination_account,destination_ifsc,"
        "amount,currency,timestamp,transaction_type,payment_reference,status\n"
        "D1,900000000051,SYNB0000001,900000000052,SYNB0000001,99.0000,INR,2026-01-19,imps,REF-D1,posted\n"
    )
    again = _upload(client, case_id, "same-id.csv", changed.encode("utf-8"))
    again_issues = client.get(f"/api/v1/jobs/{again['id']}/issues").json()["items"]
    assert again_issues[0]["category"] == "duplicate_source_id"
    assert _count(case_id) == 1


def test_json_transfer_and_chain(client: TestClient) -> None:
    _investigator(client, "json-user")
    case_id = _case(client, "SYN-JSON")
    job = _upload(client, case_id, "normal.json", scenario_bundle()["normal.json"])
    assert job["status"] == "succeeded"
    assert job["summary"]["records_valid"] == 2
    chain = _upload(client, case_id, "mule_chain.csv", scenario_bundle()["mule_chain.csv"])
    assert chain["summary"]["records_valid"] == 3


def test_malformed_json_and_empty_and_encoding(client: TestClient) -> None:
    _investigator(client, "badfiles")
    case_id = _case(client, "SYN-BAD")
    malformed = _upload(client, case_id, "bad.json", b"{")
    assert malformed["status"] == "failed"
    empty = client.post(
        f"/api/v1/cases/{case_id}/statements",
        files={"file": ("empty.csv", b"", "text/csv")},
    )
    assert empty.status_code == 422
    encoded = _upload(client, case_id, "bad.csv", b"\xff\xfe\x00")
    assert encoded["status"] == "failed"
    assert _count(case_id) == 0


def test_unauthorised_and_cross_case_upload(client: TestClient) -> None:
    _investigator(client, "owner")
    case_id = _case(client, "SYN-OWNER")
    client.post("/api/v1/auth/logout")
    init_engine(load_settings())
    db = open_session()
    try:
        create_user = __import__("vagexa.application.auth_service", fromlist=["create_user"]).create_user
        create_user(
            db,
            username="other",
            display_name="other",
            password="correct-horse",
            role_names=["investigator"],
        )
        create_user(
            db,
            username="reader",
            display_name="reader",
            password="correct-horse",
            role_names=["analyst"],
        )
        db.commit()
    finally:
        db.close()
    login = client.post("/api/v1/auth/login", json={"username": "other", "password": "correct-horse"})
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    denied = client.post(
        f"/api/v1/cases/{case_id}/statements",
        files={"file": ("normal.csv", scenario_bundle()["normal.csv"], "text/csv")},
    )
    assert denied.status_code == 404
    client.post("/api/v1/auth/logout")
    analyst = client.post("/api/v1/auth/login", json={"username": "reader", "password": "correct-horse"})
    client.headers["X-CSRF-Token"] = analyst.json()["csrf_token"]
    own = client.post(
        "/api/v1/cases",
        json={
            "reference": "SYN-READER",
            "title": "Reader",
            "opened_on": "2026-01-15",
            "data_classification": "synthetic",
        },
    )
    assert own.status_code == 403


def test_ground_truth_is_stable() -> None:
    first = scenario_bundle()
    second = scenario_bundle()
    assert first == second
    truth = ground_truth()
    assert truth["data_classification"] == "synthetic"
    assert truth["expected_inserted"]["mule_chain.csv"] == ["C1", "C2", "C3"]
    assert "finding" not in json.dumps(truth).lower() or "not a finding" in json.dumps(truth)


def test_unexpected_column_is_reported(client: TestClient) -> None:
    _investigator(client, "extra")
    case_id = _case(client, "SYN-EXTRA")
    raw = (
        "source_transaction_id,source_account,source_ifsc,destination_account,destination_ifsc,"
        "amount,currency,timestamp,transaction_type,payment_reference,status,surprise\n"
        "X1,900000000091,SYNB0000001,900000000092,SYNB0000001,1.0000,INR,2026-04-01,upi,REF-X1,posted,hello\n"
    )
    job = _upload(client, case_id, "extra.csv", raw.encode("utf-8"))
    assert "surprise" in job["summary"]["unexpected_columns"]
    assert job["summary"]["records_valid"] == 1


def test_reprocess_hides_the_first_parse_and_keeps_the_rows(client: TestClient) -> None:
    _investigator(client, "reprocessor")
    case_id = _case(client, "SYN-REPROCESS")
    payload = (
        b"line_number,booking_date,booking_time,direction,amount,currency,rail,narration,"
        b"counterparty_account,counterparty_ifsc,reference\n"
        b"1,2026-03-01,09:00:00,debit,1000.5000,INR,imps,synthetic note,900000000099,SYNB0000001,REF-R1\n"
        b"2,2026-03-02,10:00:00,credit,20.0000,INR,imps,synthetic note,900000000098,SYNB0000001,REF-R2\n"
    )
    job = _upload(
        client,
        case_id,
        "reprocess.csv",
        payload,
        subject_account="900000000090",
        subject_ifsc="SYNB0000001",
    )
    listed = client.get(f"/api/v1/cases/{case_id}/statements")
    assert listed.status_code == 200, listed.text
    statement_id = listed.json()["items"][0]["id"]
    source = client.get(f"/api/v1/statements/{statement_id}/source")
    assert source.status_code == 200
    assert source.content == payload
    again = client.post(f"/api/v1/statements/{statement_id}/reprocess")
    assert again.status_code == 202, again.text
    assert again.json()["kind"] == "reprocess_statement"
    current = client.get(f"/api/v1/cases/{case_id}/transactions")
    assert len(current.json()["items"]) == job["summary"]["records_valid"]
    all_rows = client.get(f"/api/v1/cases/{case_id}/transactions?include_superseded=true")
    assert len(all_rows.json()["items"]) == job["summary"]["records_valid"] * 2
    current_statements = client.get(f"/api/v1/cases/{case_id}/statements")
    assert len(current_statements.json()["items"]) == 1
    assert current_statements.json()["items"][0]["supersedes_statement_id"] == statement_id
    replay = client.post(f"/api/v1/statements/{statement_id}/reprocess")
    assert replay.status_code == 409


def test_holder_name_and_broken_balance_are_stored(client: TestClient) -> None:
    _investigator(client, "balances")
    case_id = _case(client, "SYN-BALANCE")
    raw = (
        "line_number,booking_date,booking_time,direction,amount,currency,rail,narration,"
        "counterparty_account,counterparty_ifsc,reference,balance_after,holder_name,bank_name\n"
        "1,2026-03-01,09:00:00,credit,100.0000,INR,imps,in,900000000099,SYNB0000001,REF-B1,100.0000,"
        "Synthetic Holder,Synthetic Bank\n"
        "2,2026-03-01,10:00:00,debit,10.0000,INR,imps,out,900000000098,SYNB0000001,REF-B2,50.0000,"
        "Synthetic Holder,Synthetic Bank\n"
    )
    job = _upload(
        client,
        case_id,
        "balances.csv",
        raw.encode("utf-8"),
        subject_account="900000000090",
        subject_ifsc="SYNB0000001",
    )
    assert job["summary"]["records_valid"] == 2
    accounts = client.get(f"/api/v1/cases/{case_id}/accounts")
    assert accounts.status_code == 200, accounts.text
    holders = [
        observation["holder_name_raw"]
        for item in accounts.json()["items"]
        for observation in item["observations"]
        if observation["holder_name_raw"]
    ]
    assert "Synthetic Holder" in holders
    findings = client.get(f"/api/v1/cases/{case_id}/findings")
    kinds = {item["finding_kind"] for item in findings.json()["items"]}
    assert "data_quality" in kinds
    detail = client.get(f"/api/v1/accounts/{accounts.json()['items'][0]['id']}")
    assert detail.status_code == 200
    assert detail.json()["account_number"]


def test_narration_vpa_is_inferred_and_does_not_create_fan_in(client: TestClient) -> None:
    _investigator(client, "narration")
    case_id = _case(client, "SYN-NARRATION")
    raw = (
        "line_number,booking_date,direction,amount,currency,rail,narration\n"
        "1,2026-03-01,debit,10.0000,INR,upi,paid to shop@oksbi\n"
        "2,2026-03-01,debit,11.0000,INR,upi,paid shop@oksbi then other@ybl\n"
        "3,2026-03-01,debit,12.0000,INR,upi,UTR ABCDEF123456 posted\n"
    )
    job = _upload(
        client,
        case_id,
        "narration.csv",
        raw.encode("utf-8"),
        subject_account="900000000090",
        subject_ifsc="SYNB0000001",
    )
    assert job["summary"]["records_valid"] == 3
    rows = client.get(f"/api/v1/cases/{case_id}/transactions").json()["items"]
    by_line = {item["line_number"]: item for item in rows}
    assert by_line[1]["counterparty_resolution"] == "narration_pattern"
    assert by_line[1]["extracted_vpa"] == "shop@oksbi"
    assert by_line[1]["extractor_version"] == "narration_extractor.v1"
    assert by_line[2]["counterparty_resolution"] == "unresolved"
    assert by_line[2]["extracted_vpa"] is None
    assert by_line[3]["extracted_utr"] == "ABCDEF123456"
    assert by_line[3]["reference_raw"] is None
    indicators = client.post(
        f"/api/v1/cases/{case_id}/indicator-runs",
        json={"window_start": "2026-03-01", "window_end": "2026-03-01", "currency": "INR"},
    )
    assert indicators.status_code == 200, indicators.text
    assert indicators.json()["items"] == []


def test_upload_without_subject_is_rejected(client: TestClient) -> None:
    _investigator(client, "nosubject")
    case_id = _case(client, "SYN-NOSUBJECT")
    response = client.post(
        f"/api/v1/cases/{case_id}/statements",
        files={"file": ("statement.csv", STATEMENT.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 422, response.text
    assert _count(case_id) == 0


def test_date_only_row_keeps_a_null_time(client: TestClient) -> None:
    _investigator(client, "dateonly")
    case_id = _case(client, "SYN-DATE")
    payload = (
        "line_number,booking_date,booking_time,direction,amount,currency,rail,narration,"
        "counterparty_account,counterparty_ifsc,reference\n"
        "1,2026-03-01,,debit,10.0000,INR,imps,synthetic note,900000000099,SYNB0000001,REF-D1\n"
    )
    job = _upload(
        client,
        case_id,
        "date.csv",
        payload.encode("utf-8"),
        subject_account="900000000090",
        subject_ifsc="SYNB0000001",
    )
    assert job["summary"]["records_valid"] == 1
    row = client.get(f"/api/v1/cases/{case_id}/transactions").json()["items"][0]
    assert row["booking_time"] is None
    assert row["time_precision"] == "date"


def test_two_holder_observations_both_remain(client: TestClient) -> None:
    _investigator(client, "holders")
    case_id = _case(client, "SYN-HOLDERS")
    first = (
        "line_number,booking_date,booking_time,direction,amount,currency,rail,narration,"
        "counterparty_account,counterparty_ifsc,reference,holder_name,bank_name\n"
        "1,2026-03-01,09:00:00,credit,100.0000,INR,imps,in,900000000099,SYNB0000001,REF-H1,"
        "First Holder,Synthetic Bank\n"
    )
    second = (
        "line_number,booking_date,booking_time,direction,amount,currency,rail,narration,"
        "counterparty_account,counterparty_ifsc,reference,holder_name,bank_name\n"
        "1,2026-03-02,09:00:00,debit,10.0000,INR,imps,out,900000000098,SYNB0000001,REF-H2,"
        "Second Holder,Synthetic Bank\n"
    )
    _upload(
        client,
        case_id,
        "one.csv",
        first.encode("utf-8"),
        subject_account="900000000090",
        subject_ifsc="SYNB0000001",
    )
    _upload(
        client,
        case_id,
        "two.csv",
        second.encode("utf-8"),
        subject_account="900000000090",
        subject_ifsc="SYNB0000001",
    )
    accounts = client.get(f"/api/v1/cases/{case_id}/accounts")
    holders = [
        observation["holder_name_raw"]
        for item in accounts.json()["items"]
        for observation in item["observations"]
        if observation["holder_name_raw"]
    ]
    assert "First Holder" in holders
    assert "Second Holder" in holders


def test_wallet_account_is_rejected() -> None:
    engine = create_engine(os.environ["VAGEXA_DATABASE_URL"])
    with engine.connect() as connection:
        with pytest.raises(DBAPIError):
            connection.execute(
                text(
                    "INSERT INTO accounts (kind, account_number_norm, ifsc_norm) "
                    "VALUES ('wallet', '900000000001', 'SYNB0000001')"
                )
            )
            connection.commit()
        connection.rollback()
    engine.dispose()

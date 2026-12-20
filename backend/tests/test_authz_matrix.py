"""Every case route refuses an unassigned caller without leaking the title."""

from fastapi.testclient import TestClient

from vagexa.adapters.persistence.session import init_engine, open_session
from vagexa.application.auth_service import create_user
from vagexa.config import load_settings

TITLE = "Private matrix title"
UNKNOWN = "00000000-0000-4000-8000-000000000001"


def _user(name: str, role: str) -> None:
    init_engine(load_settings())
    db = open_session()
    try:
        create_user(db, username=name, display_name=name, password="correct-horse", role_names=[role])
        db.commit()
    finally:
        db.close()


def _login(client: TestClient, name: str) -> None:
    login = client.post("/api/v1/auth/login", json={"username": name, "password": "correct-horse"})
    assert login.status_code == 200, login.text
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]


def test_unassigned_user_cannot_see_any_case_route(client: TestClient) -> None:
    _user("matrix-owner", "investigator")
    _user("matrix-outsider", "investigator")
    _user("matrix-admin", "administrator")
    _login(client, "matrix-owner")
    created = client.post(
        "/api/v1/cases",
        json={
            "reference": "SYN-MATRIX",
            "title": TITLE,
            "opened_on": "2026-01-15",
            "data_classification": "synthetic",
        },
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]
    routes: list[tuple[str, str, dict[str, object] | None]] = [
        ("GET", f"/api/v1/cases/{case_id}", None),
        ("POST", f"/api/v1/cases/{case_id}/title", {"title": "Nope"}),
        ("POST", f"/api/v1/cases/{case_id}/close", None),
        ("GET", f"/api/v1/cases/{case_id}/summary", None),
        ("GET", f"/api/v1/cases/{case_id}/entities", None),
        ("GET", f"/api/v1/cases/{case_id}/audit-events", None),
        ("GET", f"/api/v1/cases/{case_id}/evidence", None),
        ("POST", f"/api/v1/cases/{case_id}/evidence/{UNKNOWN}/supersede", {"reason": "no"}),
        ("GET", f"/api/v1/cases/{case_id}/evidence/transaction/{UNKNOWN}", None),
        ("GET", f"/api/v1/cases/{case_id}/gateway-records", None),
        (
            "POST",
            f"/api/v1/cases/{case_id}/gateway-records",
            {
                "source_record_id": "X",
                "payment_reference": "X",
                "payee_account": "900000000099",
                "payee_ifsc": "SYNB0000001",
                "merchant_domain": "syn-x.test",
                "amount": "1.0000",
                "currency": "INR",
                "processed_at": "2026-01-15T03:30:20+00:00",
            },
        ),
        ("GET", f"/api/v1/cases/{case_id}/complaints", None),
        (
            "POST",
            f"/api/v1/cases/{case_id}/complaints",
            {"external_reference": "X", "narrative": "Hidden"},
        ),
        ("GET", f"/api/v1/cases/{case_id}/seed-candidates", None),
        (
            "POST",
            f"/api/v1/cases/{case_id}/complaint-seeds",
            {"complaint_id": UNKNOWN, "transaction_id": UNKNOWN},
        ),
        ("GET", f"/api/v1/cases/{case_id}/complaint-seeds", None),
        ("POST", f"/api/v1/cases/{case_id}/copilot/queries", {"tool": "summarize_case"}),
        ("GET", f"/api/v1/cases/{case_id}/copilot/queries", None),
        ("POST", f"/api/v1/cases/{case_id}/reports", None),
        ("GET", f"/api/v1/cases/{case_id}/transactions.csv", None),
        ("GET", f"/api/v1/cases/{case_id}/annotations", None),
        (
            "POST",
            f"/api/v1/cases/{case_id}/annotations",
            {"target_kind": "case", "target_id": case_id, "body": "Hidden"},
        ),
        ("GET", f"/api/v1/cases/{case_id}/statements", None),
        ("GET", f"/api/v1/cases/{case_id}/accounts", None),
        ("GET", f"/api/v1/cases/{case_id}/transactions", None),
        ("GET", f"/api/v1/cases/{case_id}/transactions/{UNKNOWN}", None),
        ("POST", f"/api/v1/cases/{case_id}/traces", {"seed_transaction_ids": [UNKNOWN]}),
        (
            "POST",
            f"/api/v1/cases/{case_id}/indicator-runs",
            {"window_start": "2026-01-01", "window_end": "2026-01-31"},
        ),
        ("GET", f"/api/v1/cases/{case_id}/indicators", None),
        (
            "POST",
            f"/api/v1/cases/{case_id}/statement-walks",
            {
                "start_account_id": UNKNOWN,
                "direction": "forward",
                "window_start": "2026-01-01",
                "window_end": "2026-01-31",
            },
        ),
        ("GET", f"/api/v1/cases/{case_id}/findings", None),
        ("GET", f"/api/v1/cases/{case_id}/analytical-runs", None),
        ("GET", f"/api/v1/cases/{case_id}/activity", None),
        ("GET", f"/api/v1/cases/{case_id}/financial-summary", None),
        ("POST", f"/api/v1/cases/{case_id}/correlations", None),
        ("GET", f"/api/v1/cases/{case_id}/relationships", None),
        ("GET", f"/api/v1/cases/{case_id}/graph", None),
        ("GET", f"/api/v1/cases/{case_id}/cross-case-signals", None),
        ("GET", f"/api/v1/cases/{case_id}/observations", None),
        (
            "POST",
            f"/api/v1/cases/{case_id}/observations",
            {
                "kind": "dns",
                "domain": "syn-x.test",
                "rrtype": "A",
                "rdata": "203.0.113.10",
                "observed_at": "2026-01-15T03:30:20+00:00",
            },
        ),
        ("POST", f"/api/v1/cases/{case_id}/observations/dns", {"domain": "syn-x.test"}),
    ]
    for name in ("matrix-outsider", "matrix-admin"):
        client.post("/api/v1/auth/logout")
        _login(client, name)
        for method, path, body in routes:
            if method == "GET":
                response = client.get(path)
            else:
                response = client.post(path, json=body)
            assert response.status_code == 404, (
                f"{name} {method} {path} {response.status_code} {response.text}"
            )
            assert TITLE not in response.text

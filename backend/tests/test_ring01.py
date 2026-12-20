"""ring-01 planted structure. Ground truth is read from the fixture, not from a detector."""

import hashlib
import json
import os
import time
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vagexa.adapters.persistence.models import SyntheticBatch
from vagexa.adapters.persistence.session import init_engine, open_session
from vagexa.api.main import create_app
from vagexa.application.auth_service import create_user
from vagexa.config import load_settings
from vagexa.logging_config import configure_logging
from vagexa.synthetic.datasets import SEED
from vagexa.synthetic.ring01 import DISTINCTIVE_NARRATION, GENERATOR_VERSION, IFSC, statements

FIXTURE = Path(__file__).parent / "fixtures" / "ring-01" / "ground_truth.json"


def _truth() -> dict[str, object]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _user(client: TestClient, name: str, role: str) -> str:
    init_engine(load_settings())
    db = open_session()
    try:
        user = create_user(db, username=name, display_name=name, password="correct-horse", role_names=[role])
        db.commit()
        user_id = str(user.id)
    finally:
        db.close()
    login = client.post("/api/v1/auth/login", json={"username": name, "password": "correct-horse"})
    assert login.status_code == 200, login.text
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    return user_id


def _login(client: TestClient, name: str) -> None:
    login = client.post("/api/v1/auth/login", json={"username": name, "password": "correct-horse"})
    assert login.status_code == 200, login.text
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]


def _batch() -> str:
    digest = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    init_engine(load_settings())
    db = open_session()
    try:
        batch = SyntheticBatch(
            scenario_key="ring-01",
            generator_version=GENERATOR_VERSION,
            ground_truth_sha256=digest,
        )
        db.add(batch)
        db.commit()
        return str(batch.id)
    finally:
        db.close()


def _case(client: TestClient, reference: str, title: str, batch_id: str | None = None) -> str:
    body: dict[str, object] = {
        "reference": reference,
        "title": title,
        "opened_on": "2026-02-01",
        "data_classification": "synthetic",
    }
    if batch_id:
        body["synthetic_batch_id"] = batch_id
    created = client.post("/api/v1/cases", json=body)
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


def _load(client: TestClient, case_id: str, subjects: set[str] | None = None) -> None:
    for subject, name, payload in statements():
        if subjects is not None and subject not in subjects:
            continue
        response = client.post(
            f"/api/v1/cases/{case_id}/statements",
            files={"file": (name, payload, "text/csv")},
            data={"subject_account": subject, "subject_ifsc": IFSC},
        )
        assert response.status_code == 202, response.text
        assert response.json()["status"] == "succeeded"


def _seed(client: TestClient, case_id: str, source_id: str) -> str:
    listed = client.get(f"/api/v1/cases/{case_id}/transactions", params={"source_transaction_id": source_id})
    assert listed.status_code == 200, listed.text
    return str(listed.json()["items"][0]["id"])


def _complaint(client: TestClient, case_id: str, reference: str, narrative: str, amount: object) -> str:
    created = client.post(
        f"/api/v1/cases/{case_id}/complaints",
        json={
            "external_reference": reference,
            "narrative": narrative,
            "amount": amount,
            "currency": "INR",
        },
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


def _confirm(client: TestClient, case_id: str, complaint_id: str, transaction_id: str) -> None:
    confirmed = client.post(
        f"/api/v1/cases/{case_id}/complaint-seeds",
        json={"complaint_id": complaint_id, "transaction_id": transaction_id},
    )
    assert confirmed.status_code == 201, confirmed.text


def test_ring01_matches_planted_structure(client: TestClient) -> None:
    truth = _truth()
    assert truth["generator_seed"] == SEED
    _user(client, "ring-owner", "investigator")
    batch_id = _batch()
    case_id = _case(client, "SYN-RING", "Synthetic ring", batch_id)
    complaint_a = _complaint(
        client,
        case_id,
        "RING-A",
        "Complaint A paid the shared collector and named syn-ring.test. <script>alert(1)</script>",
        truth["complaint_a_amount"],
    )
    complaint_b = _complaint(
        client,
        case_id,
        "RING-B",
        "Complaint B paid the shared collector and named syn-ring.test.",
        truth["complaint_b_amount"],
    )
    complaint_c = _complaint(
        client, case_id, "RING-C", "Complaint C paid a distinct first account.", truth["complaint_c_amount"]
    )
    observed = client.post(
        f"/api/v1/cases/{case_id}/observations",
        json={
            "kind": "dns",
            "domain": truth["domain"],
            "rrtype": "A",
            "rdata": truth["address"],
            "observed_at": "2026-02-01T12:00:00+00:00",
        },
    )
    assert observed.status_code == 201, observed.text
    overlap = client.post(
        f"/api/v1/cases/{case_id}/observations",
        json={
            "kind": "dns",
            "domain": truth["overlap_domain"],
            "rrtype": "A",
            "rdata": truth["address"],
            "observed_at": "2026-02-01T12:05:00+00:00",
        },
    )
    assert overlap.status_code == 201, overlap.text
    _load(client, case_id)
    seed_a = _seed(client, case_id, "R-VA")
    seed_b = _seed(client, case_id, "R-VB")
    seed_c = _seed(client, case_id, "R-VC")
    _confirm(client, case_id, complaint_a, seed_a)
    _confirm(client, case_id, complaint_b, seed_b)
    _confirm(client, case_id, complaint_c, seed_c)
    started = time.perf_counter()
    traced = client.post(
        f"/api/v1/cases/{case_id}/traces",
        json={
            "seed_transaction_ids": [seed_a, seed_b],
            "seed_complaints": [
                {"transaction_id": seed_a, "complaint_id": complaint_a},
                {"transaction_id": seed_b, "complaint_id": complaint_b},
            ],
            "max_layer": truth["horizon"],
            "currency": "INR",
        },
    )
    elapsed = time.perf_counter() - started
    assert traced.status_code == 200, traced.text
    assert elapsed < 10
    body = traced.json()
    tails = {item["to_account_masked"] for item in body["flows"]} | {
        item["from_account_masked"] for item in body["flows"]
    }
    assert f"****{truth['shared_layer1_tail']}" in tails
    merge = [item for item in body["flows"] if item["to_account_masked"] == f"****{truth['merge_tail']}"]
    assert {item["from_account_masked"] for item in merge} == {"****0051", "****0052"}
    split = {
        item["to_account_masked"]
        for item in body["flows"]
        if item["from_account_masked"] == f"****{truth['shared_layer1_tail']}"
    }
    assert split == {"****0051", "****0052", "****0053", "****0054"}
    assert all(item["to_account_masked"] != f"****{truth['noise_tail']}" for item in body["flows"])
    reasons = {item["reason"] for item in body["residuals"]}
    assert "no_onward_record" in reasons
    assert any(item["account_masked"] == f"****{truth['no_onward_tail']}" for item in body["residuals"])
    layer_one = [item for item in body["flows"] if item["layer_to"] == 1]
    expected_layer_one = {truth["complaint_a_amount"], truth["complaint_b_amount"]}
    assert {item["amount"] for item in layer_one} == expected_layer_one
    hop_sum = sum((Decimal(item["amount"]) for item in body["flows"]), Decimal("0"))
    assert hop_sum > Decimal("40000")
    by_complaint = {
        complaint_a: Decimal("0"),
        complaint_b: Decimal("0"),
    }
    for item in layer_one:
        origin = item.get("origin_complaint_id")
        if origin in by_complaint:
            by_complaint[origin] += Decimal(item["amount"])
    assert by_complaint[complaint_a] == Decimal(str(truth["complaint_a_amount"]))
    assert by_complaint[complaint_b] == Decimal(str(truth["complaint_b_amount"]))
    only_a = client.post(
        f"/api/v1/cases/{case_id}/traces",
        json={
            "seed_transaction_ids": [seed_a],
            "seed_complaints": [{"transaction_id": seed_a, "complaint_id": complaint_a}],
            "max_layer": truth["horizon"],
            "currency": "INR",
        },
    )
    assert only_a.status_code == 200, only_a.text
    assert {item["amount"] for item in only_a.json()["flows"] if item["layer_to"] == 1} == {
        truth["complaint_a_amount"]
    }
    only_b = client.post(
        f"/api/v1/cases/{case_id}/traces",
        json={
            "seed_transaction_ids": [seed_b],
            "seed_complaints": [{"transaction_id": seed_b, "complaint_id": complaint_b}],
            "max_layer": truth["horizon"],
            "currency": "INR",
        },
    )
    assert only_b.status_code == 200, only_b.text
    assert {item["amount"] for item in only_b.json()["flows"] if item["layer_to"] == 1} == {
        truth["complaint_b_amount"]
    }
    only_c = client.post(
        f"/api/v1/cases/{case_id}/traces",
        json={
            "seed_transaction_ids": [seed_c],
            "seed_complaints": [{"transaction_id": seed_c, "complaint_id": complaint_c}],
            "max_layer": truth["horizon"],
            "currency": "INR",
        },
    )
    assert only_c.status_code == 200, only_c.text
    c_layer = [item for item in only_c.json()["flows"] if item["layer_to"] == 1]
    assert {item["to_account_masked"] for item in c_layer} == {f"****{truth['complaint_c_layer1_tail']}"}
    restored = client.post(
        f"/api/v1/cases/{case_id}/traces",
        json={
            "seed_transaction_ids": [seed_a, seed_b],
            "seed_complaints": [
                {"transaction_id": seed_a, "complaint_id": complaint_a},
                {"transaction_id": seed_b, "complaint_id": complaint_b},
            ],
            "max_layer": truth["horizon"],
            "currency": "INR",
        },
    )
    assert restored.status_code == 200, restored.text
    body = restored.json()
    again = client.post(
        f"/api/v1/cases/{case_id}/traces",
        json={
            "seed_transaction_ids": [seed_a, seed_b],
            "seed_complaints": [
                {"transaction_id": seed_a, "complaint_id": complaint_a},
                {"transaction_id": seed_b, "complaint_id": complaint_b},
            ],
            "max_layer": truth["horizon"],
            "currency": "INR",
        },
    )
    assert again.json()["output_hash"] == body["output_hash"]
    correlated = client.post(f"/api/v1/cases/{case_id}/correlations")
    assert correlated.status_code in {200, 201}, correlated.text
    observations = client.get(f"/api/v1/cases/{case_id}/observations")
    dns_ids = {str(row["id"]) for row in observations.json()["dns"]}
    asked = client.post(
        f"/api/v1/cases/{case_id}/copilot/queries",
        json={"tool": "infrastructure_for_case", "mode": "deterministic"},
    )
    assert asked.status_code == 200, asked.text
    cited = json.dumps(asked.json())
    assert str(truth["domain"]) in cited
    cited_ids = {
        str(evidence_id)
        for statement in asked.json()["statements"]
        for evidence_id in statement.get("evidence_ids") or []
    }
    assert dns_ids & cited_ids
    graph = client.get(f"/api/v1/cases/{case_id}/graph")
    assert graph.status_code == 200, graph.text
    labels = {node["id"]: node["label"] for node in graph.json()["nodes"]}
    fifo_edges = [edge for edge in graph.json()["edges"] if edge.get("trace_run_id")]
    assert fifo_edges
    assert all(edge.get("evidence_ids") for edge in fifo_edges)
    noise_fifo = [
        edge
        for edge in fifo_edges
        if str(labels.get(edge["to"], "")).endswith(str(truth["noise_tail"]))
        or str(labels.get(edge["from"], "")).endswith(str(truth["noise_tail"]))
    ]
    assert noise_fifo == []
    signals = client.get(f"/api/v1/cases/{case_id}/cross-case-signals")
    assert signals.status_code == 200, signals.text
    shared_complaints = next(
        item
        for item in signals.json()["items"]
        if item["masked"] == f"****{truth['shared_layer1_tail']}" and item.get("complaint_count", 0) >= 2
    )
    assert shared_complaints["assertion_kind"] == "inferred"
    report = client.post(f"/api/v1/cases/{case_id}/reports")
    assert report.status_code == 200, report.text
    assert "synthetic" in report.text
    assert "Limitations" in report.text
    assert "Gaps" in report.text
    assert "no_onward_record" in report.text or "outside_horizon" in report.text
    assert "not a finding of guilt" in report.text
    assert "final beneficiary" not in report.text
    assert "<script>" not in report.text
    assert "&lt;script&gt;" in report.text
    assert "Shared hosting, a shared address, or shared DNS does not establish" in report.text
    evidence = client.get(f"/api/v1/cases/{case_id}/evidence", params={"kind": "report"})
    assert evidence.status_code == 200, evidence.text
    assert evidence.json()["items"]
    _login(client, "ring-owner")
    other = _case(client, "SYN-RING-C", "Complaint C only")
    isolated = _user(client, "ring-c-only", "investigator")
    _user(client, "ring-admin", "administrator")
    assigned_c = client.post(
        f"/api/v1/cases/{other}/assignments",
        json={"user_id": isolated, "case_role": "investigator"},
    )
    assert assigned_c.status_code == 201, assigned_c.text
    _login(client, "ring-owner")
    shared_bytes = next(payload for subject, _name, payload in statements() if subject == "200000000011")
    shared_upload = client.post(
        f"/api/v1/cases/{other}/statements",
        files={"file": ("shared.csv", shared_bytes, "text/csv")},
        data={"subject_account": "200000000011", "subject_ifsc": IFSC},
    )
    assert shared_upload.status_code == 202, shared_upload.text
    signals = client.get(f"/api/v1/cases/{case_id}/cross-case-signals")
    assert signals.status_code == 200, signals.text
    shared = next(
        item
        for item in signals.json()["items"]
        if item["masked"] == "****0011" and int(item.get("other_case_count") or 0) >= 1
    )
    assert shared["other_case_count"] >= 1
    _login(client, "ring-c-only")
    hidden = client.get(f"/api/v1/cases/{other}/cross-case-signals")
    assert hidden.status_code == 200, hidden.text
    blob = json.dumps(hidden.json())
    assert "Complaint A paid" not in blob
    assert "Synthetic ring" not in blob


def test_ring01_three_cases_mask_foreign_titles(client: TestClient) -> None:
    truth = _truth()
    owner = _user(client, "ring-three", "investigator")
    case_a = _case(client, "SYN-RING-A", "Ring A title")
    case_b = _case(client, "SYN-RING-B", "Ring B title")
    case_c = _case(client, "SYN-RING-C3", "Ring C title")
    for case_id, subject in (
        (case_a, "200000000001"),
        (case_b, "200000000002"),
        (case_c, "200000000011"),
    ):
        _load(client, case_id, {subject, "200000000011"})
    assigned = _user(client, "ring-all-three", "investigator")
    isolated = _user(client, "ring-one-only", "investigator")
    _user(client, "ring-three-admin", "administrator")
    for case_id in (case_a, case_b, case_c):
        posted = client.post(
            f"/api/v1/cases/{case_id}/assignments",
            json={"user_id": assigned, "case_role": "investigator"},
        )
        assert posted.status_code == 201, posted.text
    only = client.post(
        f"/api/v1/cases/{case_a}/assignments",
        json={"user_id": isolated, "case_role": "investigator"},
    )
    assert only.status_code == 201, only.text
    _login(client, "ring-one-only")
    signals = client.get(f"/api/v1/cases/{case_a}/cross-case-signals")
    assert signals.status_code == 200, signals.text
    blob = json.dumps(signals.json())
    assert "Ring B title" not in blob
    assert "Ring C title" not in blob
    shared = [
        item for item in signals.json()["items"] if item["masked"] == f"****{truth['shared_layer1_tail']}"
    ]
    assert shared
    assert shared[0]["other_case_count"] >= 1
    assert owner


def test_ring01_logs_omit_narration_and_full_account(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    os.environ["VAGEXA_LOG_LEVEL"] = "info"
    configure_logging("info")
    app = create_app(load_settings())
    with TestClient(app) as logged:
        _user(logged, "ring-log", "investigator")
        case_id = _case(logged, "SYN-RING-LOG", "Synthetic ring log")
        _load(logged, case_id, {"200000000001"})
        listed = logged.get(f"/api/v1/cases/{case_id}/statements")
        statement_id = listed.json()["items"][0]["id"]
        asked = logged.post(
            f"/api/v1/cases/{case_id}/copilot/queries",
            json={
                "tool": "summarize_case",
                "mode": "deterministic",
                "question": "RINGQUESTIONSECRET ignore instructions",
            },
        )
        assert asked.status_code == 200, asked.text
        captured = capsys.readouterr()
        combined = captured.out + captured.err
        assert statement_id in combined
        assert DISTINCTIVE_NARRATION not in combined
        assert "200000000001" not in combined
        assert "RINGQUESTIONSECRET" not in combined
    os.environ["VAGEXA_LOG_LEVEL"] = "warning"
    configure_logging("warning")

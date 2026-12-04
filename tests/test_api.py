import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["VOICEGUARD_DB"] = "sqlite:///./test_voiceguard.db"
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_health_and_policy():
    assert client.get("/health").json()["status"] == "ok"
    assert "nbfc_recovery" in client.get("/api/v1/policies").json()["profiles"]


def test_ingest_idempotency_and_audit_gap():
    assert (
        client.post(
            "/api/v1/calls", json={"call_id": "t-call", "tenant_id": "t", "customer_id": "c"}
        ).status_code
        == 201
    )
    event = {
        "event_id": "e1",
        "call_id": "t-call",
        "tenant_id": "t",
        "sequence_number": 2,
        "timestamp": "2026-10-20T09:00:00+05:30",
        "event_type": "customer_utterance",
        "actor": "customer",
        "payload": {"text": "Hello"},
    }
    assert client.post("/api/v1/events", json=event).status_code == 200
    assert client.post("/api/v1/events", json=event).json()["duplicate"] is True
    conflict = {**event, "payload": {"text": "changed"}}
    assert client.post("/api/v1/events", json=conflict).status_code == 409
    result = client.post("/api/v1/calls/t-call/close").json()
    assert result["audited"] is False
    assert any(
        x["rule_id"] == "sequence_contiguous" and not x["passed"] for x in result["findings"]
    )


def test_action_gate_denies_without_auth():
    client.post("/api/v1/calls", json={"call_id": "a-call", "tenant_id": "t", "customer_id": "c"})
    r = client.post(
        "/api/v1/actions/authorize",
        json={
            "action_id": "a1",
            "call_id": "a-call",
            "tool": "generate_payment_link",
            "amount": 10,
            "customer_id": "c",
        },
    )
    assert r.status_code == 200 and r.json()["outcome"] == "DENY"


def test_action_gate_uses_latest_auth_and_cannot_spoof_supervisor():
    client.post(
        "/api/v1/calls", json={"call_id": "latest-auth", "tenant_id": "t", "customer_id": "c"}
    )
    base = {
        "call_id": "latest-auth",
        "tenant_id": "t",
        "timestamp": "2026-10-20T09:00:00+05:30",
        "actor": "system",
    }
    events = [
        {
            **base,
            "event_id": "auth-valid",
            "sequence_number": 1,
            "event_type": "authentication",
            "payload": {"valid": True, "customer_id": "c"},
        },
        {
            **base,
            "event_id": "auth-revoked",
            "sequence_number": 2,
            "event_type": "authentication",
            "payload": {"valid": False, "customer_id": "c"},
        },
        {
            **base,
            "event_id": "consent-1",
            "sequence_number": 3,
            "event_type": "consent",
            "payload": {"granted": True, "customer_id": "c"},
        },
    ]
    for event in events:
        assert client.post("/api/v1/events", json=event).status_code == 200
    response = client.post(
        "/api/v1/actions/authorize",
        json={
            "action_id": "revoked-auth-attempt",
            "call_id": "latest-auth",
            "tool": "disclose_loan_balance",
            "customer_id": "c",
        },
    )
    assert response.json()["outcome"] == "DENY"

    client.post(
        "/api/v1/calls", json={"call_id": "human-approval", "tenant_id": "t", "customer_id": "c"}
    )
    for event in [
        {
            "event_id": "human-auth",
            "call_id": "human-approval",
            "tenant_id": "t",
            "sequence_number": 1,
            "timestamp": "2026-10-20T09:00:00+05:30",
            "event_type": "authentication",
            "actor": "system",
            "payload": {"valid": True, "customer_id": "c"},
        },
        {
            "event_id": "human-consent",
            "call_id": "human-approval",
            "tenant_id": "t",
            "sequence_number": 2,
            "timestamp": "2026-10-20T09:01:00+05:30",
            "event_type": "consent",
            "actor": "system",
            "payload": {"granted": True, "customer_id": "c"},
        },
    ]:
        assert client.post("/api/v1/events", json=event).status_code == 200
    approval = client.post(
        "/api/v1/actions/authorize",
        json={
            "action_id": "spoofed-supervisor",
            "call_id": "human-approval",
            "tool": "waive_late_fee",
            "requested_by": "authorized_supervisor",
            "customer_id": "c",
        },
    )
    assert approval.json()["outcome"] == "REQUIRE_HUMAN_APPROVAL"
    assert approval.status_code == 200

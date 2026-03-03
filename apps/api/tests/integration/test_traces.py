from __future__ import annotations

from uuid import UUID

from fastapi.testclient import TestClient

_TRACEPARENT = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


def _create_trace(client: TestClient) -> dict[str, object]:
    response = client.post(
        "/api/v1/traces",
        json={
            "policy_id": "policy.trace",
            "policy_ver": 7,
            "context_bundle_hash": "ctx-123",
        },
        headers={"traceparent": _TRACEPARENT},
    )
    assert response.status_code == 201
    assert response.headers["traceparent"] == _TRACEPARENT
    return response.json()


def test_create_trace_uses_header_traceparent(client: TestClient) -> None:
    created = _create_trace(client)
    trace_id = UUID(str(created["id"]))

    assert created["traceparent"] == _TRACEPARENT

    fetched = client.get(f"/api/v1/traces/{trace_id}")
    assert fetched.status_code == 200
    body = fetched.json()
    assert body["traceparent"] == _TRACEPARENT
    assert body["event_count"] == 0


def test_append_event_is_idempotent_and_replay_exact(client: TestClient) -> None:
    created = _create_trace(client)
    trace_id = UUID(str(created["id"]))
    body = {
        "kind": "tool.call.started",
        "payload": {"tool": "search"},
        "idempotency_key": "tool-1",
    }

    first = client.post(f"/api/v1/traces/{trace_id}/events", json=body)
    second = client.post(f"/api/v1/traces/{trace_id}/events", json=body)

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["seq"] == 1
    assert second.json()["seq"] == 1

    completed = client.post(
        f"/api/v1/traces/{trace_id}/events",
        json={
            "kind": "tool.call.completed",
            "payload": {"tool": "search", "ok": True},
            "idempotency_key": "tool-2",
        },
    )
    assert completed.status_code == 201
    assert completed.json()["seq"] == 2

    fetched = client.get(f"/api/v1/traces/{trace_id}")
    assert fetched.status_code == 200
    assert fetched.json()["event_count"] == 2

    replay = client.get(f"/api/v1/traces/{trace_id}/replay")
    assert replay.status_code == 200
    assert replay.json()["steps"] == [
        {"kind": "tool.call", "seq_from": 1, "seq_to": 2, "event_count": 2}
    ]


def test_audit_returns_write_packet_and_ignores_invalid_as_of(client: TestClient) -> None:
    created = _create_trace(client)
    trace_id = UUID(str(created["id"]))

    appended = client.post(
        f"/api/v1/traces/{trace_id}/events",
        json={
            "kind": "write.committed",
            "payload": {"resource_kind": "fact", "resource_id": "f-1"},
            "idempotency_key": "write-1",
        },
    )
    assert appended.status_code == 201

    audit = client.get(f"/api/v1/traces/{trace_id}/audit", params={"as_of": "not-a-date"})
    assert audit.status_code == 200
    packet = audit.json()
    assert packet["trace_id"] == str(trace_id)
    assert packet["view_ver"] == 1
    assert packet["why"]["event_count"] == 1
    assert packet["writes"] == [
        {
            "seq": 1,
            "kind": "write.committed",
            "payload": {"resource_kind": "fact", "resource_id": "f-1"},
        }
    ]


def test_trace_errors_surface_404_and_422(client: TestClient) -> None:
    missing = UUID("00000000-0000-0000-0000-000000000099")

    not_found = client.get(f"/api/v1/traces/{missing}")
    invalid = client.post(
        f"/api/v1/traces/{missing}/events",
        json={
            "kind": "not.valid",
            "payload": {},
            "idempotency_key": "x",
        },
    )

    assert not_found.status_code == 404
    assert invalid.status_code == 422

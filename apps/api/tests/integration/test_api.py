from __future__ import annotations


def test_healthz_liveness(client) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_append_and_list_events(client) -> None:
    create_response = client.post(
        "/api/v1/events",
        json={"stream": "orders", "kind": "created", "payload": {"id": "o1"}},
    )
    assert create_response.status_code == 201

    list_response = client.get("/api/v1/events", params={"stream": "orders"})
    assert list_response.status_code == 200
    payload = list_response.json()
    assert len(payload) == 1
    assert payload[0]["kind"] == "created"


def test_clock_uses_stream_events(client, seeded_events) -> None:
    del seeded_events
    response = client.get("/api/v1/events/clock", params={"stream": "test-stream"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "event-stream"
    assert payload["now"].startswith("2025-01-01T12:01:00")


def test_invalid_event_returns_422(client) -> None:
    response = client.post(
        "/api/v1/events",
        json={"stream": "bad stream!", "kind": "x", "payload": {}},
    )
    assert response.status_code == 422
    body = response.json()
    assert "status" in body
    assert body["status"] == 422


def test_openapi_at_versioned_url(client) -> None:
    response = client.get("/api/v1/openapi.json")
    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["version"] == "0.1.0"

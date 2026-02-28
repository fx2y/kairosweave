from __future__ import annotations


def test_health_returns_db_ok(client) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["db_ok"] is True


def test_append_and_list_events(client) -> None:
    create_response = client.post(
        "/events",
        json={"stream": "orders", "kind": "created", "payload": {"id": "o1"}},
    )
    assert create_response.status_code == 201

    list_response = client.get("/events", params={"stream": "orders"})
    assert list_response.status_code == 200
    payload = list_response.json()
    assert len(payload) == 1
    assert payload[0]["kind"] == "created"


def test_clock_uses_stream_events(client, seeded_events) -> None:
    del seeded_events
    response = client.get("/events/clock", params={"stream": "test-stream"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "event-stream"
    assert payload["now"].startswith("2025-01-01T12:01:00")

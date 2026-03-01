from __future__ import annotations

import os
from datetime import datetime
from hashlib import sha256

import httpx


def main() -> None:
    api_port = os.environ.get("API_PORT", "8000")
    base_url = f"http://127.0.0.1:{api_port}"
    stream = f"e2e-{datetime.now().strftime('%Y%m%d%H%M%S')}"

    create_resp = httpx.post(
        f"{base_url}/api/v1/events",
        json={"stream": stream, "kind": "e2e-smoke", "payload": {"ok": True}},
        timeout=10,
    )
    create_resp.raise_for_status()

    list_resp = httpx.get(f"{base_url}/api/v1/events", params={"stream": stream}, timeout=10)
    list_resp.raise_for_status()
    events = list_resp.json()
    if len(events) != 1:
        raise RuntimeError(f"expected 1 event, got {len(events)}")

    clock_resp = httpx.get(f"{base_url}/api/v1/events/clock", params={"stream": stream}, timeout=10)
    clock_resp.raise_for_status()
    clock = clock_resp.json()
    if clock.get("source") != "event-stream":
        raise RuntimeError("clock did not resolve from event stream")

    # Content ingest idempotency smoke (G-CY1A-03)
    payload = f"e2e-smoke-content-{stream}".encode()
    sha = sha256(payload).hexdigest()
    ingest1 = httpx.post(
        f"{base_url}/api/v1/content",
        data={"media_type": "text/plain"},
        files={"file": payload},
        timeout=10,
    )
    ingest1.raise_for_status()
    if ingest1.status_code != 201:
        raise RuntimeError(f"first ingest expected 201, got {ingest1.status_code}")
    content_id = ingest1.json()["id"]

    ingest2 = httpx.post(
        f"{base_url}/api/v1/content",
        data={"media_type": "text/plain"},
        files={"file": payload},
        timeout=10,
    )
    if ingest2.status_code != 200 or ingest2.json()["id"] != content_id:
        raise RuntimeError("second ingest must return 200 with same id")

    get_resp = httpx.get(f"{base_url}/api/v1/content/{content_id}", timeout=10)
    get_resp.raise_for_status()
    if get_resp.json()["sha256"] != sha:
        raise RuntimeError("GET /content/{id} sha256 mismatch")

    print("e2e-smoke=ok")


if __name__ == "__main__":
    main()

from __future__ import annotations

import os
from datetime import datetime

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

    print("e2e-smoke=ok")


if __name__ == "__main__":
    main()

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import UTC, datetime

API_BASE = os.getenv("API_BASE", "http://127.0.0.1:8000")


def _post(path: str, payload: dict[str, object]) -> tuple[int, dict[str, object]]:
    req = urllib.request.Request(
        f"{API_BASE}{path}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as resp:  # noqa: S310
            body = json.loads(resp.read().decode())
            return resp.getcode(), body
    except urllib.error.HTTPError as exc:
        body = exc.read().decode()
        try:
            return exc.code, json.loads(body)
        except json.JSONDecodeError:
            return exc.code, {"detail": body}


def _seed_trace(idx: int) -> str:
    status, created = _post(
        "/api/v1/traces",
        {
            "policy_id": f"policy.contract.seed.{idx}",
            "policy_ver": 1,
            "context_bundle_hash": f"ctx-contract-seed-{idx}",
        },
    )
    if status != 201:
        raise RuntimeError(f"seed trace create failed: {status} {created}")
    trace_id = str(created["id"])
    events = [
        {
            "kind": "policy.eval.started",
            "payload": {"policy_id": f"policy.contract.seed.{idx}"},
            "idempotency_key": f"contract-seed-{idx}-1",
        },
        {
            "kind": "policy.eval.completed",
            "payload": {"decision": "allow"},
            "idempotency_key": f"contract-seed-{idx}-2",
        },
        {
            "kind": "write.committed",
            "payload": {"resource_kind": "fact", "resource_id": f"seed-{idx}"},
            "idempotency_key": f"contract-seed-{idx}-3",
        },
    ]
    for event in events:
        event_status, event_body = _post(f"/api/v1/traces/{trace_id}/events", event)
        if event_status != 201:
            raise RuntimeError(f"seed trace event failed: {event_status} {event_body}")
    return trace_id


def main() -> None:
    trace_ids = [_seed_trace(i) for i in range(1, 4)]

    as_of = datetime(2031, 1, 1, tzinfo=UTC).isoformat()
    status, snap = _post("/api/v1/worldmodel/snapshot/build", {"as_of": as_of})
    if status != 200:
        raise RuntimeError(f"snapshot seed failed: {status} {snap}")
    snapshot_id = str(snap["snapshot_id"])

    emb_status, emb = _post("/api/v1/worldmodel/embedding/build", {"snapshot_id": snapshot_id})
    if emb_status != 200:
        raise RuntimeError(f"embedding seed failed: {emb_status} {emb}")

    prec_status, prec = _post(
        "/api/v1/worldmodel/precedents",
        {
            "trace_id": trace_ids[0],
            "snapshot_id": snapshot_id,
            "as_of": as_of,
            "k": 3,
        },
    )
    if prec_status != 200:
        raise RuntimeError(f"precedent seed failed: {prec_status} {prec}")


if __name__ == "__main__":
    main()

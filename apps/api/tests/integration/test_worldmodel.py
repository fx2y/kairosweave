from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from kairosweave.infra.db.repositories.fact import FactRepository
from sqlalchemy.orm import Session

AS_OF = "2030-01-15T00:00:00+00:00"


def _create_trace(client: TestClient, policy: str, ver: int) -> UUID:
    resp = client.post(
        "/api/v1/traces",
        json={
            "policy_id": policy,
            "policy_ver": ver,
            "context_bundle_hash": f"ctx-{policy}-{ver}",
        },
    )
    assert resp.status_code == 201
    return UUID(resp.json()["id"])


def _append_event(
    client: TestClient,
    trace_id: UUID,
    *,
    seq_key: str,
    kind: str,
    payload: dict[str, object],
) -> None:
    resp = client.post(
        f"/api/v1/traces/{trace_id}/events",
        json={
            "kind": kind,
            "payload": payload,
            "idempotency_key": f"{trace_id}:{seq_key}",
        },
    )
    assert resp.status_code == 201


def _seed_fact(db_session: Session) -> tuple[UUID, UUID]:
    repo = FactRepository(db_session)
    entity_id = uuid4()
    record, _created = repo.insert_fact(
        assertion="worldmodel linked outcome fact",
        norm_hash=hashlib.sha256(b"worldmodel-linked").digest(),
        status="raw",
        valid_range_lower=datetime(2026, 1, 1, tzinfo=UTC),
        valid_range_upper=None,
        source_run_id=uuid4(),
        confidence=0.9,
        entity_ids=[entity_id],
    )
    db_session.commit()
    return record.id, entity_id


def _build_and_embed(client: TestClient) -> UUID:
    build = client.post(
        "/api/v1/worldmodel/snapshot/build",
        json={"as_of": AS_OF},
    )
    assert build.status_code == 200
    snapshot_id = UUID(build.json()["snapshot_id"])

    emb = client.post(
        "/api/v1/worldmodel/embedding/build",
        json={"snapshot_id": str(snapshot_id)},
    )
    assert emb.status_code == 200
    return snapshot_id


def test_worldmodel_snapshot_and_embedding_deterministic(
    client: TestClient,
    db_session: Session,
) -> None:
    fact_id, entity_id = _seed_fact(db_session)

    t1 = _create_trace(client, "policy.world", 1)
    t2 = _create_trace(client, "policy.world", 1)

    _append_event(
        client,
        t1,
        seq_key="1",
        kind="tool.call.started",
        payload={"fact_id": str(fact_id), "entity_id": str(entity_id)},
    )
    _append_event(
        client,
        t1,
        seq_key="2",
        kind="tool.call.completed",
        payload={"fact_ids": [str(fact_id)]},
    )
    _append_event(
        client,
        t2,
        seq_key="1",
        kind="tool.call.started",
        payload={"fact_id": str(fact_id), "entity_id": str(entity_id)},
    )

    first = client.post(
        "/api/v1/worldmodel/snapshot/build",
        json={"as_of": AS_OF},
    )
    second = client.post(
        "/api/v1/worldmodel/snapshot/build",
        json={"as_of": AS_OF},
    )
    assert first.status_code == 200
    assert second.status_code == 200

    b1 = first.json()
    b2 = second.json()
    assert b1["snapshot_id"] == b2["snapshot_id"]
    assert b1["graph_hash"] == b2["graph_hash"]
    assert b1["created"] is True
    assert b2["created"] is False

    embed_first = client.post(
        "/api/v1/worldmodel/embedding/build",
        json={"snapshot_id": b1["snapshot_id"]},
    )
    embed_second = client.post(
        "/api/v1/worldmodel/embedding/build",
        json={"snapshot_id": b1["snapshot_id"]},
    )
    assert embed_first.status_code == 200
    assert embed_second.status_code == 200
    e1 = embed_first.json()
    e2 = embed_second.json()
    assert e1["embedding_hash"] == e2["embedding_hash"]
    assert e1["vector_count"] == e2["vector_count"]


def test_worldmodel_similarity_perf_and_planner_smoke(
    client: TestClient,
    db_session: Session,
) -> None:
    fact_id, entity_id = _seed_fact(db_session)
    traces = [_create_trace(client, "policy.rank", 1) for _ in range(3)]

    for idx, trace_id in enumerate(traces):
        _append_event(
            client,
            trace_id,
            seq_key="start",
            kind="policy.eval.started",
            payload={
                "fact_id": str(fact_id),
                "entity_id": str(entity_id),
                "slot": idx,
            },
        )
        _append_event(
            client,
            trace_id,
            seq_key="done",
            kind="policy.eval.completed",
            payload={"fact_ids": [str(fact_id)]},
        )

    snapshot_id = _build_and_embed(client)

    body = {
        "node_type": "trace",
        "node_id": str(traces[0]),
        "snapshot_id": str(snapshot_id),
        "k": 5,
        "debug": True,
    }

    start = time.perf_counter()
    resp = client.post("/api/v1/worldmodel/similar", json=body)
    elapsed = time.perf_counter() - start

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["items"], "expected at least one similar node"
    assert elapsed < 1.5

    scores = [item["score"] for item in payload["items"]]
    assert scores == sorted(scores, reverse=True)
    planner = payload["planner"].lower()
    assert "node_embed_hnsw" in planner or "index" in planner


def test_worldmodel_similar_resolves_snapshot_from_as_of(
    client: TestClient,
    db_session: Session,
) -> None:
    fact_id, entity_id = _seed_fact(db_session)
    trace_id = _create_trace(client, "policy.asof", 1)
    _append_event(
        client,
        trace_id,
        seq_key="1",
        kind="tool.call.started",
        payload={"fact_id": str(fact_id), "entity_id": str(entity_id)},
    )

    early = client.post(
        "/api/v1/worldmodel/snapshot/build",
        json={"as_of": "2030-01-01T00:00:00+00:00"},
    )
    late = client.post(
        "/api/v1/worldmodel/snapshot/build",
        json={"as_of": "2030-02-01T00:00:00+00:00"},
    )
    assert early.status_code == 200
    assert late.status_code == 200
    early_id = early.json()["snapshot_id"]

    emb = client.post("/api/v1/worldmodel/embedding/build", json={"snapshot_id": early_id})
    assert emb.status_code == 200

    resp = client.post(
        "/api/v1/worldmodel/similar",
        json={
            "node_type": "trace",
            "node_id": str(trace_id),
            "as_of": "2030-01-15T00:00:00+00:00",
            "k": 3,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["snapshot_id"] == early_id


def test_worldmodel_precedent_stability_same_trace_asof(
    client: TestClient,
    db_session: Session,
) -> None:
    fact_id, entity_id = _seed_fact(db_session)
    traces = [_create_trace(client, "policy.prec", 1) for _ in range(3)]

    for trace_id in traces:
        _append_event(
            client,
            trace_id,
            seq_key="1",
            kind="tool.call.started",
            payload={"fact_id": str(fact_id), "entity_id": str(entity_id)},
        )

    snapshot_id = _build_and_embed(client)
    req = {
        "trace_id": str(traces[0]),
        "as_of": AS_OF,
        "snapshot_id": str(snapshot_id),
        "k": 3,
    }

    first = client.post("/api/v1/worldmodel/precedents", json=req)
    second = client.post("/api/v1/worldmodel/precedents", json=req)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["items"] == second.json()["items"]


def test_worldmodel_outcome_simulate_eval_flow(
    client: TestClient,
    db_session: Session,
) -> None:
    fact_id, entity_id = _seed_fact(db_session)
    traces = [_create_trace(client, "policy.eval", 1) for _ in range(3)]

    for trace_id in traces:
        _append_event(
            client,
            trace_id,
            seq_key="1",
            kind="policy.eval.started",
            payload={"fact_id": str(fact_id), "entity_id": str(entity_id)},
        )
        _append_event(
            client,
            trace_id,
            seq_key="2",
            kind="policy.eval.completed",
            payload={"fact_ids": [str(fact_id)]},
        )

    snapshot_id = _build_and_embed(client)

    prec = client.post(
        "/api/v1/worldmodel/precedents",
        json={
            "trace_id": str(traces[0]),
            "as_of": AS_OF,
            "snapshot_id": str(snapshot_id),
            "k": 3,
        },
    )
    assert prec.status_code == 200
    precedent_items = prec.json()["items"]
    precedent_trace_ids = [
        UUID(item["node_id"]) for item in precedent_items if item["node_type"] == "trace"
    ]

    for idx, trace_id in enumerate(precedent_trace_ids[:2], start=1):
        obs = client.post(
            "/api/v1/worldmodel/outcomes",
            json={
                "trace_id": str(trace_id),
                "metric": "latency_ms",
                "value": 120.0 + idx,
                "observed_at": "2026-01-20T00:00:00+00:00",
                "linked_fact_id": str(fact_id),
                "meta": {"source": "test"},
            },
        )
        assert obs.status_code == 200
        assert obs.json()["linked_fact_id"] == str(fact_id)

    target_outcome = client.post(
        "/api/v1/worldmodel/outcomes",
        json={
            "trace_id": str(traces[0]),
            "metric": "latency_ms",
            "value": 90.0,
            "observed_at": "2026-01-20T01:00:00+00:00",
            "linked_fact_id": str(fact_id),
            "meta": {"source": "target"},
        },
    )
    assert target_outcome.status_code == 200

    simulate = client.post(
        "/api/v1/worldmodel/simulate",
        json={
            "trace_id": str(traces[0]),
            "metric": "latency_ms",
            "as_of": AS_OF,
            "snapshot_id": str(snapshot_id),
            "k": 3,
        },
    )
    assert simulate.status_code == 200
    sim = simulate.json()
    assert "based_on" in sim and isinstance(sim["based_on"], list)
    assert "assumptions" in sim and sim["assumptions"]

    eval_resp = client.post(
        "/api/v1/worldmodel/eval",
        json={"snapshot_id": str(snapshot_id)},
    )
    assert eval_resp.status_code == 200
    board = eval_resp.json()
    assert board["snapshot_id"] == str(snapshot_id)
    assert board["case_count"] >= 1
    assert 0.0 <= board["hit_at_10"] <= 1.0

    board_get = client.get(
        "/api/v1/worldmodel/scoreboard", params={"snapshot_id": str(snapshot_id)}
    )
    assert board_get.status_code == 200
    assert board_get.json()["snapshot_id"] == str(snapshot_id)

    board_get_null = client.get("/api/v1/worldmodel/scoreboard", params={"snapshot_id": "null"})
    assert board_get_null.status_code == 200
    assert board_get_null.json()["snapshot_id"] == str(snapshot_id)

    board_get_invalid = client.get(
        "/api/v1/worldmodel/scoreboard", params={"snapshot_id": "not-a-uuid"}
    )
    assert board_get_invalid.status_code == 200
    assert board_get_invalid.json()["snapshot_id"] == str(snapshot_id)


def test_worldmodel_outcome_rejects_whitespace_metric(client: TestClient) -> None:
    trace_id = _create_trace(client, "policy.metric", 1)
    resp = client.post(
        "/api/v1/worldmodel/outcomes",
        json={
            "trace_id": str(trace_id),
            "metric": "   ",
            "value": 1.0,
            "observed_at": "2026-01-20T01:00:00+00:00",
            "meta": {},
        },
    )
    assert resp.status_code == 422

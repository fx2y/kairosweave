"""Trace repository: concrete DB adapters for TraceStorePort + AuditPort (N-C4-DB-REPO).

Implements both ports in one class (shared session; same transaction scope).
Caller (route) owns session commit + rollback (D15/TK308).
No SA session access inside service layer (C55).

Seq allocation strategy:
  Lock trace row (SELECT FOR UPDATE) → MAX(seq)+1 → INSERT.
  Prevents seq gaps from concurrent appends on the same trace.

Idempotency: ON CONFLICT(trace_id,idempotency_key) DO NOTHING then fetch existing.
Audit cache: stored as JSONB packet; key=(trace_id,view_ver,as_of) for temporal correctness.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from kairosweave.infra.db.models import (
    ApprovalRecord,
    AuditPacketCacheRecord,
    PolicyVersionRecord,
    TraceEventRecord,
)
from kairosweave.infra.db.models import (
    TraceRecord as TraceORMRecord,
)
from kairosweave.trace.domain import (
    AuditPacket,
    TraceApproval,
    TraceEvent,
    TraceRecord,
    TraceStep,
    group_steps,
)
from sqlalchemy import select, text
from sqlalchemy.orm import Session


class TraceRepository:
    """Persistence adapter for trace + audit; implements TraceStorePort + AuditPort (C55).

    Service layer calls these methods only; never accesses _session directly.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------------
    # TraceStorePort impl
    # ------------------------------------------------------------------

    def create_trace(
        self,
        *,
        policy_id: str,
        policy_ver: int,
        context_bundle_hash: str,
        traceparent: str | None = None,
    ) -> TraceRecord:
        """Insert trace header; return domain TraceRecord."""
        record = TraceORMRecord(
            policy_id=policy_id,
            policy_ver=policy_ver,
            context_bundle_hash=context_bundle_hash,
            traceparent=traceparent,
        )
        self._session.add(record)
        self._session.flush()
        return self._to_domain_trace(record)

    def append_event(
        self,
        *,
        trace_id: UUID,
        kind: str,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> TraceEvent:
        """Append event with monotonic seq; idempotent on idempotency_key (SN1 pattern).

        Lock trace row for update → allocate MAX(seq)+1 → insert.
        ON CONFLICT(trace_id, idempotency_key) DO NOTHING → fetch existing on conflict.
        """
        # Lock trace row to serialize concurrent appends per trace
        self._session.execute(
            text("SELECT id FROM trace WHERE id = :tid FOR UPDATE"),
            {"tid": str(trace_id)},
        )
        # Allocate next seq and insert; idempotency key prevents duplicates
        result = self._session.execute(
            text(
                """
                WITH ins AS (
                    INSERT INTO trace_event(trace_id, seq, kind, idempotency_key, payload)
                    SELECT :tid, COALESCE(MAX(seq), 0) + 1, :kind, :ikey, CAST(:payload AS jsonb)
                    FROM trace_event WHERE trace_id = :tid
                    ON CONFLICT (trace_id, idempotency_key) DO NOTHING
                    RETURNING seq
                )
                SELECT seq FROM ins
                UNION ALL
                SELECT seq FROM trace_event
                WHERE trace_id = :tid AND idempotency_key = :ikey
                  AND NOT EXISTS (SELECT 1 FROM ins)
                LIMIT 1
                """
            ),
            {
                "tid": str(trace_id),
                "kind": kind,
                "ikey": idempotency_key,
                "payload": json.dumps(payload),
            },
        )
        row = result.one()
        seq: int = row[0]
        # Fetch via ORM to get ts / other defaults
        ev_record = self._session.get(TraceEventRecord, (trace_id, seq))
        assert ev_record is not None
        self._insert_write_link(
            trace_id=trace_id,
            event_seq=seq,
            kind=kind,
            payload=payload,
        )
        return self._to_domain_event(ev_record)

    def get_trace(self, trace_id: UUID) -> TraceRecord | None:
        """Fetch trace header by id; None if not found."""
        record = self._session.get(TraceORMRecord, trace_id)
        return self._to_domain_trace(record) if record else None

    def list_events(self, trace_id: UUID) -> list[TraceEvent]:
        """Return all events for a trace, ordered by seq ascending."""
        rows = self._session.scalars(
            select(TraceEventRecord)
            .where(TraceEventRecord.trace_id == trace_id)
            .order_by(TraceEventRecord.seq.asc())
        ).all()
        return [self._to_domain_event(r) for r in rows]

    def get_replay_steps(self, trace_id: UUID) -> list[TraceStep]:
        """Project events into replay steps via pure group_steps fn (N-C4-SVC-REPLAY)."""
        return group_steps(self.list_events(trace_id))

    # ------------------------------------------------------------------
    # AuditPort impl
    # ------------------------------------------------------------------

    def get_audit(
        self,
        trace_id: UUID,
        *,
        as_of: datetime | None = None,
        view_ver: int = 1,
    ) -> AuditPacket | None:
        """Fetch cached audit packet; None if not yet built."""
        if as_of is None:
            return None
        row = self._session.scalars(
            select(AuditPacketCacheRecord).where(
                AuditPacketCacheRecord.trace_id == trace_id,
                AuditPacketCacheRecord.view_ver == view_ver,
                AuditPacketCacheRecord.as_of == as_of,
            )
        ).first()
        if row is None:
            return None
        return self._unpack_audit(row)

    def build_and_cache_audit(
        self,
        trace_id: UUID,
        *,
        as_of: datetime | None = None,
        view_ver: int = 1,
    ) -> AuditPacket:
        """Build audit packet from events and upsert into cache (C4 §6)."""
        effective_as_of = as_of or datetime.now(tz=UTC)
        events = self.list_events(trace_id)
        trace = self.get_trace(trace_id)
        if trace is None:
            raise KeyError(f"trace {trace_id} not found")
        approvals = self.list_approvals(trace_id)
        writes = self._build_write_entries(trace_id=trace_id, events=events)
        fact_ids = self._extract_fact_ids(events)
        facts_as_of = self._fetch_facts_as_of(fact_ids=fact_ids, as_of=effective_as_of)
        evidence = self._fetch_evidence(fact_ids=fact_ids)
        policy = self._fetch_policy_schema(policy_id=trace.policy_id, policy_ver=trace.policy_ver)
        packet = AuditPacket(
            trace_id=trace_id,
            view_ver=view_ver,
            why={
                "event_count": len(events),
                "approval_count": len(approvals),
                "write_count": len(writes),
                "policy_id": trace.policy_id,
                "policy_ver": trace.policy_ver,
            },
            evidence=evidence,
            facts_as_of=facts_as_of,
            approvals=[self._approval_to_dict(row) for row in approvals],
            writes=writes,
            policy=policy,
            as_of=effective_as_of,
        )
        # Upsert cache row for exact (trace_id, view_ver, as_of) key.
        self._session.execute(
            text(
                """
                INSERT INTO audit_packet_cache(trace_id, view_ver, as_of, packet)
                VALUES (:tid, :vv, :as_of, CAST(:packet AS jsonb))
                ON CONFLICT (trace_id, view_ver, as_of) DO UPDATE
                  SET packet = EXCLUDED.packet, as_of = EXCLUDED.as_of,
                      cached_at = now()
                """
            ),
            {
                "tid": str(trace_id),
                "vv": view_ver,
                "as_of": effective_as_of.isoformat(),
                "packet": json.dumps(self._pack_audit(packet)),
            },
        )
        return packet

    # ------------------------------------------------------------------
    # Approval CRUD (N-C4-DOM-APP)
    # ------------------------------------------------------------------

    def create_approval(
        self,
        *,
        trace_id: UUID,
        approver_entity_id: UUID,
    ) -> TraceApproval:
        """Create pending approval request for a trace exception."""
        row = ApprovalRecord(trace_id=trace_id, approver_entity_id=approver_entity_id)
        self._session.add(row)
        self._session.flush()
        return self._to_domain_approval(row)

    def decide_approval(
        self,
        approval_id: UUID,
        *,
        decision: str,
        reason: str | None = None,
    ) -> TraceApproval | None:
        """Record approval decision (approved/denied); idempotent if already decided."""
        row = self._session.get(ApprovalRecord, approval_id)
        if row is None:
            return None
        if row.decision is None:
            row.decision = decision
            row.reason = reason
            row.decided_at = datetime.now(tz=UTC)
            self._session.flush()
        return self._to_domain_approval(row)

    def list_approvals(self, trace_id: UUID) -> list[TraceApproval]:
        """Return all approvals for a trace ordered by requested_at."""
        rows = self._session.scalars(
            select(ApprovalRecord)
            .where(ApprovalRecord.trace_id == trace_id)
            .order_by(ApprovalRecord.requested_at.asc())
        ).all()
        return [self._to_domain_approval(row) for row in rows]

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _insert_write_link(
        self,
        *,
        trace_id: UUID,
        event_seq: int,
        kind: str,
        payload: dict[str, Any],
    ) -> None:
        if not kind.startswith("write."):
            return
        resource_kind = payload.get("resource_kind")
        resource_id = payload.get("resource_id")
        if not isinstance(resource_kind, str) or not isinstance(resource_id, str):
            return
        self._session.execute(
            text(
                """
                INSERT INTO write_event_link(trace_id, event_seq, resource_kind, resource_id)
                VALUES (:trace_id, :event_seq, :resource_kind, :resource_id)
                ON CONFLICT (trace_id, event_seq) DO NOTHING
                """
            ),
            {
                "trace_id": str(trace_id),
                "event_seq": int(event_seq),
                "resource_kind": resource_kind,
                "resource_id": resource_id,
            },
        )

    def _build_write_entries(
        self,
        *,
        trace_id: UUID,
        events: list[TraceEvent],
    ) -> list[dict[str, Any]]:
        link_rows = self._session.execute(
            text(
                """
                SELECT event_seq, resource_kind, resource_id
                FROM write_event_link
                WHERE trace_id = :trace_id
                ORDER BY event_seq
                """
            ),
            {"trace_id": str(trace_id)},
        ).fetchall()
        links = {
            int(row[0]): {"resource_kind": str(row[1]), "resource_id": str(row[2])}
            for row in link_rows
        }

        out: list[dict[str, Any]] = []
        for event in events:
            if not event.kind.startswith("write."):
                continue
            link = links.get(event.seq)
            if link is None:
                rk = event.payload.get("resource_kind")
                rid = event.payload.get("resource_id")
                if isinstance(rk, str) and isinstance(rid, str):
                    link = {"resource_kind": rk, "resource_id": rid}
            out.append(
                {
                    "seq": event.seq,
                    "kind": event.kind,
                    "payload": event.payload,
                    "link": link,
                }
            )
        return out

    @staticmethod
    def _extract_fact_ids(events: list[TraceEvent]) -> list[UUID]:
        seen: set[UUID] = set()
        out: list[UUID] = []

        def _push(value: Any) -> None:
            if isinstance(value, UUID):
                if value not in seen:
                    seen.add(value)
                    out.append(value)
                return
            if isinstance(value, str):
                try:
                    parsed = UUID(value)
                except ValueError:
                    return
                if parsed not in seen:
                    seen.add(parsed)
                    out.append(parsed)
                return
            if isinstance(value, list):
                for item in value:
                    _push(item)
                return
            if isinstance(value, dict):
                for key in ("fact_id", "linked_fact_id", "id"):
                    if key in value:
                        _push(value[key])

        for event in events:
            payload = event.payload
            for key in ("fact_id", "linked_fact_id", "fact_ids", "facts"):
                if key in payload:
                    _push(payload[key])
        return out

    def _fetch_facts_as_of(
        self,
        *,
        fact_ids: list[UUID],
        as_of: datetime,
    ) -> list[dict[str, Any]]:
        if not fact_ids:
            return []
        ids_arr = "ARRAY[" + ",".join(f"'{fact_id!s}'::uuid" for fact_id in fact_ids) + "]::uuid[]"
        rows = self._session.execute(
            text(
                f"""
                SELECT
                  f.id,
                  f.assertion,
                  f.status,
                  f.confidence,
                  lower(f.valid_range) AS valid_from,
                  upper(f.valid_range) AS valid_to
                FROM fact f
                WHERE f.id = ANY({ids_arr})
                  AND f.valid_range @> CAST(:as_of AS timestamptz)
                ORDER BY f.id
                """
            ),
            {"as_of": as_of.isoformat()},
        ).fetchall()
        return [
            {
                "fact_id": str(row[0]),
                "assertion": str(row[1]),
                "status": str(row[2]),
                "confidence": float(row[3]),
                "valid_from": row[4].isoformat() if row[4] else None,
                "valid_to": row[5].isoformat() if row[5] else None,
            }
            for row in rows
        ]

    def _fetch_evidence(self, *, fact_ids: list[UUID]) -> list[dict[str, Any]]:
        if not fact_ids:
            return []
        ids_arr = "ARRAY[" + ",".join(f"'{fact_id!s}'::uuid" for fact_id in fact_ids) + "]::uuid[]"
        rows = self._session.execute(
            text(
                f"""
                SELECT
                  e.fact_id,
                  e.content_id,
                  c.uri,
                  e.span,
                  e.strength
                FROM fact_evidence e
                JOIN content c ON c.id = e.content_id
                WHERE e.fact_id = ANY({ids_arr})
                ORDER BY e.fact_id, e.content_id
                """
            )
        ).fetchall()
        return [
            {
                "fact_id": str(row[0]),
                "content_id": str(row[1]),
                "uri": str(row[2]) if row[2] is not None else None,
                "span": dict(row[3] or {}),
                "strength": float(row[4]),
            }
            for row in rows
        ]

    def _fetch_policy_schema(self, *, policy_id: str, policy_ver: int) -> dict[str, Any]:
        row = self._session.scalars(
            select(PolicyVersionRecord)
            .where(
                PolicyVersionRecord.policy_id == policy_id,
                PolicyVersionRecord.ver == policy_ver,
            )
            .order_by(PolicyVersionRecord.created_at.desc())
        ).first()
        return {
            "policy_id": policy_id,
            "policy_ver": policy_ver,
            "schema": row.schema if row is not None else None,
        }

    @staticmethod
    def _to_domain_trace(record: TraceORMRecord) -> TraceRecord:
        return TraceRecord(
            id=record.id,
            policy_id=record.policy_id,
            policy_ver=record.policy_ver,
            context_bundle_hash=record.context_bundle_hash,
            traceparent=record.traceparent,
            created_at=record.created_at,
        )

    @staticmethod
    def _to_domain_event(record: TraceEventRecord) -> TraceEvent:
        return TraceEvent(
            trace_id=record.trace_id,
            seq=record.seq,
            kind=record.kind,
            payload=record.payload,
            idempotency_key=record.idempotency_key,
            recorded_at=record.ts,
        )

    @staticmethod
    def _to_domain_approval(record: ApprovalRecord) -> TraceApproval:
        return TraceApproval(
            id=record.id,
            trace_id=record.trace_id,
            requested_at=record.requested_at,
            approver_entity_id=record.approver_entity_id,
            decided_at=record.decided_at,
            decision=record.decision,
            reason=record.reason,
        )

    @staticmethod
    def _approval_to_dict(record: TraceApproval) -> dict[str, Any]:
        return {
            "id": str(record.id),
            "requested_at": record.requested_at.isoformat(),
            "approver_entity_id": str(record.approver_entity_id),
            "decided_at": record.decided_at.isoformat() if record.decided_at else None,
            "decision": record.decision,
            "reason": record.reason,
        }

    @staticmethod
    def _pack_audit(packet: AuditPacket) -> dict[str, Any]:
        """Serialize AuditPacket to JSONB-storable dict."""
        return {
            "trace_id": str(packet.trace_id),
            "view_ver": packet.view_ver,
            "why": packet.why,
            "evidence": packet.evidence,
            "facts_as_of": packet.facts_as_of,
            "approvals": packet.approvals,
            "writes": packet.writes,
            "policy": packet.policy,
            "as_of": packet.as_of.isoformat(),
        }

    @staticmethod
    def _unpack_audit(row: AuditPacketCacheRecord) -> AuditPacket:
        """Deserialize JSONB packet back to AuditPacket domain object."""
        p = row.packet
        return AuditPacket(
            trace_id=UUID(p["trace_id"]),
            view_ver=p["view_ver"],
            why=p["why"],
            evidence=p["evidence"],
            facts_as_of=p["facts_as_of"],
            approvals=p.get("approvals", []),
            writes=p["writes"],
            policy=p.get("policy", {}),
            as_of=datetime.fromisoformat(p["as_of"]),
        )

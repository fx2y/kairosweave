"""Entity + alias + redirect repositories."""

from __future__ import annotations

from uuid import UUID

from kairosweave.infra.db.models import EntityAliasRecord, EntityRecord, EntityRedirectRecord
from sqlalchemy import select, text
from sqlalchemy.orm import Session


class EntityRepository:
    """Persistence adapter for entity aggregate (N421 / D16)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------------
    # Core entity CRUD
    # ------------------------------------------------------------------

    def create(self, record: EntityRecord) -> EntityRecord:
        self._session.add(record)
        self._session.flush()
        return record

    def get_by_id(self, entity_id: UUID) -> EntityRecord | None:
        return self._session.get(EntityRecord, entity_id)

    def get_by_canonical_key(self, key: str) -> EntityRecord | None:
        return self._session.scalars(
            select(EntityRecord).where(EntityRecord.canonical_key == key)
        ).first()

    # ------------------------------------------------------------------
    # Alias resolution (N422 / ST11)
    # ------------------------------------------------------------------

    def add_alias(self, entity_id: UUID, alias: str) -> EntityAliasRecord:
        record = EntityAliasRecord(entity_id=entity_id, alias=alias)
        self._session.add(record)
        self._session.flush()
        return record

    def find_by_alias_exact(self, alias: str) -> EntityRecord | None:
        """Return entity for exact alias match."""
        row = self._session.scalars(
            select(EntityAliasRecord).where(EntityAliasRecord.alias == alias)
        ).first()
        if row is None:
            return None
        return self.get_by_id(row.entity_id)

    def find_by_alias_fuzzy(
        self, alias: str, threshold: float = 0.3
    ) -> list[tuple[UUID, str, float]]:
        """Return (entity_id, alias, score) ordered by score desc, entity_id asc (TK12).

        Uses GIN index via % operator + session-level set_limit (ST11).
        """
        self._session.execute(text("SELECT set_limit(CAST(:t AS real))"), {"t": threshold})
        rows = self._session.execute(
            text(
                "SELECT entity_id, alias, similarity(alias, :q) AS score "
                "FROM entity_alias WHERE alias % :q "
                "ORDER BY score DESC, entity_id ASC LIMIT 20"
            ),
            {"q": alias},
        ).fetchall()
        return [(UUID(str(r[0])), r[1], float(r[2])) for r in rows]

    # ------------------------------------------------------------------
    # Redirect (merge / N423 / ST12)
    # ------------------------------------------------------------------

    def add_redirect(self, from_id: UUID, to_id: UUID) -> None:
        """Append-only merge redirect; ON CONFLICT DO NOTHING (TK11)."""
        self._session.execute(
            text(
                "INSERT INTO entity_redirect(from_id, to_id) VALUES (:f, :t) ON CONFLICT DO NOTHING"
            ),
            {"f": str(from_id), "t": str(to_id)},
        )

    def get_redirect_target(self, entity_id: UUID) -> UUID | None:
        """Follow redirect chain (single hop; caller resolves chain)."""
        row = self._session.scalars(
            select(EntityRedirectRecord).where(EntityRedirectRecord.from_id == entity_id)
        ).first()
        if row is None:
            return None
        return UUID(str(row.to_id))

    def resolve_canonical(self, entity_id: UUID) -> EntityRecord | None:
        """Follow redirect(s) to canonical entity."""
        seen: set[UUID] = set()
        current = entity_id
        while current not in seen:
            seen.add(current)
            target = self.get_redirect_target(current)
            if target is None:
                return self.get_by_id(current)
            current = target
        return None  # cycle guard

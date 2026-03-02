"""fact plane: HNSW index on fact.emb vector(1536) for semantic channel (N511/ST313)

Wire pgvector: alter emb float[] → vector(1536); add HNSW cosine index.
ef_search knob is applied per-request via SET LOCAL (ST314) in FactRepository.
Drop+recreate fact_current view + fact_asof fn (SELECT * depends on emb column type).

Revision ID: 20260302_0007
Revises: 20260301_0006
Create Date: 2026-03-02 00:00:00.000000
"""

from __future__ import annotations

from alembic import op

revision = "20260302_0007"
down_revision = "20260301_0006"
branch_labels = None
depends_on = None

_VIEW_SQL = "CREATE OR REPLACE VIEW fact_current AS SELECT * FROM fact WHERE valid_range @> now()"
_FN_SQL = """CREATE OR REPLACE FUNCTION fact_asof(ts timestamptz)
RETURNS SETOF fact AS $$
  SELECT * FROM fact WHERE valid_range @> ts;
$$ LANGUAGE sql STABLE"""


def upgrade() -> None:
    # Drop view+fn that depend on fact (SELECT * includes emb column type)
    op.execute("DROP FUNCTION IF EXISTS fact_asof(timestamptz)")
    op.execute("DROP VIEW IF EXISTS fact_current")

    # Wire pgvector column type: float[] → vector(1536)
    op.execute("ALTER TABLE fact ALTER COLUMN emb TYPE vector(1536) USING emb::vector(1536)")

    # ST313: HNSW cosine index; partial WHERE emb IS NOT NULL avoids NULL rows
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS fact_emb_hnsw
        ON fact USING hnsw (emb vector_cosine_ops)
        WHERE emb IS NOT NULL
        """
    )

    # Restore view + fn (identical logic to migration 0006 / ST306)
    op.execute(_VIEW_SQL)
    op.execute(_FN_SQL)


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS fact_asof(timestamptz)")
    op.execute("DROP VIEW IF EXISTS fact_current")
    op.execute("DROP INDEX IF EXISTS fact_emb_hnsw")
    op.execute("ALTER TABLE fact ALTER COLUMN emb TYPE float[] USING emb::float[]")
    op.execute(_VIEW_SQL)
    op.execute(_FN_SQL)

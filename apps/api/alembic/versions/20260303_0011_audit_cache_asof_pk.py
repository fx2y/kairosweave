"""audit packet cache key includes as_of for temporal correctness.

Revision ID: 20260303_0011
Revises: 20260303_0010
Create Date: 2026-03-03 00:00:00.000000
"""

from __future__ import annotations

from alembic import op

revision = "20260303_0011"
down_revision = "20260303_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("pk_audit_packet_cache", "audit_packet_cache", type_="primary")
    op.create_primary_key(
        "pk_audit_packet_cache",
        "audit_packet_cache",
        ["trace_id", "view_ver", "as_of"],
    )


def downgrade() -> None:
    op.drop_constraint("pk_audit_packet_cache", "audit_packet_cache", type_="primary")
    op.create_primary_key(
        "pk_audit_packet_cache",
        "audit_packet_cache",
        ["trace_id", "view_ver"],
    )

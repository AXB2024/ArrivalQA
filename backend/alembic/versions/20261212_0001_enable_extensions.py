"""Enable database extensions required by the schema.

Revision ID: 0001
Revises:
Create Date: 2026-12-12
"""
from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # PostGIS: geography types, spatial indexes, ST_* functions.
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    # citext: case-insensitive unique e-mail addresses.
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")
    # gen_random_uuid() is built into PostgreSQL 13+, so pgcrypto is not needed.


def downgrade() -> None:
    op.execute("DROP EXTENSION IF EXISTS citext")
    # PostGIS is intentionally left installed: the postgis/postgis image's topology and tiger
    # extensions depend on it, and dropping it would not be a clean reversal of this revision.

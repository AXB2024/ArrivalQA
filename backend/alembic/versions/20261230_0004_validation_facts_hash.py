"""Key verdicts by a fingerprint of the facts they were based on (D-5.24).

`facts_hash` joins the unique run indexes, so changed destination data gives a new verdict.
`is_latest_run` marks the newest verdict per subject, engine version and thresholds.
Existing verdicts keep a NULL fingerprint (their facts were not recorded), which never
matches: the next validation of each subject computes a new verdict. There is at most one
of them per subject, engine version and thresholds, so all start as the latest run.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-30
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0004'
down_revision: str | None = '0003'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = 'arrival_validations'
SUBJECTS = ('trip', 'incident')


def _create_run_index(subject: str, *extra_columns: str) -> None:
    op.create_index(
        f'uq_arrival_validations_{subject}_run',
        TABLE,
        [f'{subject}_id', 'engine_version', 'thresholds_hash', *extra_columns],
        unique=True,
        postgresql_where=sa.text(f'{subject}_id IS NOT NULL'),
    )


def upgrade() -> None:
    op.add_column(TABLE, sa.Column('facts_hash', sa.String(length=64), nullable=True))
    op.add_column(
        TABLE,
        sa.Column('is_latest_run', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    )
    for subject in SUBJECTS:
        op.drop_index(f'uq_arrival_validations_{subject}_run', table_name=TABLE)
        _create_run_index(subject, 'facts_hash')
        op.create_index(
            f'uq_arrival_validations_latest_{subject}_run',
            TABLE,
            [f'{subject}_id', 'engine_version', 'thresholds_hash'],
            unique=True,
            postgresql_where=sa.text(f'is_latest_run AND {subject}_id IS NOT NULL'),
        )


def downgrade() -> None:
    # The old indexes allow one verdict per subject, engine version and thresholds. Keep the
    # latest; a current verdict is always the latest of its key, so none of those are lost.
    op.execute('DELETE FROM arrival_validations WHERE NOT is_latest_run')
    for subject in SUBJECTS:
        op.drop_index(f'uq_arrival_validations_latest_{subject}_run', table_name=TABLE)
        op.drop_index(f'uq_arrival_validations_{subject}_run', table_name=TABLE)
        _create_run_index(subject)
    op.drop_column(TABLE, 'is_latest_run')
    op.drop_column(TABLE, 'facts_hash')

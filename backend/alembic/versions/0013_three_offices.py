"""release 2.5.0 — three offices, certificate sharing, and no second factor

Revision ID: 0013_three_offices
Revises: 0012_instrument_short_labels

The schema half of the 2.5.0 rebuild. The *data* half — deleting the trial runs, emptying the
identity tables and seeding the three offices — is `scripts/release_2_5_0_reset.py`, run by a
person, because a migration that deletes records should be a decision rather than something
that happens on deploy.

What this revision changes
--------------------------
* ``calibration_runs.shared_at`` — when an approved certificate was first shared. The action
  appears after approval; the column records the first publication.
* ``shared_certificates`` — one row per (run, department): who shared it, with which note.
  The row is the record; delivery can be added later behind the same table.
* the ``legacy_office`` marker on ``users`` — an archived account (one that existed before the
  rebuild and is still named by the audit chain) keeps its rows but holds no office. The
  column makes that state explicit instead of inferring it from an empty join table.
* every TOTP column is *kept* and no longer read: 2.5.0 removed the second factor from the
  login flow, but dropping columns that hold enrolments in the same release that deletes
  accounts is more risk than the tidiness is worth. They can be dropped in a later release.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013_three_offices"
down_revision = "0012_instrument_short_labels"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "calibration_runs",
        sa.Column("shared_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column(
            "legacy_office",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
            comment="archived by the 2.5.0 identity rebuild: keeps its name, holds no office",
        ),
    )
    op.create_table(
        "shared_certificates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("calibration_runs.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "department_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("lab_departments.id"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "shared_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("note", sa.Text(), nullable=True),
        # ``Timestamped`` declares ``server_default=now()``; a column added by hand without
        # it accepted NULL at DDL time and failed at INSERT time with a NotNullViolation
        # that surfaced as a generic 409. The two defaults below are what the model says.
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("run_id", "department_id", name="uq_shared_run_department"),
    )


def downgrade() -> None:
    op.drop_table("shared_certificates")
    op.drop_column("users", "legacy_office")
    op.drop_column("calibration_runs", "shared_at")

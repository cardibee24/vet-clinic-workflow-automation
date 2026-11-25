"""security phase 0: single staff role, staff roster, audit log, ticket_day uniqueness, pre-check

Revision ID: c9e1a7d3b5f2
Revises: 5c8f1a3d9b2e
Create Date: 2026-11-25

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c9e1a7d3b5f2"
down_revision: str | None = "5c8f1a3d9b2e"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    # One staff role: 'vet' (everyone at the clinic, full access). The old 'owner'
    # staff role (clinic manager) folds into it; 'owner' now only means the pet owner.
    op.execute("ALTER TYPE user_role RENAME TO user_role_old")
    op.execute("CREATE TYPE user_role AS ENUM ('vet')")
    op.execute("ALTER TABLE users ALTER COLUMN role TYPE user_role USING 'vet'::user_role")
    op.execute("DROP TYPE user_role_old")

    op.add_column("users", sa.Column("password_changed_at", sa.DateTime(), nullable=True))

    op.create_table(
        "staff_members",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_staff_members"),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("user_email", sa.String(), nullable=True),
        sa.Column("actor_name", sa.String(), nullable=True),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("entity_type", sa.String(), nullable=False),
        sa.Column("entity_id", sa.String(), nullable=True),
        sa.Column("changes", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_audit_logs_user_id_users"),
        sa.PrimaryKeyConstraint("id", name="pk_audit_logs"),
    )
    for col in ("at", "user_id", "action", "entity_type", "entity_id"):
        op.create_index(f"ix_audit_logs_{col}", "audit_logs", [col])

    # Assistant pre-check, kept apart from the vet's visit notes.
    op.add_column("appointments", sa.Column("temperature_c", sa.Float(), nullable=True))
    op.add_column("appointments", sa.Column("weight_kg", sa.Float(), nullable=True))
    op.add_column("appointments", sa.Column("precheck_notes", sa.String(), nullable=True))

    op.add_column("appointments", sa.Column("ticket_day", sa.Date(), nullable=True))
    # Existing check-ins are bucketed by UTC day (the old behaviour); new ones use CLINIC_TIMEZONE.
    op.execute(
        "UPDATE appointments SET ticket_day = checked_in_at::date "
        "WHERE ticket_number IS NOT NULL AND checked_in_at IS NOT NULL"
    )
    # The old max()+1 could hand out duplicates under concurrency; renumber the later
    # duplicates so the unique index can be built.
    op.execute(
        """
        WITH dup AS (
            SELECT id, ticket_day,
                   ROW_NUMBER() OVER (PARTITION BY ticket_day, ticket_number ORDER BY checked_in_at, id) AS rn
            FROM appointments WHERE ticket_day IS NOT NULL AND ticket_number IS NOT NULL
        ), mx AS (
            SELECT ticket_day, MAX(ticket_number) AS m FROM appointments GROUP BY ticket_day
        ), fix AS (
            SELECT dup.id, mx.m + ROW_NUMBER() OVER (PARTITION BY dup.ticket_day ORDER BY dup.id) AS new_no
            FROM dup JOIN mx USING (ticket_day) WHERE dup.rn > 1
        )
        UPDATE appointments a SET ticket_number = fix.new_no FROM fix WHERE a.id = fix.id
        """
    )
    op.create_index(
        "uq_appointments_ticket_day_number",
        "appointments",
        ["ticket_day", "ticket_number"],
        unique=True,
        postgresql_where=sa.text("ticket_number IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_appointments_ticket_day_number", table_name="appointments")
    op.drop_column("appointments", "ticket_day")
    op.drop_column("appointments", "precheck_notes")
    op.drop_column("appointments", "weight_kg")
    op.drop_column("appointments", "temperature_c")
    op.drop_table("audit_logs")
    op.drop_table("staff_members")
    op.drop_column("users", "password_changed_at")
    op.execute("ALTER TYPE user_role RENAME TO user_role_new")
    op.execute("CREATE TYPE user_role AS ENUM ('vet', 'owner')")
    op.execute(
        "ALTER TABLE users ALTER COLUMN role TYPE user_role "
        "USING (CASE WHEN role::text = 'vet' THEN 'vet' ELSE 'owner' END)::user_role"
    )
    op.execute("DROP TYPE user_role_new")

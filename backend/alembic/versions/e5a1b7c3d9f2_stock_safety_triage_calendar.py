"""stock + safety data, structured allergies, kiosk triage, calendar/rooms, consult timestamps

Revision ID: e5a1b7c3d9f2
Revises: d1f3a5c7e9b2
Create Date: 2026-11-29 10:00:00.000000

"""
import re
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e5a1b7c3d9f2"
down_revision: Union[str, Sequence[str], None] = "d1f3a5c7e9b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_KINDS = ("drug", "food", "environmental", "other")
_SEVERITIES = ("unknown", "mild", "moderate", "severe")


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
    ]


def upgrade() -> None:
    # ---- medications: safety data + stock
    op.add_column("medications", sa.Column("ingredient", sa.String(), nullable=True))
    op.add_column("medications", sa.Column("drug_class", sa.String(), nullable=True))
    op.add_column("medications", sa.Column("unsafe_species", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("medications", sa.Column("safety_note", sa.String(), nullable=True))
    op.add_column("medications", sa.Column("safety_verified", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("medications", sa.Column("stock_quantity", sa.Integer(), nullable=True))
    op.add_column("medications", sa.Column("reorder_level", sa.Integer(), nullable=True))

    op.create_table(
        "stock_movements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("medication_id", sa.Uuid(), nullable=False),
        sa.Column("delta", sa.Integer(), nullable=False),
        sa.Column("quantity_after", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("appointment_id", sa.Uuid(), nullable=True),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column("actor_name", sa.String(), nullable=True),
        *_ts(),
        sa.ForeignKeyConstraint(["medication_id"], ["medications.id"], name=op.f("fk_stock_movements_medication_id_medications")),
        sa.ForeignKeyConstraint(
            ["appointment_id"], ["appointments.id"], ondelete="SET NULL",
            name=op.f("fk_stock_movements_appointment_id_appointments"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_movements")),
    )
    op.create_index(op.f("ix_stock_movements_medication_id"), "stock_movements", ["medication_id"])

    # ---- structured allergies
    allergy_kind = sa.Enum(*_KINDS, name="allergy_kind")
    allergy_severity = sa.Enum(*_SEVERITIES, name="allergy_severity")
    op.create_table(
        "pet_allergies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("pet_id", sa.Uuid(), nullable=False),
        sa.Column("allergen", sa.String(), nullable=False),
        sa.Column("kind", allergy_kind, server_default="other", nullable=False),
        sa.Column("severity", allergy_severity, server_default="unknown", nullable=False),
        sa.Column("reaction", sa.String(), nullable=True),
        *_ts(),
        sa.ForeignKeyConstraint(["pet_id"], ["pets.id"], ondelete="CASCADE", name=op.f("fk_pet_allergies_pet_id_pets")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pet_allergies")),
    )
    op.create_index(op.f("ix_pet_allergies_pet_id"), "pet_allergies", ["pet_id"])

    # Carry the old free-text allergies over: "penicillin, chicken; beef" -> three rows.
    # Kind and severity are unknowable from free text, so they stay 'other' / 'unknown'
    # rather than being guessed; the vet refines them on the pet page.
    conn = op.get_bind()
    pets = conn.execute(sa.text("SELECT id, allergies FROM pets WHERE allergies IS NOT NULL AND btrim(allergies) <> ''")).all()
    for pet_id, text_value in pets:
        seen: set[str] = set()
        for part in re.split(r"[,;\n/]+|\band\b", text_value, flags=re.IGNORECASE):
            allergen = part.strip(" .-\t")
            if not allergen or allergen.lower() in seen or allergen.lower() in {"none", "no", "nil", "n/a", "nka", "nkda"}:
                continue
            seen.add(allergen.lower())
            conn.execute(
                sa.text("INSERT INTO pet_allergies (id, pet_id, allergen) VALUES (:id, :pet_id, :allergen)"),
                {"id": uuid.uuid4(), "pet_id": pet_id, "allergen": allergen[:120]},
            )

    # ---- rooms, bookable staff, scheduling settings
    op.create_table(
        "rooms",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("active", sa.Boolean(), server_default="true", nullable=False),
        *_ts(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rooms")),
        sa.UniqueConstraint("name", name=op.f("uq_rooms_name")),
    )
    op.add_column("staff_members", sa.Column("bookable", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("clinic_settings", sa.Column("visit_durations", sa.JSON(), nullable=False, server_default="{}"))
    op.add_column("clinic_settings", sa.Column("online_booking_enabled", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("clinic_settings", sa.Column("booking_min_notice_hours", sa.Integer(), nullable=False, server_default="2"))
    op.add_column("clinic_settings", sa.Column("booking_horizon_days", sa.Integer(), nullable=False, server_default="60"))

    # ---- appointments
    op.add_column("appointments", sa.Column("staff_id", sa.Uuid(), nullable=True))
    op.add_column("appointments", sa.Column("room_id", sa.Uuid(), nullable=True))
    op.add_column("appointments", sa.Column("duration_minutes", sa.Integer(), nullable=False, server_default="30"))
    op.add_column("appointments", sa.Column("source", sa.String(), nullable=False, server_default="staff"))
    op.add_column("appointments", sa.Column("started_at", sa.DateTime(), nullable=True))
    op.add_column("appointments", sa.Column("completed_at", sa.DateTime(), nullable=True))
    op.add_column("appointments", sa.Column("symptoms", sa.String(), nullable=True))
    op.add_column("appointments", sa.Column("triage_tier", sa.Integer(), nullable=True))
    op.add_column("appointments", sa.Column("triage_source", sa.String(), nullable=True))
    op.add_column("appointments", sa.Column("triage_red_flags", sa.JSON(), nullable=True))
    op.add_column("appointments", sa.Column("triage_reasoning", sa.String(), nullable=True))
    op.add_column("appointments", sa.Column("triage_acknowledged_at", sa.DateTime(), nullable=True))
    op.add_column("appointments", sa.Column("triage_acknowledged_by", sa.String(), nullable=True))
    op.create_foreign_key(op.f("fk_appointments_staff_id_staff_members"), "appointments", "staff_members", ["staff_id"], ["id"])
    op.create_foreign_key(op.f("fk_appointments_room_id_rooms"), "appointments", "rooms", ["room_id"], ["id"])
    op.create_index(op.f("ix_appointments_staff_id"), "appointments", ["staff_id"])
    op.create_index(op.f("ix_appointments_room_id"), "appointments", ["room_id"])
    # Self check-ins were created with scheduled_at == checked_in_at; nothing else produces that.
    op.execute("UPDATE appointments SET source = 'walk_in' WHERE checked_in_at IS NOT NULL AND scheduled_at = checked_in_at")


def downgrade() -> None:
    op.drop_index(op.f("ix_appointments_room_id"), table_name="appointments")
    op.drop_index(op.f("ix_appointments_staff_id"), table_name="appointments")
    op.drop_constraint(op.f("fk_appointments_room_id_rooms"), "appointments", type_="foreignkey")
    op.drop_constraint(op.f("fk_appointments_staff_id_staff_members"), "appointments", type_="foreignkey")
    for column in (
        "triage_acknowledged_by", "triage_acknowledged_at", "triage_reasoning", "triage_red_flags", "triage_source",
        "triage_tier", "symptoms", "completed_at", "started_at", "source", "duration_minutes", "room_id", "staff_id",
    ):
        op.drop_column("appointments", column)
    for column in ("booking_horizon_days", "booking_min_notice_hours", "online_booking_enabled", "visit_durations"):
        op.drop_column("clinic_settings", column)
    op.drop_column("staff_members", "bookable")
    op.drop_table("rooms")
    op.drop_index(op.f("ix_pet_allergies_pet_id"), table_name="pet_allergies")
    op.drop_table("pet_allergies")
    sa.Enum(name="allergy_severity").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="allergy_kind").drop(op.get_bind(), checkfirst=True)
    op.drop_index(op.f("ix_stock_movements_medication_id"), table_name="stock_movements")
    op.drop_table("stock_movements")
    for column in ("reorder_level", "stock_quantity", "safety_verified", "safety_note", "unsafe_species", "drug_class", "ingredient"):
        op.drop_column("medications", column)

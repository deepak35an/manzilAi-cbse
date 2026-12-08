"""nullable duration_months for topic-wise study plans

Revision ID: g1a2b3c4d5e6
Revises: f8b90a12c3d4
Create Date: 2026-10-23 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "g1a2b3c4d5e6"
down_revision: Union[str, None] = "f8b90a12c3d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index(
        "ix_study_plan_templates_exam_duration",
        table_name="study_plan_templates",
    )
    op.alter_column(
        "study_plan_templates",
        "duration_months",
        existing_type=sa.Integer(),
        nullable=True,
    )
    # Week-wise templates: unique (exam, duration_months) when duration is set
    op.create_index(
        "ix_study_plan_templates_exam_duration",
        "study_plan_templates",
        ["exam", "duration_months"],
        unique=True,
        postgresql_where=sa.text("duration_months IS NOT NULL"),
    )
    # Topic-wise templates: at most one durationless template per exam
    op.create_index(
        "ix_study_plan_templates_exam_topicwise",
        "study_plan_templates",
        ["exam"],
        unique=True,
        postgresql_where=sa.text("duration_months IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_study_plan_templates_exam_topicwise",
        table_name="study_plan_templates",
    )
    op.drop_index(
        "ix_study_plan_templates_exam_duration",
        table_name="study_plan_templates",
    )
    # Fill NULLs before restoring NOT NULL (topic-wise → sentinel 0)
    op.execute(
        "UPDATE study_plan_templates SET duration_months = 0 WHERE duration_months IS NULL"
    )
    op.alter_column(
        "study_plan_templates",
        "duration_months",
        existing_type=sa.Integer(),
        nullable=False,
    )
    op.create_index(
        "ix_study_plan_templates_exam_duration",
        "study_plan_templates",
        ["exam", "duration_months"],
        unique=True,
    )

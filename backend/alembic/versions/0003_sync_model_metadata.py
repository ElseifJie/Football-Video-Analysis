"""sync event timestamps and prompt indexes

Revision ID: 0003
Revises: 0002
Create Date: 2026-07-08
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "detected_events",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_prompt_templates_name",
        "prompt_templates",
        ["name"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_prompt_templates_name", table_name="prompt_templates")
    op.drop_column("detected_events", "updated_at")

"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-07-03
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "prompt_templates",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False, unique=True),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("is_default", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.current_timestamp(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.current_timestamp(), nullable=False),
    )

    op.create_table(
        "analysis_tasks",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("tos_uri", sa.Text, nullable=False),
        sa.Column("match_id", sa.Text),
        sa.Column("status", sa.Text, nullable=False, index=True),
        sa.Column("progress", sa.Integer, nullable=False),
        sa.Column("total_files", sa.Integer, nullable=False),
        sa.Column("completed_files", sa.Integer, nullable=False),
        sa.Column("failed_files", sa.Integer, nullable=False),
        sa.Column("prompt_template_id", sa.Text, sa.ForeignKey("prompt_templates.id", ondelete="SET NULL")),
        sa.Column("prompt_name_snapshot", sa.Text),
        sa.Column("prompt_content_snapshot", sa.Text),
        sa.Column("prompt_version_snapshot", sa.Integer),
        sa.Column("model_id", sa.Text, nullable=False),
        sa.Column("event_rule_version", sa.Text, nullable=False),
        sa.Column("preprocess_mode", sa.Text, nullable=False),
        sa.Column("preprocess_config", sa.JSON),
        sa.Column("cancel_requested", sa.Boolean, nullable=False),
        sa.Column("idempotency_key", sa.Text, index=True),
        sa.Column("error_code", sa.Text),
        sa.Column("error_message", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.current_timestamp(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.current_timestamp(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "task_videos",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("task_id", sa.Text, sa.ForeignKey("analysis_tasks.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("sequence", sa.Integer, nullable=False),
        sa.Column("object_key", sa.Text, nullable=False),
        sa.Column("source_uri", sa.Text, nullable=False),
        sa.Column("filename", sa.Text, nullable=False),
        sa.Column("format", sa.Text, nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False),
        sa.Column("duration_ms", sa.Integer),
        sa.Column("derived_uri", sa.Text),
        sa.Column("ark_file_id", sa.Text),
        sa.Column("status", sa.Text, nullable=False, index=True),
        sa.Column("progress", sa.Integer, nullable=False),
        sa.Column("attempt_count", sa.Integer, nullable=False),
        sa.Column("error_code", sa.Text),
        sa.Column("error_message", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.current_timestamp(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.current_timestamp(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("task_id", "sequence", name="uq_task_video_sequence"),
        sa.UniqueConstraint("task_id", "object_key", name="uq_task_video_object_key"),
    )

    op.create_table(
        "analysis_attempts",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("video_id", sa.Text, sa.ForeignKey("task_videos.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("attempt_no", sa.Integer, nullable=False),
        sa.Column("stage", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("ark_request_id", sa.Text),
        sa.Column("raw_response", sa.Text),
        sa.Column("usage_json", sa.JSON),
        sa.Column("error_code", sa.Text),
        sa.Column("error_message", sa.Text),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "detected_events",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("task_id", sa.Text, sa.ForeignKey("analysis_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("video_id", sa.Text, sa.ForeignKey("task_videos.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_ref", sa.Text),
        sa.Column("event_code", sa.Text, nullable=False),
        sa.Column("priority", sa.Text, nullable=False),
        sa.Column("start_time_ms", sa.Integer, nullable=False),
        sa.Column("key_moment_ms", sa.Integer, nullable=False),
        sa.Column("end_time_ms", sa.Integer, nullable=False),
        sa.Column("confidence", sa.Float, nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("attributes", sa.JSON),
        sa.Column("dedup_metadata", sa.JSON),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.current_timestamp(), nullable=False),
    )
    op.create_index("ix_events_task_code", "detected_events", ["task_id", "event_code"])
    op.create_index("ix_events_video_start", "detected_events", ["video_id", "start_time_ms"])

    op.create_table(
        "event_relations",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("source_event_id", sa.Text, sa.ForeignKey("detected_events.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("target_event_id", sa.Text, sa.ForeignKey("detected_events.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("relation_type", sa.Text, nullable=False),
        sa.UniqueConstraint("source_event_id", "target_event_id", "relation_type", name="uq_event_relation"),
    )


def downgrade() -> None:
    op.drop_table("event_relations")
    op.drop_index("ix_events_video_start", table_name="detected_events")
    op.drop_index("ix_events_task_code", table_name="detected_events")
    op.drop_table("detected_events")
    op.drop_table("analysis_attempts")
    op.drop_table("task_videos")
    op.drop_table("analysis_tasks")
    op.drop_table("prompt_templates")

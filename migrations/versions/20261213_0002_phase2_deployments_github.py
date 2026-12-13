"""Phase 2 schema: deployments, deployment_policies, github_connections, github_events.

Revision ID: 20261213_0002
Revises: 20261213_0001
Create Date: 2026-12-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261213_0002"
down_revision: Union[str, Sequence[str], None] = "20261213_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "deployments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("environment_name", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("commit_sha", sa.String(length=64), nullable=True),
        sa.Column("branch", sa.String(length=64), nullable=False),
        sa.Column("release_tag", sa.String(length=64), nullable=False),
        sa.Column("image_tag", sa.String(length=255), nullable=True),
        sa.Column("endpoint_url", sa.String(length=512), nullable=True),
        sa.Column("plan_json", sa.Text(), nullable=False),
        sa.Column("build_logs", sa.Text(), nullable=False),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("triggered_by", sa.String(length=64), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "deployment_policies",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("environment_name", sa.String(length=32), nullable=False),
        sa.Column("branch_pattern", sa.String(length=64), nullable=False),
        sa.Column("auto_deploy", sa.Boolean(), nullable=False),
        sa.Column("require_approval", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "environment_name", name="uq_policy_project_env"),
    )

    op.create_table(
        "github_connections",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("repo_full_name", sa.String(length=255), nullable=False),
        sa.Column("default_branch", sa.String(length=64), nullable=False),
        sa.Column("encrypted_webhook_secret", sa.Text(), nullable=False),
        sa.Column("last_event_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id"),
    )
    op.create_index("ix_github_connections_repo_full_name", "github_connections", ["repo_full_name"], unique=False)

    op.create_table(
        "github_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("delivery_id", sa.String(length=128), nullable=True),
        sa.Column("repo_full_name", sa.String(length=255), nullable=False),
        sa.Column("branch", sa.String(length=64), nullable=True),
        sa.Column("commit_sha", sa.String(length=64), nullable=True),
        sa.Column("sender", sa.String(length=128), nullable=True),
        sa.Column("signature_verified", sa.Boolean(), nullable=False),
        sa.Column("action_taken", sa.String(length=128), nullable=False),
        sa.Column("payload_summary_json", sa.Text(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_github_events_repo_full_name", "github_events", ["repo_full_name"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_github_events_repo_full_name", table_name="github_events")
    op.drop_table("github_events")
    op.drop_index("ix_github_connections_repo_full_name", table_name="github_connections")
    op.drop_table("github_connections")
    op.drop_table("deployment_policies")
    op.drop_table("deployments")

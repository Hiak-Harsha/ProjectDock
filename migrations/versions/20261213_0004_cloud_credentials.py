"""Phase 4 schema: provider_credentials for encrypted cloud API tokens.

Revision ID: 20261213_0004
Revises: 20261213_0003
Create Date: 2026-12-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261213_0004"
down_revision: Union[str, Sequence[str], None] = "20261213_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "provider_credentials",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("provider_id", sa.String(length=64), nullable=False),
        sa.Column("encrypted_secrets", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider_id"),
    )
    op.create_index("ix_provider_credentials_provider_id", "provider_credentials", ["provider_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_provider_credentials_provider_id", table_name="provider_credentials")
    op.drop_table("provider_credentials")

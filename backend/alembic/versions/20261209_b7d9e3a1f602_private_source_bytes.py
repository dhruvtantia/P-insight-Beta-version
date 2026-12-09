"""Transactional private original-source storage.

Revision ID: b7d9e3a1f602
Revises: 9c6e8f4a2b11
"""
from alembic import op
import sqlalchemy as sa

revision = "b7d9e3a1f602"
down_revision = "9c6e8f4a2b11"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "source_blobs",
        sa.Column("storage_key", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
    )
    op.create_index("ix_source_blobs_user_id", "source_blobs", ["user_id"])


def downgrade():
    # Never leave metadata pointing to removed bytes after an explicit downgrade.
    op.execute("UPDATE source_objects SET storage_key = NULL WHERE storage_key LIKE 'db:%'")
    op.drop_table("source_blobs")

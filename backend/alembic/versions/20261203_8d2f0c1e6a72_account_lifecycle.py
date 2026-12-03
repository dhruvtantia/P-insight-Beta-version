"""Add W2 account lifecycle boundary.

Revision ID: 8d2f0c1e6a72
Revises: e0c9b9255b45
"""

from alembic import op
import sqlalchemy as sa

revision = "8d2f0c1e6a72"
down_revision = "e0c9b9255b45"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("is_disabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "account_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_account_requests_user_id", "account_requests", ["user_id"])
    op.create_index(
        "uq_active_account_request", "account_requests", ["user_id", "kind"], unique=True,
        postgresql_where=sa.text("status IN ('pending', 'processing')"),
        sqlite_where=sa.text("status IN ('pending', 'processing')"),
    )
    op.create_table(
        "revoked_access_tokens",
        sa.Column("token_digest", sa.String(length=64), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_revoked_access_tokens_user_id", "revoked_access_tokens", ["user_id"])


def downgrade():
    op.drop_index("ix_revoked_access_tokens_user_id", table_name="revoked_access_tokens")
    op.drop_table("revoked_access_tokens")
    op.drop_index("ix_account_requests_user_id", table_name="account_requests")
    op.drop_index("uq_active_account_request", table_name="account_requests")
    op.drop_table("account_requests")
    op.drop_column("users", "is_disabled")

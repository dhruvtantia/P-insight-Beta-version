"""Add owner-scoped accepted portfolio revisions.

Revision ID: 45d4a61c924e
Revises: 8d2f0c1e6a72
"""

from alembic import op
import sqlalchemy as sa

revision = "45d4a61c924e"
down_revision = "8d2f0c1e6a72"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "source_objects",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("sha256_digest", sa.String(64), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("media_type", sa.String(100), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "sha256_digest", name="uq_source_owner_digest"),
    )
    op.create_index("ix_source_objects_user_id", "source_objects", ["user_id"])
    op.create_table(
        "portfolio_revisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("portfolio_id", sa.Integer(), sa.ForeignKey("portfolios.id"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("source_object_id", sa.Integer(), sa.ForeignKey("source_objects.id"), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("portfolio_id", "number", name="uq_portfolio_revision_number"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_revision_owner_command"),
    )
    op.create_index("ix_portfolio_revisions_portfolio_id", "portfolio_revisions", ["portfolio_id"])
    op.create_index("ix_portfolio_revisions_user_id", "portfolio_revisions", ["user_id"])
    op.create_table(
        "holding_revisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("revision_id", sa.Integer(), sa.ForeignKey("portfolio_revisions.id"), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.UniqueConstraint("revision_id", "ordinal", name="uq_holding_revision_ordinal"),
    )
    op.create_index("ix_holding_revisions_revision_id", "holding_revisions", ["revision_id"])
    with op.batch_alter_table("portfolios") as batch_op:
        batch_op.add_column(sa.Column("active_revision_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_portfolios_active_revision_id", "portfolio_revisions", ["active_revision_id"], ["id"]
        )


def downgrade():
    with op.batch_alter_table("portfolios") as batch_op:
        batch_op.drop_constraint("fk_portfolios_active_revision_id", type_="foreignkey")
        batch_op.drop_column("active_revision_id")
    op.drop_index("ix_holding_revisions_revision_id", table_name="holding_revisions")
    op.drop_table("holding_revisions")
    op.drop_index("ix_portfolio_revisions_user_id", table_name="portfolio_revisions")
    op.drop_index("ix_portfolio_revisions_portfolio_id", table_name="portfolio_revisions")
    op.drop_table("portfolio_revisions")
    op.drop_index("ix_source_objects_user_id", table_name="source_objects")
    op.drop_table("source_objects")

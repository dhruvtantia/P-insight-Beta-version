"""Owned normalized observations; never relabel legacy quotes as verified."""
from alembic import op
import sqlalchemy as sa

revision = "e14b508c729a"
down_revision = "d93f2a401b65"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "market_observations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "portfolio_id",
            sa.Integer(),
            sa.ForeignKey("portfolios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "revision_id",
            sa.Integer(),
            sa.ForeignKey("portfolio_revisions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("durable_jobs.id", ondelete="CASCADE")),
        sa.Column("stage_id", sa.Integer(), sa.ForeignKey("job_stages.id", ondelete="CASCADE")),
        sa.Column("stage_key", sa.String(64), nullable=False),
        sa.Column("subject", sa.String(64), nullable=False),
        sa.Column("ticker", sa.String(20), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "revision_id", "stage_key", "subject", name="uq_market_revision_stage_subject"
        ),
    )
    for column in ("user_id", "portfolio_id", "revision_id", "job_id"):
        op.create_index("ix_market_observations_" + column, "market_observations", [column])


def downgrade():
    op.drop_table("market_observations")
